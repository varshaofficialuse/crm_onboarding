"""Integration tests for document Celery tasks."""
import pytest
from datetime import datetime, UTC
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import select
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.models.document import Document, ScanStatus, DocumentType
from app.models.timeline import TicketTimeline, TimelineEventType
from app.workers.document_tasks import extract_attachments, run_virus_scan, parse_documents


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


async def _seed_ticket(session, email="doc@example.com", raw_payload=None) -> Ticket:
    raw = RawEmail(
        idempotency_key=str(uuid4()),
        sender_email=email,
        raw_payload=raw_payload or {},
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


async def _seed_document(session, ticket_id, filename="aadhaar.pdf",
                          scan_status=ScanStatus.pending) -> Document:
    doc = Document(
        ticket_id=ticket_id,
        file_name=filename,
        file_path=f"/tmp/{filename}",
        file_hash=str(uuid4()),
        file_size=1024,
        mime_type="application/pdf",
        document_type=DocumentType.aadhaar,
        scan_status=scan_status,
        is_duplicate=False,
    )
    session.add(doc)
    await session.flush()
    return doc


# ---------------------------------------------------------------------------
# Celery task metadata
# ---------------------------------------------------------------------------

def test_extract_attachments_retry_policy():
    assert extract_attachments.max_retries == 3
    assert extract_attachments.retry_backoff is True


def test_run_virus_scan_retry_policy():
    assert run_virus_scan.max_retries == 3
    assert run_virus_scan.retry_backoff is True


def test_parse_documents_retry_policy():
    assert parse_documents.max_retries == 3
    assert parse_documents.retry_backoff is True


# ---------------------------------------------------------------------------
# TODO-03a: _extract tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_extract_attachments_no_attachments_returns_ticket_id(session):
    """Empty raw_payload attachments list → no documents created, returns ticket_id."""
    from app.workers.document_tasks import _extract

    ticket = await _seed_ticket(session)
    await session.commit()

    result = await _extract(session, str(ticket.id))
    assert result == str(ticket.id)


@pytest.mark.asyncio
async def test_extract_attachments_missing_ticket_raises(session):
    """Non-existent ticket_id → ValueError."""
    from app.workers.document_tasks import _extract

    with pytest.raises(ValueError, match="not found"):
        await _extract(session, str(uuid4()))


# ---------------------------------------------------------------------------
# TODO-03b: _scan (virus scan + quarantine timeline event) tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_scan_safe_doc_no_timeline_event(session):
    """Safe document → no DOCUMENT_QUARANTINED event written."""
    from app.workers.document_tasks import _scan

    ticket = await _seed_ticket(session)
    await _seed_document(session, ticket.id, filename="aadhaar.pdf")
    await session.commit()

    await _scan(session, str(ticket.id))

    quarantine_events = list((await session.scalars(
        select(TicketTimeline).where(
            TicketTimeline.ticket_id == ticket.id,
            TicketTimeline.event_type == TimelineEventType.DOCUMENT_QUARANTINED,
        )
    )).all())
    assert len(quarantine_events) == 0


@pytest.mark.asyncio
async def test_scan_virus_doc_writes_quarantine_timeline_event(session):
    """Document with 'virus' in filename → DOCUMENT_QUARANTINED event written."""
    from app.workers.document_tasks import _scan

    ticket = await _seed_ticket(session)
    await _seed_document(session, ticket.id, filename="virus_payload.pdf")
    await session.commit()

    await _scan(session, str(ticket.id))

    quarantine_events = list((await session.scalars(
        select(TicketTimeline).where(
            TicketTimeline.ticket_id == ticket.id,
            TicketTimeline.event_type == TimelineEventType.DOCUMENT_QUARANTINED,
        )
    )).all())
    assert len(quarantine_events) == 1


@pytest.mark.asyncio
async def test_scan_no_docs_returns_ticket_id(session):
    """Ticket with no documents → _scan returns ticket_id."""
    from app.workers.document_tasks import _scan

    ticket = await _seed_ticket(session)
    await session.commit()

    result = await _scan(session, str(ticket.id))
    assert result == str(ticket.id)


@pytest.mark.asyncio
async def test_scan_updates_scan_status_to_safe(session):
    """Safe doc → scan_status becomes ScanStatus.safe after _scan."""
    from app.workers.document_tasks import _scan

    ticket = await _seed_ticket(session)
    doc = await _seed_document(session, ticket.id, filename="clean.pdf")
    await session.commit()

    await _scan(session, str(ticket.id))
    assert doc.scan_status == ScanStatus.safe


@pytest.mark.asyncio
async def test_scan_updates_scan_status_to_quarantined(session):
    """Virus doc → scan_status becomes ScanStatus.quarantined."""
    from app.workers.document_tasks import _scan

    ticket = await _seed_ticket(session)
    doc = await _seed_document(session, ticket.id, filename="virus_doc.pdf")
    await session.commit()

    await _scan(session, str(ticket.id))
    assert doc.scan_status == ScanStatus.quarantined


# ---------------------------------------------------------------------------
# Virus scan via DocumentService directly (existing tests kept)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_virus_scan_marks_safe_document(session):
    from app.services.document_service import DocumentService
    ticket = await _seed_ticket(session)
    doc = await _seed_document(session, ticket.id, filename="aadhaar.pdf")
    await session.commit()
    status = await DocumentService().simulate_virus_scan(doc.id, session)
    assert status == ScanStatus.safe


@pytest.mark.asyncio
async def test_virus_scan_quarantines_virus_document(session):
    from app.services.document_service import DocumentService
    ticket = await _seed_ticket(session)
    doc = await _seed_document(session, ticket.id, filename="virus_test.pdf")
    await session.commit()
    status = await DocumentService().simulate_virus_scan(doc.id, session)
    assert status == ScanStatus.quarantined
