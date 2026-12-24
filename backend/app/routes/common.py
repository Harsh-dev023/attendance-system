from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import Person, User
from ..security import allowed_group_ids

MAX_RANGE_DAYS = 366


def check_range(start: date, end: date) -> None:
    if end < start:
        raise HTTPException(400, "The end date is before the start date")
    if end - start > timedelta(days=MAX_RANGE_DAYS):
        raise HTTPException(400, "Pick a range of up to one year")


def person_in_scope(db: Session, user: User, person_id: int) -> Person:
    p = db.get(Person, person_id)
    if not p:
        raise HTTPException(404, "Person not found")
    scope = allowed_group_ids(user)
    if scope is not None and p.group_id not in scope:
        raise HTTPException(403, "This person is not in your groups")
    return p


def check_group_scope(user: User, group_id: int | None) -> None:
    scope = allowed_group_ids(user)
    if scope is not None and group_id is not None and group_id not in scope:
        raise HTTPException(403, "This group is not one of yours")
