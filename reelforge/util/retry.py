"""Small retry helper with exponential backoff and jitter."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")
log = logging.getLogger(__name__)


def retry(
    fn: Callable[[], T],
    *,
    attempts: int = 3,
    base_delay: float = 0.5,
    max_delay: float = 8.0,
    retry_on: tuple[type[BaseException], ...] = (Exception,),
    should_retry: Callable[[BaseException], bool] | None = None,
    on_retry: Callable[[int, BaseException], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    last: BaseException | None = None
    for i in range(1, attempts + 1):
        try:
            return fn()
        except retry_on as exc:  # type: ignore[misc]
            last = exc
            if i >= attempts or (should_retry is not None and not should_retry(exc)):
                raise
            delay = min(max_delay, base_delay * (2 ** (i - 1))) * (0.75 + random.random() * 0.5)
            log.debug("retry %d/%d after %.2fs: %s", i, attempts, delay, exc)
            if on_retry:
                on_retry(i, exc)
            sleep(delay)
    assert last is not None  # pragma: no cover
    raise last  # pragma: no cover
