# 8. Offline resilience

Status: accepted · 2026-12-22

## Decision
- **Worker**: every event gets a UUID and is written to a SQLite outbox on disk
  before sending. A background thread sends it in order. Network errors, HTTP 5xx
  and 429 leave it queued for retry; other 4xx (it can never succeed) are logged and
  dropped. The backend ignores an `event_id` it already has, so replays never
  double-count. The queue is capped at 100,000 events (oldest dropped first) and
  survives restarts. The worker also keeps a cached copy of the gallery, so it can
  still recognise people when it starts while the backend is down.
- Event times are when the face was seen, not when the backend received them, so
  attendance from an outage is recorded at the right time.
- **Video loop**: heartbeats, gallery refreshes and sending all run off the video
  thread. Live cameras are read by a grabber thread that keeps only the newest frame,
  and a stall watchdog reconnects after `STALL_TIMEOUT_S` (10 s) without frames.
- **Kiosk**: recognition happens on the server, so a kiosk can't work offline. It
  says so plainly ("Can't reach the server…") instead of pretending.
- **Dashboard**: shows an offline banner, reconnects the live feed with back-off and
  refetches recent events after reconnecting.
