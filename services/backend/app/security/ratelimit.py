"""Fixed-window rate limiting with in-memory and Redis back ends."""

from __future__ import annotations

import logging
import threading
import time
from typing import Protocol

from app.core.config import get_settings
from app.core.errors import too_many

log = logging.getLogger("securec.ratelimit")


class RateLimiter(Protocol):
    def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Count one request. Return ``(allowed, retry_after_seconds)``."""
        ...

    def reset(self) -> None: ...


class InMemoryRateLimiter:
    """Single-process limiter. Adequate for development and one API process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._windows: dict[str, tuple[int, int]] = {}
        self._last_sweep = 0.0

    def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        now = time.time()
        window = int(now // window_seconds)
        with self._lock:
            if now - self._last_sweep > 60:
                self._sweep(now)
            stored_window, count = self._windows.get(key, (window, 0))
            if stored_window != window:
                stored_window, count = window, 0
            count += 1
            self._windows[key] = (stored_window, count)
        retry_after = int((window + 1) * window_seconds - now) + 1
        return count <= limit, retry_after

    def _sweep(self, now: float) -> None:
        self._last_sweep = now
        if len(self._windows) > 50_000:
            self._windows.clear()

    def reset(self) -> None:
        with self._lock:
            self._windows.clear()


class RedisRateLimiter:
    """Limits shared by every API process.

    Rate limiting must never be the reason a student cannot save or submit. If
    Redis cannot be reached, the request is counted by a per-process limiter
    instead (weaker, since each process counts separately, but still a limit)
    and Redis is tried again after a short pause.
    """

    RETRY_AFTER_FAILURE_SECONDS = 5.0

    def __init__(self, client) -> None:  # type: ignore[no-untyped-def]
        self._client = client
        self._fallback = InMemoryRateLimiter()
        self._unavailable_until = 0.0

    @property
    def degraded(self) -> bool:
        return time.monotonic() < self._unavailable_until

    def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        if self.degraded:
            return self._fallback.hit(key, limit, window_seconds)
        now = time.time()
        window = int(now // window_seconds)
        redis_key = f"securec:rl:{key}:{window}"
        try:
            pipe = self._client.pipeline()
            pipe.incr(redis_key)
            pipe.expire(redis_key, window_seconds + 1)
            count = int(pipe.execute()[0])
        except Exception as exc:
            self._unavailable_until = time.monotonic() + self.RETRY_AFTER_FAILURE_SECONDS
            log.error("rate limiter cannot reach Redis (%s); counting per process until it returns", type(exc).__name__)
            return self._fallback.hit(key, limit, window_seconds)
        retry_after = int((window + 1) * window_seconds - now) + 1
        return count <= limit, retry_after

    def reset(self) -> None:
        self._fallback.reset()
        self._unavailable_until = 0.0
        for key in self._client.scan_iter("securec:rl:*"):
            self._client.delete(key)


_limiter: RateLimiter | None = None


def get_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        settings = get_settings()
        if settings.redis_url:
            import redis

            # Short time-outs: a slow Redis must not hold a request for long.
            _limiter = RedisRateLimiter(
                redis.Redis.from_url(settings.redis_url, socket_timeout=1.0, socket_connect_timeout=1.0)
            )
        else:
            _limiter = InMemoryRateLimiter()
    return _limiter


def set_limiter(limiter: RateLimiter | None) -> None:
    global _limiter
    _limiter = limiter


def enforce(key: str, limit: int, window_seconds: int = 60, message: str | None = None) -> None:
    allowed, retry_after = get_limiter().hit(key, limit, window_seconds)
    if not allowed:
        raise too_many(message or "Too many requests. Please slow down.", retry_after)
