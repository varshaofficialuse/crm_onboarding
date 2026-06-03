"""Unit tests for EmailService — extract_body_fields, idempotency key, thread detection."""
import pytest
from datetime import date, datetime, UTC
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.services.email_service import EmailService
from app.schemas.email_inbound import EmailInboundRequest


# ---------------------------------------------------------------------------
# Shared session fixture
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


# ---------------------------------------------------------------------------
# TODO-10a: extract_body_fields — DOB parsing
# ---------------------------------------------------------------------------

def test_extract_body_fields_parses_name_phone_address():
    svc = EmailService()
    fields = svc.extract_body_fields(
        "Name: John Doe\nPhone: 9876543210\nAddress: 123 Main St"
    )
    assert fields["user_name"] == "John Doe"
    assert "9876543210" in fields["user_phone"]
    assert fields["user_address"] == "123 Main St"


def test_extract_body_fields_parses_dob_slash_format():
    """DOB: DD/MM/YYYY → parsed as date."""
    svc = EmailService()
    fields = svc.extract_body_fields("Name: Test\nDOB: 15/03/1990")
    assert fields["user_dob"] == date(1990, 3, 15)


def test_extract_body_fields_parses_dob_dash_format():
    """DOB: DD-MM-YYYY → parsed as date."""
    svc = EmailService()
    fields = svc.extract_body_fields("Name: Test\nDOB: 20-06-1985")
    assert fields["user_dob"] == date(1985, 6, 20)


def test_extract_body_fields_date_of_birth_label():
    """'Date of Birth:' label also works."""
    svc = EmailService()
    fields = svc.extract_body_fields("Date of Birth: 01/01/1990")
    assert fields["user_dob"] == date(1990, 1, 1)


def test_extract_body_fields_computes_age_from_dob():
    """user_age is computed correctly from user_dob."""
    from app.utils.date_utils import compute_age
    svc = EmailService()
    fields = svc.extract_body_fields("DOB: 01/01/1990")
    assert fields["user_age"] == compute_age(date(1990, 1, 1))


def test_extract_body_fields_no_dob_returns_none():
    """Body without DOB → user_dob and user_age are None."""
    svc = EmailService()
    fields = svc.extract_body_fields("Name: Test\nPhone: 9000000001")
    assert fields["user_dob"] is None
    assert fields["user_age"] is None


def test_extract_body_fields_empty_text():
    """Empty body → all fields None."""
    svc = EmailService()
    fields = svc.extract_body_fields("")
    assert fields["user_name"] is None
    assert fields["user_phone"] is None
    assert fields["user_dob"] is None


def test_extract_body_fields_none_text():
    """None body → all fields None, no error."""
    svc = EmailService()
    fields = svc.extract_body_fields(None)
    assert fields["user_name"] is None


# ---------------------------------------------------------------------------
# TODO-10b: compute_idempotency_key
# ---------------------------------------------------------------------------

def test_idempotency_key_is_deterministic():
    """Same payload → same key every time."""
    svc = EmailService()
    req = EmailInboundRequest(
        sender_email="a@b.com",
        subject="Test",
        body_text="Hello",
        attachments=[],
    )
    k1 = svc.compute_idempotency_key(req)
    k2 = svc.compute_idempotency_key(req)
    assert k1 == k2


def test_idempotency_key_differs_for_different_payloads():
    """Different payloads → different keys."""
    svc = EmailService()
    r1 = EmailInboundRequest(sender_email="a@b.com", subject="S1", body_text="B1", attachments=[])
    r2 = EmailInboundRequest(sender_email="a@b.com", subject="S2", body_text="B2", attachments=[])
    assert svc.compute_idempotency_key(r1) != svc.compute_idempotency_key(r2)


def test_idempotency_key_is_64_hex_chars():
    """SHA-256 hex → 64 characters."""
    svc = EmailService()
    req = EmailInboundRequest(sender_email="x@y.com", subject="S", body_text="B", attachments=[])
    key = svc.compute_idempotency_key(req)
    assert len(key) == 64
    assert all(c in "0123456789abcdef" for c in key)


# ---------------------------------------------------------------------------
# TODO-11: Email thread detection — in_reply_to links parent_ticket_id
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_ingest_reply_email_links_parent_ticket(session):
    """Reply email (in_reply_to set) links to original ticket via parent_ticket_id."""
    from sqlalchemy import select
    from app.models.ticket import Ticket

    svc = EmailService()

    # Original email
    original_req = EmailInboundRequest(
        sender_email="thread@example.com",
        subject="Original",
        body_text="Name: Thread User\nPhone: 9111111111",
        message_id="<original-msg-id@mail.example.com>",
        attachments=[],
    )
    result1 = await svc.ingest(original_req, session, redis=None)
    await session.commit()
    original_ticket_id = result1.ticket_id

    # Reply email
    reply_req = EmailInboundRequest(
        sender_email="thread@example.com",
        subject="Re: Original",
        body_text="Name: Thread User Reply\nPhone: 9222222222",
        message_id="<reply-msg-id@mail.example.com>",
        in_reply_to="<original-msg-id@mail.example.com>",
        attachments=[],
    )
    result2 = await svc.ingest(reply_req, session, redis=None)
    await session.commit()

    # Get the reply ticket
    reply_ticket = (await session.scalars(
        select(Ticket).where(Ticket.id == result2.ticket_id)
    )).first()
    assert reply_ticket is not None
    assert reply_ticket.parent_ticket_id == original_ticket_id


@pytest.mark.asyncio
async def test_ingest_without_in_reply_to_has_no_parent(session):
    """Fresh email with no in_reply_to → parent_ticket_id is None."""
    from sqlalchemy import select
    from app.models.ticket import Ticket

    svc = EmailService()
    req = EmailInboundRequest(
        sender_email="fresh@example.com",
        subject="Fresh",
        body_text="Name: Fresh User\nPhone: 9333333333",
        attachments=[],
    )
    result = await svc.ingest(req, session, redis=None)
    await session.commit()

    ticket = (await session.scalars(
        select(Ticket).where(Ticket.id == result.ticket_id)
    )).first()
    assert ticket.parent_ticket_id is None


# ---------------------------------------------------------------------------
# TODO-12: Duplicate at ingest sets parent_ticket_id + is_duplicate
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_ingest_duplicate_email_sets_is_duplicate_flag(session):
    """Second submission from same email (after existing approved ticket) sets is_duplicate=True."""
    from sqlalchemy import select
    from app.models.ticket import Ticket

    svc = EmailService()

    # First ingest
    req1 = EmailInboundRequest(
        sender_email="dupcheck@example.com",
        subject="First",
        body_text="Name: Dup User\nPhone: 9444444444",
        attachments=[],
    )
    r1 = await svc.ingest(req1, session, redis=None)
    await session.commit()

    # Manually approve so DuplicateService finds it
    ticket1 = (await session.scalars(
        select(Ticket).where(Ticket.id == r1.ticket_id)
    )).first()
    from app.models.ticket import TicketStatus
    ticket1.status = TicketStatus.approved
    await session.commit()

    # Second ingest from same email — different subject to avoid idempotency match
    req2 = EmailInboundRequest(
        sender_email="dupcheck@example.com",
        subject="Second submission",
        body_text="Name: Dup User Again\nPhone: 9444444444",
        attachments=[],
    )
    r2 = await svc.ingest(req2, session, redis=None)
    await session.commit()

    ticket2 = (await session.scalars(
        select(Ticket).where(Ticket.id == r2.ticket_id)
    )).first()
    assert ticket2.is_duplicate is True
    assert ticket2.parent_ticket_id == ticket1.id
