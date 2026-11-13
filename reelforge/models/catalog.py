"""Recommended low-VRAM model catalog (data only - nothing is downloaded from here
unless the user explicitly approves a download)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

CATALOG_FILE = Path(__file__).with_name("catalog.json")

MOCK_ENTRY = {
    "id": "mock-test-download", "stage": "test", "title": "Test download (local, 32 MB)", "recommended": False,
    "description": "Served by ReelForge itself. Use it to try pause / resume / cancel / verify without internet.",
    "source": {"type": "mock"}, "size_bytes": 32 * 1024 * 1024, "license": "n/a", "tier": "official",
    "dest_hint": "test", "vram_gb": 0, "ram_gb": 0,
}


@lru_cache(maxsize=1)
def _load() -> list[dict[str, Any]]:
    return json.loads(CATALOG_FILE.read_text(encoding="utf-8"))["entries"]


def load_catalog(include_mock: bool = False) -> list[dict[str, Any]]:
    entries = [dict(e) for e in _load()]
    if include_mock:
        entries.append(dict(MOCK_ENTRY))
    return entries


def catalog_entry(entry_id: str, include_mock: bool = True) -> dict[str, Any] | None:
    return next((e for e in load_catalog(include_mock) if e["id"] == entry_id), None)
