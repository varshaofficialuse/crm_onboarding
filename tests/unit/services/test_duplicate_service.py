"""Unit tests for DuplicateService — uses real async DB session via SQLite in-memory."""
import pytest
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.models.ticket import Ticket, TicketStatus
from app.models.document import Document, ScanStatus, DocumentType
from app.models.raw_email import RawEmail
from app.services.duplicate_service import DuplicateService
from datetime import datetime, UTC
import uuid


# ---------------------------------------------------------------------------
# Shared fixtures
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


async def _make_raw_email(session, sender="existing@example.com"):
    raw = RawEmail(
        idempotency_key=str(uuid.uuid4()),
        sender_email=sender,
        raw_payload={},
    )
    session.add(raw)
    await session.flush()
    return raw


async def _make_approved_ticket(session, email="existing@example.com", phone="9999999999"):
    raw = await _make_raw_email(session, email)
    ticket = Ticket(
        raw_email_id=raw.id,
        status=TicketStatus.approved,
        user_email=email,
        user_phone=phone,
        sla_deadline=datetime.now(UTC),
    )
    session.add(ticket)
    await session.flush()
    return ticket


async def _make_document(session, ticket_id, file_hash="abc123", doc_number="1234567890"):
    doc = Document(
        ticket_id=ticket_id,
        file_name="aadhaar.pdf",
        file_path="/tmp/aadhaar.pdf",
        file_hash=file_hash,
        file_size=1024,
        mime_type="application/pdf",
        document_type=DocumentType.aadhaar,
        scan_status=ScanStatus.safe,
        parsed_doc_number=doc_number,
    )
    session.add(doc)
    await session.flush()
    return doc


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_duplicate_email_detected(session):
    """Existing approved ticket with same email → is_duplicate=True, 'email' in fields."""
    ticket = await _make_approved_ticket(session, email="dup@example.com")
    svc = DuplicateService()
    result = await svc.check_all(email="dup@example.com", session=session)
    assert result.is_duplicate is True
    assert "email" in result.duplicate_fields
    assert result.existing_ticket_id == ticket.id


@pytest.mark.asyncio
async def test_duplicate_phone_detected(session):
    """Existing approved ticket with same phone → is_duplicate=True, 'phone' in fields."""
    ticket = await _make_approved_ticket(session, email="a@example.com", phone="8888888888")
    svc = DuplicateService()
    result = await svc.check_all(phone="8888888888", session=session)
    assert result.is_duplicate is True
    assert "phone" in result.duplicate_fields
    assert result.existing_ticket_id == ticket.id


@pytest.mark.asyncio
async def test_duplicate_doc_hash_detected(session):
    """Existing document with same file hash → is_duplicate=True, 'document_hash' in fields."""
    ticket = await _make_approved_ticket(session)
    await _make_document(session, ticket.id, file_hash="deadbeef1234")
    svc = DuplicateService()
    result = await svc.check_all(doc_hash="deadbeef1234", session=session)
    assert result.is_duplicate is True
    assert "document_hash" in result.duplicate_fields


@pytest.mark.asyncio
async def test_duplicate_doc_number_detected(session):
    """Existing document with same parsed_doc_number → is_duplicate=True."""
    ticket = await _make_approved_ticket(session)
    await _make_document(session, ticket.id, doc_number="ABCDE1234F")
    svc = DuplicateService()
    result = await svc.check_all(doc_number="ABCDE1234F", session=session)
    assert result.is_duplicate is True
    assert "document_number" in result.duplicate_fields


@pytest.mark.asyncio
async def test_no_duplicate_returns_clean(session):
    """No matching records → is_duplicate=False, empty fields."""
    svc = DuplicateService()
    result = await svc.check_all(
        email="new@example.com",
        phone="1111111111",
        doc_number="ZZZZZ9999Z",
        doc_hash="nonexistenthash",
        session=session,
    )
    assert result.is_duplicate is False
    assert result.duplicate_fields == []
    assert result.existing_ticket_id is None
