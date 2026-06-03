"""Integration tests for notification Celery tasks."""
import pytest
from datetime import datetime, UTC
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import select, func
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.models.notification import Notification, NotificationStatus
from app.models.timeline import TicketTimeline, TimelineEventType
from app.workers.notification_tasks import send_notification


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


async def _seed_ticket(session, email="notify@example.com") -> Ticket:
    raw = RawEmail(idempotency_key=str(uuid4()), sender_email=email, raw_payload={})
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
# Celery task metadata
# ---------------------------------------------------------------------------

def test_send_notification_retry_policy():
    assert send_notification.max_retries == 3
    assert send_notification.retry_backoff is True


# ---------------------------------------------------------------------------
# TODO-04a: _send — notification created + marked sent
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_send_creates_notification_and_marks_sent(session):
    """_send creates Notification row with status=sent."""
    from app.workers.notification_tasks import _send

    ticket = await _seed_ticket(session)
    await session.commit()

    result = await _send(session, str(ticket.id), "TICKET_CREATED")
    assert result == str(ticket.id)

    notification = (await session.scalars(
        select(Notification).where(Notification.ticket_id == ticket.id)
    )).first()
    assert notification is not None
    assert notification.status == NotificationStatus.sent


@pytest.mark.asyncio
async def test_send_writes_notification_sent_timeline_event(session):
    """_send writes a NOTIFICATION_SENT timeline event with notification_id."""
    from app.workers.notification_tasks import _send

    ticket = await _seed_ticket(session)
    await session.commit()

    await _send(session, str(ticket.id), "TICKET_APPROVED")

    events = list((await session.scalars(
        select(TicketTimeline).where(
            TicketTimeline.ticket_id == ticket.id,
            TicketTimeline.event_type == TimelineEventType.NOTIFICATION_SENT,
        )
    )).all())
    assert len(events) == 1
    assert "notification_id" in events[0].event_metadata
    assert events[0].event_metadata.get("event_type") == "TICKET_APPROVED"


@pytest.mark.asyncio
async def test_send_event_type_in_notification_subject(session):
    """Notification subject contains the event_type string."""
    from app.workers.notification_tasks import _send

    ticket = await _seed_ticket(session)
    await session.commit()

    await _send(session, str(ticket.id), "TICKET_REJECTED")

    notification = (await session.scalars(
        select(Notification).where(Notification.ticket_id == ticket.id)
    )).first()
    assert "TICKET_REJECTED" in notification.subject


@pytest.mark.asyncio
async def test_send_multiple_events_creates_multiple_notifications(session):
    """Two _send calls → two separate Notification rows."""
    from app.workers.notification_tasks import _send

    ticket = await _seed_ticket(session)
    await session.commit()

    await _send(session, str(ticket.id), "TICKET_CREATED")
    await _send(session, str(ticket.id), "TICKET_APPROVED")
    await session.flush()

    count = await session.scalar(
        select(func.count()).select_from(Notification).where(
            Notification.ticket_id == ticket.id
        )
    )
    assert count == 2


@pytest.mark.asyncio
async def test_send_notification_sent_at_is_set(session):
    """After _send, Notification.sent_at is populated."""
    from app.workers.notification_tasks import _send

    ticket = await _seed_ticket(session)
    await session.commit()

    await _send(session, str(ticket.id), "TICKET_CREATED")

    notification = (await session.scalars(
        select(Notification).where(Notification.ticket_id == ticket.id)
    )).first()
    assert notification.sent_at is not None
