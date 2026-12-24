# 6. Matching: threshold, margin and calibration

Status: accepted · 2026-12-22

## Decision
- A face matches the person with the highest cosine similarity across all of their
  enrolled samples, if it is at least `MATCH_THRESHOLD` (default 0.40) and beats the
  next-best *other* person by `MATCH_MARGIN` (0.05). The margin stops a face that is
  roughly similar to two people (twins, siblings, look-alikes) from going to either.
- A track (worker) or a kiosk session needs `CONFIRM_FRAMES` agreeing frames, and the
  similarity recorded is their median.
- Per-camera thresholds can override the default (Cameras page). A worker picks up
  its camera's threshold from the heartbeat reply.
- 0.40 is between SFace's published operating point (about 0.363) and a stricter
  setting. **It has not been calibrated on real school data.** Our two test photos
  are not enough to measure accuracy, and we don't quote an accuracy figure.
- `scripts/calibrate_threshold.py` (camera-worker) embeds a folder of consented photos,
  one sub-folder per person, and prints false-accept and false-reject rates for each
  threshold. It suggests the lowest threshold whose false-accept rate is under
  `--target-far` (0.1% by default). Use photos from the real cameras and lighting.
- Enrolment rejects photos with a face under 80 px, too dark/bright, blurry, turned
  too far (yaw ratio over 0.35, roughly 30–35°), tilted over 20°, several faces, or a near-duplicate of an existing sample
  (similarity ≥ 0.97). It warns if the new face looks like someone else already enrolled.
- `PREPROCESS=clahe` evens out lighting before embedding. It must be the same on
  workers and backend. Changing it means re-enrolling, because old embeddings were
  made without it. It is off by default and has not been measured on dim footage.
