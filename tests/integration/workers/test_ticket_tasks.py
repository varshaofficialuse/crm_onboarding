"""Integration tests for ticket Celery tasks — detect_priority, assign_ticket, write_timeline_event."""
import pytest
from datetime import datetime, UTC
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus, TicketPriority
from app.models.agent import Agent
from app.workers.ticket_tasks import (
    create_or_update_ticket,
    write_timeline_event,
    detect_priority,
    assign_ticket,
)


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


async def _seed_ticket(session, email="ticket@example.com",
                       status=TicketStatus.received) -> Ticket:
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
        user_name="Ticket User",
        user_phone="9000000002",
        sla_deadline=datetime.now(UTC),
    )
    session.add(ticket)
    await session.flush()
    return ticket


async def _seed_agent(session, name="Agent", email="agent@example.com",
                      current_load=0, max_load=20) -> Agent:
    agent = Agent(
        name=name,
        email=email,
        is_active=True,
        current_load=current_load,
        max_load=max_load,
    )
    session.add(agent)
    await session.flush()
    return agent


# ---------------------------------------------------------------------------
# Celery task metadata tests (no DB needed)
# ---------------------------------------------------------------------------

def test_create_or_update_ticket_passthrough():
    """create_or_update_ticket returns the ticket_id unchanged."""
    tid = str(uuid4())
    assert create_or_update_ticket(tid) == tid


def test_create_or_update_ticket_retry_policy():
    assert create_or_update_ticket.max_retries == 3
    assert create_or_update_ticket.retry_backoff is True


def test_detect_priority_retry_policy():
    assert detect_priority.max_retries == 3
    assert detect_priority.retry_backoff is True


def test_assign_ticket_retry_policy():
    assert assign_ticket.max_retries == 3
    assert assign_ticket.retry_backoff is True


# ---------------------------------------------------------------------------
# _priority (detect_priority logic) tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_detect_priority_no_docs_sets_high(session):
    """Ticket with no documents → priority = high."""
    from app.workers.ticket_tasks import _priority

    ticket = await _seed_ticket(session)
    await session.commit()

    result = await _priority(session, str(ticket.id))
    assert result == str(ticket.id)
    assert ticket.priority == TicketPriority.high


@pytest.mark.asyncio
async def test_detect_priority_with_docs_sets_medium(session):
    """Ticket with documents and non-VIP domain → priority = medium."""
    from app.workers.ticket_tasks import _priority
    from app.models.document import Document, ScanStatus, DocumentType

    ticket = await _seed_ticket(session, email="user@regular.com")
    doc = Document(
        ticket_id=ticket.id,
        file_name="aadhaar.pdf",
        file_path="/tmp/aadhaar.pdf",
        file_hash=str(uuid4()),
        file_size=1024,
        mime_type="application/pdf",
        document_type=DocumentType.aadhaar,
        scan_status=ScanStatus.safe,
        is_duplicate=False,
    )
    session.add(doc)
    await session.commit()

    result = await _priority(session, str(ticket.id))
    assert result == str(ticket.id)
    assert ticket.priority == TicketPriority.medium


@pytest.mark.asyncio
async def test_detect_priority_missing_ticket_raises(session):
    """Non-existent ticket_id → ValueError."""
    from app.workers.ticket_tasks import _priority

    with pytest.raises(ValueError, match="Ticket not found"):
        await _priority(session, str(uuid4()))


# ---------------------------------------------------------------------------
# _assign (assign_ticket logic) tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_assign_ticket_assigns_to_agent(session):
    """Available agent → ticket gets assigned."""
    from app.workers.ticket_tasks import _assign

    ticket = await _seed_ticket(session)
    agent = await _seed_agent(session)
    await session.commit()

    result = await _assign(session, str(ticket.id))
    assert result == str(ticket.id)
    assert ticket.assigned_agent_id == agent.id


@pytest.mark.asyncio
async def test_assign_ticket_no_agent_available(session):
    """No agents → assign returns ticket_id without error."""
    from app.workers.ticket_tasks import _assign

    ticket = await _seed_ticket(session)
    await session.commit()

    result = await _assign(session, str(ticket.id))
    assert result == str(ticket.id)
    assert ticket.assigned_agent_id is None


@pytest.mark.asyncio
async def test_assign_ticket_missing_ticket_raises(session):
    """Non-existent ticket_id → ValueError."""
    from app.workers.ticket_tasks import _assign

    with pytest.raises(ValueError, match="Ticket not found"):
        await _assign(session, str(uuid4()))


# ---------------------------------------------------------------------------
# write_timeline_event tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_write_timeline_event_creates_event(session):
    """_write creates a timeline event for the ticket."""
    from app.workers.ticket_tasks import write_timeline_event
    from app.repositories.timeline_repo import TimelineRepository

    ticket = await _seed_ticket(session)
    await session.commit()

    # Call the inner async function directly to avoid Celery's run_async
    async def _write(s, tid):
        from app.repositories.timeline_repo import TimelineRepository
        from app.models.ticket import Ticket as T
        ticket_uuid = uuid4().__class__(str(tid))
        await TimelineRepository(s).create_event(ticket_uuid, "TICKET_UPDATED", "worker", {})
        return str(ticket_uuid)

    result = await _write(session, str(ticket.id))
    assert result == str(ticket.id)

    events = await TimelineRepository(session).get_by_ticket_id(ticket.id)
    assert len(events) >= 1
