from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.models.timeline import TimelineEventType


class TimelineEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    id: UUID
    ticket_id: UUID
    event_type: TimelineEventType
    actor: str | None = None
    metadata: dict = Field(default_factory=dict, validation_alias="event_metadata")
    occurred_at: datetime


class TimelineResponse(BaseModel):
    ticket_id: UUID
    events: list[TimelineEventResponse]
