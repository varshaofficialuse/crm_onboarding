import hashlib
import re
from pathlib import Path


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_file_hash(file_bytes: bytes) -> str:
    return compute_sha256(file_bytes)


def sanitize_filename(filename: str) -> str:
    name = Path(filename).name
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)[:200]


def validate_mime_type(mime: str, allowed: list[str]) -> bool:
    return mime in allowed
