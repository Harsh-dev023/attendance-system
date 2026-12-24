from datetime import date

from sqlalchemy.orm import Session

from ..models import AuditLog, User


def actor_of(user: User | None, camera_name: str | None = None) -> str:
    if user is not None:
        return f"user:{user.username}"
    if camera_name:
        return f"camera:{camera_name}"
    return "system"


def log(db: Session, actor: str, source: str, action: str, person_id: int | None = None, day: date | None = None,
        old: dict | None = None, new: dict | None = None, reason: str | None = None) -> None:
    """Adds an audit row to the current transaction (the caller commits)."""
    db.add(AuditLog(actor=actor, source=source, action=action, person_id=person_id, day=day,
                    old=_plain(old), new=_plain(new), reason=reason))


def _plain(d: dict | None) -> dict | None:
    if d is None:
        return None
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in d.items()}
