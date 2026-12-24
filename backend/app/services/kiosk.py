"""Server-side recognition for browser kiosks (a tablet or laptop at a door).

The browser sends a JPEG a few times a second. Each kiosk session:
1. gives live feedback until one clear face is in view ("move closer", "too dark"),
2. needs KIOSK_CONFIRM_FRAMES agreeing matches (median similarity, with a margin over
   the next-best person) before it decides who it is,
3. with LIVENESS_MODE=challenge, asks for a head turn to each side in random order,
4. then records the sighting and shows the result.

Sessions live in this process's memory: with several backend replicas, route each
kiosk to one replica (sticky sessions).
"""
from __future__ import annotations

import random
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Camera
from . import quality as q
from .attendance import process_sighting
from .face_engine import decode_image
from .gallery import gallery_cache

SESSION_TTL_S = 120
REPEAT_SUPPRESS_S = 8  # after a result, keep showing it instead of recording the same person again
FEEDBACK_ORDER = ["too_small", "too_dark", "too_bright", "blurry", "turned_away", "tilted"]


@dataclass
class KioskSession:
    votes: deque = field(default_factory=lambda: deque(maxlen=10))
    sims: deque = field(default_factory=lambda: deque(maxlen=10))
    challenge: q.HeadTurnChallenge | None = None
    pending: tuple[int, str, float] | None = None  # (person_id, name, similarity) awaiting the challenge
    last_activity: float = field(default_factory=time.time)
    shown: dict = field(default_factory=dict)  # person_id or "unknown" -> (time, response)

    def reset(self) -> None:
        self.votes.clear()
        self.sims.clear()
        self.challenge = None
        self.pending = None


class KioskSessions:
    def __init__(self) -> None:
        self._sessions: dict[str, KioskSession] = {}
        self._lock = threading.Lock()

    def get(self, session_id: str) -> KioskSession:
        now = time.time()
        with self._lock:
            for sid in [s for s, v in self._sessions.items() if now - v.last_activity > SESSION_TTL_S]:
                del self._sessions[sid]
            s = self._sessions.setdefault(session_id, KioskSession())
            s.last_activity = now
            return s


sessions = KioskSessions()


def handle_frame(db: Session, engine, camera: Camera, session_id: str, data: bytes) -> dict:
    s = get_settings()
    sess = sessions.get(session_id)
    img = decode_image(data)
    rows = engine.detect(img)

    if sess.challenge is not None:
        return _challenge_frame(db, camera, sess, img, rows)

    if not rows:
        sess.reset()
        return {"state": "scanning", "message": "Look at the camera"}
    if len(rows) > 1:
        sess.reset()
        return {"state": "adjust", "message": "One person at a time", "issues": ["multiple_faces"],
                "boxes": [_box(r, img) for r in rows]}

    row = rows[0]
    box = _box(row, img)
    quality = q.assess(img, [row], q.LIVE, check_center=False)
    blocking = [i for i in FEEDBACK_ORDER if i in quality.issues]
    if blocking:
        sess.reset()
        return {"state": "adjust", "message": q.MESSAGES[blocking[0]], "issues": blocking, "box": box}

    gallery_cache.refresh(db)
    vec = engine.embed(img, row)
    match = gallery_cache.best(vec)
    threshold = camera.match_threshold or s.match_threshold
    pid = match.person_id if match and match.similarity >= threshold and match.margin >= s.match_margin else None

    key = pid if pid is not None else "unknown"
    shown = sess.shown.get(key)
    if shown and time.time() - shown[0] < REPEAT_SUPPRESS_S:
        return {**shown[1], "box": box}

    if sess.votes and sess.votes[-1] != pid:
        sess.reset()  # the answer changed: start counting again
    sess.votes.append(pid)
    sess.sims.append(match.similarity if match else 0.0)
    if len(sess.votes) < s.kiosk_confirm_frames:
        return {"state": "verifying", "message": "Hold still…", "progress": len(sess.votes) / s.kiosk_confirm_frames,
                "box": box}

    sims = sorted(sess.sims)
    similarity = float(sims[len(sims) // 2])  # median: one lucky frame can't carry a match
    if pid is not None and s.liveness_mode == "challenge":
        order = ["left", "right"]
        random.shuffle(order)
        sess.challenge = q.HeadTurnChallenge(order, s.challenge_min_yaw, s.challenge_max_frames)
        sess.pending = (pid, match.name, similarity)
        return {"state": "challenge", "message": sess.challenge.prompt(), "name": match.name, "progress": 0.0,
                "box": box}
    return _finish(db, camera, sess, pid, match.name if pid and match else None, similarity, None, box)


def _challenge_frame(db: Session, camera: Camera, sess: KioskSession, img, rows) -> dict:
    ch, (pid, name, similarity) = sess.challenge, sess.pending
    if len(rows) > 1:
        sess.reset()
        return {"state": "adjust", "message": "One person at a time", "issues": ["multiple_faces"]}
    if rows:
        ch.add(rows[0])
    else:
        ch.frames += 1  # turning away can lose the face for a frame; that still uses up time
    box = _box(rows[0], img) if rows else None
    if ch.passed:
        return _finish(db, camera, sess, pid, name, similarity, "live", box)
    if ch.failed:
        return _finish(db, camera, sess, pid, name, similarity, "suspected", box)
    done = sum(st.done for st in ch.steps)
    return {"state": "challenge", "message": ch.prompt(), "name": name, "progress": done / len(ch.steps),
            "box": box}


def _finish(db, camera, sess, pid, name, similarity, liveness, box) -> dict:
    result = process_sighting(db, camera, pid, similarity if pid else 0.0, liveness=liveness)
    sess.reset()
    response = _response(result, name, similarity, liveness)
    sess.shown[pid if pid is not None else "unknown"] = (time.time(), response)
    return {**response, "box": box}


def _response(result: str, name: str | None, similarity: float, liveness: str | None) -> dict:
    r = {"result": result, "name": name, "similarity": round(similarity, 3), "liveness": liveness}
    if result in ("checked_in", "checked_out"):
        verb = "Welcome" if result == "checked_in" else "Goodbye"
        msg = f"{verb}, {name}" + (" (flagged for review)" if liveness == "suspected" else "")
        return {**r, "state": "recognized", "message": msg}
    if result in ("duplicate", "manual_locked"):
        return {**r, "state": "already", "message": f"{name}, you're already checked in"}
    if result == "unknown":
        return {**r, "state": "unknown", "message": "Face not recognised. Please see the office."}
    if result == "spoof_suspected":
        return {**r, "state": "spoof", "message": "Couldn't verify a live face. Please see the office."}
    if result == "ignored":
        return {**r, "state": "unknown", "message": "This person is not active. Please see the office."}
    return {**r, "state": "error", "message": "Something went wrong"}


def _box(row, img) -> dict:
    h, w = img.shape[:2]
    x, y, bw, bh = (float(v) for v in row[:4])
    return {"x": x / w, "y": y / h, "w": bw / w, "h": bh / h}
