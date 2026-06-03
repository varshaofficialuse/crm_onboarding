"""Unit tests for NotificationService — queue_notification."""
import pytest
from datetime import datetime, UTC
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import select, func
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.models.notification import Notification, NotificationStatus
from app.services.notification_service import NotificationService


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


async def _make_ticket(session, email="notify@example.com"):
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


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_queue_notification_creates_record(session):
    """queue_notification creates a Notification row with queued status."""
    ticket = await _make_ticket(session)
    await session.commit()

    svc = NotificationService()
    notification = await svc.queue_notification(
        ticket.id, "TICKET_CREATED", session, enqueue=False
    )

    assert notification.id is not None
    assert notification.ticket_id == ticket.id
    assert notification.status == NotificationStatus.queued


@pytest.mark.asyncio
async def test_queue_notification_subject_contains_event_type(session):
    """Notification subject includes the event_type string."""
    ticket = await _make_ticket(session)
    await session.commit()

    svc = NotificationService()
    notification = await svc.queue_notification(
        ticket.id, "TICKET_APPROVED", session, enqueue=False
    )

    assert "TICKET_APPROVED" in notification.subject


@pytest.mark.asyncio
async def test_queue_notification_multiple_events(session):
    """Multiple calls create separate notification rows."""
    ticket = await _make_ticket(session)
    await session.commit()

    svc = NotificationService()
    await svc.queue_notification(ticket.id, "TICKET_CREATED", session, enqueue=False)
    await svc.queue_notification(ticket.id, "TICKET_APPROVED", session, enqueue=False)
    await session.flush()

    count = await session.scalar(
        select(func.count()).select_from(Notification).where(Notification.ticket_id == ticket.id)
    )
    assert count == 2


@pytest.mark.asyncio
async def test_queue_notification_body_contains_ticket_id(session):
    """Notification body references the ticket id."""
    ticket = await _make_ticket(session)
    await session.commit()

    svc = NotificationService()
    notification = await svc.queue_notification(
        ticket.id, "STATUS_UPDATED", session, enqueue=False
    )

    assert str(ticket.id) in notification.body
