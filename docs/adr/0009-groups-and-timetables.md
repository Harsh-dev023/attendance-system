# 9. Classes, timetables and holidays

Status: accepted · 2026-12-22

## Decision
- A group is a class (students) or a department (staff), with its own
  `on_time_until`, `late_until` and school weekdays. People without a group use the
  server defaults (`ON_TIME_UNTIL`, `LATE_UNTIL`, `SCHOOL_DAYS`).
- Holidays apply to everyone: nobody is absent on a holiday.
- Teachers are assigned groups and see only those (ADR 0007).
- Reports are per range and group: attendance rate ((present + late) / (present + late + absent); excused days left out),
  day-by-day and per-class breakdowns, a list of people below a chosen rate, CSV and
  Excel exports, and a monthly PDF register in the familiar grid layout.
- `notify-absentees` (cron, weekdays) emails each teacher the absentees in their
  classes. Without `SMTP_HOST` it only logs the messages, so it can be tried safely.
