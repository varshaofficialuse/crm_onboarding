"""
Pydantic schemas for email inbound endpoint.

The public API now uses multipart/form-data (Form fields + UploadFile).
AttachmentSchema is kept for internal use — it describes the metadata stored
in raw_email.raw_payload after files have been saved to disk.
EmailInboundRequest is an internal dataclass built by the endpoint handler
from the parsed Form fields; it is passed to EmailService.ingest().
"""
from dataclasses import dataclass, field
from uuid import UUID
from pydantic import BaseModel


class AttachmentSchema(BaseModel):
    """
    Metadata-only schema stored in raw_payload and passed to the Celery pipeline.
    No longer carries base64 content — files are already on disk at storage_path.
    """
    filename: str
    content_type: str
    size: int
    file_hash: str
    storage_path: str


@dataclass
class EmailInboundRequest:
    """
    Internal dataclass built by the API endpoint from multipart form fields.
    Passed directly to EmailService.ingest().
    """
    sender_email: str
    sender_name: str | None = None
    subject: str | None = None
    body_text: str | None = None
    body_html: str | None = None
    message_id: str | None = None
    in_reply_to: str | None = None
    references_header: str | None = None
    # List of (filename, content_type, raw_bytes) tuples from UploadFile reads
    attachments: list[tuple[str, str, bytes]] = field(default_factory=list)


class EmailInboundResponse(BaseModel):
    status: str
    ticket_id: UUID | None = None
    idempotency_key: str
    message: str
