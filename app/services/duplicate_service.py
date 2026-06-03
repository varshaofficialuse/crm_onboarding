from dataclasses import dataclass, field
from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession
from app.repositories.ticket_repo import TicketRepository
from app.repositories.document_repo import DocumentRepository


@dataclass
class DuplicateCheckResult:
    is_duplicate: bool = False
    duplicate_fields: list[str] = field(default_factory=list)
    existing_ticket_id: UUID | None = None


class DuplicateService:
    async def check_all(
        self, email=None, phone=None, doc_number=None, doc_hash=None, session: AsyncSession | None = None
    ):
        if session is None:
            raise ValueError("session is required")
        fields: list[str] = []
        existing = None
        trepo = TicketRepository(session)
        drepo = DocumentRepository(session)
        if email and (t := await trepo.get_by_email(email)):
            fields.append("email")
            existing = t.id
        if phone and (t := await trepo.get_by_phone(phone)):
            fields.append("phone")
            existing = existing or t.id
        if doc_number and (d := await drepo.get_by_doc_number(doc_number)):
            fields.append("document_number")
            existing = existing or d.ticket_id
        if doc_hash and (d := await drepo.get_by_hash(doc_hash)):
            fields.append("document_hash")
            existing = existing or d.ticket_id
        return DuplicateCheckResult(bool(fields), fields, existing)
