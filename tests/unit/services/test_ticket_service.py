"""Unit tests for TicketService — update_status, reprocess, create_from_email, transition_guard."""
import pytest
from datetime import datetime, UTC, date
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.services.ticket_service import TicketService
from app.core.exceptions import InvalidTransitionError, ValidationError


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


async def _make_raw_email(session, sender="test@example.com"):
    raw = RawEmail(
        idempotency_key=str(uuid4()),
        sender_email=sender,
        raw_payload={},
    )
    session.add(raw)
    await session.flush()
    return raw


async def _make_ticket(session, status=TicketStatus.received, email="test@example.com"):
    raw = await _make_raw_email(session, email)
    ticket = Ticket(
        raw_email_id=raw.id,
        status=status,
        user_email=email,
        user_name="Test User",
        user_phone="9000000001",
        sla_deadline=datetime.now(UTC),
    )
    session.add(ticket)
    await session.flush()
    return ticket


# ---------------------------------------------------------------------------
# transition_guard tests (pure logic, no DB needed)
# ---------------------------------------------------------------------------

def test_transition_guard_allows_received_to_processing():
    svc = TicketService()
    assert svc.transition_guard(TicketStatus.received, TicketStatus.processing) is True


def test_transition_guard_allows_processing_to_awaiting_validation():
    svc = TicketService()
    assert svc.transition_guard(TicketStatus.processing, TicketStatus.awaiting_validation) is True


def test_transition_guard_allows_awaiting_validation_to_approved():
    svc = TicketService()
    assert svc.transition_guard(TicketStatus.awaiting_validation, TicketStatus.approved) is True


def test_transition_guard_allows_awaiting_validation_to_rejected():
    svc = TicketService()
    assert svc.transition_guard(TicketStatus.awaiting_validation, TicketStatus.rejected) is True


def test_transition_guard_allows_failed_to_processing():
    svc = TicketService()
    assert svc.transition_guard(TicketStatus.failed, TicketStatus.processing) is True


def test_transition_guard_allows_same_status():
    svc = TicketService()
    assert svc.transition_guard(TicketStatus.received, TicketStatus.received) is True


def test_transition_guard_blocks_approved_to_processing():
    svc = TicketService()
    assert svc.transition_guard(TicketStatus.approved, TicketStatus.processing) is False


def test_transition_guard_blocks_received_to_approved():
    svc = TicketService()
    assert svc.transition_guard(TicketStatus.received, TicketStatus.approved) is False


# ---------------------------------------------------------------------------
# update_status tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_update_status_valid_transition(session):
    """received → processing is allowed; ticket status is updated."""
    ticket = await _make_ticket(session, status=TicketStatus.received)
    await session.commit()

    svc = TicketService()
    updated = await svc.update_status(
        ticket.id, TicketStatus.processing, "admin", "moving to processing", session
    )
    assert updated.status == TicketStatus.processing


@pytest.mark.asyncio
async def test_update_status_invalid_transition_raises(session):
    """approved → processing is blocked → InvalidTransitionError."""
    ticket = await _make_ticket(session, status=TicketStatus.approved)
    await session.commit()

    svc = TicketService()
    with pytest.raises(InvalidTransitionError):
        await svc.update_status(
            ticket.id, TicketStatus.processing, "admin", None, session
        )


@pytest.mark.asyncio
async def test_update_status_ticket_not_found_raises(session):
    """Non-existent ticket_id → ValidationError."""
    svc = TicketService()
    with pytest.raises(ValidationError):
        await svc.update_status(uuid4(), TicketStatus.processing, "admin", None, session)


# ---------------------------------------------------------------------------
# create_from_email tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_create_from_email_creates_ticket(session):
    """create_from_email with valid raw_email_id creates a ticket row."""
    raw = await _make_raw_email(session, "create@example.com")
    await session.commit()

    svc = TicketService()
    ticket = await svc.create_from_email(
        raw.id,
        {"user_name": "Create User", "user_phone": "9111111111"},
        session,
    )
    assert ticket.id is not None
    assert ticket.user_email == "create@example.com"
    assert ticket.sla_deadline is not None


@pytest.mark.asyncio
async def test_create_from_email_missing_raw_raises(session):
    """Non-existent raw_email_id → ValidationError."""
    svc = TicketService()
    with pytest.raises(ValidationError):
        await svc.create_from_email(uuid4(), {}, session)


# ---------------------------------------------------------------------------
# reprocess tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_reprocess_resets_ticket_to_received(session):
    """reprocess on a failed ticket resets status to received and clears attempts."""
    ticket = await _make_ticket(session, status=TicketStatus.failed)
    ticket.processing_attempts = 3
    ticket.last_error = "some error"
    await session.commit()

    svc = TicketService()
    result = await svc.reprocess(ticket.id, session)
    assert result.status == TicketStatus.received
    assert result.processing_attempts == 0
    assert result.last_error is None


@pytest.mark.asyncio
async def test_reprocess_approved_ticket_raises(session):
    """Approved tickets cannot be reprocessed → InvalidTransitionError."""
    ticket = await _make_ticket(session, status=TicketStatus.approved)
    await session.commit()

    svc = TicketService()
    with pytest.raises(InvalidTransitionError):
        await svc.reprocess(ticket.id, session)
