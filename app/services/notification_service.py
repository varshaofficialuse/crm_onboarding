from sqlalchemy.ext.asyncio import AsyncSession
from app.config import get_settings
from app.models.notification import NotificationChannel
from app.models.timeline import TimelineEventType
from app.repositories.notification_repo import NotificationRepository
from app.repositories.timeline_repo import TimelineRepository


class NotificationService:
    """Builds notification records and dispatches async delivery through Celery."""

    async def queue_notification(
        self, ticket_id, event_type, session: AsyncSession, enqueue: bool = True
    ):
        from app.repositories.ticket_repo import TicketRepository
        ticket = await TicketRepository(session).get_by_id(ticket_id)
        recipient = (ticket.user_email if ticket and ticket.user_email else "ops@example.com")

        # Route to webhook for critical events, email for others
        webhook_events = {"validation_failed", "ticket_rejected", "ticket_approved",
                          "VALIDATION_FAILED", "TICKET_REJECTED", "TICKET_APPROVED"}
        channel = (
            NotificationChannel.webhook
            if str(event_type) in webhook_events
            else NotificationChannel.email
        )

        notification = await NotificationRepository(session).create(
            {
                "ticket_id": ticket_id,
                "channel": channel,
                "recipient": recipient,
                "subject": f"CRM Onboarding: {event_type}",
                "body": f"Your onboarding ticket {ticket_id} has been updated: {event_type}",
            }
        )
        await TimelineRepository(session).create_event(
            ticket_id,
            TimelineEventType.NOTIFICATION_QUEUED,
            "system",
            {"notification_id": str(notification.id), "event_type": str(event_type)},
        )
        if enqueue and not get_settings().celery.task_always_eager:
            from app.workers.notification_tasks import send_notification

            send_notification.delay(str(ticket_id), str(event_type))
        return notification
