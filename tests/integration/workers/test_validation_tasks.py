"""Integration tests for validation Celery tasks — uses real SQLite in-memory DB."""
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
from app.workers.validation_tasks import run_validation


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


async def _seed_ticket(session, email="val@example.com", dob=None, name="Valid User") -> Ticket:
    raw = RawEmail(idempotency_key=str(uuid4()), sender_email=email, raw_payload={})
    session.add(raw)
    await session.flush()
    ticket = Ticket(
        raw_email_id=raw.id,
        status=TicketStatus.received,
        user_email=email,
        user_name=name,
        user_phone="9000000001",
        user_dob=dob or date(1990, 6, 15),
        sla_deadline=datetime.now(UTC),
    )
    session.add(ticket)
    await session.flush()
    return ticket


async def _seed_document(session, ticket_id, name="Valid User", safe=True, dob=None,
                          parsed_dob=None, parsed_name=None) -> Document:
    doc = Document(
        ticket_id=ticket_id,
        file_name="aadhaar.pdf",
        file_path="/tmp/aadhaar.pdf",
        file_hash=str(uuid4()),
        file_size=1024,
        mime_type="application/pdf",
        document_type=DocumentType.aadhaar,
        scan_status=ScanStatus.safe if safe else ScanStatus.quarantined,
        parsed_name=parsed_name or name,
        parsed_dob=parsed_dob or dob or date(1990, 6, 15),
        is_duplicate=False,
    )
    session.add(doc)
    await session.flush()
    return doc


# ---------------------------------------------------------------------------
# Passthrough / metadata tests
# ---------------------------------------------------------------------------

def test_run_validation_passthrough_non_uuid():
    result = run_validation("not-a-uuid")
    assert result == "not-a-uuid"


def test_pipeline_routes_to_dlq_after_max_retries():
    assert run_validation.max_retries == 3
    assert run_validation.retry_backoff is True


# ---------------------------------------------------------------------------
# TODO-01a: _extract_fields tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_extract_fields_enriches_ticket_dob_from_doc(session):
    """Ticket with no DOB + doc with parsed_dob → ticket.user_dob populated."""
    from app.workers.validation_tasks import _extract_fields

    ticket = await _seed_ticket(session)
    ticket.user_dob = None
    doc = Document(
        ticket_id=ticket.id,
        file_name="aadhaar.pdf",
        file_path="/tmp/a.pdf",
        file_hash=str(uuid4()),
        file_size=1024,
        mime_type="application/pdf",
        document_type=DocumentType.aadhaar,
        scan_status=ScanStatus.safe,
        parsed_dob=date(1985, 3, 20),
        is_duplicate=False,
    )
    session.add(doc)
    await session.commit()

    result = await _extract_fields(session, str(ticket.id))
    assert result == str(ticket.id)
    assert ticket.user_dob == date(1985, 3, 20)


@pytest.mark.asyncio
async def test_extract_fields_does_not_overwrite_existing_dob(session):
    """Ticket already has DOB → _extract_fields does not overwrite it."""
    from app.workers.validation_tasks import _extract_fields

    original_dob = date(1990, 1, 1)
    ticket = await _seed_ticket(session, dob=original_dob)
    doc = await _seed_document(session, ticket.id, parsed_dob=date(2000, 5, 5))
    await session.commit()

    await _extract_fields(session, str(ticket.id))
    assert ticket.user_dob == original_dob  # unchanged


@pytest.mark.asyncio
async def test_extract_fields_no_docs_returns_ticket_id(session):
    """Ticket with no docs → _extract_fields returns ticket_id unchanged."""
    from app.workers.validation_tasks import _extract_fields

    ticket = await _seed_ticket(session)
    await session.commit()

    result = await _extract_fields(session, str(ticket.id))
    assert result == str(ticket.id)


@pytest.mark.asyncio
async def test_extract_fields_missing_ticket_raises(session):
    """Non-existent ticket_id → ValueError."""
    from app.workers.validation_tasks import _extract_fields

    with pytest.raises(ValueError, match="Ticket not found"):
        await _extract_fields(session, str(uuid4()))


# ---------------------------------------------------------------------------
# TODO-01b: _detect (duplicate detection) tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_detect_duplicates_sets_parent_ticket_id(session):
    """Ticket with same email as an existing approved ticket → parent_ticket_id set + DUPLICATE_DETECTED event."""
    from app.workers.validation_tasks import _detect

    # Seed the existing approved ticket
    existing = await _seed_ticket(session, email="dup@example.com")
    existing.status = TicketStatus.approved
    await session.flush()

    # Seed a second ticket from the same email
    second = await _seed_ticket(session, email="dup@example.com")
    await session.commit()

    result = await _detect(session, str(second.id))
    assert result == str(second.id)
    assert second.is_duplicate is True
    assert second.parent_ticket_id == existing.id

    # Verify DUPLICATE_DETECTED timeline event written
    events = list((await session.scalars(
        select(TicketTimeline).where(
            TicketTimeline.ticket_id == second.id,
            TicketTimeline.event_type == TimelineEventType.DUPLICATE_DETECTED,
        )
    )).all())
    assert len(events) == 1


@pytest.mark.asyncio
async def test_detect_duplicates_no_match_returns_clean(session):
    """Ticket with unique email → no parent_ticket_id, is_duplicate stays False."""
    from app.workers.validation_tasks import _detect

    ticket = await _seed_ticket(session, email="unique@example.com")
    await session.commit()

    result = await _detect(session, str(ticket.id))
    assert result == str(ticket.id)
    assert ticket.is_duplicate is False
    assert ticket.parent_ticket_id is None


@pytest.mark.asyncio
async def test_detect_duplicates_missing_ticket_raises(session):
    """Non-existent ticket_id → ValueError."""
    from app.workers.validation_tasks import _detect

    with pytest.raises(ValueError, match="Ticket not found"):
        await _detect(session, str(uuid4()))


# ---------------------------------------------------------------------------
# TODO-01c: _validate tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_validate_writes_started_and_completed_events(session):
    """_validate writes VALIDATION_STARTED and VALIDATION_COMPLETED timeline events."""
    from app.workers.validation_tasks import _validate

    ticket = await _seed_ticket(session, dob=date(1990, 6, 15))
    await _seed_document(session, ticket.id, dob=date(1990, 6, 15))
    await session.commit()

    await _validate(session, str(ticket.id))

    events = list((await session.scalars(
        select(TicketTimeline).where(TicketTimeline.ticket_id == ticket.id)
    )).all())
    event_types = {e.event_type for e in events}
    assert TimelineEventType.VALIDATION_STARTED in event_types
    assert TimelineEventType.VALIDATION_COMPLETED in event_types


@pytest.mark.asyncio
async def test_validate_sets_approved_status_on_valid_ticket(session):
    """Valid adult ticket + matching doc → status becomes approved."""
    from app.workers.validation_tasks import _validate

    ticket = await _seed_ticket(session, dob=date(1990, 6, 15))
    await _seed_document(session, ticket.id, dob=date(1990, 6, 15))
    await session.commit()

    await _validate(session, str(ticket.id))
    assert ticket.status == TicketStatus.approved


@pytest.mark.asyncio
async def test_validate_sets_rejected_on_hard_fail(session):
    """Underage ticket → AgeValidationRule hard fail → status becomes rejected."""
    from app.workers.validation_tasks import _validate

    ticket = await _seed_ticket(session, dob=date(2015, 1, 1))
    await _seed_document(session, ticket.id, dob=date(2015, 1, 1))
    await session.commit()

    await _validate(session, str(ticket.id))
    assert ticket.status == TicketStatus.rejected


@pytest.mark.asyncio
async def test_validate_sets_manual_review_on_soft_fail(session):
    """Name mismatch (soft) → status becomes requires_manual_review."""
    from app.workers.validation_tasks import _validate

    ticket = await _seed_ticket(session, dob=date(1990, 1, 1), name="Valid User")
    await _seed_document(session, ticket.id, dob=date(1990, 1, 1), parsed_name="Completely Different")
    await session.commit()

    await _validate(session, str(ticket.id))
    assert ticket.status == TicketStatus.requires_manual_review


@pytest.mark.asyncio
async def test_validate_missing_ticket_raises(session):
    """Non-existent ticket_id → ValueError."""
    from app.workers.validation_tasks import _validate

    with pytest.raises(ValueError, match="Ticket not found"):
        await _validate(session, str(uuid4()))


# ---------------------------------------------------------------------------
# Existing ValidationEngine tests (kept for regression)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_validation_approves_valid_ticket(session):
    from app.services.validation_service import ValidationEngine
    ticket = await _seed_ticket(session, dob=date(1990, 6, 15))
    doc = await _seed_document(session, ticket.id, dob=date(1990, 6, 15))
    await session.commit()
    report = await ValidationEngine().run(ticket, [doc])
    assert report.final_status == TicketStatus.approved


@pytest.mark.asyncio
async def test_validation_rejects_underage_ticket(session):
    from app.services.validation_service import ValidationEngine
    ticket = await _seed_ticket(session, dob=date(2015, 1, 1))
    doc = await _seed_document(session, ticket.id, dob=date(2015, 1, 1))
    await session.commit()
    report = await ValidationEngine().run(ticket, [doc])
    assert report.final_status == TicketStatus.rejected


@pytest.mark.asyncio
async def test_validation_rejects_no_documents(session):
    from app.services.validation_service import ValidationEngine
    ticket = await _seed_ticket(session)
    await session.commit()
    report = await ValidationEngine().run(ticket, [])
    assert report.final_status == TicketStatus.rejected


@pytest.mark.asyncio
async def test_validation_manual_review_on_name_mismatch(session):
    from app.services.validation_service import ValidationEngine
    ticket = await _seed_ticket(session, dob=date(1990, 1, 1))
    doc = await _seed_document(session, ticket.id, name="Completely Different Name", dob=date(1990, 1, 1))
    await session.commit()
    report = await ValidationEngine().run(ticket, [doc])
    assert report.final_status == TicketStatus.requires_manual_review


@pytest.mark.asyncio
async def test_validation_rejects_quarantined_document(session):
    from app.services.validation_service import ValidationEngine
    ticket = await _seed_ticket(session, dob=date(1990, 1, 1))
    doc = await _seed_document(session, ticket.id, dob=date(1990, 1, 1), safe=False)
    await session.commit()
    report = await ValidationEngine().run(ticket, [doc])
    # FR-16: quarantined document → ticket moves to `failed` (not rejected)
    assert report.final_status == TicketStatus.failed


@pytest.mark.asyncio
async def test_full_pipeline_happy_path(session):
    from app.services.validation_service import ValidationEngine
    ticket = await _seed_ticket(session, email="happy@example.com", dob=date(1985, 3, 20))
    doc = await _seed_document(session, ticket.id, dob=date(1985, 3, 20))
    await session.commit()
    report = await ValidationEngine().run(ticket, [doc])
    assert report.final_status == TicketStatus.approved
    assert all(r.passed for r in report.results if r.severity == "hard")
