from uuid import UUID
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.models.ticket import Ticket
from app.models.timeline import TimelineEventType
from app.repositories.document_repo import DocumentRepository
from app.repositories.ticket_repo import TicketRepository
from app.repositories.timeline_repo import TimelineRepository
from app.services.document_service import DocumentService
from app.services.parsing_service import ParsingService
from app.workers.celery_app import celery_app
from app.workers.utils import run_async, with_session


def _uuid(value: str) -> UUID:
    return UUID(str(value))


async def _extract(session, ticket_id: str) -> str:
    tid = _uuid(ticket_id)
    import uuid as _uuid_mod
    worker_id = f"worker-{_uuid_mod.uuid4()}"

    # Load ticket first to verify existence, then acquire lock
    result = await session.execute(
        select(Ticket).options(selectinload(Ticket.raw_email)).where(Ticket.id == tid)
    )
    ticket = result.scalar_one_or_none()
    if ticket is None or ticket.raw_email is None:
        raise ValueError(f"Ticket or raw email not found: {ticket_id}")

    repo = TicketRepository(session)
    acquired = await repo.lock_ticket(tid, worker_id)
    if not acquired:
        raise ValueError(f"Ticket {ticket_id} is already locked by another worker")

    try:
        # FIX-03 + FIX-05: Transition to processing and increment attempts
        from app.models.ticket import TicketStatus
        if ticket.status == TicketStatus.received:
            ticket.status = TicketStatus.processing
        ticket.processing_attempts = (ticket.processing_attempts or 0) + 1
        await session.flush()

        raw_payload = ticket.raw_email.raw_payload or {}
        for data in raw_payload.get("attachments", []):
            # data is now metadata-only: filename, content_type, size, file_hash, storage_path
            doc = await DocumentService().store_attachment_from_metadata(
                filename=data["filename"],
                content_type=data["content_type"],
                size=data["size"],
                file_hash=data["file_hash"],
                storage_path=data["storage_path"],
                ticket_id=ticket.id,
                session=session,
            )
            await TimelineRepository(session).create_event(
                ticket.id, TimelineEventType.DOCUMENT_UPLOADED, "worker", {"document_id": str(doc.id)}
            )
        return str(ticket.id)
    finally:
        await repo.unlock_ticket(tid)


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def extract_attachments(self, ticket_id: str) -> str:
    return run_async(with_session(_extract, ticket_id))


def store_files(ticket_id: str) -> str:
    _uuid(ticket_id)
    return ticket_id


async def _scan(session, ticket_id: str) -> str:
    tid = _uuid(ticket_id)
    docs = await DocumentRepository(session).get_by_ticket_id(tid)
    svc = DocumentService()
    for doc in docs:
        status = await svc.simulate_virus_scan(doc.id, session)
        if str(status).endswith("quarantined"):
            await TimelineRepository(session).create_event(
                tid, TimelineEventType.DOCUMENT_QUARANTINED, "worker", {"document_id": str(doc.id)}
            )
    return str(tid)


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def run_virus_scan(self, ticket_id: str) -> str:
    return run_async(with_session(_scan, ticket_id))


async def _parse(session, ticket_id: str) -> str:
    """
    FIX-16: Parse each document independently so a single OCR failure doesn't
    block other documents. Uses sequential processing here; can be upgraded to
    a Celery group fan-out when a real OCR engine is integrated.
    """
    tid = _uuid(ticket_id)
    docs = await DocumentRepository(session).get_by_ticket_id(tid)
    svc = ParsingService()
    parse_errors = []
    for doc in docs:
        try:
            await svc.parse_document(doc.id, session)
            await TimelineRepository(session).create_event(
                tid, TimelineEventType.DOCUMENT_PARSED, "worker", {"document_id": str(doc.id)}
            )
        except Exception as exc:
            # FIX-16: Individual doc failure is logged but does not abort other docs
            parse_errors.append({"document_id": str(doc.id), "error": str(exc)[:200]})
            await TimelineRepository(session).create_event(
                tid,
                TimelineEventType.TASK_FAILED,
                "worker",
                {"document_id": str(doc.id), "error": str(exc)[:200]},
            )
    if parse_errors and len(parse_errors) == len(docs):
        # All documents failed — propagate so the task can retry
        raise RuntimeError(f"All {len(docs)} document(s) failed to parse: {parse_errors}")
    return str(tid)


@celery_app.task(
    bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3}
)
def parse_documents(self, ticket_id: str) -> str:
    return run_async(with_session(_parse, ticket_id))


@celery_app.task(
    name="app.workers.document_tasks.parse_document",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def parse_document(self, doc_id: str) -> dict:
    async def _one(session, document_id: str):
        parsed = await ParsingService().parse_document(_uuid(document_id), session)
        return parsed.__dict__

    return run_async(with_session(_one, doc_id))
