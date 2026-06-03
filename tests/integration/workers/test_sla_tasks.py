"""Integration tests for SLA and metrics Celery tasks."""
import pytest
from datetime import datetime, UTC, timedelta, date
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import select
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.models.processing_metric import ProcessingMetric
from app.workers.sla_tasks import check_sla_breaches, monitor_dlq, aggregate_metrics


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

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


async def _seed_ticket(session, email="sla@example.com", status=TicketStatus.processing,
                       sla_deadline=None, sla_breached=False, is_duplicate=False) -> Ticket:
    raw = RawEmail(idempotency_key=str(uuid4()), sender_email=email, raw_payload={})
    session.add(raw)
    await session.flush()
    ticket = Ticket(
        raw_email_id=raw.id,
        status=status,
        user_email=email,
        sla_deadline=sla_deadline or datetime.now(UTC),
        sla_breached=sla_breached,
        is_duplicate=is_duplicate,
    )
    session.add(ticket)
    await session.flush()
    return ticket


# ---------------------------------------------------------------------------
# Celery task metadata
# ---------------------------------------------------------------------------

def test_check_sla_breaches_retry_policy():
    assert check_sla_breaches.max_retries == 3
    assert check_sla_breaches.retry_backoff is True


def test_aggregate_metrics_retry_policy():
    assert aggregate_metrics.max_retries == 3
    assert aggregate_metrics.retry_backoff is True


# ---------------------------------------------------------------------------
# TODO-02a: _aggregate tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_aggregate_metrics_inserts_new_row(session):
    """First call inserts a ProcessingMetric row for today."""
    from app.workers.sla_tasks import _aggregate

    await _seed_ticket(session, email="a@x.com", status=TicketStatus.approved)
    await _seed_ticket(session, email="b@x.com", status=TicketStatus.rejected)
    await session.commit()

    result = await _aggregate(session)
    assert result["total"] == 2

    metric = (await session.scalars(select(ProcessingMetric))).first()
    assert metric is not None
    assert metric.emails_received == 2
    assert metric.tickets_approved == 1
    assert metric.tickets_rejected == 1
    assert metric.validation_failures == 1  # rejected counts as failure


@pytest.mark.asyncio
async def test_aggregate_metrics_updates_existing_row(session):
    """Second call updates the same row (upsert), not inserts a new one."""
    from app.workers.sla_tasks import _aggregate
    from sqlalchemy import func

    await _seed_ticket(session, email="c@x.com", status=TicketStatus.received)
    await session.commit()

    await _aggregate(session)
    await _aggregate(session)  # second call — same date

    count = await session.scalar(select(func.count()).select_from(ProcessingMetric))
    assert count == 1  # only one row per day


@pytest.mark.asyncio
async def test_aggregate_metrics_counts_duplicates(session):
    """Duplicate tickets are counted correctly."""
    from app.workers.sla_tasks import _aggregate

    await _seed_ticket(session, email="d@x.com", is_duplicate=True)
    await session.commit()

    await _aggregate(session)

    metric = (await session.scalars(select(ProcessingMetric))).first()
    assert metric.duplicates_detected == 1


@pytest.mark.asyncio
async def test_aggregate_metrics_counts_sla_breaches(session):
    """SLA-breached tickets are counted correctly."""
    from app.workers.sla_tasks import _aggregate

    await _seed_ticket(session, email="e@x.com", sla_breached=True)
    await session.commit()

    await _aggregate(session)

    metric = (await session.scalars(select(ProcessingMetric))).first()
    assert metric.sla_breaches == 1


@pytest.mark.asyncio
async def test_aggregate_metrics_counts_manual_review_as_failure(session):
    """requires_manual_review tickets count toward validation_failures."""
    from app.workers.sla_tasks import _aggregate

    await _seed_ticket(session, email="f@x.com", status=TicketStatus.requires_manual_review)
    await _seed_ticket(session, email="g@x.com", status=TicketStatus.rejected)
    await session.commit()

    await _aggregate(session)

    metric = (await session.scalars(select(ProcessingMetric))).first()
    assert metric.validation_failures == 2  # 1 manual_review + 1 rejected


@pytest.mark.asyncio
async def test_aggregate_metrics_empty_db(session):
    """Empty DB → all zero counts."""
    from app.workers.sla_tasks import _aggregate

    result = await _aggregate(session)
    assert result["total"] == 0

    metric = (await session.scalars(select(ProcessingMetric))).first()
    assert metric.emails_received == 0
    assert metric.tickets_approved == 0


# ---------------------------------------------------------------------------
# TODO-02b: monitor_dlq test
# ---------------------------------------------------------------------------

def test_monitor_dlq_returns_integer():
    """monitor_dlq returns an integer (≥ -1) regardless of Celery availability."""
    result = monitor_dlq()
    assert isinstance(result, int)
    assert result >= -1


# ---------------------------------------------------------------------------
# Existing _check (SLA breach) tests — kept for regression
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_sla_check_finds_overdue_ticket(session):
    from app.workers.sla_tasks import _check
    past = datetime.now(UTC) - timedelta(hours=2)
    ticket = await _seed_ticket(session, sla_deadline=past)
    await session.commit()
    count = await _check(session)
    assert count == 1
    assert ticket.sla_breached is True


@pytest.mark.asyncio
async def test_sla_check_no_overdue_tickets(session):
    from app.workers.sla_tasks import _check
    future = datetime.now(UTC) + timedelta(hours=24)
    await _seed_ticket(session, sla_deadline=future)
    await session.commit()
    count = await _check(session)
    assert count == 0


@pytest.mark.asyncio
async def test_sla_check_ignores_already_breached(session):
    from app.workers.sla_tasks import _check
    past = datetime.now(UTC) - timedelta(hours=2)
    await _seed_ticket(session, sla_deadline=past, sla_breached=True)
    await session.commit()
    count = await _check(session)
    assert count == 0


@pytest.mark.asyncio
async def test_sla_check_ignores_approved_tickets(session):
    from app.workers.sla_tasks import _check
    past = datetime.now(UTC) - timedelta(hours=2)
    await _seed_ticket(session, sla_deadline=past, status=TicketStatus.approved)
    await session.commit()
    count = await _check(session)
    assert count == 0


@pytest.mark.asyncio
async def test_sla_check_multiple_overdue_tickets(session):
    from app.workers.sla_tasks import _check
    past = datetime.now(UTC) - timedelta(hours=3)
    t1 = await _seed_ticket(session, email="a@x.com", sla_deadline=past)
    t2 = await _seed_ticket(session, email="b@x.com", sla_deadline=past)
    await session.commit()
    count = await _check(session)
    assert count == 2
    assert t1.sla_breached is True
    assert t2.sla_breached is True
