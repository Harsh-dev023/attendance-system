# 1. Split into camera worker, backend and dashboard

Status: accepted · 2026-12-22

## Context
The system must plug into whatever camera a site already has, and one site may
have several cameras. Video processing is CPU-heavy; storing and reporting is not.

## Decision
- **camera-worker**: one process per camera, close to the camera. It does all video
  work and sends only small JSON events ("person 12 seen at 09:02, similarity 0.71").
- **backend**: the source of truth for people, face embeddings and attendance rules.
- **dashboard**: a static React app talking to the backend.

The worker can also run **stand-alone** (local gallery + CSV) so it can be tested
and used without any server.

## Consequences
- Video never leaves the camera's network; only events do.
- Workers scale with cameras; the backend scales with users.
- Matching rules (thresholds, tracking) live in the worker; attendance rules
  (late, cooldown, check-out) live in the backend, so they're the same for every camera.
