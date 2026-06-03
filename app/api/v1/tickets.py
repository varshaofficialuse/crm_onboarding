from uuid import UUID
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_async_session
from app.core.exceptions import NotFoundError
from app.models.ticket import Ticket, TicketPriority, TicketStatus
from app.repositories.ticket_repo import TicketRepository
from app.repositories.document_repo import DocumentRepository
from app.repositories.timeline_repo import TimelineRepository
from app.schemas.ticket import (
    TicketListResponse,
    TicketResponse,
    TicketStatusUpdateRequest,
    ReprocessRequest,
)
from app.schemas.document import DocumentResponse
from app.schemas.timeline import TimelineResponse
from app.services.ticket_service import TicketService

router = APIRouter(prefix="/tickets", tags=["tickets"])


@router.get("", response_model=TicketListResponse)
async def list_tickets(
    status: TicketStatus | None = None,
    priority: TicketPriority | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 20,
    session: AsyncSession = Depends(get_async_session),
):
    repo = TicketRepository(session)
    items = await (
        repo.search(search)
        if search
        else repo.list(
            {"status": status, "priority": priority}, page, page_size, Ticket.created_at.desc()
        )
    )
    total = await repo.count()
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/{id}", response_model=TicketResponse)
async def get_ticket(id: UUID, session: AsyncSession = Depends(get_async_session)):
    ticket = await TicketRepository(session).get_by_id(id)
    if ticket is None:
        raise NotFoundError("Ticket not found", {"ticket_id": str(id)})
    return ticket


@router.patch("/{id}/status", response_model=TicketResponse)
async def patch_status(
    id: UUID, payload: TicketStatusUpdateRequest, session: AsyncSession = Depends(get_async_session)
):
    t = await TicketService().update_status(id, payload.status, "admin", payload.note, session)
    await session.commit()
    return t


@router.get("/{id}/timeline", response_model=TimelineResponse)
async def timeline(id: UUID, session: AsyncSession = Depends(get_async_session)):
    return {"ticket_id": id, "events": await TimelineRepository(session).get_by_ticket_id(id)}


@router.get("/{id}/documents", response_model=list[DocumentResponse])
async def documents(id: UUID, session: AsyncSession = Depends(get_async_session)):
    return await DocumentRepository(session).get_by_ticket_id(id)


@router.get("/{id}/notifications", response_model=list)
async def notifications(id: UUID, session: AsyncSession = Depends(get_async_session)):
    """Return all notifications for a ticket (FR-52, admin visibility)."""
    from sqlalchemy import select
    from app.models.notification import Notification
    from app.schemas.notification import NotificationResponse
    results = list((await session.scalars(
        select(Notification).where(Notification.ticket_id == id)
        .order_by(Notification.created_at.desc())
    )).all())
    return [NotificationResponse.model_validate(n) for n in results]


@router.post("/{id}/reprocess")
async def reprocess(
    id: UUID,
    payload: ReprocessRequest | None = None,
    session: AsyncSession = Depends(get_async_session),
):
    await TicketService().reprocess(id, session)
    await session.commit()
    return {"status": "reprocessing", "ticket_id": id}
