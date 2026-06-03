from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.raw_email import RawEmail
from app.models.ticket import Ticket, TicketStatus


class MetricsService:
    async def get_metrics(self, session: AsyncSession, redis=None) -> dict:
        total = int(await session.scalar(select(func.count()).select_from(Ticket)) or 0)
        emails = int(await session.scalar(select(func.count()).select_from(RawEmail)) or 0)
        approved = int(
            await session.scalar(
                select(func.count())
                .select_from(Ticket)
                .where(Ticket.status == TicketStatus.approved)
            )
            or 0
        )
        rejected = int(
            await session.scalar(
                select(func.count())
                .select_from(Ticket)
                .where(Ticket.status == TicketStatus.rejected)
            )
            or 0
        )
        manual_review = int(
            await session.scalar(
                select(func.count())
                .select_from(Ticket)
                .where(Ticket.status == TicketStatus.requires_manual_review)
            )
            or 0
        )
        sla = int(
            await session.scalar(
                select(func.count()).select_from(Ticket).where(Ticket.sla_breached.is_(True))
            )
            or 0
        )
        duplicates = int(
            await session.scalar(
                select(func.count()).select_from(Ticket).where(Ticket.is_duplicate.is_(True))
            )
            or 0
        )
        # Compute avg processing time as avg(updated_at - created_at) in milliseconds
        avg_ms: float | None = None
        try:
            avg_result = await session.scalar(
                select(
                    func.avg(
                        func.julianday(Ticket.updated_at) - func.julianday(Ticket.created_at)
                    )
                    * 86400000  # days → milliseconds
                ).select_from(Ticket)
            )
            avg_ms = float(avg_result) if avg_result is not None else None
        except Exception:
            avg_ms = None

        queue_depths = {
            "crm.inbound": 0,
            "crm.documents": 0,
            "crm.validation": 0,
            "crm.notifications": 0,
            "crm.dlq": 0,
        }
        if redis:
            for queue in queue_depths:
                try:
                    queue_depths[queue] = int(await redis.llen(queue))
                except Exception:
                    pass

        return {
            "emails_received_today": emails,   # from raw_emails table
            "tickets_created_today": total,    # from tickets table
            "tickets_approved_today": approved,
            "tickets_rejected_today": rejected,
            "validation_failures_today": rejected + manual_review,
            "duplicates_detected_today": duplicates,
            "avg_processing_ms": avg_ms,
            "sla_breaches_today": sla,
            "queue_depths": queue_depths,
        }
