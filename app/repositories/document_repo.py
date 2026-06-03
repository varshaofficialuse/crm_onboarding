from uuid import UUID
from sqlalchemy import select
from app.models.document import Document
from app.repositories.base import BaseRepository


class DocumentRepository(BaseRepository[Document]):
    model = Document

    async def get_by_hash(self, hash: str):
        return (
            await self.session.scalars(select(Document).where(Document.file_hash == hash))
        ).first()

    async def get_by_ticket_id(self, ticket_id: UUID) -> list[Document]:
        return list(
            (
                await self.session.scalars(select(Document).where(Document.ticket_id == ticket_id))
            ).all()
        )

    async def get_by_doc_number(self, number: str):
        return (
            await self.session.scalars(select(Document).where(Document.parsed_doc_number == number))
        ).first()
