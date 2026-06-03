from datetime import datetime, timedelta, UTC
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import get_settings
from app.models.timeline import TimelineEventType
from app.repositories.ticket_repo import TicketRepository
from app.repositories.timeline_repo import TimelineRepository


class SLAService:
    def set_deadline(self, ticket, session):
        ticket.sla_deadline = datetime.now(UTC) + timedelta(hours=get_settings().sla_hours)
        return ticket.sla_deadline

    async def check_all_breaches(self, session: AsyncSession):
        return await TicketRepository(session).get_overdue_tickets(datetime.now(UTC))

    async def mark_breach(self, ticket_id, session):
        t = await TicketRepository(session).get_by_id(ticket_id)
        t.sla_breached = True
        await TimelineRepository(session).create_event(
            ticket_id, TimelineEventType.SLA_BREACHED, "system", {}
        )
        await session.flush()
