"""The main loop: camera -> detect -> track -> recognise (new faces only) -> report.

Network work (heartbeats, gallery refreshes, sending queued events) runs on a
separate thread so a slow backend never stalls the video.
"""
from __future__ import annotations

import logging
import signal
import threading
import time
from collections import deque

import cv2
import numpy as np

from .camera.source import VideoSource, describe_source, redact
from .config import Settings
from .recognition.engine import Face, FaceEngine
from .recognition.gallery import Gallery
from .tracking.tracker import UNKNOWN, FaceTracker

log = logging.getLogger(__name__)

GREEN, RED, GREY = (80, 200, 80), (60, 60, 230), (180, 180, 180)


class Timings:
    def __init__(self) -> None:
        self.detect = deque(maxlen=100)
        self.embed = deque(maxlen=100)
        self.processed = deque(maxlen=100)  # timestamps of processed frames

    @staticmethod
    def avg_ms(d) -> float:
        return round(1000 * sum(d) / len(d), 1) if d else 0.0

    @property
    def processed_fps(self) -> float:
        p = self.processed
        return round((len(p) - 1) / (p[-1] - p[0]), 1) if len(p) > 1 and p[-1] > p[0] else 0.0


class BackgroundService(threading.Thread):
    """Heartbeats, gallery refreshes and flushing the event queue, off the video thread."""

    def __init__(self, settings: Settings, sink, gallery: Gallery, stats_fn):
        super().__init__(name="worker-service", daemon=True)
        self.s, self.sink, self.gallery, self.stats_fn = settings, sink, gallery, stats_fn
        self.stop_event = threading.Event()
        self.threshold_override: float | None = None

    def run(self) -> None:
        last_beat = last_refresh = 0.0
        while not self.stop_event.is_set():
            now = time.time()
            try:
                if now - last_beat >= self.s.heartbeat_s:
                    reply = self.sink.heartbeat(self.stats_fn())
                    if reply and reply.get("match_threshold"):
                        self.threshold_override = float(reply["match_threshold"])
                    last_beat = now
                if now - last_refresh >= self.s.gallery_refresh_s:
                    self.sink.refresh_gallery(self.gallery)
                    last_refresh = now
                self.sink.flush()
            except Exception:  # never let the service thread die silently
                log.exception("Background service error")
            self.stop_event.wait(1.0)

    def stop(self) -> None:
        self.stop_event.set()


def draw(frame: np.ndarray, tracker: FaceTracker) -> None:
    for t in tracker.active():
        x, y, w, h = t.box
        color = GREY if t.identity is None else RED if t.identity == UNKNOWN else GREEN
        cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)
        cv2.putText(frame, t.label, (x, max(15, y - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)


def run(settings: Settings, sink, display: bool = False, max_frames: int | None = None) -> dict:
    engine = FaceEngine(settings.models_dir, settings.detect_threshold, settings.min_face_size, settings.preprocess)
    gallery: Gallery = sink.load_gallery()
    if len(gallery) == 0:
        log.warning("No one is enrolled yet: every face will show as Unknown. Enrol people first.")
    tracker = FaceTracker(confirm_frames=settings.confirm_frames)
    source = VideoSource(settings.source, stall_timeout_s=settings.stall_timeout_s)
    timings = Timings()
    stats = {"frames": 0, "processed": 0, "checked_in": 0, "unknown": 0, "events": deque(maxlen=50)}

    def heartbeat_stats() -> dict:
        st = source.stats
        return {
            "camera_fps": st.camera_fps, "processed_fps": timings.processed_fps,
            "detect_ms": Timings.avg_ms(timings.detect), "embed_ms": Timings.avg_ms(timings.embed),
            "reconnects": st.reconnects, "last_error": redact(st.last_error) if st.last_error else None,
            "resolution": st.resolution, "queued_events": sink.pending(), "gallery_people": len(gallery),
        }

    service = BackgroundService(settings, sink, gallery, heartbeat_stats)
    service.start()

    def _stop(*_):
        log.info("Stopping")
        source.stop()

    old_int = signal.signal(signal.SIGINT, _stop)
    old_term = signal.signal(signal.SIGTERM, _stop)

    # Live cameras: limit detection by time. Files: by frame count, so a file read faster than
    # real time is sampled the same way a live camera would be.
    file_step = 1
    if source.is_file:
        cap = cv2.VideoCapture(settings.source)
        fps = cap.get(cv2.CAP_PROP_FPS) or 25
        cap.release()
        file_step = max(1, round(fps / max(settings.detect_fps, 0.1)))
    min_interval = 1.0 / max(settings.detect_fps, 0.1)
    last_detect = 0.0
    log.info("Watching %s as '%s' (%s mode, detecting up to %.0f/s)", describe_source(settings.source),
             settings.camera_name, settings.mode, settings.detect_fps)

    try:
        for i, frame in enumerate(source.frames()):
            stats["frames"] += 1
            now = time.time()
            due = (i % file_step == 0) if source.is_file else (now - last_detect >= min_interval)
            if due:
                last_detect = now
                _process(frame, engine, gallery, tracker, settings, service, sink, timings, stats)
            if display:
                draw(frame, tracker)
                cv2.imshow(f"Attendance - {settings.camera_name} (q to quit)", frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
            if max_frames and stats["frames"] >= max_frames:
                break
    finally:
        source.release()
        signal.signal(signal.SIGINT, old_int)
        signal.signal(signal.SIGTERM, old_term)
        service.stop()
        service.join(timeout=5)
        if getattr(sink, "queued", False):
            sink.flush()  # last attempt to deliver before exiting; anything left stays queued on disk
        if display:
            cv2.destroyAllWindows()
    stats["timings"] = heartbeat_stats()
    stats["events"] = list(stats["events"])
    return stats


def _process(frame, engine, gallery, tracker, settings, service, sink, timings, stats) -> None:
    t0 = time.perf_counter()
    faces: list[Face] = engine.detect(frame)
    timings.detect.append(time.perf_counter() - t0)
    timings.processed.append(time.time())
    stats["processed"] += 1
    threshold = service.threshold_override or settings.match_threshold
    tracks = tracker.associate([f.box for f in faces])
    for face, track in zip(faces, tracks):
        if not track.needs_embedding:
            continue  # already decided: skip the expensive embedding
        t1 = time.perf_counter()
        emb = engine.embed(frame, face)
        timings.embed.append(time.perf_counter() - t1)
        m = gallery.match(emb, threshold, settings.match_margin)
        event = tracker.observe(track, m.person_id if m else None, m.name if m else None, m.similarity if m else 0.0)
        if event is None:
            continue
        result = sink.send(event)
        who = event.name or "Unknown face"
        log.info("%s (similarity %.2f) -> %s", who, event.similarity, result)
        stats["events"].append({"name": who, "result": result, "similarity": round(event.similarity, 3)})
        if event.person_id is None:
            stats["unknown"] += 1
        elif result in ("checked_in", "checked_out", "queued", "ok"):
            stats["checked_in"] += 1


def capture_samples(settings: Settings, count: int = 5, display: bool = True,
                    max_seconds: float = 90) -> list[tuple[np.ndarray, np.ndarray]]:
    """Guided enrolment from the camera: asks for several head positions and keeps only
    frames that pass the quality checks. Returns (embedding, jpeg-ready frame) pairs."""
    from .recognition import quality as q

    engine = FaceEngine(settings.models_dir, settings.detect_threshold, 20, settings.preprocess)
    source = VideoSource(settings.source)
    wanted = ["front", "left", "right", "front", "up"][:count] + ["front"] * max(0, count - 5)
    samples: list[tuple[np.ndarray, np.ndarray]] = []
    last_msg, last_take, start = "", 0.0, time.time()
    prompts = {"front": "Look straight at the camera", "left": "Turn your head slightly to your left",
               "right": "Turn your head slightly to your right", "up": "Lift your chin slightly"}
    try:
        for frame in source.frames():
            if time.time() - start > max_seconds:
                print("Timed out before all samples were captured")
                break
            target = wanted[len(samples)]
            faces = engine.detect(frame, min_size=20)
            quality = q.assess(frame, [f.raw for f in faces], q.ENROL, check_center=True)
            if quality.ok:
                bucket = q.pose_bucket(quality.pose)
                if bucket == target and time.time() - last_take > 0.8:
                    face = max(faces, key=lambda f: f.box[2] * f.box[3])
                    samples.append((engine.embed(frame, face), frame.copy()))
                    last_take = time.time()
                    print(f"  sample {len(samples)}/{count} ({target})")
                    if len(samples) >= count:
                        break
                    continue
                msg = prompts[target]
            else:
                msg = quality.messages[0]
            if msg != last_msg:
                print(f"  {msg}")
                last_msg = msg
            if display:
                for f in faces:
                    x, y, w, h = f.box
                    cv2.rectangle(frame, (x, y), (x + w, y + h), GREEN if quality.ok else RED, 2)
                cv2.putText(frame, msg, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
                cv2.imshow("Enrolment (q to cancel)", frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    finally:
        source.release()
        if display:
            cv2.destroyAllWindows()
    return samples
