from uuid import UUID
from sqlalchemy import select
from app.models.timeline import TicketTimeline
from app.repositories.base import BaseRepository


class TimelineRepository(BaseRepository[TicketTimeline]):
    model = TicketTimeline

    async def get_by_ticket_id(self, ticket_id: UUID) -> list[TicketTimeline]:
        return list(
            (
                await self.session.scalars(
                    select(TicketTimeline)
                    .where(TicketTimeline.ticket_id == ticket_id)
                    .order_by(TicketTimeline.occurred_at.desc())
                )
            ).all()
        )

    async def create_event(self, ticket_id, event_type, actor="system", metadata=None):
        return await self.create(
            {
                "ticket_id": ticket_id,
                "event_type": event_type,
                "actor": actor,
                "event_metadata": metadata or {},
            }
        )

    async def bulk_create(self, events: list[dict]) -> None:
        self.session.add_all([TicketTimeline(**e) for e in events])
        await self.session.flush()
