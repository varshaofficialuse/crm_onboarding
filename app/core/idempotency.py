from dataclasses import dataclass
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.ticket import Ticket
from app.repositories.raw_email_repo import RawEmailRepository


@dataclass
class IdempotencyResult:
    is_duplicate: bool
    existing_ticket_id: UUID | None = None


class IdempotencyGuard:
    """Redis-first idempotency guard with database fallback."""

    def __init__(self, redis_store=None):
        self.redis_store = redis_store

    async def check_and_set(self, key: str, session: AsyncSession) -> IdempotencyResult:
        if self.redis_store:
            try:
                existing = await self.redis_store.get(key)
                if existing and existing != "pending":
                    try:
                        return IdempotencyResult(True, UUID(existing))
                    except ValueError:
                        return IdempotencyResult(True, None)
                if existing == "pending" or not await self.redis_store.set_if_new(key):
                    return IdempotencyResult(True, None)
            except Exception:
                # Redis is an acceleration layer. DB fallback preserves correctness
                # during Redis outages and in local test environments.
                pass
        raw = await RawEmailRepository(session).get_by_idempotency_key(key)
        if not raw:
            return IdempotencyResult(False, None)
        ticket_id = await session.scalar(select(Ticket.id).where(Ticket.raw_email_id == raw.id))
        return IdempotencyResult(True, ticket_id)
