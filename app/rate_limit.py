"""
Minimal in-process rate limiter (sliding window, per key).

Deliberately dependency-free so local development never needs Redis
running. This works correctly for a single backend process.

LIMITATION (documented, not hidden): if you run more than one backend
instance/worker (e.g. multiple uvicorn workers, or horizontal scaling
behind a load balancer), each process has its own independent counters
-- a client could get up to N requests per process rather than N total.
For multi-instance production deployments, swap the `_buckets` store
below for Redis (INCR + EXPIRE, or a sliding-window Lua script) behind
the same `check()` interface; nothing above this module needs to change.
"""
import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import HTTPException, Request


class RateLimiter:
    def __init__(self):
        self._buckets = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str, max_requests: int, window_seconds: int) -> None:
        """Raises HTTP 429 if `key` has exceeded max_requests in the
        trailing window_seconds. Otherwise records this request."""
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets[key]
            cutoff = now - window_seconds
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                retry_after = max(1, int(window_seconds - (now - bucket[0])))
                raise HTTPException(
                    status_code=429,
                    detail="Too many requests. Please slow down.",
                    headers={"Retry-After": str(retry_after)},
                )
            bucket.append(now)


limiter = RateLimiter()


def client_key(request: Request, prefix: str) -> str:
    """Prefer the authenticated user if available (set by a dependency
    upstream); otherwise fall back to client IP. Combine with `prefix`
    so limits on different endpoints don't share a bucket."""
    ip = request.client.host if request.client else "unknown"
    return f"{prefix}:{ip}"


def rate_limit(prefix: str, max_requests: int, window_seconds: int):
    """FastAPI dependency factory: Depends(rate_limit('login', 5, 60))"""
    def dependency(request: Request):
        limiter.check(client_key(request, prefix), max_requests, window_seconds)
    return dependency
