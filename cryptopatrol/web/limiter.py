"""A small per-IP rate limiter.

The scanning endpoints fan out into upstream API calls, so leaving them
unthrottled let one client exhaust the shared Etherscan quota for everybody.
This is an in-process fixed-window counter: adequate for a single deployment,
and the obvious thing to swap for Redis when running more than one worker.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from functools import wraps

from flask import current_app, jsonify, request

_lock = threading.Lock()
_hits: dict[str, deque[float]] = {}

#: Stop the dict growing without bound on a long-running process.
_MAX_TRACKED_CLIENTS = 10_000


def _client_key() -> str:
    # X-Forwarded-For is only meaningful behind a trusted proxy; take the first
    # hop when present and fall back to the socket address.
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def _allow(key: str, limit: int, window: float) -> tuple[bool, float]:
    now = time.monotonic()
    with _lock:
        if len(_hits) > _MAX_TRACKED_CLIENTS:
            _hits.clear()
        bucket = _hits.setdefault(key, deque())
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if len(bucket) >= limit:
            return False, window - (now - bucket[0])
        bucket.append(now)
        return True, 0.0


def rate_limited(view):
    """Reject callers exceeding ``RATE_LIMIT_REQUESTS`` per window."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        limit = current_app.config.get("RATE_LIMIT_REQUESTS", 30)
        window = current_app.config.get("RATE_LIMIT_WINDOW_SECONDS", 60)
        if limit <= 0:
            return view(*args, **kwargs)

        allowed, retry_after = _allow(_client_key(), limit, window)
        if not allowed:
            response = jsonify({
                "error": "Too many requests. Please slow down.",
                "retry_after_seconds": round(retry_after, 1),
            })
            response.status_code = 429
            response.headers["Retry-After"] = str(max(1, int(retry_after)))
            return response
        return view(*args, **kwargs)

    return wrapper


def reset() -> None:
    """Clear all counters (used by tests)."""
    with _lock:
        _hits.clear()
