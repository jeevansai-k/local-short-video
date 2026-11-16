"""Recognise "the server could not load this model" failures (out of memory, crashed engine ...)."""

from __future__ import annotations

LOAD_FAILURE_MARKERS = (
    "failed to load model", "sigsegv", "exited before becoming healthy", "out of memory", "insufficient memory",
    "not enough memory", "cannot allocate", "model requires more system memory", "unable to load model",
    "failed to allocate", "cuda error",
)


def is_load_failure(text: str) -> bool:
    low = (text or "").lower()
    return any(m in low for m in LOAD_FAILURE_MARKERS)
