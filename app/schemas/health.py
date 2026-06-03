from datetime import datetime
from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    database: str
    redis: str
    celery: str
    timestamp: datetime


class MetricsResponse(BaseModel):
    emails_received_today: int = 0
    tickets_created_today: int = 0
    tickets_approved_today: int = 0
    tickets_rejected_today: int = 0
    validation_failures_today: int = 0
    duplicates_detected_today: int = 0
    avg_processing_ms: float | None = None
    sla_breaches_today: int = 0
    queue_depths: dict[str, int] = {}
