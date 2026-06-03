import asyncio
from collections.abc import Coroutine
from app.core.database import AsyncSessionLocal


def run_async(awaitable: Coroutine):
    return asyncio.run(awaitable)


async def with_session(fn, *args, **kwargs):
    async with AsyncSessionLocal() as session:
        result = await fn(session, *args, **kwargs)
        await session.commit()
        return result
