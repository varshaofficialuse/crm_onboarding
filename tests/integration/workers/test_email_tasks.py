"""Integration tests for email Celery tasks — uses real SQLite in-memory DB."""
import pytest
from datetime import datetime, UTC
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.workers.email_tasks import persist_raw_email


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


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_persist_raw_email_passthrough():
    """persist_raw_email task returns the ticket_id it receives (passthrough stub)."""
    tid = str(uuid4())
    result = persist_raw_email(tid)
    assert result == tid


def test_persist_raw_email_with_uuid_string():
    """Task accepts any string ticket_id and returns it unchanged."""
    tid = "550e8400-e29b-41d4-a716-446655440000"
    assert persist_raw_email(tid) == tid


@pytest.mark.asyncio
async def test_ticket_created_on_email_ingest(session):
    """After EmailService.ingest(), a Ticket row exists in the DB."""
    from app.services.email_service import EmailService
    from app.schemas.email_inbound import EmailInboundRequest

    payload = EmailInboundRequest(
        sender_email="worker_test@example.com",
        sender_name="Worker Test",
        subject="Worker Ingest Test",
        body_text="Name: Worker Test\nPhone: 9000000099\nAddress: 1 Worker St",
        attachments=[],
    )
    svc = EmailService()
    result = await svc.ingest(payload, session, redis=None)
    await session.commit()

    assert result.is_duplicate is False
    assert result.ticket_id is not None

    # Verify the ticket actually exists in DB
    from sqlalchemy import select
    ticket = (
        await session.scalars(select(Ticket).where(Ticket.id == result.ticket_id))
    ).first()
    assert ticket is not None
    assert ticket.status == TicketStatus.received
    assert ticket.user_email == "worker_test@example.com"


@pytest.mark.asyncio
async def test_idempotency_prevents_duplicate_ticket(session):
    """Calling ingest twice with same payload creates only one ticket."""
    from app.services.email_service import EmailService
    from app.schemas.email_inbound import EmailInboundRequest
    from sqlalchemy import select, func

    payload = EmailInboundRequest(
        sender_email="idem_worker@example.com",
        sender_name="Idem Worker",
        subject="Idempotency Test",
        body_text="Name: Idem Worker\nPhone: 9000000088",
        attachments=[],
    )
    svc = EmailService()
    r1 = await svc.ingest(payload, session, redis=None)
    await session.commit()
    r2 = await svc.ingest(payload, session, redis=None)
    await session.commit()

    assert r1.is_duplicate is False
    assert r2.is_duplicate is True

    count = await session.scalar(select(func.count()).select_from(Ticket))
    assert count == 1


def test_celery_retries_on_db_failure():
    """Celery retry policy is configured on the task (max_retries=3, retry_backoff=True)."""
    # Verify task metadata rather than triggering actual retries
    assert persist_raw_email.max_retries == 3
    assert persist_raw_email.retry_backoff is True
