import enum
from datetime import date, datetime
from uuid import UUID, uuid4
from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy import JSON, Uuid
from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB

from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base

JSONB = PG_JSONB().with_variant(JSON(), "sqlite")
PG_UUID = Uuid


class DocumentType(str, enum.Enum):
    aadhaar = "aadhaar"
    pan = "pan"
    passport = "passport"
    other = "other"


class ScanStatus(str, enum.Enum):
    pending = "pending"
    scanning = "scanning"
    safe = "safe"
    quarantined = "quarantined"


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    ticket_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE")
    )
    file_name: Mapped[str] = mapped_column(String(500))
    file_path: Mapped[str] = mapped_column(String(1000))
    file_hash: Mapped[str] = mapped_column(String(64), unique=True)
    file_size: Mapped[int] = mapped_column(BigInteger)
    mime_type: Mapped[str] = mapped_column(String(100))
    document_type: Mapped[DocumentType] = mapped_column(
        Enum(DocumentType, name="document_type"), default=DocumentType.other
    )
    scan_status: Mapped[ScanStatus] = mapped_column(
        Enum(ScanStatus, name="scan_status"), default=ScanStatus.pending
    )
    parsed_name: Mapped[str | None] = mapped_column(String(255))
    parsed_dob: Mapped[date | None] = mapped_column(Date)
    parsed_address: Mapped[str | None] = mapped_column(Text)
    parsed_doc_number: Mapped[str | None] = mapped_column(String(100))
    parsed_data: Mapped[dict] = mapped_column(JSONB, default=dict)
    is_duplicate: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    duplicate_of: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("documents.id")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), onupdate=datetime.utcnow
    )
    ticket = relationship("Ticket", back_populates="documents")
    __table_args__ = (
        Index("idx_documents_hash", "file_hash", unique=True),
        Index("idx_documents_ticket", "ticket_id"),
        Index("idx_documents_doc_number", "parsed_doc_number"),
        Index("idx_documents_scan_status", "scan_status"),
    )
