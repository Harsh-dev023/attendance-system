"""Settings for the camera worker, read from environment variables and CLI flags."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class Settings:
    # Camera: a webcam index ("0"), an RTSP/HTTP URL, or a path to a video file.
    source: str = field(default_factory=lambda: _env("CAMERA_SOURCE", "0"))
    camera_name: str = field(default_factory=lambda: _env("CAMERA_NAME", "camera-1"))

    # "local": everything stays on this machine (gallery + CSV log).
    # "api":   faces are enrolled in the backend and attendance is sent there.
    mode: str = field(default_factory=lambda: _env("WORKER_MODE", "local"))
    api_url: str = field(default_factory=lambda: _env("API_URL", "http://localhost:8000"))
    # A per-camera key from the dashboard (Cameras -> Issue key), or the shared WORKER_API_KEY.
    api_key: str = field(default_factory=lambda: _env("WORKER_API_KEY", "change-me"))

    models_dir: Path = field(default_factory=lambda: Path(_env("MODELS_DIR", str(ROOT / "models"))))
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", str(ROOT / "data"))))

    # Cosine similarity needed to call two faces the same person. Calibrate with
    # scripts/calibrate_threshold.py on your own enrolled photos.
    match_threshold: float = field(default_factory=lambda: float(_env("MATCH_THRESHOLD", "0.40")))
    # The best person must beat the next-best person by this much (stops look-alike mix-ups).
    match_margin: float = field(default_factory=lambda: float(_env("MATCH_MARGIN", "0.05")))
    detect_threshold: float = field(default_factory=lambda: float(_env("DETECT_THRESHOLD", "0.85")))
    # A face must be recognised as the same person in this many frames before it counts.
    confirm_frames: int = field(default_factory=lambda: int(_env("CONFIRM_FRAMES", "3")))
    # Faces smaller than this (pixels) are ignored: too far away to recognise reliably.
    min_face_size: int = field(default_factory=lambda: int(_env("MIN_FACE_SIZE", "60")))
    # Face detection runs at most this many times a second; frames in between are skipped.
    detect_fps: float = field(default_factory=lambda: float(_env("DETECT_FPS", "8")))
    # Low-light correction before embedding: off | clahe (must match the backend's PREPROCESS).
    preprocess: str = field(default_factory=lambda: _env("PREPROCESS", "off"))
    # Local mode: minutes before the same person is logged again (API mode: the backend decides).
    cooldown_minutes: float = field(default_factory=lambda: float(_env("COOLDOWN_MINUTES", "5")))
    # API mode: seconds between gallery refreshes, heartbeats, and offline-queue retries.
    gallery_refresh_s: float = field(default_factory=lambda: float(_env("GALLERY_REFRESH_S", "30")))
    heartbeat_s: float = field(default_factory=lambda: float(_env("HEARTBEAT_S", "15")))
    stall_timeout_s: float = field(default_factory=lambda: float(_env("STALL_TIMEOUT_S", "10")))
