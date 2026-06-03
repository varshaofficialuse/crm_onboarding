"""Tests for TicketRepository — lock/unlock, overdue, search."""
import pytest
from datetime import datetime, UTC, timedelta
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.repositories.ticket_repo import TicketRepository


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


async def _seed(session, email="t@example.com", status=TicketStatus.received,
                sla_deadline=None, sla_breached=False) -> Ticket:
    raw = RawEmail(idempotency_key=str(uuid4()), sender_email=email, raw_payload={})
    session.add(raw)
    await session.flush()
    t = Ticket(
        raw_email_id=raw.id,
        status=status,
        user_email=email,
        user_name="Test User",
        user_phone="9000000001",
        sla_deadline=sla_deadline or datetime.now(UTC) + timedelta(hours=24),
        sla_breached=sla_breached,
    )
    session.add(t)
    await session.flush()
    return t


# ---------------------------------------------------------------------------
# TODO-06a: lock_ticket / unlock_ticket
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_lock_ticket_sets_locked_by(session):
    """lock_ticket returns True and sets locked_by in the DB."""
    from sqlalchemy import select

    ticket = await _seed(session)
    await session.commit()

    repo = TicketRepository(session)
    acquired = await repo.lock_ticket(ticket.id, "worker-1")
    assert acquired is True

    # Refresh from DB — UPDATE statement doesn't update the in-memory object
    await session.refresh(ticket)
    assert ticket.locked_by == "worker-1"
    assert ticket.locked_at is not None


@pytest.mark.asyncio
async def test_lock_ticket_fails_when_already_locked(session):
    """Second lock attempt on an already-locked ticket returns False."""
    from sqlalchemy import select

    ticket = await _seed(session)
    await session.commit()

    repo = TicketRepository(session)
    first = await repo.lock_ticket(ticket.id, "worker-1")
    await session.flush()
    second = await repo.lock_ticket(ticket.id, "worker-2")

    assert first is True
    assert second is False

    # Confirm original lock owner is unchanged
    await session.refresh(ticket)
    assert ticket.locked_by == "worker-1"


@pytest.mark.asyncio
async def test_unlock_ticket_clears_lock(session):
    """unlock_ticket clears locked_by and locked_at in the DB."""
    ticket = await _seed(session)
    await session.commit()

    repo = TicketRepository(session)
    await repo.lock_ticket(ticket.id, "worker-1")
    await session.flush()
    await repo.unlock_ticket(ticket.id)
    await session.flush()

    # Refresh to see DB state
    await session.refresh(ticket)
    assert ticket.locked_by is None
    assert ticket.locked_at is None


# ---------------------------------------------------------------------------
# TODO-06b: get_overdue_tickets
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_overdue_tickets_returns_past_sla(session):
    """Ticket with SLA in the past and not yet breached → returned."""
    past = datetime.now(UTC) - timedelta(hours=2)
    ticket = await _seed(session, sla_deadline=past, status=TicketStatus.processing)
    await session.commit()

    repo = TicketRepository(session)
    overdue = await repo.get_overdue_tickets(datetime.now(UTC))
    assert any(t.id == ticket.id for t in overdue)


@pytest.mark.asyncio
async def test_get_overdue_tickets_excludes_future_sla(session):
    """Ticket with future SLA → not returned."""
    future = datetime.now(UTC) + timedelta(hours=24)
    await _seed(session, sla_deadline=future, status=TicketStatus.processing)
    await session.commit()

    repo = TicketRepository(session)
    overdue = await repo.get_overdue_tickets(datetime.now(UTC))
    assert overdue == []


@pytest.mark.asyncio
async def test_get_overdue_tickets_excludes_approved(session):
    """Approved tickets excluded even if SLA is past."""
    past = datetime.now(UTC) - timedelta(hours=2)
    await _seed(session, sla_deadline=past, status=TicketStatus.approved)
    await session.commit()

    repo = TicketRepository(session)
    overdue = await repo.get_overdue_tickets(datetime.now(UTC))
    assert overdue == []


@pytest.mark.asyncio
async def test_get_overdue_tickets_excludes_already_breached(session):
    """Already-breached ticket not returned again."""
    past = datetime.now(UTC) - timedelta(hours=2)
    await _seed(session, sla_deadline=past, status=TicketStatus.processing, sla_breached=True)
    await session.commit()

    repo = TicketRepository(session)
    overdue = await repo.get_overdue_tickets(datetime.now(UTC))
    assert overdue == []


# ---------------------------------------------------------------------------
# TODO-07: base_repo update + delete
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_base_repo_update_modifies_field(session):
    """BaseRepository.update modifies the specified field."""
    ticket = await _seed(session)
    await session.commit()

    repo = TicketRepository(session)
    updated = await repo.update(ticket, {"user_name": "Updated Name"})
    assert updated.user_name == "Updated Name"


@pytest.mark.asyncio
async def test_base_repo_delete_removes_row(session):
    """BaseRepository.delete removes the row from DB."""
    from sqlalchemy import select, func

    ticket = await _seed(session)
    await session.commit()

    repo = TicketRepository(session)
    await repo.delete(ticket)
    await session.flush()

    count = await session.scalar(
        select(func.count()).select_from(Ticket).where(Ticket.id == ticket.id)
    )
    assert count == 0


# ---------------------------------------------------------------------------
# get_by_email / get_by_phone
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_by_email_finds_approved_ticket(session):
    """get_by_email returns ticket for an approved ticket with matching email."""
    ticket = await _seed(session, email="find@example.com", status=TicketStatus.approved)
    await session.commit()

    repo = TicketRepository(session)
    result = await repo.get_by_email("find@example.com")
    assert result is not None
    assert result.id == ticket.id


@pytest.mark.asyncio
async def test_get_by_email_ignores_non_approved(session):
    """get_by_email returns None for non-approved tickets."""
    await _seed(session, email="pending@example.com", status=TicketStatus.received)
    await session.commit()

    repo = TicketRepository(session)
    result = await repo.get_by_email("pending@example.com")
    assert result is None


@pytest.mark.asyncio
async def test_get_by_phone_finds_approved_ticket(session):
    """get_by_phone returns ticket for approved ticket with matching phone."""
    ticket = await _seed(session, email="phone@example.com", status=TicketStatus.approved)
    await session.commit()

    repo = TicketRepository(session)
    result = await repo.get_by_phone("9000000001")
    assert result is not None
    assert result.id == ticket.id
