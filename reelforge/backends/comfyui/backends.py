"""Image and video backends that run ComfyUI workflow templates."""

from __future__ import annotations

import io
import logging
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

from ...errors import ModelNotConfigured, ReelForgeError
from ...media import encoders as enc_mod
from ...media.assemble import CPU_H264
from ...media.ffmpeg import FFmpegInfo, run_ffmpeg
from ..base import CancelFn, ImageBackend, ProgressFn, VideoBackend, _never, _noop_progress
from .client import ComfyUIClient, ComfyUIError
from .manager import ComfyUIProcess
from .templates import WorkflowTemplate

log = logging.getLogger(__name__)

VIDEO_EXT = (".mp4", ".webm", ".mov", ".mkv", ".gif", ".webp")


class _ComfyBase:
    engine = "comfyui"
    heavy = True
    supports_offload = True

    def __init__(self, client: ComfyUIClient, template: WorkflowTemplate, models: dict[str, str],
                 overrides: dict[str, Any], process: ComfyUIProcess | None = None) -> None:
        self.client = client
        self.template = template
        self.models = {k: v for k, v in (models or {}).items() if v}
        self.overrides = {k: v for k, v in (overrides or {}).items() if v is not None}
        self.process = process
        self._validated = False

    def model_label(self) -> str:
        main = next(iter(self.template.required_models), None)
        chosen = self.models.get(main) if main else None
        default = self.template.required_models.get(main, {}).get("default") if main else None
        return f"{self.template.id}:{chosen or default or ''}"

    def check(self) -> None:
        if self.process is not None and self.process.command:
            return  # will be started on load()
        self.client.system_stats()

    def load(self) -> None:
        if self.process is not None:
            self.process.ensure_running()
        else:
            self.client.system_stats()
        if not self._validated:
            problems = self.template.validate(self.client.object_info(refresh=True), self.models)
            if problems:
                raise ModelNotConfigured(
                    f"ComfyUI is missing what the '{self.template.title}' workflow needs.",
                    code="model_missing", advice=problems + ["Then press Retry."],
                    details={"problems": problems})
            self._validated = True

    def unload(self) -> None:
        self.client.free(unload_models=True, free_memory=True)

    def vram_estimate_gb(self) -> float | None:
        return self.template.vram_gb

    def ram_estimate_gb(self) -> float | None:
        return self.template.ram_gb

    def _values(self, **kw: Any) -> dict[str, Any]:
        vals = {**self.models, **self.overrides, **kw}
        return {k: v for k, v in vals.items() if v is not None}


class ComfyUIImage(_ComfyBase, ImageBackend):
    name = "comfyui"

    def size_multiple(self) -> int:
        return self.template.size_multiple

    def generate(self, *, prompt: str, negative: str, width: int, height: int, seed: int, out_path: Path,
                 on_progress: ProgressFn = _noop_progress, cancel: CancelFn = _never) -> dict[str, Any]:
        values = self._values(positive_prompt=prompt, negative_prompt=negative, seed=int(seed), width=width,
                              height=height, filename_prefix=f"reelforge/{out_path.stem}")
        wf = self.template.build(values)
        pid = self.client.queue_prompt(wf)
        hist = self.client.wait(pid, on_progress=on_progress, cancel=cancel, expected_seconds=60)
        files = [f for f in self.client.collect_files(hist, self.template.outputs or None)
                 if f["filename"].lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
        if not files:
            raise ComfyUIError("The workflow finished but produced no image.")
        f = files[0]
        data = self.client.view(f["filename"], f.get("subfolder", ""), f.get("type", "output"))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img = Image.open(io.BytesIO(data))
        img.convert("RGB").save(out_path, "PNG")
        return {"width": img.width, "height": img.height, "seed": seed, "prompt_id": pid,
                "template": self.template.id, "comfy_file": f["filename"]}


class ComfyUIVideo(_ComfyBase, VideoBackend):
    name = "comfyui"

    def __init__(self, *args: Any, ffmpeg: FFmpegInfo, encoder_planner: Any = None, **kw: Any) -> None:
        super().__init__(*args, **kw)
        self.ffmpeg = ffmpeg
        self.encoder_planner = encoder_planner  # codec -> EncoderChoice, decided from live VRAM

    def _clip_encoder(self):
        """The video model is still resident here, so VRAM is usually scarce: the planner decides GPU vs CPU."""
        return self.encoder_planner("h264") if self.encoder_planner else CPU_H264

    @staticmethod
    def _encode_tail(choice, tmp_out: Path) -> list[str]:
        vf = ["-vf", enc_mod.filter_tail(choice)] if choice.api == "vaapi" else []
        return [*vf, *enc_mod.video_args(choice, crf=16, preset="veryfast", intermediate=True), str(tmp_out)]

    def animate(self, *, image_path: Path, prompt: str, negative: str, width: int, height: int, frames: int,
                fps: int, seed: int, out_path: Path, on_progress: ProgressFn = _noop_progress,
                cancel: CancelFn = _never) -> dict[str, Any]:
        start_name = self.client.upload_image(image_path, name=f"reelforge_{out_path.stem}.png")
        values = self._values(positive_prompt=prompt, negative_prompt=negative, seed=int(seed), width=width,
                              height=height, frames=int(frames), start_image=start_name,
                              filename_prefix=f"reelforge/{out_path.stem}")
        wf = self.template.build(values)
        pid = self.client.queue_prompt(wf)
        hist = self.client.wait(pid, on_progress=lambda f, m=None: on_progress(0.9 * f, m), cancel=cancel,
                                expected_seconds=300)
        files = self.client.collect_files(hist, self.template.outputs or None)
        videos = [f for f in files if f["filename"].lower().endswith(VIDEO_EXT) and not f["filename"].lower().endswith(".png")]
        frames_files = sorted([f for f in files if f["filename"].lower().endswith(".png")],
                              key=lambda f: f["filename"])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = out_path.with_name(out_path.stem + ".part.mp4")
        choice = self._clip_encoder()
        pre = enc_mod.pre_input_args(choice)
        with tempfile.TemporaryDirectory(prefix="rf_clip_") as td:
            tdp = Path(td)
            if videos:
                v = videos[0]
                src = tdp / Path(v["filename"]).name
                src.write_bytes(self.client.view(v["filename"], v.get("subfolder", ""), v.get("type", "output")))
                args = [*pre, "-i", str(src), "-an", *self._encode_tail(choice, tmp_out)]
            elif frames_files:
                for i, f in enumerate(frames_files):
                    (tdp / f"f_{i:05d}.png").write_bytes(
                        self.client.view(f["filename"], f.get("subfolder", ""), f.get("type", "output")))
                    if cancel():
                        from ...errors import JobCancelled

                        raise JobCancelled()
                args = [*pre, "-framerate", str(self.template.fps or fps), "-i", str(tdp / "f_%05d.png"),
                        *self._encode_tail(choice, tmp_out)]
            else:
                raise ComfyUIError("The video workflow finished but produced no frames or video file.")
            run_ffmpeg(self.ffmpeg.ffmpeg, args, cancel_check=cancel)
        tmp_out.replace(out_path)
        on_progress(1.0, None)
        if not out_path.is_file():
            raise ReelForgeError("Clip encoding failed.", code="video_failed")
        return {"frames": len(frames_files) or frames, "fps": self.template.fps or fps, "width": width,
                "height": height, "seed": seed, "prompt_id": pid, "template": self.template.id,
                "encoder": choice.label}
