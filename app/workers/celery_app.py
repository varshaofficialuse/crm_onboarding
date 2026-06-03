from celery import Celery
from celery.signals import task_retry
from kombu import Exchange, Queue
from app.config import get_settings

settings = get_settings()
crm_exchange = Exchange("crm", type="direct")
celery_app = Celery(
    "crm_onboarding",
    broker=settings.celery.broker_url,
    backend=settings.celery.result_backend,
    include=[
        "app.workers.email_tasks",
        "app.workers.document_tasks",
        "app.workers.validation_tasks",
        "app.workers.ticket_tasks",
        "app.workers.notification_tasks",
        "app.workers.sla_tasks",
    ],
)


@task_retry.connect
def on_task_retry(sender=None, request=None, reason=None, **kwargs):
    """FIX-20: Write TASK_RETRIED timeline event when a Celery task is retried."""
    if not request or not request.args:
        return
    ticket_id = request.args[0] if request.args else None
    if not ticket_id or not isinstance(ticket_id, str):
        return
    try:
        from uuid import UUID
        UUID(ticket_id)  # validate it's a UUID before writing
        from app.workers.utils import run_async, with_session

        async def _write_retry(session, tid: str):
            from app.repositories.ticket_repo import TicketRepository
            from app.repositories.timeline_repo import TimelineRepository
            from app.models.timeline import TimelineEventType
            ticket = await TicketRepository(session).get_by_id(UUID(tid))
            if ticket:
                await TimelineRepository(session).create_event(
                    ticket.id,
                    TimelineEventType.TASK_RETRIED,
                    "worker",
                    {
                        "task": getattr(sender, "name", "unknown"),
                        "reason": str(reason)[:200] if reason else "",
                    },
                )
            return tid

        run_async(with_session(_write_retry, ticket_id))
    except Exception:
        pass  # Never let signal handler crash the task
celery_app.conf.update(
    task_always_eager=settings.celery.task_always_eager,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_default_retry_delay=60,
    task_default_exchange="crm",
    task_default_queue="crm.inbound",
    result_expires=3600,          # PROD-09: expire task results after 1h to prevent Redis bloat
    task_queues=[
        Queue(q, crm_exchange, routing_key=q)
        for q in [
            "crm.inbound",
            "crm.documents",
            "crm.validation",
            "crm.tickets",
            "crm.notifications",
            "crm.sla",
            "crm.dlq",
        ]
    ],
    task_routes={
        "app.workers.email_tasks.*": {"queue": "crm.inbound", "routing_key": "crm.inbound"},
        "app.workers.document_tasks.*": {"queue": "crm.documents", "routing_key": "crm.documents"},
        "app.workers.validation_tasks.*": {
            "queue": "crm.validation",
            "routing_key": "crm.validation",
        },
        "app.workers.ticket_tasks.*": {"queue": "crm.tickets", "routing_key": "crm.tickets"},
        "app.workers.notification_tasks.*": {
            "queue": "crm.notifications",
            "routing_key": "crm.notifications",
        },
        "app.workers.sla_tasks.*": {"queue": "crm.sla", "routing_key": "crm.sla"},
    },
    beat_schedule={
        "check_sla_breaches": {
            "task": "app.workers.sla_tasks.check_sla_breaches",
            "schedule": 300.0,  # every 5 minutes
        },
        "aggregate_metrics": {
            "task": "app.workers.sla_tasks.aggregate_metrics",
            "schedule": 3600.0,  # every hour
        },
        "monitor_dlq": {
            "task": "app.workers.sla_tasks.monitor_dlq",
            "schedule": 900.0,  # every 15 minutes
        },
    },
)
