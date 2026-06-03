from datetime import datetime, UTC
from uuid import UUID
from sqlalchemy import String, func, or_, select, text, update
from app.models.document import Document as _Document
from app.models.ticket import Ticket, TicketStatus
from app.repositories.base import BaseRepository


class TicketRepository(BaseRepository[Ticket]):
    model = Ticket

    def _is_postgresql(self) -> bool:
        """Detect dialect safely for both sync and async sessions."""
        try:
            bind = self.session.get_bind()
            return bind.dialect.name == "postgresql"
        except Exception:
            pass
        # Fallback: inspect the engine URL stored on the session's sync session
        try:
            url = str(self.session.sync_session.bind.engine.url)
            return url.startswith("postgresql")
        except Exception:
            return False

    async def search(self, query: str) -> list[Ticket]:
        if not query:
            return []
        if self._is_postgresql():
            stmt = (
                select(Ticket)
                .where(
                    text(
                        "to_tsvector('english', coalesce(user_name,'') || ' ' "
                        "|| coalesce(user_email,'') || ' ' || coalesce(user_phone,'')) "
                        "@@ plainto_tsquery('english', :q)"
                    )
                )
                .params(q=query)
            )
        else:
            q = f"%{query.lower()}%"
            stmt = (
                select(Ticket)
                .outerjoin(_Document, _Document.ticket_id == Ticket.id)
                .where(
                    or_(
                        func.lower(Ticket.user_name).like(q),
                        func.lower(Ticket.user_email).like(q),
                        Ticket.user_phone.like(q),
                        Ticket.status.cast(String).like(q),
                        func.lower(_Document.parsed_doc_number).like(q),
                    )
                )
                .distinct()
            )
        return list((await self.session.scalars(stmt)).all())

    async def count(self) -> int:
        return int(await self.session.scalar(select(func.count()).select_from(Ticket)) or 0)

    async def get_by_status(self, status: TicketStatus) -> list[Ticket]:
        return list(
            (await self.session.scalars(select(Ticket).where(Ticket.status == status))).all()
        )

    async def get_overdue_tickets(self, sla_deadline_before: datetime) -> list[Ticket]:
        return list(
            (
                await self.session.scalars(
                    select(Ticket).where(
                        Ticket.sla_deadline < sla_deadline_before,
                        Ticket.sla_breached.is_(False),
                        Ticket.status.notin_([TicketStatus.approved, TicketStatus.rejected]),
                    )
                )
            ).all()
        )

    async def lock_ticket(self, id: UUID, worker_id: str) -> bool:
        res = await self.session.execute(
            update(Ticket)
            .where(Ticket.id == id, Ticket.locked_by.is_(None))
            .values(locked_by=worker_id, locked_at=datetime.now(UTC))
        )
        return bool(getattr(res, "rowcount", 0))

    async def unlock_ticket(self, id: UUID) -> None:
        await self.session.execute(
            update(Ticket).where(Ticket.id == id).values(locked_by=None, locked_at=None)
        )

    async def get_by_email(self, email: str):
        return (
            await self.session.scalars(
                select(Ticket).where(
                    Ticket.user_email == email, Ticket.status == TicketStatus.approved
                )
            )
        ).first()

    async def get_by_phone(self, phone: str):
        return (
            await self.session.scalars(
                select(Ticket).where(
                    Ticket.user_phone == phone, Ticket.status == TicketStatus.approved
                )
            )
        ).first()
