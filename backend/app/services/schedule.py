"""Attendance windows, school days and holidays: what status a day should get."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from ..config import get_settings
from ..models import AttendanceRecord, Person
from ..utils.time import now_local, parse_hhmm


@dataclass
class Window:
    on_time_until: str
    late_until: str
    weekdays: str


def window_for(person: Person) -> Window:
    s = get_settings()
    g = person.group
    if g is None:
        return Window(s.on_time_until, s.late_until, s.school_days)
    return Window(g.on_time_until, g.late_until, g.weekdays)


def status_for_check_in(ts: datetime, w: Window) -> str:
    t = ts.time()
    if t <= parse_hhmm(w.on_time_until):
        return "present"
    if t <= parse_hhmm(w.late_until):
        return "late"
    return "absent"  # arrived after the late window closed: recorded, but counts as absent


def scheduled(person: Person, day: date, holidays: set[date]) -> str | None:
    """None if the person is expected that day, else the reason they aren't ('holiday' or 'off')."""
    if day in holidays:
        return "holiday"
    if str(day.weekday()) not in window_for(person).weekdays:
        return "off"
    return None


def day_status(person: Person, day: date, record: AttendanceRecord | None, holidays: set[date],
               now: datetime | None = None) -> str:
    """present | late | absent | excused | holiday | off | pending (today, window still open)."""
    if record is not None:
        return record.status
    reason = scheduled(person, day, holidays)
    if reason:
        return reason
    now = now or now_local()
    if day > now.date():
        return "pending"
    if day == now.date() and now.time() <= parse_hhmm(window_for(person).late_until):
        return "pending"
    return "absent"


def counts_toward_rate(status: str) -> bool:
    return status in ("present", "late", "absent")


def attended(status: str) -> bool:
    return status in ("present", "late")
