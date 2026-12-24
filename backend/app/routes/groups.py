from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Group, Holiday, Person, User
from ..schemas import GroupIn, GroupOut, HolidayIn, HolidayOut
from ..security import allowed_group_ids, require_admin, require_staff
from ..services import audit

router = APIRouter(tags=["groups"])


def _check_window(body: GroupIn) -> None:
    if body.late_until < body.on_time_until:
        raise HTTPException(422, "'Late until' must be after 'On time until'")


@router.get("/groups", response_model=list[GroupOut])
def list_groups(db: Session = Depends(get_db), user: User = Depends(require_staff)):
    counts = dict(db.execute(select(Person.group_id, func.count(Person.id)).where(Person.active.is_(True))
                             .group_by(Person.group_id)).all())
    q = select(Group).order_by(Group.name)
    scope = allowed_group_ids(user)
    if scope is not None:
        q = q.where(Group.id.in_(scope))
    return [GroupOut.model_validate(g).model_copy(update={"member_count": counts.get(g.id, 0)}) for g in db.scalars(q)]


@router.post("/groups", response_model=GroupOut, status_code=201)
def create_group(body: GroupIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    _check_window(body)
    g = Group(**body.model_dump())
    db.add(g)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A group with that name exists")
    audit.log(db, audit.actor_of(admin), "manual", "group_create", new=body.model_dump())
    db.commit()
    return GroupOut.model_validate(g)


@router.patch("/groups/{group_id}", response_model=GroupOut)
def update_group(group_id: int, body: GroupIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    _check_window(body)
    g = db.get(Group, group_id)
    if not g:
        raise HTTPException(404, "Group not found")
    old = GroupIn.model_validate(g, from_attributes=True).model_dump()
    for k, v in body.model_dump().items():
        setattr(g, k, v)
    try:
        audit.log(db, audit.actor_of(admin), "manual", "group_update", old=old, new=body.model_dump())
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A group with that name exists")
    return GroupOut.model_validate(g)


@router.delete("/groups/{group_id}", status_code=204)
def delete_group(group_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    g = db.get(Group, group_id)
    if not g:
        raise HTTPException(404, "Group not found")
    audit.log(db, audit.actor_of(admin), "manual", "group_delete", old={"name": g.name})
    db.delete(g)  # members keep their records; their group becomes empty
    db.commit()


@router.get("/holidays", response_model=list[HolidayOut])
def list_holidays(db: Session = Depends(get_db), _=Depends(require_staff)):
    return list(db.scalars(select(Holiday).order_by(Holiday.day)))


@router.post("/holidays", response_model=HolidayOut, status_code=201)
def add_holiday(body: HolidayIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    h = Holiday(**body.model_dump())
    db.add(h)
    try:
        audit.log(db, audit.actor_of(admin), "manual", "holiday_add", day=body.day, new={"name": body.name})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "That day is already a holiday")
    return h


@router.delete("/holidays/{holiday_id}", status_code=204)
def delete_holiday(holiday_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    h = db.get(Holiday, holiday_id)
    if not h:
        raise HTTPException(404, "Holiday not found")
    audit.log(db, audit.actor_of(admin), "manual", "holiday_delete", day=h.day, old={"name": h.name})
    db.delete(h)
    db.commit()
