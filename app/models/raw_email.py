from datetime import datetime
from uuid import UUID, uuid4
from sqlalchemy import DateTime, Index, String, Text, text
from sqlalchemy import JSON, Uuid
from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB

from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base

JSONB = PG_JSONB().with_variant(JSON(), "sqlite")
PG_UUID = Uuid


class RawEmail(Base):
    __tablename__ = "raw_emails"
    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    sender_email: Mapped[str] = mapped_column(String(255), nullable=False)
    sender_name: Mapped[str | None] = mapped_column(String(255))
    subject: Mapped[str | None] = mapped_column(Text)
    body_text: Mapped[str | None] = mapped_column(Text)
    body_html: Mapped[str | None] = mapped_column(Text)
    raw_payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP")
    )
    message_id: Mapped[str | None] = mapped_column(String(500))
    in_reply_to: Mapped[str | None] = mapped_column(String(500))
    references_header: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP")
    )
    ticket = relationship("Ticket", back_populates="raw_email", uselist=False)
    __table_args__ = (
        Index("idx_raw_emails_idempotency", "idempotency_key"),
        Index("idx_raw_emails_sender", "sender_email"),
        Index("idx_raw_emails_message_id", "message_id"),
        Index("idx_raw_emails_in_reply_to", "in_reply_to"),
    )
