"""Cross-process locks (per-story state lock, global GPU lock)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock, Timeout

from ..errors import Conflict


@contextmanager
def file_lock(path: Path, timeout: float = 30.0) -> Iterator[None]:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(path))
    try:
        lock.acquire(timeout=timeout)
    except Timeout:
        raise Conflict(f"Could not lock {path.name}: another process is using it. Try again in a moment.")
    try:
        yield
    finally:
        lock.release()


class GpuLock:
    """Process-wide exclusive lock used by the worker so two workers can never
    drive the GPU at the same time (defence in depth: normally only one worker
    exists)."""

    def __init__(self, locks_dir: Path) -> None:
        self.path = Path(locks_dir) / "gpu.lock"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = FileLock(str(self.path))

    def try_acquire(self, timeout: float = 0.5) -> bool:
        try:
            self._lock.acquire(timeout=timeout)
            return True
        except Timeout:
            return False

    def release(self) -> None:
        if self._lock.is_locked:
            self._lock.release()

    @property
    def held(self) -> bool:
        return self._lock.is_locked
