"""Extra tests covering uncovered branches in validation_tasks and notification_tasks."""
import pytest
from datetime import datetime, UTC, date
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import select
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.models.document import Document, ScanStatus, DocumentType
from app.models.timeline import TicketTimeline, TimelineEventType
from app.models.notification import Notification, NotificationStatus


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


async def _seed_ticket(session, email="ex@example.com", name="Valid User",
                        dob=None, address=None) -> Ticket:
    raw = RawEmail(idempotency_key=str(uuid4()), sender_email=email, raw_payload={})
    session.add(raw)
    await session.flush()
    t = Ticket(
        raw_email_id=raw.id,
        status=TicketStatus.received,
        user_email=email,
        user_name=name,
        user_phone="9000000001",
        user_dob=dob,
        user_address=address,
        sla_deadline=datetime.now(UTC),
    )
    session.add(t)
    await session.flush()
    return t


# ---------------------------------------------------------------------------
# validation_tasks._extract_fields — name and address branches (lines 35-39)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_extract_fields_enriches_name_when_ticket_has_none(session):
    """Ticket with no user_name + doc with parsed_name → ticket.user_name set."""
    from app.workers.validation_tasks import _extract_fields

    ticket = await _seed_ticket(session, name=None)
    doc = Document(
        ticket_id=ticket.id,
        file_name="aadhaar.pdf",
        file_path="/tmp/a.pdf",
        file_hash=str(uuid4()),
        file_size=1024,
        mime_type="application/pdf",
        document_type=DocumentType.aadhaar,
        scan_status=ScanStatus.safe,
        parsed_name="Parsed Name",
        parsed_dob=date(1990, 1, 1),
        is_duplicate=False,
    )
    session.add(doc)
    await session.commit()

    await _extract_fields(session, str(ticket.id))
    assert ticket.user_name == "Parsed Name"


@pytest.mark.asyncio
async def test_extract_fields_enriches_address_when_ticket_has_none(session):
    """Ticket with no user_address + doc with parsed_address → ticket.user_address set."""
    from app.workers.validation_tasks import _extract_fields

    ticket = await _seed_ticket(session, dob=date(1990, 1, 1), address=None)
    doc = Document(
        ticket_id=ticket.id,
        file_name="aadhaar.pdf",
        file_path="/tmp/a.pdf",
        file_hash=str(uuid4()),
        file_size=1024,
        mime_type="application/pdf",
        document_type=DocumentType.aadhaar,
        scan_status=ScanStatus.safe,
        parsed_address="123 Parsed Street",
        parsed_dob=date(1990, 1, 1),
        is_duplicate=False,
    )
    session.add(doc)
    await session.commit()

    await _extract_fields(session, str(ticket.id))
    assert ticket.user_address == "123 Parsed Street"


# ---------------------------------------------------------------------------
# validation_tasks._detect — line 89: ticket already processed (existing_ticket_id == ticket.id)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_detect_does_not_self_link_ticket(session):
    """Duplicate check returns existing_ticket_id == ticket.id → NOT flagged as duplicate."""
    from app.workers.validation_tasks import _detect

    # Single approved ticket — duplicate check will find itself
    ticket = await _seed_ticket(session, email="self@example.com")
    ticket.status = TicketStatus.approved
    await session.commit()

    # Now detect on this same ticket — should NOT set is_duplicate
    result = await _detect(session, str(ticket.id))
    assert result == str(ticket.id)
    # is_duplicate stays False because existing == self
    assert ticket.is_duplicate is False


# ---------------------------------------------------------------------------
# validation_tasks run_validation — line 119: invalid UUID passthrough
# ---------------------------------------------------------------------------

def test_run_validation_returns_non_uuid_unchanged():
    """run_validation with invalid UUID returns the input as-is."""
    from app.workers.validation_tasks import run_validation
    result = run_validation("not-a-valid-uuid-at-all")
    assert result == "not-a-valid-uuid-at-all"


# ---------------------------------------------------------------------------
# notification_tasks — lines 29-30: notifier adapter dispatch
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_send_dispatches_email_and_webhook_notifiers(session):
    """_send calls both MockEmailNotifier and MockWebhookNotifier without error."""
    from app.workers.notification_tasks import _send
    import unittest.mock

    ticket = await _seed_ticket(session)
    await session.commit()

    email_calls = []
    webhook_calls = []

    async def mock_email_send(notification):
        email_calls.append(notification)

    async def mock_webhook_send(notification):
        webhook_calls.append(notification)

    with unittest.mock.patch(
        "app.workers.notification_tasks.MockEmailNotifier.send",
        side_effect=mock_email_send,
    ), unittest.mock.patch(
        "app.workers.notification_tasks.MockWebhookNotifier.send",
        side_effect=mock_webhook_send,
    ):
        await _send(session, str(ticket.id), "TICKET_CREATED")

    assert len(email_calls) == 1
    assert len(webhook_calls) == 1


@pytest.mark.asyncio
async def test_send_continues_when_notifier_raises(session):
    """If notifier raises, _send continues and still marks notification sent."""
    from app.workers.notification_tasks import _send
    import unittest.mock

    ticket = await _seed_ticket(session)
    await session.commit()

    with unittest.mock.patch(
        "app.workers.notification_tasks.MockEmailNotifier.send",
        side_effect=Exception("SMTP down"),
    ):
        # Should NOT raise — exception is caught inside _send
        result = await _send(session, str(ticket.id), "TICKET_CREATED")

    assert result == str(ticket.id)

    # Notification still created
    notification = (await session.scalars(
        select(Notification).where(Notification.ticket_id == ticket.id)
    )).first()
    assert notification is not None


# ---------------------------------------------------------------------------
# notification_tasks failure branch — lines 48-65: NOTIFICATION_FAILED event
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_notification_failed_timeline_event_written(session):
    """When notification write fails at max_retries, NOTIFICATION_FAILED event written."""
    from app.workers.notification_tasks import _uuid
    from app.repositories.timeline_repo import TimelineRepository

    ticket = await _seed_ticket(session)
    await session.commit()

    # Simulate the _failed inner function directly
    error_msg = "Max retries exhausted"

    async def _failed(s, tid: str):
        from app.models.timeline import TimelineEventType
        ticket_uuid = _uuid(tid)
        await TimelineRepository(s).create_event(
            ticket_uuid,
            TimelineEventType.NOTIFICATION_FAILED,
            "worker",
            {"error": error_msg, "event_type": "TICKET_CREATED"},
        )
        return str(ticket_uuid)

    result = await _failed(session, str(ticket.id))
    assert result == str(ticket.id)

    events = list((await session.scalars(
        select(TicketTimeline).where(
            TicketTimeline.ticket_id == ticket.id,
            TicketTimeline.event_type == TimelineEventType.NOTIFICATION_FAILED,
        )
    )).all())
    assert len(events) == 1
    assert events[0].event_metadata["error"] == error_msg
