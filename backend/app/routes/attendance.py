from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import User
from ..repositories import attendance as repo
from ..repositories import cameras as cam_repo
from ..schemas import AttendanceOut, ClearIn, EventOut, ManualIn, Summary
from ..security import allowed_group_ids, require_editor, require_staff
from ..services import attendance as svc
from ..services.reports import grid
from ..utils.time import now_local, to_local
from .common import check_group_scope, check_range, person_in_scope

router = APIRouter(prefix="/attendance", tags=["attendance"])


@router.get("/day", response_model=list[AttendanceOut])
def day(day: date | None = None, group_id: int | None = None, db: Session = Depends(get_db),
        user: User = Depends(require_staff)):
    check_group_scope(user, group_id)
    return [c.row() for c in grid(db, day or now_local().date(), day or now_local().date(),
                                  allowed_group_ids(user), group_id)]


@router.get("/records", response_model=list[AttendanceOut])
def records(start: date = Query(...), end: date = Query(...), group_id: int | None = None,
            person_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(require_staff)):
    check_range(start, end)
    check_group_scope(user, group_id)
    if person_id is not None:
        person_in_scope(db, user, person_id)
    return [c.row() for c in grid(db, start, end, allowed_group_ids(user), group_id, person_id)]


@router.get("/summary", response_model=Summary)
def summary(day: date | None = None, group_id: int | None = None, db: Session = Depends(get_db),
            user: User = Depends(require_staff)):
    check_group_scope(user, group_id)
    d = day or now_local().date()
    cells = grid(db, d, d, allowed_group_ids(user), group_id)
    hours: dict[int, int] = {}
    for c in cells:
        if c.record and c.record.check_in:
            hours[c.record.check_in.hour] = hours.get(c.record.check_in.hour, 0) + 1
    cams = cam_repo.list_cameras(db)
    cutoff = now_local() - timedelta(seconds=get_settings().camera_offline_after_s)
    st = [c.status for c in cells]
    return Summary(
        day=d, total_people=len(cells),
        expected=sum(s in ("present", "late", "absent", "pending") for s in st),
        present=sum(s in ("present", "late") for s in st), late=st.count("late"), absent=st.count("absent"),
        excused=st.count("excused"), pending=st.count("pending"),
        unknown_faces=repo.event_count(db, d, "unknown"), liveness_flags=repo.suspected_count(db, d),
        arrivals_by_hour=dict(sorted(hours.items())),
        cameras_online=sum(1 for c in cams if c.last_seen and c.last_seen >= cutoff), cameras_total=len(cams),
    )


@router.get("/events", response_model=list[EventOut])
def events(limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db), user: User = Depends(require_staff)):
    return [
        EventOut(id=e.id, timestamp=e.timestamp, person_id=e.person_id, name=e.person.name if e.person else None,
                 camera=e.camera.name if e.camera else None, similarity=e.similarity, result=e.result,
                 liveness=e.liveness)
        for e in repo.recent_events(db, limit, allowed_group_ids(user))
    ]


def _local(dt: datetime | None, day: date) -> datetime | None:
    if dt is None:
        return None
    dt = to_local(dt)
    if dt.date() != day:
        raise HTTPException(422, "Check-in and check-out must be on the chosen day")
    return dt


@router.put("/manual", response_model=AttendanceOut)
def manual(body: ManualIn, db: Session = Depends(get_db), user: User = Depends(require_editor)):
    """Mark or correct a day by hand. Cameras never overwrite a manual record."""
    p = person_in_scope(db, user, body.person_id)
    if body.day > now_local().date():
        raise HTTPException(422, "Can't mark attendance for a future day")
    ci, co = _local(body.check_in, body.day), _local(body.check_out, body.day)
    if body.status in ("present", "late") and ci is None:
        raise HTTPException(422, "Give a check-in time for present or late")
    if ci and co and co < ci:
        raise HTTPException(422, "Check-out is before check-in")
    if body.status in ("absent", "excused"):
        ci = co = None
    svc.set_manual(db, user, p, body.day, body.status, ci, co, body.reason)
    return grid(db, body.day, body.day, person_id=p.id)[0].row()


@router.post("/clear", status_code=204)
def clear(body: ClearIn, db: Session = Depends(get_db), user: User = Depends(require_editor)):
    """Remove a day's record (automatic or manual): the day goes back to absent/pending."""
    p = person_in_scope(db, user, body.person_id)
    svc.clear_record(db, user, p, body.day, body.reason)
