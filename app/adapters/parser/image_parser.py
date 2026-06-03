from app.adapters.parser.base import DocumentParser, ParsedDocument
from app.adapters.parser.pdf_parser import extract_fields


class ImageDocumentParser(DocumentParser):
    async def parse(self, file_bytes: bytes) -> ParsedDocument:
        # Placeholder OCR: no external OCR required; parse embedded byte text where present.
        text = file_bytes.decode("utf-8", "ignore")
        return extract_fields(text)
