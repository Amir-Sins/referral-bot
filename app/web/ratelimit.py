"""Small in-memory rate limiter for the sensitive endpoints.

The app runs as one process behind the bot, so a dict of sliding windows is
enough: it stops brute force and claim spam without adding Redis.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple

from fastapi import HTTPException

_LOCK = threading.Lock()
_HITS: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)
_last_cleanup = 0.0


def _prune(now: float, window: float) -> None:
    global _last_cleanup
    if now - _last_cleanup < 60:
        return
    _last_cleanup = now
    for key in list(_HITS):
        bucket = _HITS[key]
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if not bucket:
            _HITS.pop(key, None)


def allow(scope: str, key: str, limit: int, window: float) -> bool:
    """Count one hit and say whether it is within the allowance."""
    now = time.monotonic()
    with _LOCK:
        _prune(now, window)
        bucket = _HITS[(scope, key)]
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True


def guard(scope: str, key: str, limit: int, window: float, detail: str) -> None:
    if not allow(scope, key, limit, window):
        raise HTTPException(status_code=429, detail=detail, headers={"Retry-After": str(int(window))})


def start_cleanup() -> None:
    """Touch the limiter once so the first request is not slowed by setup."""
    allow("startup", "warmup", 1, 1.0)
