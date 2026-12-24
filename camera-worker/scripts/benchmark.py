"""Measures detection and embedding speed on this computer.

  python scripts/benchmark.py [photo.jpg]

Uses the given photo (or a test fixture) pasted into frames of common camera sizes.
Use the numbers to choose DETECT_FPS and whether to use a camera's sub-stream.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from worker.config import Settings  # noqa: E402
from worker.recognition.engine import FaceEngine  # noqa: E402

SIZES = [(640, 360), (1280, 720), (1920, 1080)]


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent.parent / "tests/fixtures/faces/lena.jpg"
    face = cv2.imread(str(src))
    if face is None:
        sys.exit(f"Can't read {src}")
    engine = FaceEngine(Settings().models_dir)
    print(f"OpenCV {cv2.__version__}, {cv2.getNumThreads()} threads\n")
    print("frame size    detect (ms)   embed (ms/face)   max detect fps")
    for w, h in SIZES:
        frame = np.full((h, w, 3), 50, np.uint8)
        s = min(h * 0.9 / face.shape[0], 1.0)  # keep the face above MIN_FACE_SIZE
        f = cv2.resize(face, None, fx=s, fy=s)
        y, x = (h - f.shape[0]) // 2, (w - f.shape[1]) // 2
        frame[y:y + f.shape[0], x:x + f.shape[1]] = f
        faces = engine.detect(frame)
        for _ in range(3):
            engine.detect(frame)
        n = 30
        t = time.perf_counter()
        for _ in range(n):
            engine.detect(frame)
        det = (time.perf_counter() - t) / n * 1000
        emb = float("nan")
        if faces:
            t = time.perf_counter()
            for _ in range(n):
                engine.embed(frame, faces[0])
            emb = (time.perf_counter() - t) / n * 1000
        print(f"{w}x{h:<9} {det:8.1f}      {emb:8.1f}          {1000 / det:6.1f}   ({len(faces)} face)")


if __name__ == "__main__":
    main()
