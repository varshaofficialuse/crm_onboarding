"""Unit tests for DocumentService — store_attachment_from_metadata, simulate_virus_scan, compute_hash."""
import pytest
from uuid import uuid4
from datetime import datetime, UTC
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.models.document import Document, ScanStatus, DocumentType
from app.services.document_service import DocumentService
from app.core.exceptions import ValidationFailedError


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


async def _make_ticket(session, email="doc@example.com"):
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
# compute_hash tests (pure, no DB)
# ---------------------------------------------------------------------------

def test_compute_hash_is_deterministic():
    svc = DocumentService()
    data = b"hello world"
    assert svc.compute_hash(data) == svc.compute_hash(data)


def test_compute_hash_differs_for_different_content():
    svc = DocumentService()
    assert svc.compute_hash(b"abc") != svc.compute_hash(b"xyz")


# ---------------------------------------------------------------------------
# store_attachment_from_metadata tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_store_attachment_creates_document(session, tmp_path, monkeypatch):
    """Valid PDF attachment metadata → Document row created with correct fields."""
    monkeypatch.setenv("STORAGE_LOCAL_PATH", str(tmp_path))
    ticket = await _make_ticket(session)

    content = b"%PDF-1.4 content"
    file_hash = DocumentService().compute_hash(content)
    # Write the file to disk so storage_path is valid
    (tmp_path / "aadhaar.pdf").write_bytes(content)

    svc = DocumentService()
    doc = await svc.store_attachment_from_metadata(
        filename="aadhaar.pdf",
        content_type="application/pdf",
        size=len(content),
        file_hash=file_hash,
        storage_path="aadhaar.pdf",
        ticket_id=ticket.id,
        session=session,
    )

    assert doc.id is not None
    assert doc.ticket_id == ticket.id
    assert doc.mime_type == "application/pdf"
    assert doc.document_type == DocumentType.aadhaar
    assert doc.scan_status == ScanStatus.pending
    assert doc.is_duplicate is False


@pytest.mark.asyncio
async def test_store_attachment_detects_pan_document(session, tmp_path):
    """Filename containing 'pan' → document_type set to pan."""
    content = b"%PDF pan content"
    file_hash = DocumentService().compute_hash(content)

    ticket = await _make_ticket(session)
    svc = DocumentService()
    doc = await svc.store_attachment_from_metadata(
        filename="pan_card.pdf",
        content_type="application/pdf",
        size=len(content),
        file_hash=file_hash,
        storage_path="pan_card.pdf",
        ticket_id=ticket.id,
        session=session,
    )
    assert doc.document_type == DocumentType.pan


@pytest.mark.asyncio
async def test_store_attachment_marks_duplicate(session, tmp_path):
    """check_duplicate returns the existing document when hash already exists."""
    from app.repositories.document_repo import DocumentRepository

    ticket = await _make_ticket(session)
    content = b"%PDF-1.4 original content"
    svc = DocumentService()
    h = svc.compute_hash(content)

    # Seed the first document directly into DB with the known hash
    first_doc = await DocumentRepository(session).create({
        "ticket_id": ticket.id,
        "file_name": "aadhaar_orig.pdf",
        "file_path": str(tmp_path / "orig.pdf"),
        "file_hash": h,
        "file_size": len(content),
        "mime_type": "application/pdf",
        "document_type": DocumentType.aadhaar,
        "scan_status": ScanStatus.pending,
        "is_duplicate": False,
    })
    await session.flush()

    # check_duplicate should find the existing document by hash
    dup = await svc.check_duplicate(h, session)
    assert dup is not None
    assert dup.id == first_doc.id


@pytest.mark.asyncio
async def test_store_attachment_rejects_invalid_mime(session, tmp_path):
    """Non-allowed MIME type → ValidationFailedError."""
    ticket = await _make_ticket(session)
    content = b"binary"
    file_hash = DocumentService().compute_hash(content)

    svc = DocumentService()
    with pytest.raises(ValidationFailedError):
        await svc.store_attachment_from_metadata(
            filename="script.exe",
            content_type="application/octet-stream",
            size=len(content),
            file_hash=file_hash,
            storage_path="script.exe",
            ticket_id=ticket.id,
            session=session,
        )


# ---------------------------------------------------------------------------
# simulate_virus_scan tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_simulate_virus_scan_safe_file(session):
    """File without 'virus' in name → scan_status = safe."""
    ticket = await _make_ticket(session)
    doc = Document(
        ticket_id=ticket.id,
        file_name="aadhaar.pdf",
        file_path="/tmp/aadhaar.pdf",
        file_hash=str(uuid4()),
        file_size=1024,
        mime_type="application/pdf",
        document_type=DocumentType.aadhaar,
        scan_status=ScanStatus.pending,
        is_duplicate=False,
    )
    session.add(doc)
    await session.flush()

    svc = DocumentService()
    status = await svc.simulate_virus_scan(doc.id, session)
    assert status == ScanStatus.safe


@pytest.mark.asyncio
async def test_simulate_virus_scan_quarantines_virus_file(session):
    """File with 'virus' in name → scan_status = quarantined."""
    ticket = await _make_ticket(session)
    doc = Document(
        ticket_id=ticket.id,
        file_name="virus_payload.pdf",
        file_path="/tmp/virus_payload.pdf",
        file_hash=str(uuid4()),
        file_size=512,
        mime_type="application/pdf",
        document_type=DocumentType.other,
        scan_status=ScanStatus.pending,
        is_duplicate=False,
    )
    session.add(doc)
    await session.flush()

    svc = DocumentService()
    status = await svc.simulate_virus_scan(doc.id, session)
    assert status == ScanStatus.quarantined


@pytest.mark.asyncio
async def test_simulate_virus_scan_missing_doc_raises(session):
    """Non-existent document_id → ValidationFailedError."""
    svc = DocumentService()
    with pytest.raises(ValidationFailedError):
        await svc.simulate_virus_scan(uuid4(), session)
