"""Face quality checks and a passive liveness heuristic.

This file is shared: the backend keeps an identical copy in
backend/app/services/quality.py so enrolment and recognition apply the same rules.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

# YuNet row: x, y, w, h, right eye (x,y), left eye, nose tip, right mouth corner, left mouth corner, score
MESSAGES = {
    "no_face": "No face found",
    "multiple_faces": "More than one face: one person at a time",
    "too_small": "Face too small: move closer",
    "not_centered": "Face not centred in the picture",
    "too_dark": "Too dark: add light in front of the face",
    "too_bright": "Too bright or backlit",
    "blurry": "Blurry: hold still",
    "turned_away": "Face turned too far to the side",
    "tilted": "Head tilted or looking too far up/down",
}


@dataclass
class QualityLimits:
    min_face: int = 80  # pixels, shorter side of the face box
    min_brightness: float = 60
    max_brightness: float = 210
    min_sharpness: float = 30  # variance of the Laplacian on a 112px-wide crop
    max_yaw: float = 0.35
    pitch_range: tuple[float, float] = (0.25, 0.80)
    max_roll_deg: float = 20
    center_margin: float = 0.08  # face centre must lie inside the middle area of the image


ENROL = QualityLimits()
LIVE = QualityLimits(min_face=60, min_sharpness=15, max_yaw=0.5, pitch_range=(0.15, 0.95), max_roll_deg=30)


@dataclass
class Pose:
    yaw: float  # 0 = frontal; +/- = turned
    pitch: float  # ~0.5 = frontal
    roll_deg: float


@dataclass
class Quality:
    ok: bool
    issues: list[str] = field(default_factory=list)
    brightness: float = 0.0
    sharpness: float = 0.0
    size: int = 0
    pose: Pose | None = None
    score: float = 0.0  # 0..1, higher is better

    @property
    def messages(self) -> list[str]:
        return [MESSAGES[i] for i in self.issues]


def landmarks(row: np.ndarray) -> np.ndarray:
    return np.asarray(row[4:14], dtype=np.float32).reshape(5, 2)


def estimate_pose(row: np.ndarray) -> Pose:
    lm = landmarks(row)
    r_eye, l_eye, nose, r_mouth, l_mouth = lm
    eye_mid = (r_eye + l_eye) / 2
    mouth_mid = (r_mouth + l_mouth) / 2
    eye_dist = float(np.linalg.norm(l_eye - r_eye)) + 1e-6
    yaw = float((nose[0] - eye_mid[0]) / eye_dist)
    span = float(mouth_mid[1] - eye_mid[1]) + 1e-6
    pitch = float((nose[1] - eye_mid[1]) / span)
    roll = float(np.degrees(np.arctan2(l_eye[1] - r_eye[1], l_eye[0] - r_eye[0])))
    return Pose(yaw=yaw, pitch=pitch, roll_deg=roll)


def face_crop(image: np.ndarray, row: np.ndarray) -> np.ndarray:
    h, w = image.shape[:2]
    x, y, bw, bh = (int(v) for v in row[:4])
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(w, x + bw), min(h, y + bh)
    return image[y0:y1, x0:x1]


def assess(image: np.ndarray, rows: list[np.ndarray] | np.ndarray | None, limits: QualityLimits = ENROL,
           check_center: bool = True) -> Quality:
    """Checks the largest face in `rows` (YuNet output) against `limits`."""
    if rows is None or len(rows) == 0:
        return Quality(ok=False, issues=["no_face"])
    issues: list[str] = []
    rows = sorted(rows, key=lambda r: r[2] * r[3], reverse=True)
    if len(rows) > 1 and rows[1][2] * rows[1][3] > 0.25 * rows[0][2] * rows[0][3]:
        issues.append("multiple_faces")  # a second face of comparable size
    row = rows[0]
    size = int(min(row[2], row[3]))
    if size < limits.min_face:
        issues.append("too_small")

    crop = face_crop(image, row)
    if crop.size == 0:
        return Quality(ok=False, issues=issues + ["not_centered"], size=size)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    gray = cv2.resize(gray, (112, max(1, int(112 * gray.shape[0] / max(1, gray.shape[1])))))
    brightness = float(gray.mean())
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if brightness < limits.min_brightness:
        issues.append("too_dark")
    elif brightness > limits.max_brightness:
        issues.append("too_bright")
    if sharpness < limits.min_sharpness:
        issues.append("blurry")

    pose = estimate_pose(row)
    if abs(pose.yaw) > limits.max_yaw:
        issues.append("turned_away")
    elif not (limits.pitch_range[0] <= pose.pitch <= limits.pitch_range[1]) or abs(pose.roll_deg) > limits.max_roll_deg:
        issues.append("tilted")

    if check_center:
        h, w = image.shape[:2]
        cx, cy = (row[0] + row[2] / 2) / w, (row[1] + row[3] / 2) / h
        m = limits.center_margin
        if not (m < cx < 1 - m and m < cy < 1 - m):
            issues.append("not_centered")

    score = (
        min(1.0, size / (2 * limits.min_face)) * 0.3
        + min(1.0, sharpness / (4 * limits.min_sharpness)) * 0.3
        + (1 - min(1.0, abs(pose.yaw) / max(limits.max_yaw, 1e-6))) * 0.2
        + (1 - min(1.0, abs(brightness - 128) / 128)) * 0.2
    )
    return Quality(ok=not issues, issues=issues, brightness=brightness, sharpness=sharpness, size=size,
                   pose=pose, score=round(float(score), 3))


def pose_bucket(pose: Pose) -> str:
    """Rough direction, used to guide enrolment through several angles."""
    if pose.yaw > 0.12:
        return "left"  # subject turned to their left (nose moves right in the image)
    if pose.yaw < -0.12:
        return "right"
    if pose.pitch < 0.4:
        return "up"
    return "front"


def preprocess(image: np.ndarray, mode: str) -> np.ndarray:
    """Optional low-light correction applied before embedding. Must match on both sides."""
    if mode != "clahe":
        return image
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    if l.mean() > 90:  # only touch dark images
        return image
    l = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(l)
    return cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR)


# Liveness: head-turn challenge ------------------------------------------------
#
# Measured on this project's test photos (docs/adr/0005-liveness.md): passive
# signals from one RGB camera (landmark jitter, texture change) read the same for
# a photo moved in front of the camera as for a real face, so they are not used.
#
# What does separate them is 3D: when a real head turns, the nose tip moves to
# one side of the eyes and then the other. A flat photo, however it is tilted,
# keeps the nose on the same side (its yaw ratio only drifts by detector jitter).
# The challenge asks for a turn to each side, in random order.


@dataclass
class ChallengeStep:
    direction: str  # "left" | "right" (the person's own left/right)
    done: bool = False


class HeadTurnChallenge:
    def __init__(self, order: list[str], min_yaw: float = 0.25, max_frames: int = 30):
        self.steps = [ChallengeStep(d) for d in order]
        self.min_yaw = min_yaw
        self.max_frames = max_frames
        self.frames = 0
        self.yaws: list[float] = []

    @property
    def current(self) -> ChallengeStep | None:
        return next((s for s in self.steps if not s.done), None)

    @property
    def passed(self) -> bool:
        return all(s.done for s in self.steps)

    @property
    def failed(self) -> bool:
        return not self.passed and self.frames >= self.max_frames

    def add(self, row: np.ndarray) -> None:
        """Feed one frame's YuNet row. A person turning to their own left moves their
        nose towards the image's right, which is a positive yaw here."""
        self.frames += 1
        yaw = estimate_pose(row).yaw
        self.yaws.append(yaw)
        step = self.current
        if step is None:
            return
        if (step.direction == "left" and yaw >= self.min_yaw) or (step.direction == "right" and yaw <= -self.min_yaw):
            step.done = True

    def prompt(self) -> str:
        step = self.current
        if step is None:
            return "Thank you"
        return f"Slowly turn your head to your {step.direction}"
