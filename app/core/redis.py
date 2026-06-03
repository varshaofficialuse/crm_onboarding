from collections.abc import AsyncGenerator
import redis.asyncio as redis
from app.config import get_settings

_pool = redis.ConnectionPool.from_url(get_settings().redis.url, decode_responses=True)


async def get_redis() -> AsyncGenerator[redis.Redis, None]:
    client = redis.Redis(connection_pool=_pool)
    try:
        yield client
    finally:
        await client.aclose()


class RedisLock:
    def __init__(self, client: redis.Redis, key: str, value: str, ttl: int = 300):
        self.client = client
        self.key = key
        self.value = value
        self.ttl = ttl
        self.acquired = False

    async def __aenter__(self):
        self.acquired = bool(await self.client.set(self.key, self.value, nx=True, ex=self.ttl))
        return self.acquired

    async def __aexit__(self, exc_type, exc, tb):
        if self.acquired and await self.client.get(self.key) == self.value:
            await self.client.delete(self.key)


class RedisIdempotencyStore:
    def __init__(self, client: redis.Redis, ttl: int = 86400):
        self.client = client
        self.ttl = ttl

    async def set_if_new(self, key: str, ticket_id: str = "pending") -> bool:
        return bool(await self.client.set(f"idempotency:{key}", ticket_id, nx=True, ex=self.ttl))

    async def get(self, key: str) -> str | None:
        return await self.client.get(f"idempotency:{key}")
