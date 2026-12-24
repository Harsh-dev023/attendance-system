from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AuditLog, Group, Person, User
from ..schemas import AuditOut
from ..security import allowed_group_ids, require_admin, require_staff
from ..services import exports, reports
from .common import check_group_scope, check_range, person_in_scope

router = APIRouter(tags=["reports"])


@router.get("/reports/summary")
def summary(start: date, end: date, group_id: int | None = None, db: Session = Depends(get_db),
            user: User = Depends(require_staff)):
    check_range(start, end)
    check_group_scope(user, group_id)
    return reports.summary(reports.grid(db, start, end, allowed_group_ids(user), group_id))


@router.get("/reports/absentees")
def absentees(start: date, end: date, below: float = Query(0.75, gt=0, le=1), group_id: int | None = None,
              db: Session = Depends(get_db), user: User = Depends(require_staff)):
    check_range(start, end)
    check_group_scope(user, group_id)
    return reports.absentees(reports.grid(db, start, end, allowed_group_ids(user), group_id), below)


@router.get("/reports/person/{person_id}")
def person(person_id: int, start: date, end: date, db: Session = Depends(get_db),
           user: User = Depends(require_staff)):
    check_range(start, end)
    p = person_in_scope(db, user, person_id)
    return {"person": {"id": p.id, "name": p.name, "employee_code": p.employee_code,
                       "group": p.group.name if p.group else None},
            **reports.person_history(reports.grid(db, start, end, person_id=p.id))}


@router.get("/reports/export")
def export(start: date, end: date, format: str = Query("csv", pattern="^(csv|xlsx)$"), group_id: int | None = None,
           db: Session = Depends(get_db), user: User = Depends(require_staff)):
    check_range(start, end)
    check_group_scope(user, group_id)
    cells = reports.grid(db, start, end, allowed_group_ids(user), group_id)
    name = f"attendance_{start}_{end}"
    if format == "xlsx":
        return Response(exports.to_xlsx(cells),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})
    return Response(exports.to_csv(cells), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


@router.get("/reports/register.pdf")
def register(month: str = Query(..., pattern=r"^\d{4}-\d{2}$"), group_id: int | None = None,
             db: Session = Depends(get_db), user: User = Depends(require_staff)):
    import calendar

    check_group_scope(user, group_id)
    year, mon = (int(x) for x in month.split("-"))
    if not 1 <= mon <= 12:
        raise HTTPException(422, "Month must be 01-12")
    start, end = date(year, mon, 1), date(year, mon, calendar.monthrange(year, mon)[1])
    title = "All groups"
    if group_id is not None:
        g = db.get(Group, group_id)
        if not g:
            raise HTTPException(404, "Group not found")
        title = g.name
    cells = reports.grid(db, start, end, allowed_group_ids(user), group_id)
    return Response(exports.register_pdf(cells, year, mon, title), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="register_{month}.pdf"'})


@router.get("/audit", response_model=list[AuditOut])
def audit_log(person_id: int | None = None, source: str | None = None, action: str | None = None,
              start: date | None = None, end: date | None = None, limit: int = Query(200, ge=1, le=1000),
              db: Session = Depends(get_db), user: User = Depends(require_admin)):
    q = select(AuditLog).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).limit(limit)
    if person_id is not None:
        person_in_scope(db, user, person_id)
        q = q.where(AuditLog.person_id == person_id)
    if source:
        q = q.where(AuditLog.source == source)
    if action:
        q = q.where(AuditLog.action == action)
    if start:
        q = q.where(AuditLog.day >= start)
    if end:
        q = q.where(AuditLog.day <= end)
    rows = list(db.scalars(q))
    names = dict(db.execute(select(Person.id, Person.name).where(
        Person.id.in_({r.person_id for r in rows if r.person_id}))).all())
    return [AuditOut.model_validate(r).model_copy(update={"person_name": names.get(r.person_id)}) for r in rows]
