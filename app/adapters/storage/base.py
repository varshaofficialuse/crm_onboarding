from abc import ABC, abstractmethod
from uuid import UUID


class StorageAdapter(ABC):
    @abstractmethod
    async def save(self, file_bytes: bytes, filename: str, ticket_id: UUID) -> str: ...
    @abstractmethod
    async def get(self, path: str) -> bytes: ...
    @abstractmethod
    async def delete(self, path: str) -> None: ...
