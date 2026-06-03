"""
EmailService — ingests multipart email payloads.

Attachments are now passed as (filename, content_type, raw_bytes) tuples.
Files are saved to disk by DocumentService during ingest so that the Celery
pipeline can reference them by storage_path without needing base64 in raw_payload.
"""
import re
from dataclasses import dataclass
from uuid import UUID
from datetime import datetime, timedelta, UTC
from sqlalchemy import select as _sa_select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import get_settings
from app.core.exceptions import ValidationError
from app.core.idempotency import IdempotencyGuard
from app.core.redis import RedisIdempotencyStore
from app.core.security import compute_file_hash, validate_mime_type
from app.models.ticket import Ticket as _TicketModel, TicketStatus
from app.models.timeline import TimelineEventType
from app.repositories.raw_email_repo import RawEmailRepository
from app.repositories.ticket_repo import TicketRepository
from app.repositories.timeline_repo import TimelineRepository
from app.schemas.email_inbound import EmailInboundRequest
from app.services.duplicate_service import DuplicateService
from app.utils.hashing import sha256_hex


@dataclass
class EmailIngestResult:
    status: str
    raw_email_id: UUID | None
    ticket_id: UUID | None
    idempotency_key: str
    is_duplicate: bool = False


class EmailService:
    """Ingests inbound emails, enforces idempotency, creates the received ticket."""

    def compute_idempotency_key(self, payload: EmailInboundRequest) -> str:
        """
        SHA-256(sender | subject | body | file_hashes).
        File bytes are hashed directly — no base64 involved.
        """
        file_hashes = "".join(
            compute_file_hash(raw_bytes)
            for _, _, raw_bytes in payload.attachments
        )
        return sha256_hex(
            f"{payload.sender_email}|{payload.subject}|{payload.body_text}|{file_hashes}"
        )

    def validate_attachments(self, payload: EmailInboundRequest) -> None:
        """Validate MIME type and file size for each uploaded file."""
        settings = get_settings()
        allowed = set(settings.storage.allowed_mimes)
        max_bytes = settings.storage.max_attachment_size_mb * 1024 * 1024

        for filename, content_type, raw_bytes in payload.attachments:
            if not validate_mime_type(content_type, list(allowed)):
                raise ValidationError(
                    "Unsupported attachment MIME type",
                    {"filename": filename, "content_type": content_type},
                )
            if len(raw_bytes) > max_bytes:
                raise ValidationError(
                    "Attachment exceeds maximum size",
                    {"filename": filename, "size": len(raw_bytes)},
                )

    def extract_body_fields(self, text: str | None) -> dict:
        """
        Extract structured user fields from unstructured email body text.
        Handles: Name:, Phone:, Address:, DOB: DD/MM/YYYY
        """
        text = text or ""

        def m(pattern: str) -> str | None:
            result = re.search(pattern, text, re.I)
            return result.group(1).strip() if result else None

        dob_str = m(r"(?:DOB|Date of Birth|dob)[:\s]+(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})")
        dob = None
        if dob_str:
            from datetime import datetime as _dt
            for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y"):
                try:
                    dob = _dt.strptime(dob_str, fmt).date()
                    break
                except ValueError:
                    pass

        from app.utils.date_utils import compute_age
        age = compute_age(dob) if dob else None

        return {
            "user_name": m(r"Name[:\s]+([^\n]+)"),
            "user_phone": m(r"Phone[:\s]+([+\d\s-]{8,})"),
            "user_address": m(r"Address[:\s]+([^\n]+)"),
            "user_dob": dob,
            "user_age": age,
        }

    async def ingest(
        self, payload: EmailInboundRequest, session: AsyncSession, redis=None
    ) -> EmailIngestResult:
        # 1. Validate attachments (MIME, size) before anything hits the DB
        self.validate_attachments(payload)

        # 2. Idempotency check
        key = self.compute_idempotency_key(payload)
        store = RedisIdempotencyStore(redis) if redis else None
        guard = IdempotencyGuard(store)
        idem_result = await guard.check_and_set(key, session)
        if idem_result.is_duplicate:
            return EmailIngestResult("duplicate", None, idem_result.existing_ticket_id, key, True)

        # 3. Save uploaded files to storage and build attachment metadata list
        attachment_metadata: list[dict] = []
        # We need a temporary ticket_id placeholder for storage path — use a temp UUID
        # Actual ticket_id is set after ticket creation; files are moved/referenced by path
        import uuid as _uuid_mod
        temp_ticket_id = _uuid_mod.uuid4()

        for filename, content_type, raw_bytes in payload.attachments:
            file_hash = compute_file_hash(raw_bytes)
            from app.adapters.storage.local import LocalStorageAdapter
            storage = LocalStorageAdapter(get_settings().storage.local_path)
            storage_path = await storage.save(raw_bytes, filename, temp_ticket_id)
            attachment_metadata.append({
                "filename": filename,
                "content_type": content_type,
                "size": len(raw_bytes),
                "file_hash": file_hash,
                "storage_path": storage_path,
            })

        # 4. Persist raw email (raw_payload stores metadata only — no base64)
        raw = await RawEmailRepository(session).create(
            {
                "idempotency_key": key,
                "sender_email": str(payload.sender_email),
                "sender_name": payload.sender_name,
                "subject": payload.subject,
                "body_text": payload.body_text,
                "body_html": payload.body_html,
                "raw_payload": {
                    "sender_email": str(payload.sender_email),
                    "sender_name": payload.sender_name,
                    "subject": payload.subject,
                    "body_text": payload.body_text,
                    "body_html": payload.body_html,
                    "message_id": payload.message_id,
                    "in_reply_to": payload.in_reply_to,
                    "references_header": payload.references_header,
                    # Metadata only — no base64 content
                    "attachments": attachment_metadata,
                },
                "message_id": payload.message_id,
                "in_reply_to": payload.in_reply_to,
                "references_header": payload.references_header,
            }
        )

        # 5. Email thread detection (FR-07)
        parent_ticket_id_from_thread = None
        if payload.in_reply_to:
            original_email = await RawEmailRepository(session).get_by_message_id(
                payload.in_reply_to
            )
            if original_email:
                parent_ticket_id_from_thread = await session.scalar(
                    _sa_select(_TicketModel.id).where(_TicketModel.raw_email_id == original_email.id)
                )

        # 6. Extract user fields from body text
        fields = self.extract_body_fields(payload.body_text)

        # 7. Duplicate user check (FR-42)
        dup_result = await DuplicateService().check_all(
            email=str(payload.sender_email),
            phone=fields.get("user_phone"),
            session=session,
        )

        # 8. Create ticket
        ticket = await TicketRepository(session).create(
            {
                "raw_email_id": raw.id,
                "status": TicketStatus.received,
                "user_email": str(payload.sender_email),
                "user_name": fields.get("user_name") or payload.sender_name,
                "user_phone": fields.get("user_phone"),
                "user_address": fields.get("user_address"),
                "user_dob": fields.get("user_dob"),
                "user_age": fields.get("user_age"),
                "sla_deadline": datetime.now(UTC) + timedelta(hours=get_settings().sla_hours),
                "is_duplicate": dup_result.is_duplicate,
                "parent_ticket_id": (
                    dup_result.existing_ticket_id
                    if dup_result.is_duplicate
                    else parent_ticket_id_from_thread
                ),
            }
        )

        # 9. Timeline events
        await TimelineRepository(session).create_event(
            ticket.id, TimelineEventType.EMAIL_RECEIVED, "system", {"raw_email_id": str(raw.id)}
        )
        await TimelineRepository(session).create_event(
            ticket.id, TimelineEventType.TICKET_CREATED, "system", {}
        )
        if dup_result.is_duplicate:
            await TimelineRepository(session).create_event(
                ticket.id,
                TimelineEventType.DUPLICATE_DETECTED,
                "system",
                {
                    "fields": dup_result.duplicate_fields,
                    "existing_ticket_id": str(dup_result.existing_ticket_id),
                },
            )

        # 10. Update Redis idempotency key with real ticket_id
        if store:
            try:
                await redis.set(f"idempotency:{key}", str(ticket.id), ex=store.ttl)
            except Exception:
                pass

        await session.flush()

        # 11. Dispatch Celery pipeline
        if not get_settings().celery.task_always_eager:
            from app.workers.email_tasks import process_email
            process_email.delay(str(ticket.id))

        return EmailIngestResult("accepted", raw.id, ticket.id, key, False)
