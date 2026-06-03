"""Unit tests for MetricsService.get_metrics."""
import pytest
from datetime import datetime, UTC
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.services.metrics_service import MetricsService


@pytest.fixture
async def session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with Session() as s:
        yield s
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def _seed_ticket(session, email, status=TicketStatus.received,
                        sla_breached=False, is_duplicate=False) -> Ticket:
    raw = RawEmail(idempotency_key=str(uuid4()), sender_email=email, raw_payload={})
    session.add(raw)
    await session.flush()
    t = Ticket(
        raw_email_id=raw.id,
        status=status,
        user_email=email,
        sla_deadline=datetime.now(UTC),
        sla_breached=sla_breached,
        is_duplicate=is_duplicate,
    )
    session.add(t)
    await session.flush()
    return t


# ---------------------------------------------------------------------------
# TODO-08: MetricsService.get_metrics
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_metrics_all_zero_on_empty_db(session):
    """Empty DB → all counters are 0."""
    result = await MetricsService().get_metrics(session)
    assert result["emails_received_today"] == 0
    assert result["tickets_created_today"] == 0
    assert result["tickets_approved_today"] == 0
    assert result["tickets_rejected_today"] == 0
    assert result["validation_failures_today"] == 0
    assert result["duplicates_detected_today"] == 0
    assert result["sla_breaches_today"] == 0


@pytest.mark.asyncio
async def test_get_metrics_counts_total_tickets(session):
    """emails_received_today and tickets_created_today reflect total ticket count."""
    await _seed_ticket(session, "a@x.com")
    await _seed_ticket(session, "b@x.com")
    await session.commit()

    result = await MetricsService().get_metrics(session)
    assert result["tickets_created_today"] == 2
    assert result["emails_received_today"] == 2


@pytest.mark.asyncio
async def test_get_metrics_counts_approved_tickets(session):
    """tickets_approved_today counts only approved tickets."""
    await _seed_ticket(session, "a@x.com", status=TicketStatus.approved)
    await _seed_ticket(session, "b@x.com", status=TicketStatus.received)
    await session.commit()

    result = await MetricsService().get_metrics(session)
    assert result["tickets_approved_today"] == 1


@pytest.mark.asyncio
async def test_get_metrics_counts_rejected_tickets(session):
    """tickets_rejected_today counts only rejected tickets."""
    await _seed_ticket(session, "a@x.com", status=TicketStatus.rejected)
    await session.commit()

    result = await MetricsService().get_metrics(session)
    assert result["tickets_rejected_today"] == 1


@pytest.mark.asyncio
async def test_get_metrics_validation_failures_includes_manual_review(session):
    """validation_failures_today = rejected + requires_manual_review."""
    await _seed_ticket(session, "a@x.com", status=TicketStatus.rejected)
    await _seed_ticket(session, "b@x.com", status=TicketStatus.requires_manual_review)
    await _seed_ticket(session, "c@x.com", status=TicketStatus.approved)
    await session.commit()

    result = await MetricsService().get_metrics(session)
    assert result["validation_failures_today"] == 2


@pytest.mark.asyncio
async def test_get_metrics_counts_duplicates(session):
    """duplicates_detected_today counts is_duplicate=True tickets."""
    await _seed_ticket(session, "a@x.com", is_duplicate=True)
    await _seed_ticket(session, "b@x.com", is_duplicate=False)
    await session.commit()

    result = await MetricsService().get_metrics(session)
    assert result["duplicates_detected_today"] == 1


@pytest.mark.asyncio
async def test_get_metrics_counts_sla_breaches(session):
    """sla_breaches_today counts sla_breached=True tickets."""
    await _seed_ticket(session, "a@x.com", sla_breached=True)
    await _seed_ticket(session, "b@x.com", sla_breached=False)
    await session.commit()

    result = await MetricsService().get_metrics(session)
    assert result["sla_breaches_today"] == 1


@pytest.mark.asyncio
async def test_get_metrics_response_has_all_required_fields(session):
    """Response dict contains all fields defined in MetricsResponse schema."""
    result = await MetricsService().get_metrics(session)
    required = {
        "emails_received_today", "tickets_created_today", "tickets_approved_today",
        "tickets_rejected_today", "validation_failures_today", "duplicates_detected_today",
        "sla_breaches_today", "queue_depths",
    }
    assert required.issubset(result.keys())


@pytest.mark.asyncio
async def test_get_metrics_queue_depths_are_zero_without_redis(session):
    """Without Redis, queue_depths all return 0."""
    result = await MetricsService().get_metrics(session, redis=None)
    for v in result["queue_depths"].values():
        assert v == 0
