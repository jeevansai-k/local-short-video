"""Text-model discovery, 1-token test ping, "use for all text stages", load-failure recovery, sanitizer."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ...errors import ValidationFailed
from ...models.llm_discovery import discover, lightweight_choice, test_model
from ...models.sanitizer import clear_for_all, load_report, sanitize
from ...models.workflow import OLLAMA_PREFIX, OPENAI_PREFIX, check_assignment, make_lookup
from ..state import AppState, get_state
from .workflow import _live_records

router = APIRouter(tags=["llm"])


@router.get("/llm/models")
async def llm_models(state: AppState = Depends(get_state)) -> dict[str, Any]:
    """Fresh list from LM Studio (/api/v0/models, else /v1/models) and Ollama (/api/tags + /api/ps)."""
    found = await asyncio.to_thread(discover, state.settings(), state.env)
    pick = lightweight_choice([m for m in found["models"]])
    found["suggested"] = pick["id"] if pick else None
    return found


class TestBody(BaseModel):
    model_id: str  # openai:<id> | ollama:<tag>


def _provider_and_name(model_id: str) -> tuple[str, str]:
    if model_id.startswith(OPENAI_PREFIX):
        return "lmstudio", model_id[len(OPENAI_PREFIX):]
    if model_id.startswith(OLLAMA_PREFIX):
        return "ollama", model_id[len(OLLAMA_PREFIX):]
    raise ValidationFailed("Only models reported by LM Studio or Ollama can be tested here.")


@router.post("/llm/test")
async def llm_test(body: TestBody, state: AppState = Depends(get_state)) -> dict[str, Any]:
    """Ask the server for ONE token. 200 OK proves the model can really be loaded and run."""
    provider, name = _provider_and_name(body.model_id)
    result = await asyncio.to_thread(test_model, state.settings(), state.env, provider, name)
    result["model"] = name
    return result


class UseAllBody(BaseModel):
    model_id: str
    retry_job_id: str | None = None


@router.post("/llm/use-for-all")
async def use_for_all(body: UseAllBody, state: AppState = Depends(get_state)) -> dict[str, Any]:
    """Make this the one text model everywhere (global, every project override, queued job plans) and,
    optionally, retry a failed job from the stage where it stopped, keeping all earlier progress."""
    _provider_and_name(body.model_id)
    _, live = await asyncio.to_thread(_live_records, state)
    rec = make_lookup(state.scanner, live)(body.model_id)
    if rec is None:
        raise ValidationFailed("That model is not offered by the local server any more. Refresh the list.")
    compat = check_assignment("script_model", rec)
    if not compat.ok:
        raise ValidationFailed(compat.errors[0])
    changed = clear_for_all(state.db, state.projects, body.model_id)
    retried = False
    if body.retry_job_id:
        state.queue.request(body.retry_job_id, "retry")
        retried = True
    state.hub.publish({"type": "settings", "settings": state.settings().model_dump(mode="json")})
    return {"saved": True, "model_id": body.model_id, "name": rec["name"], "places_updated": changed,
            "retried": retried, "warnings": compat.warnings}


@router.post("/llm/sanitize")
async def llm_sanitize(state: AppState = Depends(get_state)) -> dict[str, Any]:
    changes = await asyncio.to_thread(sanitize, state.db, state.env, state.projects)
    return {"changes": changes, "report": load_report(state.db)}


@router.get("/llm/sanitizer-report")
def sanitizer_report(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return {"report": load_report(state.db)}


@router.delete("/llm/sanitizer-report")
def clear_report(state: AppState = Depends(get_state)) -> dict[str, bool]:
    state.db.set_setting("sanitizer_report", [])
    return {"ok": True}
