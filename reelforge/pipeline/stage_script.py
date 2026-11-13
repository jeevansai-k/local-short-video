"""Stages 1-2: brief validation and script generation."""

from __future__ import annotations

from ..backends.mock import MockLLM
from ..errors import ReelForgeError
from ..llm.parsing import SCRIPT_JSON_SCHEMA, narration_word_stats, parse_script
from ..llm.prompts import INPUT_INSTRUCTIONS, render
from ..llm.splitter import WORDS_PER_SECOND, scene_count_for, split_into_scenes, target_words
from ..schemas.common import LANGUAGES
from ..schemas.script import Script, scene_id
from ..schemas.state import StoryState
from ..util.ids import fingerprint
from ..util.text import truncate
from ..util.timefmt import now_iso
from .common import StageResult
from .context import RunContext


def run_brief(ctx: RunContext) -> StageResult:
    b = ctx.brief
    ctx.progress(1.0, "Brief validated")
    return StageResult(message=f"{b.target_duration_s}s {b.aspect_ratio} {b.story_type}, profile {ctx.profile.label}",
                       fingerprint=fingerprint(b.model_dump(mode="json", exclude={"created_at", "updated_at"})))


def _prompt_vars(ctx: RunContext) -> dict[str, object]:
    b = ctx.brief
    n = scene_count_for(b.target_duration_s)
    return {
        "language_name": LANGUAGES.get(b.language, b.language),
        "words_per_second": WORDS_PER_SECOND,
        "target_words": target_words(b.target_duration_s),
        "duration": b.target_duration_s,
        "scene_count": n,
        "guidance": "",
        "story_type": b.story_type,
        "tone": b.tone or "engaging",
        "visual_style": b.visual_style or ctx.prompt_file("image_style.txt").strip() or "cinematic",
        "input_instructions": INPUT_INSTRUCTIONS.get(b.input_mode, INPUT_INSTRUCTIONS["idea"]),
        "idea": b.idea,
    }


def _fallback_script(ctx: RunContext, n: int) -> Script:
    """Deterministic script for full_script input when the LLM output is unusable."""
    b = ctx.brief
    style = b.visual_style or ctx.prompt_file("image_style.txt").strip()
    narr = split_into_scenes(b.idea, n)
    scenes = []
    moves = ["zoom_in", "pan_right", "zoom_out", "pan_left"]
    for i, text in enumerate(narr, start=1):
        scenes.append({"id": scene_id(i), "narration": text,
                       "image_prompt": f"{truncate(text, 200)}, {style}".strip(", "),
                       "motion_prompt": "slow cinematic camera movement", "camera_move": moves[(i - 1) % 4]})
    title = b.title or truncate(narr[0] if narr else "Story", 60)
    return Script.model_validate({"title": title, "hook": narr[0] if narr else "", "language": b.language,
                                  "scenes": scenes, "publish": {"title": title, "description": truncate(b.idea, 200)}})


def run_script(ctx: RunContext) -> StageResult:
    existing = ctx.store.read_script(ctx.story_id)
    if existing is not None and not ctx.plan.get("regenerate_script"):
        ctx.progress(1.0, "Using the existing script")
        return StageResult(status="skipped", message=f"Using existing script ({len(existing.scenes)} scenes)")
    b = ctx.brief
    backend = ctx.factory.llm()
    if isinstance(backend, MockLLM):
        backend.set_context(b)
    vars_ = _prompt_vars(ctx)
    n = int(vars_["scene_count"])
    system = render(ctx.prompt_file("script_system.md"), vars_)
    user = render(ctx.prompt_file("script_user.md"), vars_)
    repair_tpl = ctx.prompt_file("repair.md")
    original = b.idea if b.input_mode == "full_script" else None
    expected_tokens = n * 110 + 200
    script: Script | None = None
    attempts = 0
    errors: list[str] = []
    with ctx.runtime.exclusive("script", backend):
        messages_user = user
        for attempt in range(3):
            ctx.checkpoint()
            attempts = attempt + 1
            base = attempt / 3
            raw = backend.generate(
                system, messages_user, json_schema=SCRIPT_JSON_SCHEMA, expected_tokens=expected_tokens,
                on_progress=lambda f, m=None, base=base: ctx.progress(base + f / 3, m or "Writing script…"),
                cancel=ctx.cancel_requested)
            script, errors = parse_script(raw, language=b.language, expected_scenes=n, original_script=original)
            if script is not None:
                break
            ctx.warn(f"Script attempt {attempts} was not usable: {'; '.join(errors)[:300]}")
            messages_user = (user + "\n\nYour previous answer was:\n" + truncate(raw, 3000) + "\n\n"
                             + render(repair_tpl, {"errors": "\n".join(f"- {e}" for e in errors)}))
    if script is None:
        if b.input_mode == "full_script":
            ctx.warn("Falling back to a deterministic scene split of your script.")
            script = _fallback_script(ctx, n)
        else:
            raise ReelForgeError("The language model did not return a usable script after 3 attempts.",
                                 code="llm_bad_output", details={"errors": errors})
    stats = narration_word_stats(script, b.target_duration_s)
    if stats["target_words"] and abs(stats["words"] - stats["target_words"]) / stats["target_words"] > 0.35:
        ctx.warn(f"The script has {int(stats['words'])} words; about {int(stats['target_words'])} fit "
                 f"{b.target_duration_s}s. Consider editing it.")
    script = script.model_copy(update={
        "language": b.language,
        "generated_by": {"backend": backend.name, "model": backend.model_label(), "at": now_iso(),
                         "attempts": attempts,
                         "brief_fingerprint": fingerprint(b.model_dump(mode="json", exclude={"created_at", "updated_at"}))},
        "edited_by_user": False,
    })
    ctx.store.write_script(ctx.story_id, script)

    def reset(st: StoryState) -> None:
        st.approvals.pop("script", None)
        st.approvals.pop("final", None)
    ctx.update_state(reset)
    ctx.progress(1.0, f"Script ready: {len(script.scenes)} scenes")
    return StageResult(message=f"{len(script.scenes)} scenes, {int(stats['words'])} words",
                       backend=backend.name, model=backend.model_label())
