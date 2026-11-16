"""Human approval gates (script review, final review)."""

from __future__ import annotations

from ..errors import AwaitingApproval, ValidationFailed
from ..projects.stories import StoryStore
from ..schemas.state import Approval, StoryState
from ..util.timefmt import now_iso
from .common import StageResult, script_fingerprint
from .context import RunContext
from .fullscript import SKIP_MESSAGE

GATE_FOR_STAGE = {"script_review": "script", "final_review": "final"}
STAGE_FOR_GATE = {v: k for k, v in GATE_FOR_STAGE.items()}


def gate_fingerprint(store: StoryStore, story_id: str, gate: str) -> str | None:
    if gate == "script":
        script = store.read_script(story_id)
        return script_fingerprint(script) if script else None
    if gate == "final":
        st = store.read_state(story_id).stages.get("assembly")
        return st.fingerprint if st and st.status == "done" else None
    raise ValidationFailed(f"Unknown approval gate '{gate}'.")


def is_approved(store: StoryStore, story_id: str, gate: str) -> bool:
    appr = store.read_state(story_id).approvals.get(gate)
    fp = gate_fingerprint(store, story_id, gate)
    return bool(appr and appr.approved and fp and appr.fingerprint == fp)


def approve(store: StoryStore, story_id: str, gate: str, by: str = "user") -> Approval:
    fp = gate_fingerprint(store, story_id, gate)
    if fp is None:
        what = "script" if gate == "script" else "assembled video"
        raise ValidationFailed(f"There is nothing to approve yet: this story has no {what}.")
    approval = Approval(approved=True, at=now_iso(), by=by, fingerprint=fp)  # type: ignore[arg-type]

    def apply(st: StoryState) -> None:
        st.approvals[gate] = approval
        stage = st.stage(STAGE_FOR_GATE[gate])
        stage.status = "approved"
        stage.finished_at = now_iso()
        stage.message = f"Approved by {by}"
    store.update_state(story_id, apply)
    return approval


def restamp_if_approved(store: StoryStore, story_id: str, gate: str = "script") -> None:
    """After a user edit, keep an existing approval valid (user edits count as approval)."""
    st = store.read_state(story_id)
    if st.approvals.get(gate) and st.approvals[gate].approved:
        approve(store, story_id, gate, by="user")


def run_gate(ctx: RunContext, stage_id: str) -> StageResult:
    gate = GATE_FOR_STAGE[stage_id]
    if is_approved(ctx.store, ctx.story_id, gate):
        appr = ctx.store.read_state(ctx.story_id).approvals.get(gate)
        if gate == "script" and appr and appr.by == "user_script":
            return StageResult(status="skipped", message=SKIP_MESSAGE)
        return StageResult(status="approved", message="Approved")
    if ctx.brief.auto_approve:
        approve(ctx.store, ctx.story_id, gate, by="auto")
        ctx.log(f"{'Script' if gate == 'script' else 'Final video'} auto-approved (brief setting).")
        return StageResult(status="approved", message="Auto-approved")
    raise AwaitingApproval(gate)
