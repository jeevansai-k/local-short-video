"""Recommended low-VRAM model catalog (data only - nothing is downloaded from here
unless the user explicitly approves a download)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

CATALOG_FILE = Path(__file__).with_name("catalog.json")

@lru_cache(maxsize=1)
def _load() -> list[dict[str, Any]]:
    return json.loads(CATALOG_FILE.read_text(encoding="utf-8"))["entries"]


def load_catalog() -> list[dict[str, Any]]:
    return [dict(e) for e in _load()]


def catalog_entry(entry_id: str) -> dict[str, Any] | None:
    return next((e for e in load_catalog() if e["id"] == entry_id), None)
