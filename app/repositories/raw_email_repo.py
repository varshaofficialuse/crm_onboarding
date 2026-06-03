from sqlalchemy import select
from app.models.raw_email import RawEmail
from app.repositories.base import BaseRepository


class RawEmailRepository(BaseRepository[RawEmail]):
    model = RawEmail

    async def get_by_idempotency_key(self, key: str):
        return (
            await self.session.scalars(select(RawEmail).where(RawEmail.idempotency_key == key))
        ).first()

    async def get_by_message_id(self, message_id: str):
        return (
            await self.session.scalars(select(RawEmail).where(RawEmail.message_id == message_id))
        ).first()
