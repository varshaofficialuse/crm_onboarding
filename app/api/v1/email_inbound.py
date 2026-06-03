"""
POST /email/inbound — multipart/form-data email ingestion endpoint.

Accepts form fields for email metadata and optional file attachments via UploadFile.
Files are read into memory here and passed as raw bytes to EmailService.ingest().
All validation (MIME type, size) happens inside EmailService.

Swagger UI will automatically show a file upload widget because of the
List[UploadFile] = File(default=[]) signature.
"""
from typing import Annotated
from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_async_session
from app.core.redis import get_redis
from app.dependencies import get_email_service
from app.schemas.email_inbound import EmailInboundRequest, EmailInboundResponse
from app.services.email_service import EmailService

router = APIRouter(prefix="/email", tags=["email"])


@router.post(
    "/inbound",
    response_model=EmailInboundResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ingest inbound email with optional file attachments",
    description=(
        "Accepts multipart/form-data. "
        "Use the 'files' field to upload PDF/JPG/PNG attachments (max 10 MB each). "
        "Returns 202 on new submission, 200 on duplicate (idempotency)."
    ),
)
async def inbound_email(
    # --- Form fields ---
    sender_email: Annotated[str, Form(description="Sender email address")],
    sender_name: Annotated[str | None, Form(description="Sender display name")] = None,
    subject: Annotated[str | None, Form(description="Email subject")] = None,
    body_text: Annotated[str | None, Form(
        description="Plain-text body. Include Name:, Phone:, Address:, DOB: lines."
    )] = None,
    body_html: Annotated[str | None, Form(description="HTML body (optional)")] = None,
    message_id: Annotated[str | None, Form(description="Email Message-ID header")] = None,
    in_reply_to: Annotated[str | None, Form(
        description="For thread detection: Message-ID of original email"
    )] = None,
    references_header: Annotated[str | None, Form(description="Email References header")] = None,
    # --- File uploads ---
    files: Annotated[
        list[UploadFile],
        File(description="Attach PDF/JPG/PNG identity documents (aadhaar.pdf, pan.pdf, etc.)")
    ] = [],
    # --- Dependencies ---
    response: Response = None,
    session: AsyncSession = Depends(get_async_session),
    redis=Depends(get_redis),
    svc: EmailService = Depends(get_email_service),
):
    # Read all file bytes upfront (UploadFile streams must be consumed in the request context)
    attachment_tuples: list[tuple[str, str, bytes]] = []
    for upload in files:
        raw_bytes = await upload.read()
        attachment_tuples.append((
            upload.filename or "attachment",
            upload.content_type or "application/octet-stream",
            raw_bytes,
        ))

    payload = EmailInboundRequest(
        sender_email=sender_email,
        sender_name=sender_name,
        subject=subject,
        body_text=body_text,
        body_html=body_html,
        message_id=message_id,
        in_reply_to=in_reply_to,
        references_header=references_header,
        attachments=attachment_tuples,
    )

    result = await svc.ingest(payload, session, redis)
    await session.commit()

    if result.is_duplicate:
        response.status_code = status.HTTP_200_OK

    return EmailInboundResponse(
        status="duplicate" if result.is_duplicate else "accepted",
        ticket_id=result.ticket_id,
        idempotency_key=result.idempotency_key,
        message="Duplicate submission" if result.is_duplicate else "Email queued for processing",
    )
