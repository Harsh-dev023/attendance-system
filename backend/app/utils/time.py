from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from ..config import get_settings


def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def now_local() -> datetime:
    return datetime.now(tz()).replace(tzinfo=None)


def today() -> date:
    return now_local().date()


def to_local(dt: datetime) -> datetime:
    """Any datetime -> naive local time. Naive input is assumed to be local already."""
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(tz()).replace(tzinfo=None)


def parse_hhmm(value: str) -> time:
    h, m = value.split(":")
    t = time(int(h), int(m))
    return t


def valid_hhmm(value: str) -> bool:
    try:
        parse_hhmm(value)
        return len(value) == 5
    except (ValueError, TypeError):
        return False
