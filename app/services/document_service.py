"""
DocumentService — handles document storage, hashing, deduplication, and virus scan simulation.

store_attachment_from_metadata() is the primary method used by the Celery pipeline.
It reads the file from disk (already saved during ingest) and creates the Document DB record.
"""
from sqlalchemy.ext.asyncio import AsyncSession
from app.adapters.storage.local import LocalStorageAdapter
from app.config import get_settings
from app.core.exceptions import ValidationFailedError
from app.core.security import compute_file_hash, validate_mime_type
from app.models.document import DocumentType, ScanStatus
from app.repositories.document_repo import DocumentRepository


class DocumentService:
    def __init__(self, storage=None):
        self.storage = storage or LocalStorageAdapter(get_settings().storage.local_path)

    def compute_hash(self, file_bytes: bytes) -> str:
        return compute_file_hash(file_bytes)

    async def check_duplicate(self, file_hash: str, session: AsyncSession):
        return await DocumentRepository(session).get_by_hash(file_hash)

    async def store_attachment_from_metadata(
        self, filename: str, content_type: str, size: int,
        file_hash: str, storage_path: str,
        ticket_id, session: AsyncSession
    ):
        """
        Create a Document DB record for a file that is already on disk.
        Called by the Celery _extract task — no file reading needed.
        """
        s = get_settings()
        if not validate_mime_type(content_type, s.storage.allowed_mimes):
            raise ValidationFailedError("Invalid MIME type", {"mime": content_type})

        dup = await self.check_duplicate(file_hash, session)
        dtype = (
            DocumentType.aadhaar
            if "aadhaar" in filename.lower()
            else DocumentType.pan
            if "pan" in filename.lower()
            else DocumentType.other
        )
        return await DocumentRepository(session).create(
            {
                "ticket_id": ticket_id,
                "file_name": filename,
                "file_path": storage_path,
                "file_hash": file_hash,
                "file_size": size,
                "mime_type": content_type,
                "document_type": dtype,
                "scan_status": ScanStatus.pending,
                "is_duplicate": bool(dup),
                "duplicate_of": getattr(dup, "id", None),
            }
        )

    async def simulate_virus_scan(self, document_id, session: AsyncSession):
        doc = await DocumentRepository(session).get_by_id(document_id)
        if doc is None:
            raise ValidationFailedError("Document not found", {"document_id": str(document_id)})
        doc.scan_status = (
            ScanStatus.quarantined if "virus" in doc.file_name.lower() else ScanStatus.safe
        )
        await session.flush()
        return doc.scan_status
