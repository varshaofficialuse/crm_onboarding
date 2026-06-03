"""
Celery Beat periodic tasks:
  - check_sla_breaches  — every 5 min: detect and flag overdue tickets
  - aggregate_metrics   — every hour: snapshot daily metrics into processing_metrics table
  - monitor_dlq         — every 15 min: count active tasks in all queues
"""
from datetime import date, datetime, UTC
from sqlalchemy import func, select
from app.models.ticket import Ticket, TicketStatus
from app.models.processing_metric import ProcessingMetric
from app.services.sla_service import SLAService
from app.workers.celery_app import celery_app
from app.workers.utils import run_async, with_session


async def _check(session) -> int:
    """Detect SLA breaches and mark them. Returns count of newly breached tickets."""
    service = SLAService()
    breached = await service.check_all_breaches(session)
    for ticket in breached:
        await service.mark_breach(ticket.id, session)
    return len(breached)


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def check_sla_breaches(self) -> int:
    return run_async(with_session(_check))


async def _aggregate(session) -> dict:
    """Upsert today's processing metrics snapshot into the processing_metrics table."""
    today = date.today()

    total = int(await session.scalar(select(func.count()).select_from(Ticket)) or 0)
    approved = int(
        await session.scalar(
            select(func.count()).select_from(Ticket).where(Ticket.status == TicketStatus.approved)
        ) or 0
    )
    rejected = int(
        await session.scalar(
            select(func.count()).select_from(Ticket).where(Ticket.status == TicketStatus.rejected)
        ) or 0
    )
    manual = int(
        await session.scalar(
            select(func.count()).select_from(Ticket).where(
                Ticket.status == TicketStatus.requires_manual_review
            )
        ) or 0
    )
    dups = int(
        await session.scalar(
            select(func.count()).select_from(Ticket).where(Ticket.is_duplicate.is_(True))
        ) or 0
    )
    sla = int(
        await session.scalar(
            select(func.count()).select_from(Ticket).where(Ticket.sla_breached.is_(True))
        ) or 0
    )

    # Upsert into processing_metrics (INSERT OR REPLACE for SQLite, ON CONFLICT for PG)
    existing = (
        await session.scalars(
            select(ProcessingMetric).where(ProcessingMetric.metric_date == today)
        )
    ).first()

    if existing:
        existing.emails_received = total
        existing.tickets_created = total
        existing.tickets_approved = approved
        existing.tickets_rejected = rejected
        existing.validation_failures = rejected + manual
        existing.duplicates_detected = dups
        existing.sla_breaches = sla
        existing.updated_at = datetime.now(UTC)
    else:
        session.add(ProcessingMetric(
            metric_date=today,
            emails_received=total,
            tickets_created=total,
            tickets_approved=approved,
            tickets_rejected=rejected,
            validation_failures=rejected + manual,
            duplicates_detected=dups,
            sla_breaches=sla,
        ))
    await session.flush()
    return {"date": str(today), "total": total}


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def aggregate_metrics(self) -> dict:
    """Periodic Beat task: snapshot daily metrics into processing_metrics table."""
    return run_async(with_session(_aggregate))


@celery_app.task
def monitor_dlq() -> int:
    """Check active queue depths via Celery inspector."""
    try:
        inspector = celery_app.control.inspect(timeout=2.0)
        active = inspector.active() or {}
        return sum(len(v) for v in active.values())
    except Exception:
        return -1
