from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date


@dataclass
class ParsedDocument:
    name: str | None = None
    dob: date | None = None
    address: str | None = None
    document_number: str | None = None
    confidence_score: float = 0.0
    raw_text: str = ""


class DocumentParser(ABC):
    @abstractmethod
    async def parse(self, file_bytes: bytes) -> ParsedDocument: ...
