# 4. Security and privacy

Status: accepted · 2026-12-22 · revised in v2

## Decision
- **Users and roles** (ADR 0007): admin, teacher (only their classes), viewer, kiosk.
  Passwords are scrypt-hashed. Login is rate-limited per IP and username.
- **Tokens**: a 30-minute access token kept only in the dashboard's memory, and a
  7-day refresh token in an httpOnly, SameSite=strict cookie limited to `/api/auth`.
  "Sign out everywhere" and password changes invalidate all tokens (token version).
  The live WebSocket authenticates with the token in its first message, not the URL.
- **Workers**: a key per camera (only its SHA-256 hash is stored; rotate or revoke
  in the dashboard). The shared `WORKER_API_KEY` still works for simple setups.
- **Production guard**: with `ENVIRONMENT=production` the backend refuses to start
  while `SECRET_KEY`, `ADMIN_PASSWORD` or `WORKER_API_KEY` are defaults.
- **Consent first**: face photos can't be added until consent is recorded (who
  gave it, when). For children that is the parent or guardian. India's DPDP Act 2023
  treats a child's data as needing verifiable parental consent.
- **Photos**: optional (`KEEP_PHOTOS`), encrypted at rest with `PHOTO_ENCRYPTION_KEY`
  (Fernet), served only to admins. Uploads are size-limited and must decode as images.
- **Data rights**: export a person's data as JSON; deleting a person removes their
  embeddings, photos and history; `purge-inactive` deletes people inactive for longer
  than `RETENTION_INACTIVE_DAYS`.
- **Audit log**: every manual mark, correction, deletion, import and setting change,
  with actor and reason. There is no API to edit or delete audit rows.
- Video is processed in memory and never stored or sent; only embeddings and events leave the worker.
- HTTP: security headers from the backend and nginx (CSP, no framing, camera only on
  this origin). nginx overwrites `X-Forwarded-For` so clients can't spoof their IP.

## Known gaps
- Liveness is limited: see ADR 0005.
- Behind a Kubernetes ingress the backend sees the ingress's IP, so the per-IP part
  of the login limiter covers everyone at once. The per-username part still works.
- Kiosk sessions and the login limiter are in process memory: run one backend
  replica, or add session affinity.
