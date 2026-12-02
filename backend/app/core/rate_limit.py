"""Zero-dependency thread-safe sliding-window rate limiter for FastAPI routes."""
import os
import threading
import time
from collections import defaultdict, deque
from typing import Callable

from fastapi import HTTPException, Request, status

_LOCK = threading.Lock()
_BUCKETS: dict[tuple[str, str], deque[float]] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def reset_rate_limits() -> None:
    """Clear all tracked rate-limit buckets (primarily for testing)."""
    with _LOCK:
        _BUCKETS.clear()


def rate_limit(scope: str, *, max_requests: int, window_seconds: int = 60) -> Callable[[Request], None]:
    """Return a FastAPI dependency enforcing a sliding-window per-IP rate limit."""

    def _dependency(request: Request) -> None:
        is_test = os.environ.get("TEST_MODE", "").lower() in ("1", "true", "yes")
        force_test = os.environ.get("FORCE_RATE_LIMIT_TEST", "").lower() in ("1", "true", "yes")
        if is_test and not force_test:
            return

        ip = _client_ip(request)
        key = (scope, ip)
        now = time.monotonic()
        cutoff = now - window_seconds

        with _LOCK:
            bucket = _BUCKETS[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                retry_after = max(1, int(window_seconds - (now - bucket[0])) + 1)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many requests. Please wait a moment and try again.",
                    headers={"Retry-After": str(retry_after)},
                )
            bucket.append(now)

    return _dependency
