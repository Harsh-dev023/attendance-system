# Prompt: audit, test, fix and upgrade the Face Attendance System

You are a senior full-stack and computer-vision engineer. Audit, test, fix and
upgrade the face-recognition attendance system in this repository. It will be
used in **schools**: students and staff walking past existing CCTV/IP cameras
and USB webcams, plus an optional tablet/laptop kiosk at a classroom door.

## The system as it is today (read this first)

| Part | Path | Stack | Role |
|---|---|---|---|
| Camera worker | `camera-worker/worker/` | Python, OpenCV (YuNet detector + SFace 128-d embeddings), NumPy | Reads a webcam index, RTSP/HTTP stream or video file; detects, embeds, matches, tracks faces; reports sightings. Modes: `local` (gallery.json + CSV) and `api` (talks to backend). |
| Backend | `backend/app/` | FastAPI, SQLAlchemy 2, SQLite or Postgres, Redis pub/sub | People, face embeddings, enrolment photos, attendance rules, reports, CSV export, WebSocket live feed. Admin uses a bearer token; workers use the `X-Worker-Key` header. |
| Dashboard | `dashboard/src/` | React 18, Vite, TypeScript, Zustand | Overview (live feed), Attendance (by day, CSV export), People (photo enrolment), Cameras. |
| Infra | `docker-compose.yml`, `infra/k8s`, `infra/helm`, `.github/workflows/ci.yml` | Docker, Kubernetes, Helm, GitHub Actions | Deployment and CI. |
| Decisions | `docs/adr/0001-0004` | | Architecture, model choice, attendance rules, security. |

Current pipeline: `VideoSource` → `FaceEngine.detect_and_embed` →
`Gallery.match` (cosine ≥ `MATCH_THRESHOLD` 0.40) → `FaceTracker` (IoU
tracking, confirmed after `CONFIRM_FRAMES` 3 votes) → sink →
`POST /api/worker/events` → `services/attendance.process_sighting` (first
sighting = check-in, late after `LATE_AFTER`, duplicate within
`COOLDOWN_MINUTES`, later sighting = check-out).

Existing tests: `backend/tests` (pytest with a fake embedding engine),
`camera-worker/tests` (tracker, gallery, local sink). The dashboard has no tests.

## Rules for this work

- **Inspect the whole codebase first.** Then post a short findings list and an
  ordered plan, each item marked bug, gap or feature with the file it touches,
  before any large change.
- **Keep the architecture and stack.** Don't rewrite in another framework or
  move recognition into the browser. The Python worker stays the recognition
  engine. Add a dependency only when it clearly earns its place, and say why.
- **Keep `local` mode working.** A single laptop with a webcam and no server
  must still work.
- **Backend and worker must use the same model files.** If you change the
  recogniser or preprocessing, apply it on both sides and document re-enrolment.
- **No silent failures.** Every except/catch either recovers with a log line or
  surfaces an error to the user.
- **Don't claim accuracy you haven't measured.** Report numbers only from
  scripts you ran, and say which data they came from.
- After every phase, run `cd backend && pytest -q`,
  `cd camera-worker && pytest -q` and `cd dashboard && npm run build`. Don't
  start the next phase until they pass.

---

## Phase 1: Audit and bug fixing

Audit each part, and check at least these places where bugs are likely:

**Camera worker**
- `camera/source.py`: frames are read on the same thread as inference, so RTSP
  buffers back up and the video lags minutes behind real time. Add a grabber
  thread that keeps only the newest frame, and handle `stop()` cleanly.
- Make sure `VideoCapture` objects and `cv2` windows are released on every exit
  path, including SIGTERM in Kubernetes, and that no frame lists grow without bound.
- `runner.py`: `stats["events"]` grows forever on a long run. The gallery
  refresh and heartbeat block the frame loop when the backend is slow.
- `sinks.ApiSink.send`: after 3 failed retries the event is dropped with
  `"failed"`. That is silent data loss (fixed in Phase 4).
- `__main__.py`: CLI flag handling, and `enroll --capture` in `api` mode.

**Backend**
- `services/attendance.process_sighting`: two simultaneous first sightings of
  the same person hit the `uq_person_day` unique constraint and return HTTP 500.
  Make it idempotent and safe under concurrency on both SQLite and Postgres.
- `Base.metadata.create_all` is the only schema management. Add Alembic with a
  baseline migration so later schema changes are safe.
- Time handling: naive local datetimes, a worker timestamp in a different
  timezone, a sighting that crosses midnight, and daylight-saving changes.
- `services/live.Broadcaster`: losing the Redis connection, a client that
  disconnects mid-send, the publish path from sync handlers.
- Upload limits: the whole file is read before the size check. Also check
  non-image uploads and very large images.
- Look for anything returned by an admin API that shouldn't be: embeddings,
  file paths, internal errors.

**Dashboard**
- `useLiveFeed`: reconnect logic, duplicate sockets under React StrictMode, and
  timers left running after sign-out.
- `useAsync`: state updates after unmount, and races where an old response
  overwrites a newer one (date paging, search typing).
- `AuthPhoto`: blob URL leaks. Unhandled promise rejections in buttons that
  call `api.*` with no `try`.
- A 401 while the token is in localStorage must send the user to the login page.

**Tests to write** (add `dashboard` tests with Vitest + Testing Library):
- Enrolment: valid, missing fields, duplicate ID, a photo with no face, two
  faces, a tiny face, blurry or dark photos, a non-image file, a file over the
  size limit.
- Marking attendance: an enrolled person, an unknown face, several faces in one
  frame, a frame with no face, an inactive person.
- Duplicates: within the cooldown, after the cooldown, the same person seen by
  two cameras at once, 20 concurrent requests for the same person (only one
  check-in may result).
- Persistence: records survive a backend restart, on both SQLite and Postgres
  (Postgres through docker compose or testcontainers in CI).
- **Real-model integration tests** (pytest marker `integration`) that use the
  real ONNX models and generated test videos, run through the worker to the
  backend. Use OpenCV sample images or photos people have consented to, never
  random photos of real people.

Fix everything you find. For each bug, list the cause, the fix and the test
that now covers it.

---

## Phase 2: Camera compatibility

Recognition runs in the Python worker, so most of the camera work is there.
The browser camera is only for enrolment and the optional kiosk page.

**Worker (main path: CCTV, IP cameras, USB webcams)**
1. **Source discovery.** Add a `python -m worker cameras` command that lists
   working webcam indexes with their resolution and FPS, and tests an RTSP URL
   (connects, reads a frame, reports resolution, codec and latency).
2. **Brand presets.** Add `--camera-preset` with RTSP URL templates for
   Hikvision, Dahua/CP Plus, Uniview, TP-Link Tapo/VIGI, Axis and generic ONVIF,
   with main-stream and sub-stream variants and NVR channel numbers. Document
   them in the README.
3. **Resolution fallbacks.** Ask a webcam for 1280×720, fall back to 640×480,
   then to the driver default. On macOS use AVFoundation, on Windows MSMF then
   DSHOW, on Linux V4L2.
4. **Robust streams.** Reconnect with back-off (this exists, so verify it), add
   a stall watchdog (no new frame for N seconds means reconnect), use RTSP over
   TCP (`OPENCV_FFMPEG_CAPTURE_OPTIONS=rtsp_transport;tcp`), and survive camera
   reboots and a DVR that drops channels.
5. **Several cameras per worker** (optional), so one mini-PC can serve 4–8
   channels of an NVR, each with its own camera name.
6. **Health.** The heartbeat reports FPS, the processing interval, the
   reconnect count and the last error. Show these on the dashboard's Cameras page.

**Browser (enrolment capture and kiosk page)**
1. Add a "Capture from camera" option to enrolment in People, and an optional
   `/kiosk/:cameraName` page for a tablet or laptop at a classroom door.
2. Ask for the camera with progressive constraints: 1280×720 ideal → 640×480 →
   `{ video: true }`. Catch `OverconstrainedError`.
3. List devices with `enumerateDevices`, switch between them (front/back on
   phones with `facingMode`), and stop every track of the old stream before
   opening the new one.
4. Show a clear message and the next step for each of these:
   `NotAllowedError`, `NotReadableError` (camera in use), `NotFoundError`, the
   device unplugged mid-session (`devicechange`, track `ended`), and a page that
   isn't HTTPS.
5. Stop all tracks when the component unmounts, the modal closes, the route
   changes, or the tab is hidden (`visibilitychange`).
6. The kiosk page sends frames (JPEG, throttled) to a new backend endpoint that
   runs the same engine. Recognition stays on the server.

---

## Phase 3: Recognition accuracy and performance

1. **Enrolment quality checks**, in `backend/app/services/face_engine.py` and
   in the worker's capture command:
   - minimum face size; face roughly centred; not too blurry (variance of the
     Laplacian); not too dark or too bright (mean brightness); head pose not
     too far off (estimated from the 5 YuNet landmarks); exactly one face
   - every rejection gives a specific reason that the UI shows
   - guided capture of 5 samples: straight, slight left, slight right, slight
     up, and with or without glasses if the person wears them
   - reject a sample that is nearly identical to one already stored, and warn
     if a new sample looks more like a *different* person than this one
2. **Calibrate the threshold.** Write `scripts/calibrate_threshold.py`. It
   embeds a labelled folder (`person/xxx.jpg`), computes genuine and impostor
   similarity distributions, and reports false-accept and false-reject rates
   at a range of thresholds. Recommend a threshold for a false-accept rate
   below 0.1%. Allow a per-camera threshold override.
3. **Consensus.** Keep the tracker's voting, but require the top match to beat
   the second-best person by a margin, and allow consensus over 3–5 frames to
   be configured per camera. Use the median similarity for the decision, not
   the maximum.
4. **Preprocessing for poor light.** Apply CLAHE to the luminance channel only
   when the face is dark. Measure the effect with the calibration script and
   keep it only if it helps. If it changes embeddings, apply it the same way at
   enrolment.
5. **Liveness / anti-spoofing.** Be realistic about CCTV:
   - Passive, works on any camera: across a track's frames, require natural
     variation (landmark jitter, changing face size as the person walks,
     non-zero frame-to-frame change inside the face box). Flag faces that
     appear inside a rectangular bright border (a phone screen) or don't move.
   - Optional model: add a small passive anti-spoofing ONNX model (for example
     MiniFASNet from Silent-Face-Anti-Spoofing; check its licence) behind
     `LIVENESS_MODE=off|passive|model`.
   - Kiosk only: an optional active check (blink or turn the head).
   - A sighting that fails liveness is stored as `spoof_suspected`. It never
     creates attendance and is shown on the dashboard.
   - Document plainly what an RGB-only check can and cannot stop.
6. **Performance.**
   - Run detection at a capped rate (for example 5–8 per second per camera)
     and track in between.
   - Use the camera's sub-stream for detection if the main stream is
     4K/H.265 and too heavy.
   - Embed only new faces, or faces whose track isn't confirmed yet.
   - Report FPS and per-stage timings in the logs and the heartbeat.
   - Benchmark on a laptop and state the CPU %, FPS and maximum number of
     cameras per CPU core.

---

## Phase 4: Gaps, security and user experience

1. **UI states.** On the kiosk page and the dashboard: *Camera starting*,
   *Scanning*, *Recognised (name + confidence)*, *Unknown face*, *Already
   checked in*, *Possible spoof*, *Save failed — queued*, *Camera offline*.
   Kiosk messages: "Move closer", "Too dark", "Hold still", "One person at a time".
2. **Manual attendance.** Admins can mark someone present, late, absent or
   excused (with a reason), edit check-in and check-out times, and undo an
   automatic record. Store who did it, when, the old and new values and the
   reason.
3. **Privacy and security**
   - Embeddings and photos: encrypt enrolment photos at rest (key from an
     environment variable), offer an option to delete photos once embeddings
     exist, and add a retention setting that purges people inactive for N days.
   - Embeddings only ever go to workers (`/worker/gallery`), never to admin or
     public APIs. Add a test that checks this.
   - Users and roles: replace the single admin with users stored in the database
     (bcrypt/argon2 password hashes) and roles `admin`, `teacher` (sees only
     their own classes) and `viewer`. Rate-limit login.
   - Workers: one API key per camera, stored hashed, revocable from the
     dashboard.
   - Store the token in memory plus a refresh cookie (httpOnly, SameSite),
     instead of localStorage, or document why not.
   - Security headers on nginx. Refuse to start in production with the default
     secrets.
   - Consent: a per-person consent flag (and the guardian for a minor) is
     required before photos can be uploaded. Export or delete a person's data
     on request.
4. **Resilience**
   - Worker: an on-disk queue (SQLite) for events that couldn't be sent,
     replayed in order when the backend comes back. Each event gets a
     client-generated UUID, so a replayed event is never counted twice
     (idempotency key on the backend).
   - Worker: keep using the last cached gallery when the backend is
     unreachable at start-up.
   - Dashboard: retry and offline banners, and no lost form input.

---

## Phase 5: Features for schools

1. **Groups:** classes and sections (for example "Grade 8-B") and staff
   departments. People belong to a group, and reports filter by group.
2. **Timetables and shifts:** per-group check-in windows (on time until 08:00,
   late until 09:00, absent after that), and different rules for staff and
   students. School holidays and weekends are not marked absent.
3. **Check-in, check-out and duration:** separate entry and exit cameras
   (`camera.role = entry|exit|both`), so the check-out time comes from the exit
   camera only. Daily hours, and flag anyone who checked in but never checked out.
4. **Analytics:** daily, weekly and monthly attendance rate by group; late
   trends; a chronic-absentee list (below X% over N days); a person's own
   history page; a calendar heatmap.
5. **Exports:** CSV and Excel (`openpyxl`) for any filter, and a printable
   monthly register PDF per class.
6. **Audit log:** every attendance change records its source (`auto` with
   camera and similarity, `manual` with admin and reason, `import`), viewable
   and filterable in the dashboard.
7. **Notifications** (optional, off by default): a daily absentee summary
   e-mailed to class teachers, through a pluggable notifier.
8. **Bulk enrolment:** import a CSV of students together with a folder of
   photos named by ID, with a report of rejected photos.

Implement these in this order: 1, 2, 3, 6, 5, 4, 8, 7. If time runs short,
finish and test fewer features rather than leave half-done ones.

---

## Deliverables

1. Every test suite passing, including the new integration and dashboard
   tests, and a clean `npm run build`. Paste the final output of each.
2. `docker compose up --build` starts cleanly, and a scripted smoke test
   passes: enrol 2 people, play a test video through the worker, check today's
   report.
3. An updated README and new ADRs for: liveness, threshold calibration,
   users and roles, the offline queue, and school groups and timetables.
4. A final summary with:
   1. Bugs found and fixed (cause → fix → test).
   2. Camera and recognition improvements, with measured numbers and the data
      they came from.
   3. Gaps filled and features added.
   4. Manual steps: new environment variables, `alembic upgrade head`, model
      downloads, re-enrolment if embeddings changed, and the per-camera keys
      to issue.
   5. What is still not done or not verified, especially on real school CCTV
      hardware.
