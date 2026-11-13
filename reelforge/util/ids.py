from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:16]}"


def fingerprint(obj: Any) -> str:
    """Stable sha256 of a JSON-serialisable structure."""
    data = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()[:32]
