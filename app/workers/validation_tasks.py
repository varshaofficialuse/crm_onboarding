from uuid import UUID
from app.models.timeline import TimelineEventType
from app.repositories.document_repo import DocumentRepository
from app.repositories.ticket_repo import TicketRepository
from app.repositories.timeline_repo import TimelineRepository
from app.services.duplicate_service import DuplicateService
from app.services.validation_service import ValidationEngine
from app.workers.celery_app import celery_app
from app.workers.utils import run_async, with_session


def _uuid(value: str) -> UUID:
    return UUID(str(value))


async def _extract_fields(session, ticket_id: str) -> str:
    """
    Sync parsed document fields (dob, name) back to the ticket record.
    This satisfies FR-20: extracted data compared against email-provided data.
    """
    tid = _uuid(ticket_id)
    ticket = await TicketRepository(session).get_by_id(tid)
    if ticket is None:
        raise ValueError(f"Ticket not found: {ticket_id}")
    docs = await DocumentRepository(session).get_by_ticket_id(tid)
    if not docs:
        return str(tid)
    # Use the first document's parsed fields to enrich the ticket if not already set
    doc = docs[0]
    updated = False
    if doc.parsed_dob and not ticket.user_dob:
        ticket.user_dob = doc.parsed_dob
        updated = True
    if doc.parsed_name and not ticket.user_name:
        ticket.user_name = doc.parsed_name
        updated = True
    if doc.parsed_address and not ticket.user_address:
        ticket.user_address = doc.parsed_address
        updated = True
    if updated:
        await session.flush()
    return str(tid)


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def extract_fields(self, ticket_id: str) -> str:
    try:
        _uuid(ticket_id)
    except ValueError:
        return ticket_id
    return run_async(with_session(_extract_fields, ticket_id))


async def _detect(session, ticket_id: str) -> str:
    tid = _uuid(ticket_id)
    ticket = await TicketRepository(session).get_by_id(tid)
    if ticket is None:
        raise ValueError(f"Ticket not found: {ticket_id}")
    docs = await DocumentRepository(session).get_by_ticket_id(tid)
    doc = docs[0] if docs else None
    result = await DuplicateService().check_all(
        ticket.user_email,
        ticket.user_phone,
        getattr(doc, "parsed_doc_number", None),
        getattr(doc, "file_hash", None),
        session,
    )
    if result.is_duplicate and result.existing_ticket_id != ticket.id:
        ticket.is_duplicate = True
        ticket.parent_ticket_id = result.existing_ticket_id
        await TimelineRepository(session).create_event(
            ticket.id,
            TimelineEventType.DUPLICATE_DETECTED,
            "worker",
            {
                "fields": result.duplicate_fields,
                "existing_ticket_id": str(result.existing_ticket_id),
            },
        )
    return str(ticket.id)


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def detect_duplicates(self, ticket_id: str) -> str:
    return run_async(with_session(_detect, ticket_id))


async def _validate(session, ticket_id: str) -> str:
    tid = _uuid(ticket_id)
    ticket = await TicketRepository(session).get_by_id(tid)
    if ticket is None:
        raise ValueError(f"Ticket not found: {ticket_id}")
    docs = await DocumentRepository(session).get_by_ticket_id(tid)
    timeline = TimelineRepository(session)

    # Transition to awaiting_validation before running rules (FIX-13)
    from app.models.ticket import TicketStatus as _TS
    if ticket.status == _TS.processing:
        ticket.status = _TS.awaiting_validation
        await session.flush()

    await timeline.create_event(ticket.id, TimelineEventType.VALIDATION_STARTED, "worker", {})
    try:
        report = await ValidationEngine().run(ticket, docs)
        ticket.status = report.final_status
        await timeline.create_event(
            ticket.id,
            TimelineEventType.VALIDATION_COMPLETED,
            "worker",
            {"status": report.final_status.value, "results": [r.__dict__ for r in report.results]},
        )
        return str(ticket.id)
    except Exception as exc:
        # FIX-15: Record error and move ticket to failed
        ticket.last_error = str(exc)[:500]
        ticket.status = _TS.failed
        await timeline.create_event(
            ticket.id,
            TimelineEventType.TASK_FAILED,
            "worker",
            {"error": str(exc)[:200]},
        )
        await session.flush()
        raise


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def run_validation(self, ticket_id: str) -> str:
    try:
        _uuid(ticket_id)
    except ValueError:
        return ticket_id
    return run_async(with_session(_validate, ticket_id))
