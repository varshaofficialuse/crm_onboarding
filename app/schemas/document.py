from datetime import date, datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict
from app.models.document import DocumentType, ScanStatus


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    ticket_id: UUID
    file_name: str
    file_path: str
    file_hash: str
    file_size: int
    mime_type: str
    document_type: DocumentType
    scan_status: ScanStatus
    parsed_name: str | None = None
    parsed_dob: date | None = None
    parsed_address: str | None = None
    parsed_doc_number: str | None = None
    parsed_data: dict = {}
    is_duplicate: bool = False
    duplicate_of: UUID | None = None
    created_at: datetime
    updated_at: datetime
