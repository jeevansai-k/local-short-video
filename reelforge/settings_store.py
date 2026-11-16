"""Load/save the UI-editable :class:`AppSettings` from the SQLite settings table."""

from __future__ import annotations

import logging
from typing import Any

from pydantic import ValidationError

from .db import Database
from .schemas.settings import AppSettings, deep_merge, strip_legacy

log = logging.getLogger(__name__)
KEY = "app_settings"


def load_app_settings(db: Database) -> AppSettings:
    stored = db.get_setting(KEY, {}) or {}
    try:
        return AppSettings.model_validate(deep_merge(AppSettings().model_dump(), strip_legacy(stored)))
    except ValidationError as exc:
        log.warning("Stored settings are invalid (%s); using defaults.", exc.errors()[:2])
        return AppSettings()


def save_app_settings(db: Database, settings: AppSettings) -> AppSettings:
    db.set_setting(KEY, settings.model_dump(mode="json"))
    return settings


def patch_app_settings(db: Database, patch: dict[str, Any]) -> AppSettings:
    current = load_app_settings(db).model_dump(mode="json")
    merged = deep_merge(current, strip_legacy(patch))
    settings = AppSettings.model_validate(merged)
    return save_app_settings(db, settings)
