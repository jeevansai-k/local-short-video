"""Job queue, job events (REST + SSE) and worker control."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from ...db import loads
from ...errors import Conflict, NotFound
from ..hub import sse_format, sse_stream
from ..state import AppState, get_state

router = APIRouter(tags=["jobs"])


def _event_row(r: dict[str, Any]) -> dict[str, Any]:
    return {"type": "job_event", "id": r["id"], "job_id": r["job_id"], "ts": r["ts"], "event": r["type"],
            "stage": r["stage"], "level": r["level"], "message": r["message"], "data": loads(r["data"], {})}


@router.get("/jobs")
def list_jobs(status: str | None = None, project: str | None = None, story: str | None = None, limit: int = 50,
              state: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    jobs = state.queue.list(status=status, project=project, story=story, limit=limit)
    for j in jobs:
        j["queue_position"] = state.queue.queue_position(j["id"]) if j["status"] == "queued" else None
    return jobs


@router.get("/jobs/{job_id}")
def get_job(job_id: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    job = state.queue.require(job_id)
    job["queue_position"] = state.queue.queue_position(job_id)
    return job


@router.get("/jobs/{job_id}/events")
def job_events(job_id: str, after: int = 0, limit: int = 500, include_progress: bool = False,
               state: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    state.queue.require(job_id)
    sql = "SELECT * FROM job_events WHERE job_id=? AND id > ?"
    if not include_progress:
        sql += " AND type != 'progress'"
    sql += " ORDER BY id LIMIT ?"
    rows = state.db.query(sql, (job_id, after, max(1, min(2000, limit))))
    return [_event_row(r) for r in rows]


@router.get("/jobs/{job_id}/stream")
async def job_stream(job_id: str, request: Request, state: AppState = Depends(get_state)) -> StreamingResponse:
    state.queue.require(job_id)
    last = request.headers.get("last-event-id")
    after = int(last) if last and last.isdigit() else 0
    rows = state.db.query("SELECT * FROM job_events WHERE job_id=? AND id > ? AND type != 'progress' "
                          "ORDER BY id DESC LIMIT 400", (job_id, after))
    initial = [sse_format(_event_row(r), event="job_event", event_id=r["id"]) for r in reversed(rows)]
    prog = state.db.query_one("SELECT * FROM job_events WHERE job_id=? AND type='progress' ORDER BY id DESC LIMIT 1",
                              (job_id,))
    if prog and prog["id"] > after:
        initial.append(sse_format(_event_row(prog), event="job_event", event_id=prog["id"]))
    return StreamingResponse(
        sse_stream(request, state.hub, initial=initial,
                   filter_fn=lambda m: m.get("type") != "job_event" or m.get("job_id") == job_id),
        media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/jobs/{job_id}/{action}")
def job_action(job_id: str, action: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    if action not in ("pause", "resume", "cancel", "retry"):
        raise NotFound(f"Unknown action '{action}'.")
    return state.queue.request(job_id, action)


# ------------------------------------------------------------------ worker
@router.get("/worker")
def worker_status(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return state.supervisor.status()


@router.post("/worker/restart")
def worker_restart(state: AppState = Depends(get_state)) -> dict[str, Any]:
    state.supervisor.enabled = True
    state.supervisor.restart()
    return state.supervisor.status()


@router.post("/worker/unload")
def worker_unload(state: AppState = Depends(get_state)) -> dict[str, Any]:
    """Ask Ollama/ComfyUI to drop all loaded models (only while no job is running)."""
    running = state.queue.list(status="running", limit=1)
    if running:
        raise Conflict("A job is running; pause or cancel it before unloading models.")
    from ...runtime.engines import EngineControl

    notes = EngineControl(state.settings(), state.env).release({"ollama", "comfyui"})
    return {"notes": notes or ["No external engine had models loaded (or none is running)."]}
