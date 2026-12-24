import hashlib

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from ..models import FaceEmbedding, Person


def list_persons(db: Session, search: str | None = None, group_ids: set[int] | None = None,
                 group_id: int | None = None, include_inactive: bool = True):
    counts = (
        select(FaceEmbedding.person_id, func.count(FaceEmbedding.id).label("n"))
        .group_by(FaceEmbedding.person_id)
        .subquery()
    )
    q = (
        select(Person, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.person_id == Person.id)
        .options(joinedload(Person.group))
    )
    if search:
        like = f"%{search.lower()}%"
        q = q.where(func.lower(Person.name).like(like) | func.lower(Person.employee_code).like(like))
    if group_ids is not None:
        q = q.where(Person.group_id.in_(group_ids))
    if group_id is not None:
        q = q.where(Person.group_id == group_id)
    if not include_inactive:
        q = q.where(Person.active.is_(True))
    return db.execute(q.order_by(Person.name)).all()


def get(db: Session, person_id: int) -> Person | None:
    return db.get(Person, person_id)


def get_by_code(db: Session, code: str) -> Person | None:
    return db.scalar(select(Person).where(Person.employee_code == code))


def face_count(db: Session, person_id: int) -> int:
    return db.scalar(select(func.count(FaceEmbedding.id)).where(FaceEmbedding.person_id == person_id)) or 0


def gallery(db: Session) -> tuple[str, list[tuple[Person, FaceEmbedding]]]:
    rows = db.execute(
        select(Person, FaceEmbedding)
        .join(FaceEmbedding, FaceEmbedding.person_id == Person.id)
        .where(Person.active.is_(True))
        .order_by(FaceEmbedding.id)
    ).all()
    # Changes whenever a face is added/removed or a person is (de)activated or renamed.
    digest = hashlib.sha1(",".join(f"{f.id}:{p.id}:{p.name}" for p, f in rows).encode()).hexdigest()[:16]
    return digest, [(p, f) for p, f in rows]
