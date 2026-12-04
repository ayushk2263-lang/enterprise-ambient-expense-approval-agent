"""Rate limiting.

Two backends implement one small contract:

``memory``
    A per-process sliding window. Correct for a single replica and for tests,
    but it cannot enforce an organisation-wide limit when the API runs more than
    once. Production refuses it (see ``Settings``), so the limitation can never
    be deployed silently.

``redis``
    A shared sliding window using ``INCR``-style sorted sets with an expiry, so
    every replica observes the same counters.

Limits are expressed per minute and keyed by scope + identity. The identity is
derived from a verified bearer subject when available, otherwise from the
trusted-proxy-aware client address. Callers get ``429`` with ``Retry-After`` and
``X-RateLimit-*`` headers.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Literal, Protocol

from fastapi import Request
from starlette.responses import JSONResponse

from app.core.logging import get_logger
from app.core.net import rate_limit_identity

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int
    reset_after: int


class RateLimitBackend(Protocol):
    name: str

    async def hit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitResult: ...

    async def close(self) -> None: ...


class InMemoryRateLimitBackend:
    """Sliding-window counter held in process memory (single replica only)."""

    name = "memory"

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = asyncio.Lock()

    async def hit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitResult:
        now = time.monotonic()
        cutoff = now - window_seconds
        async with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(window_seconds - (now - bucket[0])) + 1)
                return RateLimitResult(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    retry_after=retry_after,
                    reset_after=retry_after,
                )
            bucket.append(now)
            remaining = max(0, limit - len(bucket))
            # Opportunistic cleanup so an idle process does not grow forever.
            if len(self._hits) > 10_000:
                for stale in [k for k, v in self._hits.items() if not v]:
                    self._hits.pop(stale, None)
            return RateLimitResult(
                allowed=True,
                limit=limit,
                remaining=remaining,
                retry_after=0,
                reset_after=window_seconds,
            )

    async def close(self) -> None:
        self._hits.clear()


class RedisRateLimitBackend:
    """Shared sliding window: a sorted set of hit timestamps per key."""

    name = "redis"

    def __init__(self, url: str) -> None:
        try:
            from redis.asyncio import Redis  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - depends on deployment
            raise RuntimeError(
                "RATE_LIMIT_BACKEND=redis requires the 'redis' package. Install it "
                "with `pip install redis` or use the memory backend for a single "
                "replica."
            ) from exc
        self._redis = Redis.from_url(url, decode_responses=True)

    async def hit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitResult:
        now = time.time()
        cutoff = now - window_seconds
        redis_key = f"expensiq:rl:{key}"
        member = f"{now:.6f}:{uuid.uuid4().hex[:8]}"
        pipe = self._redis.pipeline()
        pipe.zremrangebyscore(redis_key, 0, cutoff)
        pipe.zadd(redis_key, {member: now})
        pipe.zcard(redis_key)
        pipe.expire(redis_key, window_seconds + 1)
        _, _, count, _ = await pipe.execute()
        count = int(count or 0)
        if count > limit:
            # This request is over the limit; remove its own marker so a client
            # that backs off is not penalised by its rejected attempts.
            await self._redis.zrem(redis_key, member)
            oldest = await self._redis.zrange(redis_key, 0, 0, withscores=True)
            retry_after = window_seconds
            if oldest:
                retry_after = max(1, int(window_seconds - (now - float(oldest[0][1]))) + 1)
            return RateLimitResult(
                allowed=False,
                limit=limit,
                remaining=0,
                retry_after=retry_after,
                reset_after=retry_after,
            )
        return RateLimitResult(
            allowed=True,
            limit=limit,
            remaining=max(0, limit - count),
            retry_after=0,
            reset_after=window_seconds,
        )

    async def close(self) -> None:
        await self._redis.aclose()


class RateLimiter:
    """Facade used by the dependency factory below."""

    def __init__(
        self, backend: RateLimitBackend, *, enabled: bool, trusted_proxies: list[str]
    ) -> None:
        self._backend = backend
        self._enabled = enabled
        self._trusted_proxies = trusted_proxies

    @property
    def backend_name(self) -> str:
        return self._backend.name

    async def check(
        self, request: Request, *, scope: str, limit: int, window_seconds: int = 60
    ) -> RateLimitResult:
        if not self._enabled:
            return RateLimitResult(
                allowed=True,
                limit=limit,
                remaining=limit,
                retry_after=0,
                reset_after=window_seconds,
            )
        identity = rate_limit_identity(request, self._trusted_proxies)
        return await self._backend.hit(
            f"{scope}:{identity}", limit=limit, window_seconds=window_seconds
        )

    async def close(self) -> None:
        await self._backend.close()


def build_rate_limiter(settings) -> RateLimiter:
    backend: RateLimitBackend
    if settings.rate_limit_backend == "redis":
        if not settings.redis_url:
            raise RuntimeError("REDIS_URL is required when RATE_LIMIT_BACKEND=redis.")
        backend = RedisRateLimitBackend(settings.redis_url)
    else:
        backend = InMemoryRateLimitBackend()
        if settings.environment == "production":
            # Settings already refuses this; belt and braces.
            raise RuntimeError("The in-memory rate limiter cannot be used in production.")
    return RateLimiter(
        backend,
        enabled=settings.rate_limit_enabled,
        trusted_proxies=list(settings.trusted_proxies),
    )


def rate_limit(scope: str, *, setting: str, window_seconds: int = 60):
    """Dependency factory enforcing one limit for a route group.

    ``setting`` names the ``Settings`` attribute holding the per-minute limit.
    """

    async def _dependency(request: Request) -> None:
        limiter: RateLimiter | None = getattr(request.app.state, "rate_limiter", None)
        if limiter is None:  # pragma: no cover - app always installs one
            return
        settings = request.app.state.settings
        limit = int(getattr(settings, setting))
        result = await limiter.check(
            request, scope=scope, limit=limit, window_seconds=window_seconds
        )
        # Headers are attached by middleware-free response mutation below when a
        # route returns normally; the 429 path is handled here.
        request.state.rate_limit = result
        if not result.allowed:
            raise RateLimitExceeded(result)

    return _dependency


class RateLimitExceeded(Exception):
    """Internal signal converted to a 429 envelope by the registered handler."""

    status_code = 429

    def __init__(self, result: RateLimitResult) -> None:
        super().__init__("rate limit exceeded")
        self.result = result


def rate_limit_response(result: RateLimitResult) -> JSONResponse:
    from app.core.errors import error_body

    return JSONResponse(
        status_code=429,
        content=error_body(
            "RATE_LIMITED",
            "Too many requests. Please retry later.",
        ),
        headers={
            "Retry-After": str(result.retry_after),
            "X-RateLimit-Limit": str(result.limit),
            "X-RateLimit-Remaining": "0",
            "X-RateLimit-Reset": str(result.retry_after),
        },
    )


BackendName = Literal["memory", "redis"]

__all__ = [
    "BackendName",
    "InMemoryRateLimitBackend",
    "RateLimitExceeded",
    "RateLimitResult",
    "RateLimiter",
    "RedisRateLimitBackend",
    "build_rate_limiter",
    "rate_limit",
    "rate_limit_response",
]
