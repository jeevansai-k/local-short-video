from __future__ import annotations

import zlib
from dataclasses import dataclass
from typing import Any

from ..schemas.script import Script
from ..util.ids import fingerprint


@dataclass
class StageResult:
    status: str = "done"  # done | skipped
    message: str = ""
    backend: str | None = None
    model: str | None = None
    fingerprint: str | None = None


def scene_file(index: int, ext: str) -> str:
    return f"scene_{index:02d}.{ext}"


def base_seed(story_id: str, brief_seed: int | None) -> int:
    if brief_seed is not None:
        return int(brief_seed)
    return zlib.crc32(story_id.encode("utf-8")) & 0x7FFFFFFF


def scene_seed(story_id: str, brief_seed: int | None, index: int, override: int | None) -> int:
    if override is not None:
        return int(override)
    return (base_seed(story_id, brief_seed) + index * 7919) % (2**31 - 1)


def script_fingerprint(script: Script) -> str:
    data: dict[str, Any] = script.model_dump(mode="json", exclude={"updated_at", "generated_by", "edited_by_user"})
    return fingerprint(data)
