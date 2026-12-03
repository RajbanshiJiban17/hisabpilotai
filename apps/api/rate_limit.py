"""Redis-backed rate limiter with safe in-memory fallback for isolated unit tests."""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from dataclasses import dataclass

from redis import Redis
from redis.exceptions import RedisError

from shared.config import get_settings


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    remaining: int
    retry_after_seconds: int


class RateLimiter:
    """Fixed-window counter rate limiter backed by Redis (with thread-safe fallback)."""

    def __init__(self, redis_url: str | None = None, *, enable_redis: bool = True) -> None:
        self._redis_url = redis_url or get_settings().redis_url
        self._enable_redis = enable_redis
        self._redis: Redis[str] | None = None
        self._lock = threading.Lock()
        self._mem_buckets: dict[str, tuple[int, float]] = defaultdict(lambda: (0, 0.0))

    def _get_redis(self) -> Redis[str] | None:
        if not self._enable_redis:
            return None
        if self._redis is None:
            self._redis = Redis.from_url(
                self._redis_url,
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
        return self._redis

    def check(self, key: str, *, limit: int, window_seconds: int = 60) -> RateLimitResult:
        bucket = int(time.time()) // window_seconds
        redis_key = f"ratelimit:{key}:{bucket}"
        try:
            client = self._get_redis()
            if client is None:
                raise RedisError("Redis disabled")
            pipe = client.pipeline()
            pipe.incr(redis_key)
            pipe.expire(redis_key, window_seconds + 5)
            count_val, _ = pipe.execute()
            count = int(count_val)
            allowed = count <= limit
            remaining = max(0, limit - count)
            retry_after = window_seconds - (int(time.time()) % window_seconds)
            return RateLimitResult(
                allowed=allowed,
                remaining=remaining,
                retry_after_seconds=retry_after if not allowed else 0,
            )
        except RedisError:
            now = time.time()
            with self._lock:
                count, reset_at = self._mem_buckets[redis_key]
                if now >= reset_at:
                    count = 0
                    reset_at = now + window_seconds
                count += 1
                self._mem_buckets[redis_key] = (count, reset_at)
                allowed = count <= limit
                remaining = max(0, limit - count)
                return RateLimitResult(
                    allowed=allowed,
                    remaining=remaining,
                    retry_after_seconds=max(1, int(reset_at - now)) if not allowed else 0,
                )

    def reset_in_memory(self) -> None:
        with self._lock:
            self._mem_buckets.clear()


_rate_limiter: RateLimiter | None = None


def get_rate_limiter() -> RateLimiter:
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = RateLimiter()
    return _rate_limiter
