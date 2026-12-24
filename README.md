# Face Attendance System

Turn existing cameras into attendance terminals. A **camera worker** plugs into a
webcam, an IP/CCTV camera or NVR (RTSP), or a video file, recognises enrolled faces,
and records check-in and check-out. A tablet or laptop at a door can be a **kiosk**
using its own camera. A **backend** stores people, classes and attendance, and a
**dashboard** shows who is in today, live, with reports and exports.

```
 CCTV / NVR / webcam ──► camera-worker ──HTTP──┐
   detect → track → embed new faces → match    │  (events queued on disk if offline)
                                               ▼
 tablet / laptop ──► dashboard /kiosk ──► backend (FastAPI) ──► Postgres / SQLite
   browser camera       frames               │  rules, timetables, audit log
                                             ▼
                                   Redis pub/sub ──WebSocket──► dashboard (React)
```

| Folder | What it is |
|---|---|
| `camera-worker/` | Python module. Works **stand-alone** (CSV log, no server) or **connected** to the backend. |
| `backend/` | FastAPI + SQLAlchemy + Alembic. People, consent, classes, attendance rules, kiosk recognition, reports, audit log. |
| `dashboard/` | React + Vite. Overview, attendance (with manual marks), reports, people, classes, cameras, users, audit log, kiosk mode. |
| `infra/` | Kubernetes manifests (`k8s/`) and a Helm chart (`helm/attendance`). |
| `docs/adr/` | Why things are built the way they are. Start with 0003 (rules), 0004 (security), 0005 (liveness). |

Face recognition uses OpenCV's **YuNet** detector and **SFace** recogniser (two ONNX
files, about 40 MB, CPU only). No GPU, dlib or cloud service.

> **Before using it with real people:** face data is biometric personal data. Get
> written consent (from a parent or guardian for children), record it in the
> dashboard, and read [ADR 0004](docs/adr/0004-security-and-privacy.md). Test with
> recorded footage first, and see the limits of liveness in [ADR 0005](docs/adr/0005-liveness.md).

---

## 1. Quickest test: the worker on its own (no server)

```bash
cd camera-worker
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m worker download-models

python -m worker cameras                     # which webcams are there?
python -m worker enroll --name "Your Name" --id EMP001 --consent-by self --capture
python -m worker enroll --name "Asha Rao" --id EMP002 --consent-by "Parent: R. Rao" --images photos/asha/
python -m worker run --source 0 --display    # preview window, q to quit
```

`--capture` guides you through five head positions and keeps only frames that pass
the quality checks. Check-ins go to `camera-worker/data/attendance.csv`. On macOS the
first run asks for camera permission for your terminal app.

## 2. Connecting school CCTV

The worker reads the camera's RTSP stream. Most NVRs (Hikvision, Dahua, CP Plus…)
also give each channel its own RTSP address, so the worker can read through the NVR.

```bash
python -m worker cameras --preset hikvision --host 192.168.1.64 --user admin            # test it
python -m worker run --preset hikvision --host 192.168.1.64 --user admin --channel 3 --stream sub --display
```

Presets: `hikvision`, `dahua`, `cpplus`, `uniview`, `tplink` (Tapo/VIGI), `axis`,
`generic`. The password is asked for (or read from `CAMERA_PASSWORD`). Any other
camera works with `--source "rtsp://user:pass@ip:554/path"`, an `http://` MJPEG URL,
a webcam index or a video file.

What decides whether it works is **placement**, not the brand:
- Faces need to be at least 60 px tall in the frame (80 px for good accuracy). A
  ceiling camera looking down a corridor usually sees the tops of heads. A camera at
  head height at a door or gate, where people walk towards it, works best.
- Back-lit doorways (bright outside, dark inside) hide faces. `PREPROCESS=clahe`
  helps a little; moving the camera helps more.
- The `sub` stream (smaller) is lighter on CPU and fine when the camera is close.
  Use `main` when faces are small.
- Record a few minutes from the real camera and run the worker on the file first.

Streams are read over TCP, the newest frame is always used (no lag build-up), and a
stalled stream reconnects by itself.

## 3. Full system on your machine (no Docker)

Terminal 1, backend:
```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m app.download_models
cp .env.example .env          # set ADMIN_PASSWORD, SECRET_KEY, PHOTO_ENCRYPTION_KEY
uvicorn app.main:app --reload # creates/updates the database (Alembic) at start-up
```

Terminal 2, dashboard:
```bash
cd dashboard
npm install
npm run dev                   # http://localhost:5173
```

Sign in, then: **Classes & holidays** → add classes and timetables; **People** → add
people (or **Import CSV**), record consent, add 3–5 photos or use the camera;
**Cameras** → add a camera and **Issue key**.

Terminal 3, camera worker connected to the backend:
```bash
cd camera-worker && source .venv/bin/activate
export API_URL=http://localhost:8000 WORKER_API_KEY=<the camera's key>
python -m worker --mode api --camera-name front-door run --source 0 --display
```

Or open **Kiosk mode** in the dashboard on a laptop or tablet: the person looks at
the screen, is recognised, and is asked to turn their head left and right.

## 4. Full system with Docker

```bash
cp .env.example .env    # change the passwords and keys
docker compose up --build
```

Dashboard and API: http://localhost:8080 (API docs at `/api/docs` only with
`ENVIRONMENT=development`). Workers on other machines use `API_URL=http://<this machine>:8080`.

To also run a worker for an IP camera in Docker, set `CAMERA_SOURCE` and `CAMERA_KEY`
in `.env` and add `--profile camera`. Docker on macOS can't open the laptop webcam,
so run the worker natively for that.

**Kiosks need https.** Browsers only allow the camera on `https://` pages or on
`localhost`. To use a tablet at a door, serve the dashboard over https (a reverse proxy
with a certificate, or the Kubernetes ingress with TLS) and set `COOKIE_SECURE=true`.

## 5. Kubernetes

```bash
kubectl apply -k infra/k8s           # edit images, secrets and the ingress host first
# or
helm install attendance infra/helm/attendance --namespace attendance \
  --set image.registry=ghcr.io/<you> --set ingress.host=attendance.example.com --set ingress.tlsSecret=<tls secret>
```

The backend runs migrations in an init container, and two CronJobs email absentee
lists (weekdays) and purge long-inactive people (weekly). Add one worker per camera
(`cameras:` in `values.yaml`, or copy `infra/k8s/camera-worker/camera-worker.yaml`),
each with a Secret holding its `CAMERA_SOURCE` and `WORKER_API_KEY`. CI
(`.github/workflows/ci.yml`) runs all the tests and pushes images to GHCR on `main`.

---

## How attendance is decided

1. The worker detects faces up to `DETECT_FPS` times a second and tracks them between
   frames. Only faces not yet identified are embedded and matched.
2. A match needs similarity ≥ `MATCH_THRESHOLD` (0.40) **and** a margin of
   `MATCH_MARGIN` (0.05) over the next most similar person. A person counts after
   `CONFIRM_FRAMES` (3) agreeing frames, and each visit is reported once.
3. The backend applies the rules ([ADR 0003](docs/adr/0003-attendance-rules.md)):
   - first sighting → **check-in**: present until the class's "on time until",
     late until "late until", after that the day stays absent
   - entry cameras only check in, exit cameras only check out
   - seen again within `COOLDOWN_MINUTES` → duplicate, ignored
   - later sightings move **check-out** forward
   - holidays and non-school days don't count
   - a record a teacher marked by hand is never changed by a camera
   - unknown faces are counted but never create attendance

## Settings

Backend (`backend/.env`, see `.env.example`):

| Setting | Default | |
|---|---|---|
| `ENVIRONMENT` | development | `production` refuses default secrets and hides `/api/docs` |
| `DATABASE_URL` | SQLite file | Postgres for anything shared |
| `DB_INIT` | migrate | `migrate`, `create` (tests), `skip` (migrations run separately) |
| `SECRET_KEY`, `ADMIN_USERNAME`, `ADMIN_PASSWORD` | dev values | change them |
| `WORKER_API_KEY` | change-me | shared key; prefer per-camera keys |
| `PHOTO_ENCRYPTION_KEY` | none | encrypts stored photos (Fernet key) |
| `KEEP_PHOTOS` | true | false keeps only embeddings |
| `REQUIRE_CONSENT` | true | no face photos without recorded consent |
| `RETENTION_INACTIVE_DAYS` | 365 | used by `python -m app.cli purge-inactive` |
| `TIMEZONE` | Asia/Kolkata | |
| `ON_TIME_UNTIL`, `LATE_UNTIL`, `SCHOOL_DAYS` | 09:30, 12:00, 01234 | defaults for people without a class |
| `MATCH_THRESHOLD`, `MATCH_MARGIN` | 0.40, 0.05 | |
| `LIVENESS_MODE`, `LIVENESS_ACTION` | challenge, flag | kiosk head-turn check; `enforce` blocks failures |
| `PREPROCESS` | off | `clahe`; must match the workers; re-enrol after changing |
| `COOKIE_SECURE` | false | true behind https |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | none | absentee emails (logged if unset) |

Worker (environment or flags): `CAMERA_SOURCE`, `CAMERA_NAME`, `WORKER_MODE`
(`local`/`api`), `API_URL`, `WORKER_API_KEY`, `MATCH_THRESHOLD`, `MATCH_MARGIN`,
`CONFIRM_FRAMES`, `MIN_FACE_SIZE`, `DETECT_FPS`, `PREPROCESS`, `STALL_TIMEOUT_S`,
`COOLDOWN_MINUTES` (local mode), `DATA_DIR` (offline queue and gallery cache).

## Tuning

- **Calibrate the threshold on your own data** before trusting it:
  `python scripts/calibrate_threshold.py photos/` (one folder per consenting person,
  2+ photos each). It prints false-accept and false-reject rates per threshold.
- Strangers matched as someone → raise `MATCH_THRESHOLD`. Enrolled people missed →
  more photos (different angles, the real camera's lighting), better placement.
- Speed on your hardware: `python scripts/benchmark.py`. On an Apple M5, detection
  takes 3.5 ms at 640×360, 8.6 ms at 1280×720 and 16.7 ms at 1920×1080, plus about
  4 ms per face embedding. Lower `DETECT_FPS` or use the sub-stream on slow machines.

## Tests

```bash
python scripts/fetch_test_faces.py            # public OpenCV sample photos, for the integration tests
cd backend && pytest -q                       # add -m "not integration" to skip the real-model tests
cd camera-worker && pytest -q
cd dashboard && npm test && npm run build
```

## Upgrading from v1

The database now has migrations. A v1 SQLite database can't be upgraded in place:
delete `backend/attendance.db` (v1 held only test data) and restart, then re-enrol.
Logins now use per-user accounts. The first admin comes from `ADMIN_USERNAME`/`ADMIN_PASSWORD`.
