"""Unit tests for SLAService — check_all_breaches, mark_breach, set_deadline."""
import pytest
from datetime import datetime, UTC, timedelta
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.services.sla_service import SLAService


# ---------------------------------------------------------------------------
# Shared DB fixture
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


async def _make_ticket(session, email="sla@example.com", status=TicketStatus.received,
                       sla_deadline=None, sla_breached=False):
    raw = RawEmail(
        idempotency_key=str(uuid4()),
        sender_email=email,
        raw_payload={},
    )
    session.add(raw)
    await session.flush()
    ticket = Ticket(
        raw_email_id=raw.id,
        status=status,
        user_email=email,
        sla_deadline=sla_deadline or datetime.now(UTC),
        sla_breached=sla_breached,
    )
    session.add(ticket)
    await session.flush()
    return ticket


# ---------------------------------------------------------------------------
# check_all_breaches tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_check_all_breaches_finds_overdue_ticket(session):
    """Ticket with past SLA deadline and not yet breached → returned in list."""
    past = datetime.now(UTC) - timedelta(hours=2)
    ticket = await _make_ticket(session, sla_deadline=past, status=TicketStatus.processing)
    await session.commit()

    svc = SLAService()
    breached = await svc.check_all_breaches(session)
    assert any(t.id == ticket.id for t in breached)


@pytest.mark.asyncio
async def test_check_all_breaches_ignores_already_breached(session):
    """Ticket already marked sla_breached=True → not returned again."""
    past = datetime.now(UTC) - timedelta(hours=2)
    await _make_ticket(session, sla_deadline=past, status=TicketStatus.processing, sla_breached=True)
    await session.commit()

    svc = SLAService()
    breached = await svc.check_all_breaches(session)
    assert breached == []


@pytest.mark.asyncio
async def test_check_all_breaches_ignores_approved_tickets(session):
    """Approved tickets are excluded even if past deadline."""
    past = datetime.now(UTC) - timedelta(hours=2)
    await _make_ticket(session, sla_deadline=past, status=TicketStatus.approved)
    await session.commit()

    svc = SLAService()
    breached = await svc.check_all_breaches(session)
    assert breached == []


@pytest.mark.asyncio
async def test_check_all_breaches_ignores_future_deadline(session):
    """Ticket with future SLA deadline → not returned."""
    future = datetime.now(UTC) + timedelta(hours=24)
    await _make_ticket(session, sla_deadline=future, status=TicketStatus.processing)
    await session.commit()

    svc = SLAService()
    breached = await svc.check_all_breaches(session)
    assert breached == []


# ---------------------------------------------------------------------------
# mark_breach tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_mark_breach_sets_sla_breached_flag(session):
    """mark_breach sets sla_breached=True on the ticket."""
    ticket = await _make_ticket(session, status=TicketStatus.processing)
    await session.commit()

    svc = SLAService()
    await svc.mark_breach(ticket.id, session)
    await session.flush()

    assert ticket.sla_breached is True


@pytest.mark.asyncio
async def test_check_and_mark_breach_full_flow(session):
    """Full flow: overdue ticket found → marked breached → no longer returned."""
    past = datetime.now(UTC) - timedelta(hours=3)
    ticket = await _make_ticket(session, sla_deadline=past, status=TicketStatus.processing)
    await session.commit()

    svc = SLAService()
    breached = await svc.check_all_breaches(session)
    assert len(breached) == 1

    await svc.mark_breach(ticket.id, session)
    await session.flush()

    # Now it should not appear again
    breached_again = await svc.check_all_breaches(session)
    assert breached_again == []
