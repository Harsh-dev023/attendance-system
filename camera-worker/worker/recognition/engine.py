"""Face detection (YuNet) and face embeddings (SFace), both built into OpenCV."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from . import quality as q
from .models import DETECTOR_FILE, RECOGNIZER_FILE

# OpenCV prints an internal notice about DNN targets on every model load; it is harmless.
cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)


@dataclass
class Face:
    box: tuple[int, int, int, int]  # x, y, w, h
    score: float
    raw: np.ndarray  # YuNet's 15-value row: box, 5 landmarks, score (needed for alignment)
    embedding: np.ndarray | None = None


class FaceEngine:
    def __init__(self, models_dir: Path, detect_threshold: float = 0.85, min_face_size: int = 60,
                 preprocess: str = "off"):
        det = models_dir / DETECTOR_FILE
        rec = models_dir / RECOGNIZER_FILE
        if not det.exists() or not rec.exists():
            raise FileNotFoundError(
                f"Face models not found in {models_dir}. Run: python -m worker download-models"
            )
        self.detector = cv2.FaceDetectorYN.create(str(det), "", (320, 320), detect_threshold, 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(str(rec), "")
        self.min_face_size = min_face_size
        self.preprocess = preprocess

    def detect(self, frame: np.ndarray, min_size: int | None = None) -> list[Face]:
        h, w = frame.shape[:2]
        self.detector.setInputSize((w, h))
        _, rows = self.detector.detect(frame)
        if rows is None:
            return []
        limit = self.min_face_size if min_size is None else min_size
        faces = []
        for row in rows:
            x, y, bw, bh = (int(v) for v in row[:4])
            if min(bw, bh) >= limit:
                faces.append(Face(box=(x, y, bw, bh), score=float(row[14]), raw=row))
        return faces

    def embed(self, frame: np.ndarray, face: Face) -> np.ndarray:
        aligned = self.recognizer.alignCrop(frame, face.raw)
        aligned = q.preprocess(aligned, self.preprocess)
        feat = self.recognizer.feature(aligned).flatten().astype(np.float32)
        return feat / (np.linalg.norm(feat) + 1e-9)

    def detect_and_embed(self, frame: np.ndarray) -> list[Face]:
        faces = self.detect(frame)
        for f in faces:
            f.embedding = self.embed(frame, f)
        return faces

    def enrol_image(self, image: np.ndarray, check_center: bool = False) -> tuple[np.ndarray, q.Quality]:
        """Strict quality checks for an enrolment photo; raises ValueError listing every problem."""
        faces = self.detect(image, min_size=20)
        quality = q.assess(image, [f.raw for f in faces], q.ENROL, check_center=check_center)
        if not quality.ok:
            raise ValueError("; ".join(quality.messages))
        face = max(faces, key=lambda f: f.box[2] * f.box[3])
        return self.embed(image, face), quality

    def embed_single(self, image: np.ndarray) -> np.ndarray:
        return self.enrol_image(image)[0]
