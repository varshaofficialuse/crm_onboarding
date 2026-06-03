from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()


def _build_engine_kwargs() -> dict[str, object]:
    kwargs: dict[str, object] = {
        "echo": settings.debug,
        "pool_pre_ping": True,
    }

    if settings.database.url.startswith("sqlite"):
        kwargs["poolclass"] = NullPool
        return kwargs

    # Important for Celery prefork + asyncpg:
    # Do not keep pooled asyncpg connections across Celery task event loops.
    kwargs["poolclass"] = NullPool
    return kwargs


engine = create_async_engine(
    settings.database.url,
    **_build_engine_kwargs(),
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


async def init_db() -> bool:
    async with AsyncSessionLocal() as session:
        await session.execute(text("SELECT 1"))
    return True