from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict
from app.models.notification import NotificationChannel, NotificationStatus


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    ticket_id: UUID
    channel: NotificationChannel
    recipient: str
    subject: str | None = None
    body: str | None = None
    status: NotificationStatus
    attempts: int
    last_error: str | None = None
    sent_at: datetime | None = None
    created_at: datetime
