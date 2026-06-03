from uuid import UUID
from app.models.timeline import TimelineEventType
from app.repositories.document_repo import DocumentRepository
from app.repositories.ticket_repo import TicketRepository
from app.repositories.timeline_repo import TimelineRepository
from app.services.assignment_service import AssignmentService
from app.services.priority_service import PriorityService
from app.workers.celery_app import celery_app
from app.workers.utils import run_async, with_session


def _uuid(value: str) -> UUID:
    return UUID(str(value))


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def create_or_update_ticket(self, ticket_id: str) -> str:
    _uuid(ticket_id)
    return ticket_id


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def write_timeline_event(self, ticket_id: str, event_type: str = "TICKET_UPDATED") -> str:
    async def _write(session, tid: str):  # pragma: no cover
        ticket_uuid = _uuid(tid)
        await TimelineRepository(session).create_event(ticket_uuid, event_type, "worker", {})
        return str(ticket_uuid)

    return run_async(with_session(_write, ticket_id))


async def _priority(session, ticket_id: str) -> str:
    tid = _uuid(ticket_id)
    ticket = await TicketRepository(session).get_by_id(tid)
    if ticket is None:
        raise ValueError(f"Ticket not found: {ticket_id}")
    docs = await DocumentRepository(session).get_by_ticket_id(tid)
    ticket.priority = PriorityService().compute_priority(ticket, docs)
    await TimelineRepository(session).create_event(
        ticket.id, TimelineEventType.PRIORITY_UPDATED, "worker", {"priority": ticket.priority.value}
    )
    return str(ticket.id)


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def detect_priority(self, ticket_id: str) -> str:
    return run_async(with_session(_priority, ticket_id))


async def _assign(session, ticket_id: str) -> str:
    tid = _uuid(ticket_id)
    ticket = await TicketRepository(session).get_by_id(tid)
    if ticket is None:
        raise ValueError(f"Ticket not found: {ticket_id}")
    agent = await AssignmentService().assign(ticket, session)
    if agent:
        await TimelineRepository(session).create_event(
            ticket.id, TimelineEventType.TICKET_ASSIGNED, "worker", {"agent_id": str(agent.id)}
        )
    return str(ticket.id)


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def assign_ticket(self, ticket_id: str) -> str:
    return run_async(with_session(_assign, ticket_id))
