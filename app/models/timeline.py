import enum
from datetime import datetime
from uuid import UUID, uuid4
from sqlalchemy import DateTime, Enum, ForeignKey, Index, String, text
from sqlalchemy import JSON, Uuid
from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB

from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base

JSONB = PG_JSONB().with_variant(JSON(), "sqlite")
PG_UUID = Uuid


class TimelineEventType(str, enum.Enum):
    EMAIL_RECEIVED = "EMAIL_RECEIVED"
    TICKET_CREATED = "TICKET_CREATED"
    TICKET_UPDATED = "TICKET_UPDATED"
    DOCUMENT_UPLOADED = "DOCUMENT_UPLOADED"
    DOCUMENT_PARSED = "DOCUMENT_PARSED"
    DOCUMENT_QUARANTINED = "DOCUMENT_QUARANTINED"
    VALIDATION_STARTED = "VALIDATION_STARTED"
    VALIDATION_COMPLETED = "VALIDATION_COMPLETED"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    DUPLICATE_DETECTED = "DUPLICATE_DETECTED"
    STATUS_UPDATED = "STATUS_UPDATED"
    PRIORITY_UPDATED = "PRIORITY_UPDATED"
    TICKET_ASSIGNED = "TICKET_ASSIGNED"
    NOTIFICATION_QUEUED = "NOTIFICATION_QUEUED"
    NOTIFICATION_SENT = "NOTIFICATION_SENT"
    NOTIFICATION_FAILED = "NOTIFICATION_FAILED"
    REPROCESS_TRIGGERED = "REPROCESS_TRIGGERED"
    SLA_BREACHED = "SLA_BREACHED"
    TASK_FAILED = "TASK_FAILED"
    TASK_RETRIED = "TASK_RETRIED"
    LOCK_ACQUIRED = "LOCK_ACQUIRED"
    LOCK_RELEASED = "LOCK_RELEASED"


class TicketTimeline(Base):
    __tablename__ = "ticket_timeline"
    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    ticket_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE")
    )
    event_type: Mapped[TimelineEventType] = mapped_column(
        Enum(TimelineEventType, name="timeline_event_type")
    )
    actor: Mapped[str | None] = mapped_column(String(255))
    event_metadata: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP")
    )
    ticket = relationship("Ticket", back_populates="timeline")
    __table_args__ = (
        Index("idx_timeline_ticket", "ticket_id", occurred_at.desc()),
        Index("idx_timeline_event_type", "event_type"),
    )
