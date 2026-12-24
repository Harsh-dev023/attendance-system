# 5. Liveness: a head-turn challenge at kiosks, nothing reliable on CCTV

Status: accepted · 2026-12-22

## Context
Without liveness, a printed photo or a phone showing someone's face can mark them
present. We tried passive checks that work from one ordinary RGB camera and measured
them on the test photos, with simulated attacks: the photo still, slid a few pixels,
slid and scaled, and tilted ±35° in perspective.

| Signal | Still photo | Slid 3 px | Slid + scaled | Tilted |
|---|---|---|---|---|
| Landmark non-rigidity | 0.000 | 0.020 | 0.029 | 0.023 |
| Texture change (aligned crop) | 0 | 3.17 | 3.03 | 2.8 |
| Yaw ratio range over the clip | 0.000 | 0.156 | 0.181 | 0.191 |

Any photo that moves at all gives values a real face would also give, so these
checks only catch a perfectly still photo. Moving a photo slightly defeats them.
They were dropped rather than shipped as false comfort.

## Decision
- **Kiosk (`LIVENESS_MODE=challenge`, default)**: once the person is identified, the
  kiosk asks them to turn their head to each side, in random order. Each turn must
  push the yaw ratio (nose offset from the eye midpoint, divided by eye distance)
  past ±`CHALLENGE_MIN_YAW` (0.25) on the correct side within `CHALLENGE_MAX_FRAMES`
  (30, about 7 s). A flat photo, however it is tilted, keeps the nose on the same side
  of the eyes: its yaw ratio stayed within one 0.19-wide range in the table above,
  while passing needs about 0.5 with a change of sign.
- **What a failure does**: `LIVENESS_ACTION=flag` (default) still records attendance,
  marked `liveness=suspected` for review on the dashboard. `enforce` refuses it.
  Start with flag, look at what gets flagged, then decide.
- **CCTV workers** have no liveness check. People walk past, so they can't be asked
  to do anything, and the passive signals above don't work.

## What this does not stop
- A video of the person turning their head, played on a phone or tablet.
- A mask, or a photo bent around a curved surface (not tested).
- Someone standing in for another person whose face looks very similar (a matching problem, not liveness).

## Not verified
The challenge thresholds come from geometry, synthetic landmark tests and the
mirrored test photo (yaw +0.17 and −0.17). They have **not been tested with real
people turning their heads**. Try it yourself in kiosk mode before relying on it,
and adjust `CHALLENGE_MIN_YAW` if real turns fail to pass.

## If spoofing matters
Use a trained anti-spoofing model (for example one from the Silent-Face family,
checked on your own cameras), or a camera with IR or depth (Windows Hello-style).
Either can replace `HeadTurnChallenge` behind the same `liveness` field.
