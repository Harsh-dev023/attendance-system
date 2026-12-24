# 2. Use OpenCV YuNet + SFace for face recognition

Status: accepted · 2026-12-22

## Options
| Option | Pros | Cons |
|---|---|---|
| `face_recognition` (dlib) | Simple API | dlib is hard to build on macOS/ARM and slim images; old model |
| InsightFace (ArcFace) | Most accurate | Larger models, onnxruntime, licence limits on pretrained weights for commercial use |
| **OpenCV YuNet + SFace** | Ships in `opencv-python`; two small ONNX files; fast on CPU; Apache-2.0 | Somewhat less accurate than ArcFace at large scale |
| Cloud API | No model to run | Sends faces off-site; cost; needs internet |

## Decision
YuNet for detection and landmarks, SFace for 128-d embeddings, compared by cosine
similarity. Threshold defaults to 0.40 (OpenCV publishes 0.363 for SFace; we
are slightly stricter to avoid false check-ins).

## Consequences
- Runs on a laptop, a mini-PC or a Raspberry Pi 5 without a GPU.
- Backend and worker must use the **same** model files, or embeddings won't match.
- Swapping in ArcFace later only touches `recognition/engine.py` and
  `services/face_engine.py`, plus re-enrolling everyone.
