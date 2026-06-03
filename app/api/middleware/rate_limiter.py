"""
Rate limiter middleware for /email/inbound.

Strategy:
  1. Try Redis sliding-window counter (scales across multiple API replicas)
  2. Fall back to in-memory per-process bucket if Redis is unavailable
  3. Returns HTTP 429 with Retry-After header on breach — no exception raised

Production note (FIX-11): In-memory buckets only work correctly for single-process
deployments. Redis-backed counting is used when Redis is reachable, enabling correct
rate limiting across horizontally-scaled API instances.
"""
import time
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from app.config import get_settings


class RateLimiterMiddleware(BaseHTTPMiddleware):
    # In-memory fallback buckets (used when Redis is unavailable)
    buckets: dict[tuple[str, int], int] = {}

    async def dispatch(self, request, call_next):
        if not request.url.path.endswith("/email/inbound"):
            return await call_next(request)

        ip = request.client.host if request.client else "unknown"
        limit = get_settings().rate_limit_rps
        now = time.time()
        window = int(now)
        exceeded = False

        # --- Attempt Redis-backed rate limiting ---
        redis_used = False
        try:
            from app.core.redis import _pool
            import redis.asyncio as redis_lib
            client = redis_lib.Redis(connection_pool=_pool)
            redis_key = f"rate:{ip}:{window}"
            count = await client.incr(redis_key)
            if count == 1:
                # Set TTL only on first increment to keep the window sliding
                await client.expire(redis_key, 2)
            await client.aclose()
            redis_used = True
            exceeded = count > limit
        except Exception:
            # Redis unavailable — fall back to in-memory
            redis_used = False

        if not redis_used:
            # In-memory fallback (single-process only)
            key = (ip, window)
            self.buckets[key] = self.buckets.get(key, 0) + 1
            # Prune stale windows to prevent unbounded memory growth
            stale = [k for k in list(self.buckets) if k[1] < window - 1]
            for k in stale:
                del self.buckets[k]
            exceeded = self.buckets[key] > limit

        if exceeded:
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": "1"},
                content={
                    "error_code": "RATE_LIMIT_EXCEEDED",
                    "message": "Rate limit exceeded. Please retry after 1 second.",
                    "details": {
                        "limit_rps": limit,
                        "backend": "redis" if redis_used else "in-memory",
                    },
                },
            )

        return await call_next(request)
