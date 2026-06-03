import os
import pytest
import pytest_asyncio

# Must be set before any app imports so config picks them up
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["CELERY_TASK_ALWAYS_EAGER"] = "true"
# Use a local writable path for file storage during tests (not /app/uploads which is Docker-only)
os.environ.setdefault("STORAGE_LOCAL_PATH", "/tmp/crm_test_uploads")

from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base, get_async_session
from app.main import create_app


@pytest_asyncio.fixture(loop_scope="function")
async def app():
    """
    Completely isolated FastAPI app + fresh SQLite DB per test function.
    Each test gets its own engine, session factory, and app instance.
    """
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    Session = async_sessionmaker(engine, expire_on_commit=False)

    # Create all tables fresh
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_session():
        async with Session() as s:
            yield s

    application = create_app()
    application.dependency_overrides[get_async_session] = override_session

    yield application

    # Teardown — clear overrides, drop tables, dispose engine
    application.dependency_overrides.clear()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()

    # Reset rate limiter bucket state so it doesn't bleed across tests
    from app.api.middleware.rate_limiter import RateLimiterMiddleware
    RateLimiterMiddleware.buckets.clear()


@pytest_asyncio.fixture(loop_scope="function")
async def client(app):
    """AsyncClient wired to the isolated test app."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c
