from dataclasses import dataclass, field

import numpy as np
from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import FaceEmbedding, Person, User
from . import audit, storage
from .face_engine import PhotoRejected
from .gallery import gallery_cache

ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "image/bmp", "application/octet-stream", ""}
# A new sample this similar to an existing one adds nothing.
NEAR_DUPLICATE = 0.97


@dataclass
class EnrolOutcome:
    added: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def require_consent(person: Person) -> None:
    if get_settings().require_consent and not person.consent_given:
        raise HTTPException(409, "Record consent for this person (or their guardian) before adding face photos")


async def read_limited(upload: UploadFile) -> bytes:
    limit = get_settings().max_photo_mb * 1024 * 1024
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise PhotoRejected(["too_large"])
    return data


async def add_photos(db: Session, person: Person, photos: list[UploadFile], engine, actor: User | None = None,
                     actor_name: str | None = None) -> EnrolOutcome:
    """Embeds each photo after quality checks and stores it. Never raises for a single bad photo."""
    require_consent(person)
    settings = get_settings()
    out = EnrolOutcome()
    existing = [np.asarray(f.vector, dtype=np.float32) for f in person.faces]
    gallery_cache.refresh(db)

    for photo in photos:
        name = photo.filename or "photo"
        try:
            if photo.content_type not in ALLOWED_TYPES:
                raise PhotoRejected(["not_an_image"])
            data = await read_limited(photo)
            vec, quality = engine.enrol_photo(data)
        except PhotoRejected as e:
            out.errors.append(f"{name}: {e}")
            continue

        if existing and max(float(v @ vec) for v in existing) >= NEAR_DUPLICATE:
            out.errors.append(f"{name}: almost identical to a photo already enrolled; use a different angle")
            continue
        other = gallery_cache.best(vec, exclude=person.id)
        if other and other.similarity >= settings.match_threshold:
            own = max((float(v @ vec) for v in existing), default=None)
            if own is None or other.similarity > own:
                out.warnings.append(
                    f"{name}: looks similar to {other.name} ({other.similarity:.2f}). Check this is the right person."
                )

        path, encrypted = (storage.save_photo(person.id, data) if settings.keep_photos else (None, False))
        db.add(FaceEmbedding(person_id=person.id, vector=vec.tolist(), quality=quality.score,
                             image_path=path, encrypted=encrypted))
        existing.append(vec)
        out.added += 1

    if out.added:
        audit.log(db, audit.actor_of(actor, actor_name), "manual" if actor else "auto", "faces_added", person.id,
                  new={"count": out.added})
    db.commit()
    return out


from .quality import MESSAGES  # noqa: E402

MESSAGES.setdefault("too_large", f"File too large (max {get_settings().max_photo_mb} MB)")
