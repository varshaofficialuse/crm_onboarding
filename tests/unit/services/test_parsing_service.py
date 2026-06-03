"""Unit tests for ParsingService.parse_document."""
import io
import pytest
from datetime import datetime, UTC
from uuid import uuid4
from pathlib import Path
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.models.document import Document, ScanStatus, DocumentType
from app.core.exceptions import NotFoundError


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


async def _make_ticket(session, email="parse@example.com") -> Ticket:
    raw = RawEmail(idempotency_key=str(uuid4()), sender_email=email, raw_payload={})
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


def _make_pdf_bytes(name="John Doe", dob="01/01/1990", doc_number="1234 5678 9012") -> bytes:
    """Create a minimal text-based PDF that pdfplumber can parse."""
    content = (
        f"%PDF-1.4\n"
        f"Name: {name}\n"
        f"DOB: {dob}\n"
        f"Aadhaar: {doc_number}\n"
        f"Address: 123 Test Street\n"
    )
    return content.encode()


# ---------------------------------------------------------------------------
# TODO-09: ParsingService.parse_document
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_parse_document_not_found_raises(session):
    """Non-existent document_id → NotFoundError."""
    from app.services.parsing_service import ParsingService
    with pytest.raises(NotFoundError):
        await ParsingService().parse_document(uuid4(), session)


@pytest.mark.asyncio
async def test_parse_document_updates_document_record(session, tmp_path):
    """parse_document reads file from storage and updates parsed fields on Document."""
    from app.services.parsing_service import ParsingService
    from app.adapters.storage.local import LocalStorageAdapter

    ticket = await _make_ticket(session)

    # Write a fake PDF to tmp storage
    storage = LocalStorageAdapter(str(tmp_path))
    pdf_bytes = _make_pdf_bytes("Jane Smith", "15/06/1985")
    rel_path = await storage.save(pdf_bytes, "aadhaar.pdf", ticket.id)

    doc = Document(
        ticket_id=ticket.id,
        file_name="aadhaar.pdf",
        file_path=rel_path,
        file_hash=str(uuid4()),
        file_size=len(pdf_bytes),
        mime_type="application/pdf",
        document_type=DocumentType.aadhaar,
        scan_status=ScanStatus.safe,
        is_duplicate=False,
    )
    session.add(doc)
    await session.commit()

    # Patch storage path in settings
    import unittest.mock
    with unittest.mock.patch(
        "app.services.parsing_service.get_settings"
    ) as mock_settings:
        mock_settings.return_value.storage.local_path = str(tmp_path)
        parsed = await ParsingService().parse_document(doc.id, session)

    # The parser may not extract structured fields from our fake PDF bytes,
    # but the document record should be updated (even with None fields)
    assert parsed is not None
    # parsed_data should be set on document
    assert doc.parsed_data is not None


@pytest.mark.asyncio
async def test_parse_document_selects_pdf_parser_for_pdf(session, tmp_path):
    """PDF mime_type → PDFDocumentParser is used (no error)."""
    from app.services.parsing_service import ParsingService
    import unittest.mock

    ticket = await _make_ticket(session)
    storage_path = str(tmp_path)
    pdf_path = Path(tmp_path) / str(ticket.id)
    pdf_path.mkdir(parents=True, exist_ok=True)
    (pdf_path / "test.pdf").write_bytes(b"%PDF-1.4 test")

    doc = Document(
        ticket_id=ticket.id,
        file_name="test.pdf",
        file_path=f"{ticket.id}/test.pdf",
        file_hash=str(uuid4()),
        file_size=10,
        mime_type="application/pdf",
        document_type=DocumentType.aadhaar,
        scan_status=ScanStatus.safe,
        is_duplicate=False,
    )
    session.add(doc)
    await session.commit()

    with unittest.mock.patch(
        "app.services.parsing_service.get_settings"
    ) as mock_settings:
        mock_settings.return_value.storage.local_path = storage_path
        parsed = await ParsingService().parse_document(doc.id, session)

    assert parsed is not None


@pytest.mark.asyncio
async def test_parse_document_selects_image_parser_for_jpeg(session, tmp_path):
    """JPEG mime_type → ImageDocumentParser is used (no error)."""
    from app.services.parsing_service import ParsingService
    import unittest.mock

    ticket = await _make_ticket(session)
    img_dir = Path(tmp_path) / str(ticket.id)
    img_dir.mkdir(parents=True, exist_ok=True)
    # Write minimal JPEG header bytes
    (img_dir / "id.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 20)

    doc = Document(
        ticket_id=ticket.id,
        file_name="id.jpg",
        file_path=f"{ticket.id}/id.jpg",
        file_hash=str(uuid4()),
        file_size=24,
        mime_type="image/jpeg",
        document_type=DocumentType.other,
        scan_status=ScanStatus.safe,
        is_duplicate=False,
    )
    session.add(doc)
    await session.commit()

    with unittest.mock.patch(
        "app.services.parsing_service.get_settings"
    ) as mock_settings:
        mock_settings.return_value.storage.local_path = str(tmp_path)
        parsed = await ParsingService().parse_document(doc.id, session)

    assert parsed is not None
