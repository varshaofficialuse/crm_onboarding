"""Tests for NotificationRepository — get_pending, mark_sent, mark_failed."""
import pytest
from datetime import datetime, UTC
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus
from app.models.notification import Notification, NotificationStatus, NotificationChannel
from app.repositories.notification_repo import NotificationRepository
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


async def _seed_ticket(session, email="notif@example.com") -> Ticket:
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


async def _seed_notification(session, ticket_id,
                               status=NotificationStatus.queued) -> Notification:
    n = Notification(
        ticket_id=ticket_id,
        channel=NotificationChannel.email,
        recipient="ops@example.com",
        subject="Test notification",
        body="Test body",
        status=status,
    )
    session.add(n)
    await session.flush()
    return n


# ---------------------------------------------------------------------------
# TODO-05a: get_pending
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_pending_returns_queued_notifications(session):
    """get_pending returns notifications with status=queued."""
    ticket = await _seed_ticket(session)
    n = await _seed_notification(session, ticket.id, status=NotificationStatus.queued)
    await session.commit()

    repo = NotificationRepository(session)
    pending = await repo.get_pending()
    assert any(p.id == n.id for p in pending)


@pytest.mark.asyncio
async def test_get_pending_excludes_sent(session):
    """get_pending does not return already-sent notifications."""
    ticket = await _seed_ticket(session)
    await _seed_notification(session, ticket.id, status=NotificationStatus.sent)
    await session.commit()

    repo = NotificationRepository(session)
    pending = await repo.get_pending()
    assert pending == []


@pytest.mark.asyncio
async def test_get_pending_excludes_failed(session):
    """get_pending does not return failed notifications."""
    ticket = await _seed_ticket(session)
    await _seed_notification(session, ticket.id, status=NotificationStatus.failed)
    await session.commit()

    repo = NotificationRepository(session)
    pending = await repo.get_pending()
    assert pending == []


@pytest.mark.asyncio
async def test_get_pending_respects_limit(session):
    """get_pending respects the limit parameter."""
    ticket = await _seed_ticket(session)
    for _ in range(5):
        await _seed_notification(session, ticket.id)
    await session.commit()

    repo = NotificationRepository(session)
    pending = await repo.get_pending(limit=2)
    assert len(pending) == 2


# ---------------------------------------------------------------------------
# TODO-05b: mark_sent
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_mark_sent_sets_status_and_sent_at(session):
    """mark_sent sets status=sent and populates sent_at."""
    ticket = await _seed_ticket(session)
    n = await _seed_notification(session, ticket.id)
    await session.commit()

    repo = NotificationRepository(session)
    await repo.mark_sent(n.id)

    assert n.status == NotificationStatus.sent
    assert n.sent_at is not None


@pytest.mark.asyncio
async def test_mark_sent_raises_not_found_for_unknown_id(session):
    """mark_sent raises NotFoundError for non-existent notification."""
    repo = NotificationRepository(session)
    with pytest.raises(NotFoundError):
        await repo.mark_sent(uuid4())


# ---------------------------------------------------------------------------
# TODO-05c: mark_failed
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_mark_failed_sets_status_and_error(session):
    """mark_failed sets status=failed, last_error, and increments attempts."""
    ticket = await _seed_ticket(session)
    n = await _seed_notification(session, ticket.id)
    await session.commit()

    repo = NotificationRepository(session)
    await repo.mark_failed(n.id, "SMTP timeout")

    assert n.status == NotificationStatus.failed
    assert n.last_error == "SMTP timeout"
    assert n.attempts == 1


@pytest.mark.asyncio
async def test_mark_failed_increments_attempts_on_repeat(session):
    """Multiple mark_failed calls increment attempts each time."""
    ticket = await _seed_ticket(session)
    n = await _seed_notification(session, ticket.id)
    await session.commit()

    repo = NotificationRepository(session)
    await repo.mark_failed(n.id, "error 1")
    await repo.mark_failed(n.id, "error 2")

    assert n.attempts == 2
    assert n.last_error == "error 2"


@pytest.mark.asyncio
async def test_mark_failed_raises_not_found_for_unknown_id(session):
    """mark_failed raises NotFoundError for non-existent notification."""
    repo = NotificationRepository(session)
    with pytest.raises(NotFoundError):
        await repo.mark_failed(uuid4(), "error")
