from datetime import datetime, timedelta, UTC
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import get_settings
from app.core.exceptions import InvalidTransitionError, ValidationError
from app.models.ticket import TicketStatus
from app.models.timeline import TimelineEventType
from app.repositories.raw_email_repo import RawEmailRepository
from app.repositories.ticket_repo import TicketRepository
from app.repositories.timeline_repo import TimelineRepository


class TicketService:
    allowed = {
        (TicketStatus.received, TicketStatus.processing),
        (TicketStatus.processing, TicketStatus.awaiting_validation),
        (TicketStatus.processing, TicketStatus.failed),
        (TicketStatus.processing, TicketStatus.requires_manual_review),
        (TicketStatus.awaiting_validation, TicketStatus.approved),
        (TicketStatus.awaiting_validation, TicketStatus.rejected),
        (TicketStatus.awaiting_validation, TicketStatus.requires_manual_review),
        (TicketStatus.failed, TicketStatus.processing),
        (TicketStatus.rejected, TicketStatus.processing),
        (TicketStatus.requires_manual_review, TicketStatus.processing),
        (TicketStatus.received, TicketStatus.received),
    }

    def transition_guard(self, current, target):
        return (current, target) in self.allowed or current == target

    async def create_from_email(self, raw_email_id, extracted_data, session: AsyncSession):
        raw = await RawEmailRepository(session).get_by_id(raw_email_id)
        if raw is None:
            raise ValidationError("Raw email not found", {"raw_email_id": str(raw_email_id)})
        data = {
            "raw_email_id": raw_email_id,
            "user_email": raw.sender_email,
            "user_name": raw.sender_name,
            **extracted_data,
            "sla_deadline": datetime.now(UTC) + timedelta(hours=get_settings().sla_hours),
        }
        ticket = await TicketRepository(session).create(data)
        await TimelineRepository(session).create_event(
            ticket.id, TimelineEventType.TICKET_CREATED, "system", {}
        )
        return ticket

    async def update_status(self, ticket_id, new_status, actor, note, session):
        repo = TicketRepository(session)
        ticket = await repo.get_by_id(ticket_id)
        if not ticket:
            raise ValidationError("Ticket not found", {"ticket_id": str(ticket_id)})
        if not self.transition_guard(ticket.status, new_status):
            raise InvalidTransitionError(f"Cannot move {ticket.status} to {new_status}")
        ticket.status = new_status
        await TimelineRepository(session).create_event(
            ticket_id,
            TimelineEventType.STATUS_UPDATED,
            actor,
            {"note": note, "status": new_status.value},
        )
        await session.flush()
        return ticket

    async def reprocess(self, ticket_id, session):
        ticket = await TicketRepository(session).get_by_id(ticket_id)
        if ticket is None:
            raise ValidationError("Ticket not found", {"ticket_id": str(ticket_id)})
        if ticket.status == TicketStatus.approved:
            raise InvalidTransitionError("Approved tickets cannot be reprocessed")
        ticket.status = TicketStatus.received
        ticket.processing_attempts = 0
        ticket.last_error = None
        await TimelineRepository(session).create_event(
            ticket_id, TimelineEventType.REPROCESS_TRIGGERED, "admin", {}
        )
        await session.flush()
        if not get_settings().celery.task_always_eager:
            from app.workers.email_tasks import process_email
            process_email.delay(str(ticket_id))
        return ticket
