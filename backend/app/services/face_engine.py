"""Detection, quality checks and embeddings with the same OpenCV models the camera worker uses.

Both sides must use the same recogniser and preprocessing, or embeddings won't be comparable.
"""
from __future__ import annotations

import threading
from functools import lru_cache

import cv2
import numpy as np

# OpenCV prints an internal notice about DNN targets on every model load; it is harmless.
cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)

from ..config import get_settings
from . import quality as q
from .face_models import DETECTOR_FILE, RECOGNIZER_FILE, ensure_models

MAX_SIDE = 1280


class PhotoRejected(ValueError):
    def __init__(self, issues: list[str]):
        self.issues = issues
        super().__init__("; ".join(q.MESSAGES.get(i, i) for i in issues))


def decode_image(data: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise PhotoRejected(["not_an_image"])
    scale = MAX_SIDE / max(img.shape[:2])
    if scale < 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return img


q.MESSAGES.setdefault("not_an_image", "Not a readable image (use JPG or PNG)")


class FaceEngine:
    def __init__(self, models_dir, preprocess: str = "off"):
        det, rec = models_dir / DETECTOR_FILE, models_dir / RECOGNIZER_FILE
        if not det.exists() or not rec.exists():
            raise FileNotFoundError(f"Face models missing in {models_dir}: run python -m app.download_models")
        self.detector = cv2.FaceDetectorYN.create(str(det), "", (320, 320), 0.8, 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(str(rec), "")
        self.preprocess = preprocess
        # OpenCV DNN objects are not thread-safe; FastAPI runs sync handlers in a thread pool.
        self._lock = threading.Lock()

    def detect(self, img: np.ndarray) -> list[np.ndarray]:
        h, w = img.shape[:2]
        with self._lock:
            self.detector.setInputSize((w, h))
            _, faces = self.detector.detect(img)
        return [] if faces is None else list(faces)

    def embed(self, img: np.ndarray, row: np.ndarray) -> np.ndarray:
        with self._lock:
            aligned = self.recognizer.alignCrop(img, row)
            aligned = q.preprocess(aligned, self.preprocess)
            feat = self.recognizer.feature(aligned).flatten().astype(np.float32)
        return feat / (np.linalg.norm(feat) + 1e-9)

    def enrol_photo(self, data: bytes, limits: q.QualityLimits = q.ENROL) -> tuple[np.ndarray, q.Quality]:
        """Strict checks for enrolment photos. Raises PhotoRejected with every problem found."""
        img = decode_image(data)
        rows = self.detect(img)
        quality = q.assess(img, rows, limits, check_center=False)  # uploaded photos may be cropped off-centre
        if not quality.ok:
            raise PhotoRejected(quality.issues)
        row = max(rows, key=lambda r: r[2] * r[3])
        return self.embed(img, row), quality


@lru_cache
def get_engine() -> FaceEngine:
    s = get_settings()
    return FaceEngine(s.models_dir, s.preprocess)


def download() -> None:
    ensure_models(get_settings().models_dir)
