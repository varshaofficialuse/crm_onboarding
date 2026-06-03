from pathlib import Path
from uuid import UUID
from app.adapters.storage.base import StorageAdapter
from app.core.security import sanitize_filename


class LocalStorageAdapter(StorageAdapter):
    def __init__(self, base_path: str):
        self.base_path = Path(base_path)

    async def save(self, file_bytes: bytes, filename: str, ticket_id: UUID) -> str:
        name = sanitize_filename(filename)
        rel = Path(str(ticket_id)) / name
        path = self.base_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(file_bytes)
        return str(rel)

    async def get(self, path: str) -> bytes:
        return (self.base_path / path).read_bytes()

    async def delete(self, path: str) -> None:
        (self.base_path / path).unlink(missing_ok=True)
