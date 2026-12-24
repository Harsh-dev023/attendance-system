# 3. Attendance rules: confirm in the worker, decide in the backend

Status: accepted · 2026-12-22 · revised in v2 (timetables, camera roles, manual marks)

## Decision
- **Worker** tracks each face across frames and reports a person only after
  `CONFIRM_FRAMES` recognitions agree *and* that person has at least 60% of the
  track's votes. The similarity reported is the median of the winning votes.
  One visit gives one event.
- **Backend** keeps one record per person per day, in `process_sighting`:
  - Each event carries an `event_id`; a repeated id is ignored (safe replays from the offline queue).
  - The first sighting is check-in. Its status comes from the person's class
    timetable (ADR 0009): `present` until `on_time_until`, `late` until `late_until`,
    and after that the day stays `absent` (staff can still mark it by hand).
  - Camera roles: `entry` cameras only check in, `exit` cameras only check out,
    `both` check in first and then move check-out forward.
  - Sightings within `COOLDOWN_MINUTES` are duplicates.
  - An older event replayed late never moves check-out backwards.
  - A record marked by staff (`source=manual`) is locked: cameras don't change it.
  - Two cameras seeing the same person at the same moment are safe: the whole
    transaction is retried on a unique-constraint clash (measured: 20 concurrent
    first sightings, previously HTTP 500, now one record and no errors).
- Statuses shown per day: present, late, absent, excused, plus `pending` (today,
  before `late_until`, not seen yet), `holiday` and `off` (not a school day).
  Attendance rate = (present + late) / (present + late + absent): excused days are
  left out, so approved leave doesn't lower anyone's rate.
- Unknown faces are stored as events but never create attendance.
- Times are stored as local time in `TIMEZONE`.

## Consequences
With one camera (`both`), someone passing it at lunch moves their check-out to
lunchtime until seen again later; a separate exit camera makes this exact. Hours
are only shown when both check-in and check-out exist; a past day with check-in
but no check-out is flagged "missing".
