import enum
from datetime import date, datetime
from uuid import UUID, uuid4
from sqlalchemy import Boolean, Date, DateTime, Enum, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy import JSON, Uuid
from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB

from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base

JSONB = PG_JSONB().with_variant(JSON(), "sqlite")
PG_UUID = Uuid


class TicketStatus(str, enum.Enum):
    received = "received"
    processing = "processing"
    awaiting_validation = "awaiting_validation"
    approved = "approved"
    rejected = "rejected"
    failed = "failed"
    requires_manual_review = "requires_manual_review"


class TicketPriority(str, enum.Enum):
    low = "low"
    medium = "medium"
    high = "high"
    urgent = "urgent"


class Ticket(Base):
    __tablename__ = "tickets"
    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    raw_email_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("raw_emails.id"), nullable=False
    )
    status: Mapped[TicketStatus] = mapped_column(
        Enum(TicketStatus, name="ticket_status"), default=TicketStatus.received
    )
    priority: Mapped[TicketPriority] = mapped_column(
        Enum(TicketPriority, name="ticket_priority"), default=TicketPriority.medium
    )
    user_name: Mapped[str | None] = mapped_column(String(255))
    user_email: Mapped[str | None] = mapped_column(String(255))
    user_phone: Mapped[str | None] = mapped_column(String(50))
    user_address: Mapped[str | None] = mapped_column(Text)
    user_dob: Mapped[date | None] = mapped_column(Date)
    user_age: Mapped[int | None] = mapped_column(Integer)
    assigned_agent_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agents.id")
    )
    sla_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sla_breached: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    parent_ticket_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("tickets.id")
    )
    is_duplicate: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    locked_by: Mapped[str | None] = mapped_column(String(255))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(Text)
    extra_metadata: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("CURRENT_TIMESTAMP"),
        onupdate=datetime.utcnow,
    )
    raw_email = relationship("RawEmail", back_populates="ticket")
    documents = relationship("Document", back_populates="ticket")
    timeline = relationship("TicketTimeline", back_populates="ticket")
    notifications = relationship("Notification", back_populates="ticket")
    assigned_agent = relationship("Agent")
    __table_args__ = (
        Index("idx_tickets_status", "status"),
        Index("idx_tickets_user_email", "user_email"),
        Index("idx_tickets_user_phone", "user_phone"),
        Index("idx_tickets_created_at", created_at.desc()),
        Index("idx_tickets_sla", "sla_deadline"),
        Index("idx_tickets_parent", "parent_ticket_id"),
    )
