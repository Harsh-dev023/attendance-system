from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from ..models import AttendanceRecord, Holiday, Person, RecognitionEvent


def record_for(db: Session, person_id: int, day: date) -> AttendanceRecord | None:
    return db.scalar(select(AttendanceRecord).where(AttendanceRecord.person_id == person_id, AttendanceRecord.day == day))


def records_between(db: Session, start: date, end: date, person_ids: set[int] | None = None) -> list[AttendanceRecord]:
    q = (
        select(AttendanceRecord)
        .options(joinedload(AttendanceRecord.camera), joinedload(AttendanceRecord.check_out_camera))
        .where(AttendanceRecord.day >= start, AttendanceRecord.day <= end)
    )
    if person_ids is not None:
        q = q.where(AttendanceRecord.person_id.in_(person_ids))
    return list(db.scalars(q))


def people(db: Session, group_ids: set[int] | None = None, group_id: int | None = None,
           person_id: int | None = None) -> list[Person]:
    q = select(Person).options(joinedload(Person.group)).where(Person.active.is_(True))
    if group_ids is not None:
        q = q.where(Person.group_id.in_(group_ids))
    if group_id is not None:
        q = q.where(Person.group_id == group_id)
    if person_id is not None:
        q = q.where(Person.id == person_id)
    return list(db.scalars(q.order_by(Person.name)))


def holidays_between(db: Session, start: date, end: date) -> set[date]:
    return set(db.scalars(select(Holiday.day).where(Holiday.day >= start, Holiday.day <= end)))


def recent_events(db: Session, limit: int = 50, group_ids: set[int] | None = None) -> list[RecognitionEvent]:
    q = (
        select(RecognitionEvent)
        .options(joinedload(RecognitionEvent.person), joinedload(RecognitionEvent.camera))
        .order_by(RecognitionEvent.timestamp.desc(), RecognitionEvent.id.desc())
        .limit(limit)
    )
    if group_ids is not None:
        q = q.join(Person, Person.id == RecognitionEvent.person_id).where(Person.group_id.in_(group_ids))
    return list(db.scalars(q))


def event_count(db: Session, day: date, result: str) -> int:
    start = datetime.combine(day, datetime.min.time())
    return db.scalar(
        select(func.count(RecognitionEvent.id)).where(
            RecognitionEvent.result == result,
            RecognitionEvent.timestamp >= start,
            RecognitionEvent.timestamp < start + timedelta(days=1),
        )
    ) or 0


def suspected_count(db: Session, day: date) -> int:
    start = datetime.combine(day, datetime.min.time())
    return db.scalar(
        select(func.count(RecognitionEvent.id)).where(
            RecognitionEvent.liveness == "suspected",
            RecognitionEvent.timestamp >= start,
            RecognitionEvent.timestamp < start + timedelta(days=1),
        )
    ) or 0
