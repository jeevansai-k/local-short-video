"""Startup config sanitizer: a saved model that the local server no longer offers is migrated, not sent.

A text-model name can be remembered in four places (global settings, the global model map, per-project
overrides, and the plan stored on a queued job). If the server that owns the name is reachable and does not
list it, sending it would only produce a load error (or, on LM Studio, a crash while it tries to load a
huge model), so the reference is replaced by the best lightweight model that *is* installed - or cleared when
the server has no model at all. References whose server is unreachable are left alone (nothing is known).
"""

from __future__ import annotations

import logging
import time
from typing import Any

from ..config import Settings
from ..db import Database
from ..projects.manager import ProjectManager
from ..schemas.settings import AppSettings
from ..settings_store import load_app_settings, save_app_settings
from .llm_discovery import discover, lightweight_choice
from .workflow import OLLAMA_PREFIX, OPENAI_PREFIX

log = logging.getLogger(__name__)
REPORT_KEY = "sanitizer_report"
ACTIVE_JOB_STATES = ("queued", "paused", "blocked", "interrupted", "failed", "awaiting_approval")
_JOBS_SQL = "SELECT id, plan FROM jobs WHERE status IN (" + ",".join("?" * len(ACTIVE_JOB_STATES)) + ")"


def load_report(db: Database) -> list[dict[str, Any]]:
    return db.get_setting(REPORT_KEY, []) or []


def _append(db: Database, entries: list[dict[str, Any]]) -> None:
    if entries:
        db.set_setting(REPORT_KEY, (entries + load_report(db))[:25])


class _Catalog:
    """What the servers offer right now, plus helpers to decide whether a saved reference is dead."""

    def __init__(self, found: dict[str, Any]) -> None:
        self.reachable = {k: bool(v["reachable"]) for k, v in found["providers"].items()}
        self.by_provider: dict[str, list[dict[str, Any]]] = {"lmstudio": [], "ollama": []}
        for m in found["models"]:
            self.by_provider[m["provider"]].append(m)

    def dead(self, provider: str, raw: str) -> bool:
        if not raw or not self.reachable.get(provider):
            return False
        names = {m["model"] for m in self.by_provider[provider]}
        if provider == "ollama" and ":" not in raw:
            names |= {n.split(":")[0] for n in names}
        return raw not in names

    def replacement(self, provider: str) -> dict[str, Any] | None:
        return lightweight_choice(self.by_provider[provider])


def _split(map_id: str) -> tuple[str, str] | None:
    if map_id.startswith(OPENAI_PREFIX):
        return "lmstudio", map_id[len(OPENAI_PREFIX):]
    if map_id.startswith(OLLAMA_PREFIX):
        return "ollama", map_id[len(OLLAMA_PREFIX):]
    return None


def _fix_map_id(cat: _Catalog, map_id: str | None) -> tuple[str | None, dict[str, Any] | None]:
    """Returns (new_value, replacement_model) when ``map_id`` is dead, else (map_id, None)."""
    parts = _split(map_id or "")
    if not parts or not cat.dead(*parts):
        return map_id, None
    rep = cat.replacement(parts[0])
    return (rep["id"] if rep else None), rep


def sanitize(db: Database, env: Settings, projects: ProjectManager,
             found: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Run the sanitizer once. Returns the entries it recorded (empty = nothing was stale)."""
    app = load_app_settings(db)
    found = found if found is not None else discover(app, env)
    cat = _Catalog(found)
    now = time.time()
    changes: list[dict[str, Any]] = []

    def note(scope: str, what: str, old: str, new: str | None, why: str) -> None:
        changes.append({"at": now, "scope": scope, "field": what, "from": old, "to": new or "(cleared)", "reason": why})
        log.warning("Config sanitizer: %s %s %r -> %r (%s)", scope, what, old, new, why)

    why = "the model is not installed on the local server any more"

    # ---- global settings
    dirty = False
    old = app.model_map.script_model
    new, rep = _fix_map_id(cat, old)
    if old and new != old:
        app.model_map.script_model = new
        note("all projects", "script_model", old, new, why)
        dirty = True
    llm = app.stage_models.llm
    provider = {"openai_compat": "lmstudio", "ollama": "ollama"}.get(llm.backend, "")
    if llm.model and cat.dead(provider, llm.model):
        rep = cat.replacement(provider)
        note("all projects", "llm.model", llm.model, rep["model"] if rep else None, why)
        llm.model = rep["model"] if rep else ""
        dirty = True
    if dirty:
        save_app_settings(db, app)

    # ---- project overrides
    for slug in projects.slugs():
        try:
            cfg = projects.get_config(slug)
        except Exception:
            continue
        changed = False
        old = cfg.model_map.get("script_model")
        if old:
            new, _ = _fix_map_id(cat, old)
            if new != old:
                if new:
                    cfg.model_map["script_model"] = new
                else:
                    cfg.model_map.pop("script_model", None)
                note(f"project {slug}", "script_model", old, new, why)
                changed = True
        pllm = cfg.stage_models.get("llm") or {}
        pm = pllm.get("model")
        if pm:
            provider = {"openai_compat": "lmstudio", "ollama": "ollama"}.get(pllm.get("backend") or llm.backend, "")
            if cat.dead(provider, pm):
                rep = cat.replacement(provider)
                if rep:
                    pllm["model"] = rep["model"]
                else:
                    pllm.pop("model", None)
                note(f"project {slug}", "llm.model", pm, rep["model"] if rep else None, why)
                cfg.stage_models["llm"] = pllm
                changed = True
        if changed:
            projects.save_config(slug, cfg)

    # ---- plans stored on jobs that can still run (a retry must not resurrect a dead model)
    for row in db.query(_JOBS_SQL, ACTIVE_JOB_STATES):
        from ..db import dumps, loads

        plan = loads(row["plan"], {}) or {}
        mm = plan.get("model_map") or {}
        old = mm.get("script_model")
        if old:
            new, _ = _fix_map_id(cat, old)
            if new != old:
                if new:
                    mm["script_model"] = new
                else:
                    mm.pop("script_model", None)
                plan["model_map"] = mm
                db.execute("UPDATE jobs SET plan=? WHERE id=?", (dumps(plan), row["id"]))
                note(f"job {row['id']}", "script_model", old, new, why)

    _append(db, changes)
    return changes


def clear_for_all(db: Database, projects: ProjectManager, map_id: str) -> int:
    """"Use for all text stages": make ``map_id`` the one text model everywhere. Returns how many places changed."""
    from ..db import dumps, loads

    app: AppSettings = load_app_settings(db)
    n = 0
    app.model_map.script_model = map_id
    # a stale bare model name next to the map is dead weight and a source of confusion: drop it
    if app.stage_models.llm.model:
        app.stage_models.llm.model = ""
    save_app_settings(db, app)
    for slug in projects.slugs():
        try:
            cfg = projects.get_config(slug)
        except Exception:
            continue
        changed = False
        if cfg.model_map.pop("script_model", None):
            changed = True
        llm = cfg.stage_models.get("llm") or {}
        if llm.pop("model", None) is not None or llm.pop("backend", None) is not None:
            changed = True
            if llm:
                cfg.stage_models["llm"] = llm
            else:
                cfg.stage_models.pop("llm", None)
        if changed:
            projects.save_config(slug, cfg)
            n += 1
    for row in db.query(_JOBS_SQL, ACTIVE_JOB_STATES):
        plan = loads(row["plan"], {}) or {}
        if (plan.get("model_map") or {}).pop("script_model", None) is not None:
            db.execute("UPDATE jobs SET plan=? WHERE id=?", (dumps(plan), row["id"]))
            n += 1
    return n
