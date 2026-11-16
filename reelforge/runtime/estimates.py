"""Time estimates per stage, refined with measured history (EMA in SQLite)."""

from __future__ import annotations

from ..db import Database

# Seed values (seconds) used until real measurements exist. Rough numbers for an
# RTX 3050 Laptop 6 GB + mobile i7.
DEFAULTS = {"script": 45.0, "voiceover_per_scene": 3.0, "keyframe": 45.0, "clip": 360.0}
KEYFRAME_FAMILY = {"flux": 45.0, "sdxl": 22.0, "sd15": 8.0}


class Estimator:
    def __init__(self, db: Database | None) -> None:
        self.db = db

    def _hist(self, key: str) -> float | None:
        if self.db is None:
            return None
        try:
            return self.db.perf_get(key)
        except Exception:
            return None

    def per_unit(self, key: str, default: float) -> float:
        v = self._hist(key)
        return v if v is not None else default

    def record(self, key: str, seconds: float) -> None:
        if self.db is not None and seconds > 0:
            try:
                self.db.perf_record(key, seconds)
            except Exception:
                pass

    def stage_seconds(self, stage: str, *, scenes: int, duration_s: float, ai_clips: int = 0,
                      keys: dict[str, str] | None = None, family: str = "", pixel_ratio: float = 1.0) -> float:
        keys = keys or {}
        d = DEFAULTS
        if stage == "script":
            return self.per_unit(keys.get("script", "script"), d["script"])
        if stage == "voiceover":
            return scenes * self.per_unit(keys.get("voiceover", "voiceover"), d["voiceover_per_scene"])
        if stage == "keyframes":
            base = KEYFRAME_FAMILY.get(family, d["keyframe"]) * pixel_ratio
            return scenes * self.per_unit(keys.get("keyframes", "keyframes"), base)
        if stage == "motion":
            return ai_clips * self.per_unit(keys.get("motion", "motion"), d["clip"])
        if stage == "captions":
            return 1.0 + (0.15 * duration_s if keys.get("align") else 0.0)
        if stage == "assembly":
            return self.per_unit("assembly_per_second", 0.6) * max(5.0, duration_s)
        if stage == "quality_check":
            return 2.0 + 0.05 * duration_s
        if stage == "export":
            return 1.5
        return 0.5
