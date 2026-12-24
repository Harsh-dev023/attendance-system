"""Enrolment photo files, encrypted at rest when PHOTO_ENCRYPTION_KEY is set."""
from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from ..config import get_settings


def _fernet() -> Fernet | None:
    key = get_settings().photo_encryption_key
    return Fernet(key.encode()) if key else None


def person_dir(person_id: int) -> Path:
    return get_settings().media_dir / "persons" / str(person_id)


def save_photo(person_id: int, data: bytes) -> tuple[str, bool]:
    folder = person_dir(person_id)
    folder.mkdir(parents=True, exist_ok=True)
    f = _fernet()
    if f:
        path = folder / f"{uuid.uuid4().hex}.jpg.enc"
        path.write_bytes(f.encrypt(data))
        return str(path), True
    path = folder / f"{uuid.uuid4().hex}.jpg"
    path.write_bytes(data)
    return str(path), False


def read_photo(path: str, encrypted: bool) -> bytes:
    data = Path(path).read_bytes()
    if not encrypted:
        return data
    f = _fernet()
    if not f:
        raise RuntimeError("Photo is encrypted but PHOTO_ENCRYPTION_KEY is not set")
    try:
        return f.decrypt(data)
    except InvalidToken as e:
        raise RuntimeError("Photo can't be decrypted with the current PHOTO_ENCRYPTION_KEY") from e


def delete_photo(path: str | None) -> None:
    if path:
        Path(path).unlink(missing_ok=True)


def delete_person_files(person_id: int) -> None:
    shutil.rmtree(person_dir(person_id), ignore_errors=True)
