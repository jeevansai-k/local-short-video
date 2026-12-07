"""Full-script fast track: the user's own script is used as written.

No model is called. The text is split into scenes (``llm.fullscript``), written as ``script.json``, the
*Script & Scene Plan* and *Script Approval* stages are recorded as skipped, and the approval is stamped so a
run can start straight at the voiceover.
"""

from __future__ import annotations

from ..llm.fullscript import parse_full_script
from ..projects.stories import StoryStore
from ..schemas.brief import Brief
from ..schemas.script import Script, scene_id
from ..schemas.state import Approval, StoryState
from ..util.ids import fingerprint
from ..util.text import truncate
from ..util.timefmt import now_iso
from .common import script_fingerprint

SKIP_MESSAGE = "Skipped (User Script Provided)"
MOVES = ["zoom_in", "pan_right", "zoom_out", "pan_left"]


def build_script(brief: Brief, default_style: str = "") -> Script:
    parsed = parse_full_script(brief.idea, brief.target_duration_s)
    style = (brief.visual_style or default_style or "").strip()
    scenes = []
    for i, text in enumerate(parsed.scenes, start=1):
        d: dict = {"id": scene_id(i), "narration": text,
                   "image_prompt": ", ".join(x for x in (truncate(text, 200).rstrip(" .!?…;:,"), style) if x),
                   "motion_prompt": "slow cinematic camera movement", "camera_move": MOVES[(i - 1) % len(MOVES)]}
        hint = parsed.hints[i - 1] if i - 1 < len(parsed.hints) else None
        if hint and 0.5 <= hint <= 60:
            d["duration_hint_s"] = hint
        scenes.append(d)
    title = brief.title or parsed.title or truncate(parsed.scenes[0] if parsed.scenes else "Story", 60)
    return Script.model_validate({
        "title": title, "hook": parsed.scenes[0] if parsed.scenes else "", "language": brief.language, "scenes": scenes,
        "publish": {"title": title, "description": truncate(brief.idea, 200)},
        "generated_by": {"backend": "user", "model": "user-provided", "at": now_iso(), "attempts": 0,
                         "split": parsed.method,
                         "brief_fingerprint": fingerprint(brief.model_dump(mode="json",
                                                                           exclude={"created_at", "updated_at"}))},
    })


def install_user_script(store: StoryStore, story_id: str, brief: Brief, default_style: str = "") -> Script:
    script = build_script(brief, default_style)
    store.write_script(story_id, script)
    approval = Approval(approved=True, at=now_iso(), by="user_script", fingerprint=script_fingerprint(script))

    def apply(st: StoryState) -> None:
        for sid in ("script", "script_review"):
            s = st.stage(sid)
            s.status = "skipped"
            s.message = SKIP_MESSAGE
            s.finished_at = now_iso()
            s.error = None
        b = st.stage("brief")
        b.status, b.message, b.finished_at = "done", "Brief validated", now_iso()
        st.approvals["script"] = approval
        st.approvals.pop("final", None)
    store.update_state(story_id, apply)
    return script
