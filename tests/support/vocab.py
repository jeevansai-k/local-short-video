"""Per-story-type vocabulary for the test-only fake script writer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_VOCAB = json.loads((Path(__file__).with_name("fake_vocab.json")).read_text(encoding="utf-8"))


def vocab_for(story_type: str) -> dict[str, Any]:
    return _VOCAB.get(story_type) or _VOCAB["custom"]
