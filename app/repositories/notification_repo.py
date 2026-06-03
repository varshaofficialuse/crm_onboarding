from uuid import UUID
from datetime import datetime, UTC
from sqlalchemy import select
from app.models.notification import Notification, NotificationStatus
from app.core.exceptions import NotFoundError
from app.repositories.base import BaseRepository


class NotificationRepository(BaseRepository[Notification]):
    model = Notification

    async def get_pending(self, limit: int = 100):
        return list(
            (
                await self.session.scalars(
                    select(Notification)
                    .where(Notification.status == NotificationStatus.queued)
                    .limit(limit)
                )
            ).all()
        )

    async def mark_sent(self, id: UUID):
        n = await self.get_by_id(id)
        if n is None:
            raise NotFoundError("Notification not found", {"notification_id": str(id)})
        n.status = NotificationStatus.sent
        n.sent_at = datetime.now(UTC)
        await self.session.flush()

    async def mark_failed(self, id: UUID, error: str):
        n = await self.get_by_id(id)
        if n is None:
            raise NotFoundError("Notification not found", {"notification_id": str(id)})
        n.status = NotificationStatus.failed
        n.last_error = error
        n.attempts += 1
        await self.session.flush()
