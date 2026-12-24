"""Opens any camera OpenCV can read: webcams, RTSP/HTTP streams and video files.

Live sources are read on a background thread that keeps only the newest frame, so
recognition never falls behind real time (RTSP otherwise buffers and lags). A
watchdog reconnects a stream that stops delivering frames.
"""
from __future__ import annotations

import logging
import os
import platform
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

# RTSP over TCP: UDP drops packets on busy school networks and gives grey, smeared frames.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|timeout;5000000")

WEBCAM_RESOLUTIONS = [(1280, 720), (640, 480)]  # tried in order, then the driver default


def parse_source(source: str) -> int | str:
    """'0' -> webcam 0; anything else (rtsp://, http://, a file path) is passed through."""
    s = source.strip()
    return int(s) if s.isdigit() else s


def describe_source(source: str) -> str:
    parsed = parse_source(source)
    if isinstance(parsed, int):
        return f"webcam #{parsed}"
    if "://" in parsed:
        return f"{parsed.split('://', 1)[0]} stream"
    return f"video file {Path(parsed).name}"


def redact(source: str) -> str:
    """Hides the password in rtsp://user:pass@host URLs for logs and heartbeats."""
    if "://" in source and "@" in source:
        scheme, rest = source.split("://", 1)
        creds, host = rest.rsplit("@", 1)
        user = creds.split(":", 1)[0]
        return f"{scheme}://{user}:***@{host}"
    return source


def webcam_backends() -> list[int]:
    system = platform.system()
    if system == "Darwin":
        return [cv2.CAP_AVFOUNDATION, cv2.CAP_ANY]
    if system == "Windows":
        return [cv2.CAP_MSMF, cv2.CAP_DSHOW, cv2.CAP_ANY]
    return [cv2.CAP_V4L2, cv2.CAP_ANY]


def open_webcam(index: int) -> tuple[cv2.VideoCapture | None, str]:
    """Tries each OS backend, then each resolution, so older or low-res cameras still open."""
    for backend in webcam_backends():
        cap = cv2.VideoCapture(index, backend)
        if not cap.isOpened():
            cap.release()
            continue
        for w, h in WEBCAM_RESOLUTIONS:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
            ok, frame = cap.read()
            if ok and frame is not None:
                return cap, f"{frame.shape[1]}x{frame.shape[0]}"
        ok, frame = cap.read()  # whatever the driver gives by default
        if ok and frame is not None:
            return cap, f"{frame.shape[1]}x{frame.shape[0]}"
        cap.release()
    return None, "could not read a frame"


@dataclass
class SourceStats:
    reconnects: int = 0
    frames_read: int = 0
    last_error: str | None = None
    resolution: str | None = None
    started: float = field(default_factory=time.time)
    _recent: list[float] = field(default_factory=list)

    def tick(self) -> None:
        now = time.time()
        self.frames_read += 1
        self._recent.append(now)
        if len(self._recent) > 60:
            self._recent = self._recent[-60:]

    @property
    def camera_fps(self) -> float:
        r = self._recent
        return round((len(r) - 1) / (r[-1] - r[0]), 1) if len(r) > 1 and r[-1] > r[0] else 0.0


class VideoSource:
    """Iterate with frames(). Webcams and streams retry forever with back-off; a video file just ends."""

    def __init__(self, source: str, max_backoff_s: float = 30.0, stall_timeout_s: float = 10.0):
        self.raw = source
        self.source = parse_source(source)
        self.is_file = isinstance(self.source, str) and "://" not in self.source
        self.max_backoff_s = max_backoff_s
        self.stall_timeout_s = stall_timeout_s
        self.stats = SourceStats()
        self.cap: cv2.VideoCapture | None = None
        self._running = False
        self._latest: np.ndarray | None = None
        self._latest_id = 0
        self._last_frame_at = 0.0
        self._cond = threading.Condition()
        self._thread: threading.Thread | None = None

    # opening -------------------------------------------------------------------
    def open(self) -> bool:
        self._release_cap()
        if isinstance(self.source, int):
            self.cap, info = open_webcam(self.source)
            if self.cap is None:
                self.stats.last_error = f"webcam #{self.source}: {info}"
                return False
            self.stats.resolution = info
        else:
            backend = cv2.CAP_FFMPEG if not self.is_file else cv2.CAP_ANY
            self.cap = cv2.VideoCapture(self.source, backend)
            if not self.cap.isOpened():
                self.stats.last_error = f"cannot open {describe_source(self.raw)}"
                self._release_cap()
                return False
            if not self.is_file:
                self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            w, h = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            self.stats.resolution = f"{w}x{h}" if w and h else None
        log.info("Opened %s (%s)", describe_source(self.raw), self.stats.resolution or "unknown size")
        return True

    def _release_cap(self) -> None:
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    # reading -------------------------------------------------------------------
    def frames(self):
        """Yields BGR frames until the file ends or stop() is called."""
        self._running = True
        try:
            if self.is_file:
                yield from self._file_frames()
            else:
                yield from self._live_frames()
        finally:
            self.release()

    def _file_frames(self):
        if not self.open():
            raise FileNotFoundError(f"Cannot open video file: {self.source}")
        while self._running:
            ok, frame = self.cap.read()
            if not ok or frame is None:
                log.info("End of video file")
                return
            self.stats.tick()
            yield frame

    def _live_frames(self):
        self._thread = threading.Thread(target=self._grab_loop, name="frame-grabber", daemon=True)
        self._thread.start()
        seen = 0
        while self._running:
            with self._cond:
                self._cond.wait_for(lambda: self._latest_id != seen or not self._running, timeout=1.0)
                if not self._running:
                    return
                if self._latest_id == seen:
                    continue
                frame, seen = self._latest, self._latest_id
            yield frame

    def _grab_loop(self) -> None:
        backoff = 1.0
        while self._running:
            if self.cap is None:
                if not self.open():
                    log.warning("%s; retrying in %.0f s", self.stats.last_error, backoff)
                    self._sleep(backoff)
                    backoff = min(backoff * 2, self.max_backoff_s)
                    continue
                backoff = 1.0
                self._last_frame_at = time.time()
            ok, frame = self.cap.read()
            if ok and frame is not None:
                self.stats.tick()
                self._last_frame_at = time.time()
                with self._cond:
                    self._latest, self._latest_id = frame, self._latest_id + 1
                    self._cond.notify_all()
                continue
            stalled = time.time() - self._last_frame_at > self.stall_timeout_s
            if stalled or not self.cap.isOpened():
                self.stats.reconnects += 1
                self.stats.last_error = f"no frames from {describe_source(self.raw)} for {self.stall_timeout_s:.0f} s"
                log.warning("%s: reconnecting", self.stats.last_error)
                self._release_cap()
            else:
                time.sleep(0.05)
        self._release_cap()

    def _sleep(self, seconds: float) -> None:
        end = time.time() + seconds
        while self._running and time.time() < end:
            time.sleep(0.2)

    def stop(self) -> None:
        self._running = False
        with self._cond:
            self._cond.notify_all()

    def release(self) -> None:
        self.stop()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=5)
            self._thread = None
        self._release_cap()


def read_image(path: str | Path) -> np.ndarray:
    img = cv2.imread(str(path))
    if img is None:
        raise ValueError(f"Not a readable image: {path}")
    return img


def probe_webcams(max_index: int = 6) -> list[dict]:
    found = []
    for i in range(max_index):
        cap, info = open_webcam(i)
        if cap is not None:
            fps = cap.get(cv2.CAP_PROP_FPS)
            found.append({"index": i, "resolution": info, "fps": round(fps, 1) if fps else None})
            cap.release()
    return found


def probe_stream(url: str, timeout_s: float = 10.0) -> dict:
    """Connects, reads a few frames and reports what it got."""
    t0 = time.time()
    cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
    if not cap.isOpened():
        return {"ok": False, "error": "could not connect (check address, port, user/password, and that RTSP is on)"}
    frames, first = 0, None
    while time.time() - t0 < timeout_s and frames < 10:
        ok, f = cap.read()
        if ok and f is not None:
            frames += 1
            first = first or time.time()
            shape = f.shape
    fourcc = int(cap.get(cv2.CAP_PROP_FOURCC))
    cap.release()
    if not frames:
        return {"ok": False, "error": "connected but no frames arrived"}
    codec = "".join(chr((fourcc >> 8 * i) & 0xFF) for i in range(4)).strip() or "unknown"
    return {"ok": True, "resolution": f"{shape[1]}x{shape[0]}", "codec": codec,
            "first_frame_s": round(first - t0, 2), "frames": frames}
