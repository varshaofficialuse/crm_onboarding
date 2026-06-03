from datetime import date, datetime
from sqlalchemy import Date, DateTime, Float, Integer, text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class ProcessingMetric(Base):
    __tablename__ = "processing_metrics"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    metric_date: Mapped[date] = mapped_column(
        Date, server_default=text("CURRENT_DATE"), unique=True
    )
    emails_received: Mapped[int] = mapped_column(Integer, default=0)
    tickets_created: Mapped[int] = mapped_column(Integer, default=0)
    tickets_approved: Mapped[int] = mapped_column(Integer, default=0)
    tickets_rejected: Mapped[int] = mapped_column(Integer, default=0)
    validation_failures: Mapped[int] = mapped_column(Integer, default=0)
    duplicates_detected: Mapped[int] = mapped_column(Integer, default=0)
    avg_processing_ms: Mapped[float | None] = mapped_column(Float)
    sla_breaches: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP")
    )
