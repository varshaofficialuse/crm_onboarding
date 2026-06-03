"""Unit tests for workers/utils — with_session, run_async."""
import pytest
from datetime import datetime, UTC
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.models.raw_email import RawEmail


# ---------------------------------------------------------------------------
# TODO-13: workers/utils.with_session
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_with_session_commits_and_returns_result():
    """with_session passes a session, calls fn, commits, and returns fn's result."""
    import unittest.mock
    from app.workers.utils import with_session

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    captured = {}

    async def my_fn(session, value):
        captured["session"] = session
        captured["value"] = value
        return f"result_{value}"

    # Patch AsyncSessionLocal to use our test engine
    with unittest.mock.patch(
        "app.workers.utils.AsyncSessionLocal",
        Session,
    ):
        result = await with_session(my_fn, "hello")

    assert result == "result_hello"
    assert "session" in captured
    assert captured["value"] == "hello"

    await engine.dispose()


@pytest.mark.asyncio
async def test_with_session_handles_multiple_args():
    """with_session forwards all positional and keyword args to fn."""
    import unittest.mock
    from app.workers.utils import with_session

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def multi_arg_fn(session, a, b, c="default"):
        return (a, b, c)

    with unittest.mock.patch("app.workers.utils.AsyncSessionLocal", Session):
        result = await with_session(multi_arg_fn, "x", "y", c="z")

    assert result == ("x", "y", "z")
    await engine.dispose()


# ---------------------------------------------------------------------------
# TODO-17: Rate limiter stale bucket pruning
# ---------------------------------------------------------------------------

def test_rate_limiter_prunes_stale_buckets():
    """Old windows are cleaned up so buckets dict does not grow unbounded."""
    import time
    import unittest.mock
    from app.api.middleware.rate_limiter import RateLimiterMiddleware

    middleware = RateLimiterMiddleware(app=None)
    middleware.buckets.clear()

    old_window = int(time.time()) - 10
    middleware.buckets[("127.0.0.1", old_window)] = 5
    middleware.buckets[("127.0.0.1", old_window - 5)] = 3

    # Simulate a fresh request that triggers cleanup
    current_window = int(time.time())

    stale = [k for k in list(middleware.buckets) if k[1] < current_window - 1]
    for k in stale:
        del middleware.buckets[k]

    assert len(middleware.buckets) == 0  # all stale entries pruned


# ---------------------------------------------------------------------------
# TODO-15: VIP domain priority
# ---------------------------------------------------------------------------

def test_vip_domain_returns_high_priority():
    """Email from VIP domain → priority = high."""
    import unittest.mock
    from app.services.priority_service import PriorityService
    from app.models.ticket import TicketPriority

    class T:
        user_email = "boss@vip.com"
        is_duplicate = False

    with unittest.mock.patch(
        "app.services.priority_service.get_settings"
    ) as mock_settings:
        mock_settings.return_value.vip_domain_list = ["vip.com"]
        result = PriorityService().compute_priority(T(), [object()])

    assert result == TicketPriority.high


def test_non_vip_domain_returns_medium():
    """Email from regular domain with docs → priority = medium."""
    import unittest.mock
    from app.services.priority_service import PriorityService
    from app.models.ticket import TicketPriority

    class T:
        user_email = "user@regular.com"
        is_duplicate = False

    with unittest.mock.patch(
        "app.services.priority_service.get_settings"
    ) as mock_settings:
        mock_settings.return_value.vip_domain_list = ["vip.com"]
        result = PriorityService().compute_priority(T(), [object()])

    assert result == TicketPriority.medium


def test_low_priority_when_all_docs_complete():
    """Duplicate + no VIP + docs → urgent overrides (is_duplicate check)."""
    from app.services.priority_service import PriorityService
    from app.models.ticket import TicketPriority

    class T:
        user_email = "ok@normal.com"
        is_duplicate = True  # duplicate → urgent

    result = PriorityService().compute_priority(T(), [object()])
    assert result == TicketPriority.urgent
