"""Attendance statuses across people and days, for the day view, reports and exports."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from ..models import AttendanceRecord, Person
from ..repositories import attendance as repo
from ..utils.time import now_local
from .schedule import attended, counts_toward_rate, day_status


@dataclass
class Cell:
    person: Person
    day: date
    status: str
    record: AttendanceRecord | None

    @property
    def hours(self) -> float | None:
        r = self.record
        if r and r.check_in and r.check_out and r.check_out > r.check_in:
            return round((r.check_out - r.check_in).total_seconds() / 3600, 2)
        return None

    @property
    def missing_check_out(self) -> bool:
        r = self.record
        return bool(r and r.check_in and not r.check_out and self.day < now_local().date())

    def row(self) -> dict:
        r = self.record
        return {
            "person_id": self.person.id, "name": self.person.name, "employee_code": self.person.employee_code,
            "department": self.person.department, "group": self.person.group.name if self.person.group else None,
            "person_type": self.person.person_type, "day": self.day, "status": self.status,
            "check_in": r.check_in if r else None, "check_out": r.check_out if r else None,
            "hours": self.hours, "missing_check_out": self.missing_check_out,
            "camera": r.camera.name if r and r.camera else None,
            "check_out_camera": r.check_out_camera.name if r and r.check_out_camera else None,
            "confidence": r.confidence if r else None, "source": r.source if r else None,
            "note": r.note if r else None,
        }


def days(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def grid(db: Session, start: date, end: date, group_ids: set[int] | None = None, group_id: int | None = None,
         person_id: int | None = None) -> list[Cell]:
    people = repo.people(db, group_ids, group_id, person_id)
    records = {(r.person_id, r.day): r for r in repo.records_between(db, start, end, {p.id for p in people})}
    holidays = repo.holidays_between(db, start, end)
    now = now_local()
    cells = []
    for d in days(start, end):
        for p in people:
            rec = records.get((p.id, d))
            if rec is None and p.created_at and d < p.created_at.date():
                continue  # not enrolled yet that day: neither absent nor expected
            cells.append(Cell(p, d, day_status(p, d, rec, holidays, now), rec))
    return cells


def _rate(cells: list[Cell]) -> dict:
    expected = [c for c in cells if counts_toward_rate(c.status)]
    present = sum(attended(c.status) for c in expected)
    return {
        "expected": len(expected), "present": present,
        "late": sum(c.status == "late" for c in cells),
        "absent": sum(c.status == "absent" for c in cells),
        "excused": sum(c.status == "excused" for c in cells),
        "rate": round(present / len(expected), 4) if expected else None,
    }


def summary(cells: list[Cell]) -> dict:
    by_day: dict[date, list[Cell]] = defaultdict(list)
    by_group: dict[str, list[Cell]] = defaultdict(list)
    for c in cells:
        by_day[c.day].append(c)
        by_group[c.person.group.name if c.person.group else "No group"].append(c)
    return {
        "overall": _rate(cells),
        "by_day": [{"day": d, **_rate(cs)} for d, cs in sorted(by_day.items())],
        "by_group": [{"group": g, **_rate(cs)} for g, cs in sorted(by_group.items())],
    }


def absentees(cells: list[Cell], below: float) -> list[dict]:
    per: dict[int, list[Cell]] = defaultdict(list)
    for c in cells:
        per[c.person.id].append(c)
    out = []
    for cs in per.values():
        r = _rate(cs)
        if r["rate"] is not None and r["rate"] < below:
            p = cs[0].person
            out.append({"person_id": p.id, "name": p.name, "employee_code": p.employee_code,
                        "group": p.group.name if p.group else None, **r})
    return sorted(out, key=lambda x: x["rate"])


def person_history(cells: list[Cell]) -> dict:
    hours = [c.hours for c in cells if c.hours is not None]
    return {
        **_rate(cells),
        "total_hours": round(sum(hours), 2),
        "average_hours": round(sum(hours) / len(hours), 2) if hours else None,
        "days": [c.row() for c in cells],
    }


def fmt(dt: datetime | None) -> str:
    return dt.strftime("%H:%M") if dt else ""
