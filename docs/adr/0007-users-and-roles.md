# 7. Users and roles

Status: accepted · 2026-12-22

## Decision
| Role | Can |
|---|---|
| admin | everything: people, classes, cameras and keys, users, audit log |
| teacher | see and manually mark attendance for the classes assigned to them; reports for those classes |
| viewer | read attendance and reports (all classes) |
| kiosk | only send frames to `/api/kiosk/frame` (a check-in tablet) |

- The first admin comes from `ADMIN_USERNAME`/`ADMIN_PASSWORD` when the user table is
  empty; more users are added in the dashboard or with `python -m app.cli create-user`.
- Teacher scope is enforced in the API (queries are filtered by group), not only hidden in the UI.
- The last active admin can't be deleted, disabled or demoted.
