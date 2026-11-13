"""Stages 6-7: keyframe images and optional AI motion clips."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from ..backends.mock import MockImage
from ..errors import OutOfMemory, ReelForgeError
from ..runtime.oom import is_oom, oom_advice
from ..runtime.profiles import degrade_keyframe, degrade_video, keyframe_size, valid_frames, video_size
from ..schemas.script import Scene
from ..util.atomic import atomic_write_json
from ..util.ids import fingerprint
from .common import StageResult, scene_file, scene_seed
from .context import RunContext


def compose_prompt(scene: Scene, style: str) -> str:
    p = scene.image_prompt.strip().rstrip(".,")
    style = (style or "").strip().rstrip(".,")
    if style and style.lower() not in p.lower():
        p = f"{p}, {style}"
    return p


def _negative(ctx: RunContext, scene: Scene) -> str:
    parts = [scene.negative_prompt or ctx.prompt_file("negative.txt").strip()]
    if ctx.sm.image.negative_prompt:
        parts.append(ctx.sm.image.negative_prompt)
    return ", ".join(p for p in parts if p)


def _style(ctx: RunContext) -> str:
    return ctx.brief.visual_style or ctx.prompt_file("image_style.txt").strip()


def keyframe_fingerprint(ctx: RunContext, backend, scene: Scene, index: int, size: tuple[int, int]) -> tuple[str, dict]:
    seed = scene_seed(ctx.story_id, ctx.brief.seed, index, scene.seed)
    params = {"prompt": compose_prompt(scene, _style(ctx)), "negative": _negative(ctx, scene), "seed": seed,
              "w": size[0], "h": size[1], "backend": backend.perf_key(),
              "cfg": {"steps": ctx.sm.image.steps, "cfg": ctx.sm.image.cfg, "sampler": ctx.sm.image.sampler,
                      "scheduler": ctx.sm.image.scheduler, "models": ctx.sm.image.models}}
    return fingerprint(params), params


def run_keyframes(ctx: RunContext) -> StageResult:
    script = ctx.script()
    backend = ctx.factory.image()
    family = getattr(getattr(backend, "template", None), "family", "")
    size = keyframe_size(ctx.profile, ctx.brief.aspect_ratio, backend.size_multiple(), family)
    n = len(script.scenes)
    generated = 0
    notes: list[str] = []
    ctx.paths.images.mkdir(parents=True, exist_ok=True)

    todo: list[tuple[int, Scene, str, dict[str, Any]]] = []
    for i, scene in enumerate(script.scenes, start=1):
        fp, params = keyframe_fingerprint(ctx, backend, scene, i, size)
        out = ctx.paths.images / scene_file(i, "png")
        item = ctx.item("keyframes", scene.id)
        if out.is_file() and item and item.fingerprint == fp and item.status == "done" \
                and not ctx.is_forced("keyframes", scene.id):
            continue
        todo.append((i, scene, fp, params))
    if not todo:
        ctx.progress(1.0, "All keyframes are up to date")
        return StageResult(status="done", message=f"{n} keyframes up to date", backend=backend.name,
                           model=backend.model_label())

    with ctx.runtime.exclusive("keyframes", backend):
        for k, (i, scene, fp, params) in enumerate(todo):
            ctx.checkpoint()
            out = ctx.paths.images / scene_file(i, "png")
            w, h = params["w"], params["h"]
            seed = params["seed"]
            if isinstance(backend, MockImage):
                backend.scene_index, backend.scene_count, backend.style = i, n, _style(ctx)
            attempts = 0
            while True:
                attempts += 1
                t0 = time.monotonic()
                try:
                    ctx.progress(k / len(todo), f"Scene {i}/{n}: generating {w}x{h}")
                    meta = backend.generate(
                        prompt=params["prompt"], negative=params["negative"], width=w, height=h, seed=seed,
                        out_path=out, cancel=ctx.cancel_requested,
                        on_progress=lambda f, m=None, k=k, i=i: ctx.progress(
                            (k + f) / len(todo), f"Scene {i}/{n}: {m or 'generating'}"))
                    break
                except Exception as exc:
                    if is_oom(exc):
                        smaller = degrade_keyframe(w, h, backend.size_multiple())
                        if ctx.app.auto_degrade_on_oom and smaller and attempts <= 3:
                            ctx.runtime._free_python_memory()
                            if hasattr(backend, "unload"):
                                backend.unload()
                            note = f"Scene {i}: out of GPU memory at {w}x{h}; retrying at {smaller[0]}x{smaller[1]}."
                            ctx.warn(note)
                            notes.append(note)
                            w, h = smaller
                            continue
                        raise OutOfMemory(f"Keyframe {i} ran out of GPU memory at {w}x{h}.",
                                          advice=oom_advice("keyframes", width=w, height=h))
                    if isinstance(exc, ReelForgeError) and exc.code in ("comfyui_unreachable", "model_missing",
                                                                        "model_not_configured"):
                        raise
                    if attempts >= 2 or ctx.cancel_requested():
                        raise
                    seed = (seed + 1) % (2**31 - 1)
                    ctx.warn(f"Scene {i}: generation failed ({exc}); retrying once with a new seed.")
            atomic_write_json(ctx.paths.images / scene_file(i, "json"),
                              {**params, "seed": seed, "w": w, "h": h, "meta": meta, "fingerprint": fp})
            ctx.set_item("keyframes", scene.id, status="done", fingerprint=fp, output=f"images/{out.name}",
                         seed=seed, attempts=attempts, error=None,
                         notes=[n_ for n_ in notes if n_.startswith(f"Scene {i}:")])
            ctx.clear_forced("keyframes", scene.id)
            ctx.estimator.record("keyframes", time.monotonic() - t0)
            generated += 1
            ctx.progress((k + 1) / len(todo), f"Scene {i}/{n}: done")
    return StageResult(message=f"{generated} generated, {n - generated} reused ({size[0]}x{size[1]})",
                       backend=backend.name, model=backend.model_label())


# ------------------------------------------------------------------ motion
@dataclass
class MotionItem:
    index: int
    scene: Scene
    fingerprint: str
    params: dict[str, Any]


def motion_plan(ctx: RunContext, backend=None) -> tuple[list[MotionItem], str | None]:
    """Which scenes get an AI clip and with which parameters. Returns (items, reason_if_none)."""
    mode = ctx.brief.motion_mode
    if mode in ("kenburns", "static"):
        return [], "Ken Burns pan/zoom is applied during assembly (no video model needed)."
    if ctx.sm.video.backend == "none":
        return [], "AI motion was requested, but no video model is configured; using Ken Burns."
    script = ctx.script()
    if mode == "ai_all":
        chosen = list(enumerate(script.scenes, start=1))
    else:
        chosen = [(i, s) for i, s in enumerate(script.scenes, start=1) if s.use_ai_motion]
    limit = min(ctx.sm.video.max_ai_scenes, ctx.profile.max_ai_scenes) if mode == "ai_selected" else ctx.sm.video.max_ai_scenes
    if len(chosen) > limit:
        chosen = chosen[:limit]
    if not chosen:
        return [], "No scenes are marked for AI motion."
    w, h = video_size(ctx.profile, ctx.brief.aspect_ratio)
    frames = valid_frames(ctx.profile.video_frames)
    fps = ctx.sm.video.fps
    if ctx.sm.video.backend == "comfyui":
        tpl = ctx.factory.templates().get(ctx.sm.video.template)
        if tpl is not None and tpl.fps:
            fps = tpl.fps
    style = ctx.prompt_file("motion_style.txt").strip()
    items = []
    for i, scene in chosen:
        key_item = ctx.item("keyframes", scene.id)
        seed = scene_seed(ctx.story_id, ctx.brief.seed, i, scene.seed)
        prompt = ", ".join(p for p in (scene.motion_prompt, style) if p) or "subtle cinematic motion"
        params = {"prompt": prompt, "negative": "", "w": w, "h": h, "frames": frames, "fps": fps, "seed": seed,
                  "keyframe": key_item.fingerprint if key_item else None,
                  "backend": f"{ctx.sm.video.backend}:{ctx.sm.video.template if ctx.sm.video.backend == 'comfyui' else ''}",
                  "cfg": {"steps": ctx.sm.video.steps, "cfg": ctx.sm.video.cfg, "models": ctx.sm.video.models}}
        items.append(MotionItem(i, scene, fingerprint(params), params))
    return items, None


def run_motion(ctx: RunContext) -> StageResult:
    items, reason = motion_plan(ctx)
    if not items:
        ctx.progress(1.0, reason)
        if reason and "requested" in reason:
            ctx.warn(reason)
        return StageResult(status="skipped", message=reason or "Skipped")
    backend = ctx.factory.video()
    if backend is None:
        return StageResult(status="skipped", message="No video backend configured.")
    todo = []
    for it in items:
        out = ctx.paths.clips / scene_file(it.index, "mp4")
        st = ctx.item("motion", it.scene.id)
        if out.is_file() and st and st.fingerprint == it.fingerprint and st.status == "done" \
                and not ctx.is_forced("motion", it.scene.id):
            continue
        todo.append(it)
    if not todo:
        ctx.progress(1.0, "All clips are up to date")
        return StageResult(message=f"{len(items)} clips up to date", backend=backend.name, model=backend.model_label())
    ctx.paths.clips.mkdir(parents=True, exist_ok=True)
    generated = 0
    with ctx.runtime.exclusive("motion", backend):
        for k, it in enumerate(todo):
            ctx.checkpoint()
            out = ctx.paths.clips / scene_file(it.index, "mp4")
            image = ctx.paths.images / scene_file(it.index, "png")
            if not image.is_file():
                raise ReelForgeError(f"Keyframe for scene {it.index} is missing; run the keyframes stage first.")
            w, h, frames = it.params["w"], it.params["h"], it.params["frames"]
            attempts = 0
            while True:
                attempts += 1
                t0 = time.monotonic()
                try:
                    meta = backend.animate(
                        image_path=image, prompt=it.params["prompt"], negative=it.params["negative"], width=w,
                        height=h, frames=frames, fps=it.params["fps"], seed=it.params["seed"], out_path=out,
                        cancel=ctx.cancel_requested,
                        on_progress=lambda f, m=None, k=k, it=it: ctx.progress(
                            (k + f) / len(todo), f"Scene {it.index}: {m or 'animating'}"))
                    break
                except Exception as exc:
                    if is_oom(exc):
                        smaller = degrade_video(w, h, frames)
                        if ctx.app.auto_degrade_on_oom and smaller and attempts <= 3:
                            backend.unload()
                            ctx.warn(f"Scene {it.index}: out of GPU memory ({w}x{h}, {frames} frames); retrying with "
                                     f"{smaller[0]}x{smaller[1]}, {smaller[2]} frames.")
                            w, h, frames = smaller
                            continue
                        raise OutOfMemory(f"Clip for scene {it.index} ran out of GPU memory.",
                                          advice=oom_advice("motion", frames=frames))
                    raise
            ctx.set_item("motion", it.scene.id, status="done", fingerprint=it.fingerprint,
                         output=f"clips/{out.name}", seed=it.params["seed"], attempts=attempts, error=None)
            atomic_write_json(ctx.paths.clips / scene_file(it.index, "json"), {**it.params, "meta": meta})
            ctx.clear_forced("motion", it.scene.id)
            ctx.estimator.record("motion", time.monotonic() - t0)
            generated += 1
    return StageResult(message=f"{generated} clips generated, {len(items) - generated} reused",
                       backend=backend.name, model=backend.model_label())
