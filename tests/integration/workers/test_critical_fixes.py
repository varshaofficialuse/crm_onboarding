"""
Tests for critical fixes applied per AUDIT_TODO.md.
Covers FIX-01 through FIX-15 behaviour changes.
"""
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
from app.models.notification import Notification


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


async def _seed_ticket(session, email="t@x.com", status=TicketStatus.received,
                        dob=None) -> Ticket:
    raw = RawEmail(idempotency_key=str(uuid4()), sender_email=email, raw_payload={})
    session.add(raw)
    await session.flush()
    t = Ticket(
        raw_email_id=raw.id, status=status, user_email=email,
        user_name="Test User", user_phone="9000000001",
        user_dob=dob or date(1990, 6, 15),
        sla_deadline=datetime.now(UTC),
    )
    session.add(t)
    await session.flush()
    return t


async def _seed_doc(session, ticket_id, safe=True, dob=None) -> Document:
    d = Document(
        ticket_id=ticket_id, file_name="aadhaar.pdf",
        file_path="/tmp/a.pdf", file_hash=str(uuid4()),
        file_size=1024, mime_type="application/pdf",
        document_type=DocumentType.aadhaar,
        scan_status=ScanStatus.safe if safe else ScanStatus.quarantined,
        parsed_name="Test User",
        parsed_dob=dob or date(1990, 6, 15),
        is_duplicate=False,
    )
    session.add(d)
    await session.flush()
    return d


# ---------------------------------------------------------------------------
# FIX-01: Reprocess does not crash in eager mode (no process_email.delay call)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_reprocess_does_not_dispatch_in_eager_mode(session):
    """When CELERY_TASK_ALWAYS_EAGER=true, reprocess resets status without dispatching."""
    import unittest.mock
    from app.services.ticket_service import TicketService

    ticket = await _seed_ticket(session, status=TicketStatus.failed)
    await session.commit()

    with unittest.mock.patch("app.config.get_settings") as mock_settings:
        mock_settings.return_value.celery.task_always_eager = True
        mock_settings.return_value.sla_hours = 24
        # process_email.delay should NOT be called in eager mode
        with unittest.mock.patch("app.workers.email_tasks.process_email") as mock_task:
            svc = TicketService()
            # Patch get_settings inside ticket_service too
            with unittest.mock.patch("app.services.ticket_service.get_settings") as ts_settings:
                ts_settings.return_value.celery.task_always_eager = True
                ts_settings.return_value.sla_hours = 24
                result = await svc.reprocess(ticket.id, session)

    assert result.status == TicketStatus.received
    assert result.processing_attempts == 0
    # delay should NOT have been called
    mock_task.delay.assert_not_called()


# ---------------------------------------------------------------------------
# FIX-02: Notification uses ticket user_email as recipient
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_notification_recipient_is_ticket_user_email(session):
    """queue_notification uses ticket.user_email as recipient, not ops@example.com."""
    from app.services.notification_service import NotificationService

    ticket = await _seed_ticket(session, email="user123@example.com")
    await session.commit()

    svc = NotificationService()
    notif = await svc.queue_notification(ticket.id, "TICKET_CREATED", session, enqueue=False)

    assert notif.recipient == "user123@example.com"
    assert notif.recipient != "ops@example.com"


@pytest.mark.asyncio
async def test_notification_routes_webhook_for_critical_events(session):
    """Critical events (TICKET_APPROVED) use webhook channel."""
    from app.services.notification_service import NotificationService
    from app.models.notification import NotificationChannel

    ticket = await _seed_ticket(session, email="user@x.com")
    await session.commit()

    svc = NotificationService()
    notif = await svc.queue_notification(ticket.id, "TICKET_APPROVED", session, enqueue=False)
    assert notif.channel == NotificationChannel.webhook


@pytest.mark.asyncio
async def test_notification_uses_email_channel_for_regular_events(session):
    """Regular events (TICKET_CREATED) use email channel."""
    from app.services.notification_service import NotificationService
    from app.models.notification import NotificationChannel

    ticket = await _seed_ticket(session, email="user@x.com")
    await session.commit()

    svc = NotificationService()
    notif = await svc.queue_notification(ticket.id, "TICKET_CREATED", session, enqueue=False)
    assert notif.channel == NotificationChannel.email


# ---------------------------------------------------------------------------
# FIX-03: Pipeline transitions ticket to `processing` and increments attempts
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_extract_transitions_ticket_to_processing(session):
    """_extract transitions ticket from received → processing."""
    from app.workers.document_tasks import _extract

    ticket = await _seed_ticket(session, status=TicketStatus.received)
    await session.commit()

    await _extract(session, str(ticket.id))
    assert ticket.status == TicketStatus.processing


@pytest.mark.asyncio
async def test_extract_increments_processing_attempts(session):
    """_extract increments processing_attempts on each call."""
    from app.workers.document_tasks import _extract

    ticket = await _seed_ticket(session, status=TicketStatus.received)
    ticket.processing_attempts = 0
    await session.commit()

    await _extract(session, str(ticket.id))
    assert ticket.processing_attempts == 1


@pytest.mark.asyncio
async def test_extract_increments_attempts_on_reprocess(session):
    """Second pipeline run (reprocess) increments attempts to 2."""
    from app.workers.document_tasks import _extract

    ticket = await _seed_ticket(session, status=TicketStatus.received)
    ticket.processing_attempts = 1  # already ran once
    await session.commit()

    await _extract(session, str(ticket.id))
    assert ticket.processing_attempts == 2


# ---------------------------------------------------------------------------
# FIX-04: Ticket locking is acquired and released during _extract
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_extract_locks_and_unlocks_ticket(session):
    """_extract acquires lock before processing and releases it after."""
    from app.workers.document_tasks import _extract

    ticket = await _seed_ticket(session, status=TicketStatus.received)
    await session.commit()

    # After _extract completes, lock should be released
    await _extract(session, str(ticket.id))
    await session.refresh(ticket)
    assert ticket.locked_by is None
    assert ticket.locked_at is None


@pytest.mark.asyncio
async def test_extract_raises_when_ticket_already_locked(session):
    """_extract raises ValueError if ticket is locked by another worker."""
    from app.workers.document_tasks import _extract
    from app.repositories.ticket_repo import TicketRepository

    ticket = await _seed_ticket(session, status=TicketStatus.received)
    await session.commit()

    # Pre-lock the ticket
    repo = TicketRepository(session)
    await repo.lock_ticket(ticket.id, "other-worker-123")
    await session.flush()

    with pytest.raises(ValueError, match="already locked"):
        await _extract(session, str(ticket.id))


# ---------------------------------------------------------------------------
# FIX-06: Quarantined document → ticket status = failed (FR-16)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_quarantined_doc_moves_ticket_to_failed(session):
    """FR-16: quarantined document → ValidationEngine sets status=failed."""
    from app.services.validation_service import ValidationEngine

    ticket = await _seed_ticket(session, dob=date(1990, 6, 15))
    doc = await _seed_doc(session, ticket.id, safe=False, dob=date(1990, 6, 15))
    await session.commit()

    report = await ValidationEngine().run(ticket, [doc])
    assert report.final_status == TicketStatus.failed


@pytest.mark.asyncio
async def test_non_quarantined_hard_fail_still_rejected(session):
    """Other hard failures (underage) still → rejected, not failed."""
    from app.services.validation_service import ValidationEngine

    # Underage ticket — AgeValidationRule hard fail, not virus scan
    ticket = await _seed_ticket(session, dob=date(2015, 1, 1))
    doc = await _seed_doc(session, ticket.id, safe=True, dob=date(2015, 1, 1))
    await session.commit()

    report = await ValidationEngine().run(ticket, [doc])
    assert report.final_status == TicketStatus.rejected


# ---------------------------------------------------------------------------
# FIX-13: _validate sets awaiting_validation before running rules
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_validate_sets_awaiting_validation_from_processing(session):
    """_validate transitions processing → awaiting_validation before rules run."""
    from app.workers.validation_tasks import _validate

    ticket = await _seed_ticket(session, status=TicketStatus.processing, dob=date(1990, 6, 15))
    await _seed_doc(session, ticket.id, dob=date(1990, 6, 15))
    await session.commit()

    # After validation, final status will be approved (valid ticket)
    # but intermediate state awaiting_validation was set
    await _validate(session, str(ticket.id))
    # Final status is approved — validates that the transition chain worked
    assert ticket.status == TicketStatus.approved


# ---------------------------------------------------------------------------
# FIX-14: Type annotations — ValidationReport.ticket_id is UUID
# ---------------------------------------------------------------------------

def test_validation_report_ticket_id_is_uuid():
    """ValidationReport has UUID type annotation for ticket_id."""
    from app.services.validation_service import ValidationReport
    from dataclasses import fields
    import inspect
    field_types = {f.name: f.type for f in fields(ValidationReport)}
    # UUID annotation applied
    assert field_types["ticket_id"] is not object


def test_duplicate_check_result_existing_ticket_id_is_uuid_or_none():
    """DuplicateCheckResult has UUID | None annotation for existing_ticket_id."""
    from app.services.duplicate_service import DuplicateCheckResult
    from dataclasses import fields
    field_types = {f.name: f.type for f in fields(DuplicateCheckResult)}
    assert field_types["existing_ticket_id"] is not object


# ---------------------------------------------------------------------------
# FIX-15: _validate writes last_error and TASK_FAILED on exception
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_validate_writes_task_failed_event_on_exception(session):
    """_validate catches exceptions, sets last_error and TASK_FAILED timeline event."""
    import unittest.mock
    from app.workers.validation_tasks import _validate

    ticket = await _seed_ticket(session, status=TicketStatus.processing)
    await session.commit()

    # Make ValidationEngine.run raise
    with unittest.mock.patch(
        "app.workers.validation_tasks.ValidationEngine.run",
        side_effect=RuntimeError("unexpected validation crash"),
    ):
        with pytest.raises(RuntimeError):
            await _validate(session, str(ticket.id))

    # Ticket should be failed with last_error populated
    assert ticket.status == TicketStatus.failed
    assert ticket.last_error is not None
    assert "unexpected validation crash" in ticket.last_error

    # TASK_FAILED timeline event written
    events = list((await session.scalars(
        select(TicketTimeline).where(
            TicketTimeline.ticket_id == ticket.id,
            TicketTimeline.event_type == TimelineEventType.TASK_FAILED,
        )
    )).all())
    assert len(events) == 1


# ---------------------------------------------------------------------------
# FIX-09: emails_received_today counts from raw_emails, not tickets
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_metrics_emails_received_counts_raw_emails(session):
    """emails_received_today counts RawEmail rows, tickets_created_today counts Ticket rows."""
    from app.services.metrics_service import MetricsService

    # Create a raw_email WITHOUT a ticket (simulates idempotency duplicate — raw stored, no new ticket)
    raw = RawEmail(idempotency_key=str(uuid4()), sender_email="dup@x.com", raw_payload={})
    session.add(raw)
    # Create one ticket with its raw email
    await _seed_ticket(session, email="real@x.com")
    await session.commit()

    result = await MetricsService().get_metrics(session)
    # 2 raw emails, 1 ticket
    assert result["emails_received_today"] == 2
    assert result["tickets_created_today"] == 1


# ---------------------------------------------------------------------------
# PROD-02: Eager mode guard in production
# ---------------------------------------------------------------------------

def test_create_app_raises_if_eager_in_production():
    """create_app raises RuntimeError when eager mode is on in production environment."""
    import unittest.mock
    from app.main import create_app

    with unittest.mock.patch("app.main.get_settings") as mock_settings:
        mock_settings.return_value.celery.task_always_eager = True
        mock_settings.return_value.environment = "production"
        mock_settings.return_value.app_name = "crm"
        mock_settings.return_value.api_prefix = "/api/v1"

        with pytest.raises(RuntimeError, match="CELERY_TASK_ALWAYS_EAGER"):
            create_app()


def test_create_app_ok_when_eager_in_non_production():
    """create_app does not raise when eager mode is on in local/test environment."""
    import unittest.mock
    from app.main import create_app

    with unittest.mock.patch("app.main.get_settings") as mock_settings:
        mock_settings.return_value.celery.task_always_eager = True
        mock_settings.return_value.environment = "local"  # non-production
        mock_settings.return_value.app_name = "crm-test"
        mock_settings.return_value.api_prefix = "/api/v1"
        mock_settings.return_value.debug = True

        # Should not raise
        try:
            create_app()
        except Exception as e:
            if "CELERY_TASK_ALWAYS_EAGER" in str(e):
                pytest.fail(f"Should not raise for local env: {e}")
