"""Unit tests for AssignmentService — assign ticket to agent."""
import pytest
from datetime import datetime, UTC
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.models.agent import Agent
from app.services.assignment_service import AssignmentService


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


async def _make_ticket(session, email="assign@example.com"):
    raw = RawEmail(
        idempotency_key=str(uuid4()),
        sender_email=email,
        raw_payload={},
    )
    session.add(raw)
    await session.flush()
    ticket = Ticket(
        raw_email_id=raw.id,
        status=TicketStatus.received,
        user_email=email,
        sla_deadline=datetime.now(UTC),
    )
    session.add(ticket)
    await session.flush()
    return ticket


async def _make_agent(session, name="Agent One", email="agent1@example.com",
                      current_load=0, max_load=20, is_active=True):
    agent = Agent(
        name=name,
        email=email,
        is_active=is_active,
        current_load=current_load,
        max_load=max_load,
    )
    session.add(agent)
    await session.flush()
    return agent


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_assign_ticket_to_available_agent(session):
    """Available agent with capacity → ticket assigned, agent load incremented."""
    ticket = await _make_ticket(session)
    agent = await _make_agent(session, current_load=0, max_load=20)
    await session.commit()

    svc = AssignmentService()
    result = await svc.assign(ticket, session)

    assert result is not None
    assert result.id == agent.id
    assert ticket.assigned_agent_id == agent.id
    assert agent.current_load == 1


@pytest.mark.asyncio
async def test_assign_returns_none_when_no_agents(session):
    """No agents in DB → assign returns None."""
    ticket = await _make_ticket(session)
    await session.commit()

    svc = AssignmentService()
    result = await svc.assign(ticket, session)
    assert result is None


@pytest.mark.asyncio
async def test_assign_skips_full_agent(session):
    """Agent at max_load → not assigned."""
    ticket = await _make_ticket(session)
    await _make_agent(session, current_load=20, max_load=20)
    await session.commit()

    svc = AssignmentService()
    result = await svc.assign(ticket, session)
    assert result is None


@pytest.mark.asyncio
async def test_assign_skips_inactive_agent(session):
    """Inactive agent → not assigned."""
    ticket = await _make_ticket(session)
    await _make_agent(session, is_active=False, current_load=0, max_load=20)
    await session.commit()

    svc = AssignmentService()
    result = await svc.assign(ticket, session)
    assert result is None


@pytest.mark.asyncio
async def test_assign_picks_lowest_load_agent(session):
    """Two available agents → agent with lower current_load is chosen."""
    ticket = await _make_ticket(session)
    agent_busy = await _make_agent(
        session, name="Busy", email="busy@example.com", current_load=10, max_load=20
    )
    agent_free = await _make_agent(
        session, name="Free", email="free@example.com", current_load=2, max_load=20
    )
    await session.commit()

    svc = AssignmentService()
    result = await svc.assign(ticket, session)

    assert result.id == agent_free.id
