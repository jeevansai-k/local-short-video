"""Logging: console + rotating files with secret redaction."""

from __future__ import annotations

import logging
import logging.handlers
import re
import sys
from pathlib import Path

_SECRET_PATTERNS = [
    re.compile(r"hf_[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)(authorization:\s*bearer\s+)[^\s'\"]+"),
    re.compile(r"(?i)(\"?(?:api[_-]?key|token|password)\"?\s*[:=]\s*\"?)[^\s'\",}]+"),
]


def redact(text: str) -> str:
    for pat in _SECRET_PATTERNS:
        if pat.groups:
            text = pat.sub(lambda m: m.group(1) + "***", text)
        else:
            text = pat.sub("***", text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # pragma: no cover - malformed log call
            return True
        red = redact(msg)
        if red != msg:
            record.msg = red
            record.args = ()
        return True


_configured: set[str] = set()


def setup_logging(level: str = "INFO", log_dir: Path | None = None, filename: str = "app.log") -> None:
    """Idempotently configure the root logger."""
    key = f"{level}:{log_dir}:{filename}"
    if key in _configured:
        return
    root = logging.getLogger()
    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    redactor = RedactingFilter()

    for h in list(root.handlers):
        if getattr(h, "_reelforge", False):
            root.removeHandler(h)

    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(fmt)
    stream.addFilter(redactor)
    stream._reelforge = True  # type: ignore[attr-defined]
    root.addHandler(stream)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            log_dir / filename, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        fh.setFormatter(fmt)
        fh.addFilter(redactor)
        fh._reelforge = True  # type: ignore[attr-defined]
        root.addHandler(fh)

    for noisy in ("httpx", "httpcore", "websockets", "multipart", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    _configured.clear()
    _configured.add(key)
