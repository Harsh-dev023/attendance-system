"""Turns sightings into attendance records, and handles manual changes."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import AttendanceRecord, Camera, Person, RecognitionEvent, User
from ..repositories import attendance as repo
from ..utils.time import now_local, to_local
from . import audit
from .live import broadcaster
from .schedule import status_for_check_in, window_for

ATTENDANCE_RESULTS = ("checked_in", "checked_out")


def _snapshot(r: AttendanceRecord | None) -> dict | None:
    if r is None:
        return None
    return {"status": r.status, "check_in": r.check_in, "check_out": r.check_out, "source": r.source, "note": r.note}


def process_sighting(
    db: Session,
    camera: Camera,
    person_id: int | None,
    similarity: float,
    when: datetime | None = None,
    event_id: str | None = None,
    liveness: str | None = None,
) -> str:
    """Rules (see docs/adr/0003-attendance-rules.md):
    - replayed event_id -> the original result, nothing changes
    - unknown face -> 'unknown'; inactive person -> 'ignored'
    - liveness 'suspected' with LIVENESS_ACTION=enforce -> 'spoof_suspected', no attendance
    - a manual record for the day is never changed by cameras -> 'manual_locked'
    - entry/both camera, first sighting of the day -> check-in (status from the person's window)
    - within COOLDOWN_MINUTES of the last sighting -> 'duplicate'
    - exit/both camera, later sighting -> check-out moves forward
    - entry-only camera never sets check-out; exit-only camera never sets check-in
    """
    settings = get_settings()
    for attempt in range(4):
        if event_id:
            existing = db.scalar(select(RecognitionEvent).where(RecognitionEvent.event_id == event_id))
            if existing:
                return existing.result

        ts = to_local(when) if when else now_local()
        camera.last_seen = now_local()
        person = db.get(Person, person_id) if person_id is not None else None
        record_after = None

        if person_id is None:
            result = "unknown"
        elif person is None or not person.active:
            result = "ignored"
        elif liveness == "suspected" and settings.liveness_action == "enforce":
            result = "spoof_suspected"
        else:
            result, record_after = _apply(db, camera, person, ts, similarity, settings.cooldown_minutes)

        event = RecognitionEvent(event_id=event_id, timestamp=ts, person_id=person.id if person else None,
                                 camera_id=camera.id, similarity=similarity, result=result, liveness=liveness)
        db.add(event)
        try:
            db.commit()
        except IntegrityError:
            # Another request created today's record (or stored this event_id) at the same moment.
            # Roll back and run the rules again: they now see that row.
            db.rollback()
            if attempt == 3:
                raise
            continue
        break

    if result != "duplicate":
        broadcaster.publish({
            "type": "event",
            "group_id": person.group_id if person else None,
            "event": {
                "id": event.id, "timestamp": ts.isoformat(), "person_id": event.person_id,
                "name": person.name if person else None, "camera": camera.name,
                "similarity": similarity, "result": result, "liveness": liveness,
                "status": record_after.status if record_after else None,
            },
        })
    return result


def _apply(db: Session, camera: Camera, person: Person, ts: datetime, similarity: float,
           cooldown_min: int) -> tuple[str, AttendanceRecord | None]:
    day = ts.date()
    actor = audit.actor_of(None, camera.name)
    record = repo.record_for(db, person.id, day)
    if record is None:
        if camera.role == "exit":
            record = AttendanceRecord(person_id=person.id, day=day, check_in=None, check_out=ts, last_seen=ts,
                                      status=status_for_check_in(ts, window_for(person)),
                                      check_out_camera_id=camera.id, confidence=similarity,
                                      note="Seen leaving; no entry sighting")
            result, action = "checked_out", "auto_check_out"
        else:
            record = AttendanceRecord(person_id=person.id, day=day, check_in=ts, last_seen=ts,
                                      status=status_for_check_in(ts, window_for(person)),
                                      camera_id=camera.id, confidence=similarity)
            result, action = "checked_in", "auto_check_in"
        db.add(record)
        audit.log(db, actor, "auto", action, person.id, day, None, _snapshot(record),
                  reason=f"similarity {similarity:.2f}")
        return result, record

    if record.source == "manual":
        return "manual_locked", record
    last = record.last_seen or record.check_in or record.check_out
    if last is not None and abs(ts - last) < timedelta(minutes=cooldown_min):
        if record.last_seen is None or ts > record.last_seen:
            record.last_seen = ts
        return "duplicate", record
    if camera.role == "entry":
        record.last_seen = max(filter(None, [record.last_seen, ts]))
        return "duplicate", record
    if record.check_in is None and camera.role != "exit":
        old = _snapshot(record)
        record.check_in = ts
        record.status = status_for_check_in(ts, window_for(person))
        record.camera_id = camera.id
        record.last_seen = max(filter(None, [record.last_seen, ts]))
        audit.log(db, actor, "auto", "auto_check_in", person.id, day, old, _snapshot(record))
        return "checked_in", record
    if record.check_out is not None and ts <= record.check_out:
        return "duplicate", record  # an older event arriving late (e.g. replayed from a queue)
    old = _snapshot(record)
    record.check_out = ts
    record.check_out_camera_id = camera.id
    record.last_seen = max(filter(None, [record.last_seen, ts]))
    audit.log(db, actor, "auto", "auto_check_out", person.id, day, old, _snapshot(record))
    return "checked_out", record


def set_manual(db: Session, user: User, person: Person, day: date, status: str, check_in: datetime | None,
               check_out: datetime | None, reason: str) -> AttendanceRecord:
    record = repo.record_for(db, person.id, day)
    old = _snapshot(record)
    if record is None:
        record = AttendanceRecord(person_id=person.id, day=day, status=status)
        db.add(record)
    record.status = status
    record.check_in = check_in
    record.check_out = check_out
    record.last_seen = check_out or check_in
    record.source = "manual"
    record.note = reason
    audit.log(db, audit.actor_of(user), "manual", "manual_set" if old is None else "manual_change",
              person.id, day, old, _snapshot(record), reason)
    db.commit()
    broadcaster.publish({"type": "refresh"})
    return record


def clear_record(db: Session, user: User, person: Person, day: date, reason: str) -> None:
    record = repo.record_for(db, person.id, day)
    if record is None:
        return
    audit.log(db, audit.actor_of(user), "manual", "manual_delete", person.id, day, _snapshot(record), None, reason)
    db.delete(record)
    db.commit()
    broadcaster.publish({"type": "refresh"})
