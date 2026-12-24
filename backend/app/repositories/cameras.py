from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import Camera


def list_cameras(db: Session) -> list[Camera]:
    return list(db.scalars(select(Camera).order_by(Camera.name)))


def get_by_name(db: Session, name: str) -> Camera | None:
    return db.scalar(select(Camera).where(Camera.name == name))


def get_or_create(db: Session, name: str, kind: str = "worker") -> Camera:
    """Auto-registers a camera the first time it reports. Safe when two requests race to create it."""
    cam = get_by_name(db, name)
    if cam is None:
        db.add(Camera(name=name, kind=kind))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # another request created it first
        cam = get_by_name(db, name)
    return cam
