import re
import io
from datetime import datetime
import pdfplumber
from app.adapters.parser.base import DocumentParser, ParsedDocument


class PDFDocumentParser(DocumentParser):
    async def parse(self, file_bytes: bytes) -> ParsedDocument:
        text = ""
        try:
            with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
                text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        except Exception:
            text = file_bytes.decode("utf-8", "ignore")
        return extract_fields(text)


def extract_fields(text: str) -> ParsedDocument:
    name_match = re.search(r"Name[:\s]+([A-Za-z ]{3,})", text)
    dob_match = re.search(r"(?:DOB|Date of Birth)[:\s]+(\d{2}/\d{2}/\d{4})", text)
    dob = datetime.strptime(dob_match.group(1), "%d/%m/%Y").date() if dob_match else None
    aadhaar = re.search(r"\b\d{4}\s?\d{4}\s?\d{4}\b", text)
    pan = re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", text)
    addr = re.search(r"Address[:\s]+(.+)", text)
    name = name_match.group(1).strip() if name_match else None
    found = sum(bool(x) for x in [name, dob, aadhaar or pan, addr])
    return ParsedDocument(
        name=name,
        dob=dob,
        address=addr.group(1).strip() if addr else None,
        document_number=(aadhaar.group(0) if aadhaar else pan.group(0) if pan else None),
        confidence_score=found / 4,
        raw_text=text,
    )
