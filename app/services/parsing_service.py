from sqlalchemy.ext.asyncio import AsyncSession
from app.adapters.parser.pdf_parser import PDFDocumentParser
from app.adapters.parser.image_parser import ImageDocumentParser
from app.adapters.storage.local import LocalStorageAdapter
from app.config import get_settings
from app.core.exceptions import NotFoundError
from app.repositories.document_repo import DocumentRepository


class ParsingService:
    async def parse_document(self, document_id, session: AsyncSession):
        repo = DocumentRepository(session)
        doc = await repo.get_by_id(document_id)
        if doc is None:
            raise NotFoundError("Document not found", {"document_id": str(document_id)})
        data = await LocalStorageAdapter(get_settings().storage.local_path).get(doc.file_path)
        parser = (
            PDFDocumentParser() if doc.mime_type == "application/pdf" else ImageDocumentParser()
        )
        parsed = await parser.parse(data)
        await repo.update(
            doc,
            {
                "parsed_name": parsed.name,
                "parsed_dob": parsed.dob,
                "parsed_address": parsed.address,
                "parsed_doc_number": parsed.document_number,
                "parsed_data": {
                    "confidence_score": parsed.confidence_score,
                    "raw_text": parsed.raw_text,
                },
            },
        )
        return parsed
