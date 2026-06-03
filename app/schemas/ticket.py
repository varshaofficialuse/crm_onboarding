from datetime import date, datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict
from app.models.ticket import TicketPriority, TicketStatus


class TicketResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    raw_email_id: UUID
    status: TicketStatus
    priority: TicketPriority
    user_name: str | None = None
    user_email: str | None = None
    user_phone: str | None = None
    user_address: str | None = None
    user_dob: date | None = None
    user_age: int | None = None
    assigned_agent_id: UUID | None = None
    sla_deadline: datetime | None = None
    sla_breached: bool = False
    parent_ticket_id: UUID | None = None
    is_duplicate: bool = False
    created_at: datetime
    updated_at: datetime


class TicketListResponse(BaseModel):
    items: list[TicketResponse]
    total: int
    page: int
    page_size: int


class TicketStatusUpdateRequest(BaseModel):
    status: TicketStatus
    note: str | None = None


class ReprocessRequest(BaseModel):
    reason: str | None = None
