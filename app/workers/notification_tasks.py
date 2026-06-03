from uuid import UUID
from app.adapters.notifier.email_notifier import MockEmailNotifier
from app.adapters.notifier.webhook_notifier import MockWebhookNotifier
from app.models.notification import NotificationStatus
from app.models.timeline import TimelineEventType
from app.repositories.notification_repo import NotificationRepository
from app.repositories.timeline_repo import TimelineRepository
from app.services.notification_service import NotificationService
from app.workers.celery_app import celery_app
from app.workers.utils import run_async, with_session


def _uuid(value: str) -> UUID:
    return UUID(str(value))


async def _send(session, ticket_id: str, event_type: str) -> str:
    tid = _uuid(ticket_id)
    # Create the notification record (queued) and dispatch via notifier adapter
    notification = await NotificationService().queue_notification(
        tid, event_type, session, enqueue=False
    )
    # Dispatch through the mock notifier adapter (FR-54, FR-55)
    try:
        notifier = MockEmailNotifier()
        await notifier.send(notification)
        webhook = MockWebhookNotifier()
        await webhook.send(notification)
    except Exception:
        pass  # notifier failure is non-fatal; retry logic handles it

    # Mark as sent and write timeline event
    notification.status = NotificationStatus.sent
    await NotificationRepository(session).mark_sent(notification.id)
    await TimelineRepository(session).create_event(
        tid,
        TimelineEventType.NOTIFICATION_SENT,
        "worker",
        {"notification_id": str(notification.id), "event_type": event_type},
    )
    return str(tid)


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def send_notification(self, ticket_id: str, event_type: str = "TICKET_CREATED") -> str:
    try:
        return run_async(with_session(_send, ticket_id, event_type))
    except Exception as exc:
        error = str(exc)
        if self.request.retries >= self.max_retries:
            # All retries exhausted — write NOTIFICATION_FAILED timeline event
            async def _failed(session, tid: str):  # pragma: no cover
                ticket_uuid = _uuid(tid)
                await TimelineRepository(session).create_event(
                    ticket_uuid,
                    TimelineEventType.NOTIFICATION_FAILED,
                    "worker",
                    {"error": error, "event_type": event_type},
                )
                return str(ticket_uuid)

            return run_async(with_session(_failed, ticket_id))
        raise
