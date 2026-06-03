"""Extra tests covering uncovered branches in document_tasks."""
import pytest
from datetime import datetime, UTC
from uuid import uuid4
from pathlib import Path
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import select
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.models.document import Document, ScanStatus, DocumentType
from app.models.timeline import TicketTimeline, TimelineEventType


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
    t = Ticket(
        raw_email_id=raw.id,
        status=TicketStatus.received,
        user_email=email,
        sla_deadline=datetime.now(UTC),
    )
    session.add(t)
    await session.flush()
    return t


async def _seed_document(session, ticket_id, filename="aadhaar.pdf", file_path=None) -> Document:
    doc = Document(
        ticket_id=ticket_id,
        file_name=filename,
        file_path=file_path or f"/tmp/{filename}",
        file_hash=str(uuid4()),
        file_size=1024,
        mime_type="application/pdf",
        document_type=DocumentType.aadhaar,
        scan_status=ScanStatus.pending,
        is_duplicate=False,
    )
    session.add(doc)
    await session.flush()
    return doc


# ---------------------------------------------------------------------------
# Lines 44-45: store_files passthrough
# ---------------------------------------------------------------------------

def test_store_files_returns_ticket_id():
    """store_files is a passthrough that validates UUID and returns ticket_id."""
    from app.workers.document_tasks import store_files

    tid = str(uuid4())
    assert store_files(tid) == tid


def test_store_files_raises_on_invalid_uuid():
    """store_files raises ValueError for non-UUID strings."""
    from app.workers.document_tasks import store_files

    with pytest.raises(Exception):
        store_files("not-a-uuid")


# ---------------------------------------------------------------------------
# Lines 65, 69-77: _parse with real file on disk
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_parse_writes_document_parsed_timeline_event(session, tmp_path):
    """_parse calls ParsingService and writes DOCUMENT_PARSED timeline event."""
    import unittest.mock
    from app.workers.document_tasks import _parse

    ticket = await _seed_ticket(session)

    # Write a real file to tmp_path so the storage adapter can read it
    ticket_dir = Path(tmp_path) / str(ticket.id)
    ticket_dir.mkdir(parents=True)
    (ticket_dir / "aadhaar.pdf").write_bytes(b"%PDF-1.4 Name: Test User")

    doc = await _seed_document(
        session, ticket.id,
        filename="aadhaar.pdf",
        file_path=f"{ticket.id}/aadhaar.pdf",
    )
    await session.commit()

    with unittest.mock.patch(
        "app.workers.document_tasks.ParsingService.parse_document",
    ) as mock_parse:
        # Return a simple ParsedDocument-like object
        from app.adapters.parser.base import ParsedDocument
        mock_parse.return_value = ParsedDocument(
            name="Test User", confidence_score=0.9, raw_text="Name: Test User"
        )
        result = await _parse(session, str(ticket.id))

    assert result == str(ticket.id)

    # DOCUMENT_PARSED timeline event must have been written
    events = list((await session.scalars(
        select(TicketTimeline).where(
            TicketTimeline.ticket_id == ticket.id,
            TicketTimeline.event_type == TimelineEventType.DOCUMENT_PARSED,
        )
    )).all())
    assert len(events) == 1
    assert str(doc.id) in events[0].event_metadata.get("document_id", "")


@pytest.mark.asyncio
async def test_parse_no_docs_returns_ticket_id(session):
    """Ticket with no documents → _parse returns ticket_id without error."""
    from app.workers.document_tasks import _parse

    ticket = await _seed_ticket(session)
    await session.commit()

    result = await _parse(session, str(ticket.id))
    assert result == str(ticket.id)


# ---------------------------------------------------------------------------
# Lines 29-30: _extract with attachment in raw_payload
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_extract_with_attachment_writes_document_uploaded_event(session, tmp_path):
    """_extract processes attachment from raw_payload and writes DOCUMENT_UPLOADED event."""
    import unittest.mock
    from app.workers.document_tasks import _extract
    from app.core.security import compute_file_hash

    pdf_content = b"%PDF-1.4 aadhaar content"
    file_hash = compute_file_hash(pdf_content)

    # Write the file to disk so the storage path resolves
    storage_path = "aadhaar.pdf"
    (tmp_path / storage_path).write_bytes(pdf_content)

    # Use metadata-only attachment format (no content_base64)
    attachment_data = {
        "filename": "aadhaar.pdf",
        "content_type": "application/pdf",
        "size": len(pdf_content),
        "file_hash": file_hash,
        "storage_path": storage_path,
    }
    ticket = await _seed_ticket(
        session,
        raw_payload={"attachments": [attachment_data]},
    )
    await session.commit()

    with unittest.mock.patch(
        "app.workers.document_tasks.DocumentService.store_attachment_from_metadata",
    ) as mock_store:
        # Return a fake Document object
        fake_doc = Document(
            ticket_id=ticket.id,
            file_name="aadhaar.pdf",
            file_path=storage_path,
            file_hash=file_hash,
            file_size=len(pdf_content),
            mime_type="application/pdf",
            document_type=DocumentType.aadhaar,
            scan_status=ScanStatus.pending,
            is_duplicate=False,
        )
        fake_doc.id = uuid4()
        mock_store.return_value = fake_doc

        result = await _extract(session, str(ticket.id))

    assert result == str(ticket.id)
    mock_store.assert_called_once()

    # DOCUMENT_UPLOADED event written
    events = list((await session.scalars(
        select(TicketTimeline).where(
            TicketTimeline.ticket_id == ticket.id,
            TicketTimeline.event_type == TimelineEventType.DOCUMENT_UPLOADED,
        )
    )).all())
    assert len(events) == 1


# ---------------------------------------------------------------------------
# Lines 84, 95-99: parse_document task metadata
# ---------------------------------------------------------------------------

def test_parse_document_task_retry_policy():
    """parse_document Celery task has correct retry configuration."""
    from app.workers.document_tasks import parse_document

    assert parse_document.max_retries == 3
    assert parse_document.retry_backoff is True


def test_parse_document_task_name():
    """parse_document task has the correct registered name."""
    from app.workers.document_tasks import parse_document

    assert parse_document.name == "app.workers.document_tasks.parse_document"
