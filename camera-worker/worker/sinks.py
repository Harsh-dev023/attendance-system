"""Where recognised faces go: a local CSV file, or the backend API (through an on-disk queue)."""
from __future__ import annotations

import csv
import logging
import time
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
import requests

from .outbox import Outbox
from .recognition.gallery import Gallery
from .tracking.tracker import Confirmed

log = logging.getLogger(__name__)


class LocalSink:
    """Stand-alone mode: one CSV row per check-in, with a per-person cooldown."""

    queued = False

    def __init__(self, data_dir: Path, camera_name: str, cooldown_minutes: float):
        self.camera_name = camera_name
        self.cooldown_s = cooldown_minutes * 60
        self.gallery_path = data_dir / "gallery.json"
        self.log_path = data_dir / "attendance.csv"
        self._last_logged: dict[str, float] = {}
        data_dir.mkdir(parents=True, exist_ok=True)
        if not self.log_path.exists():
            with self.log_path.open("w", newline="") as f:
                csv.writer(f).writerow(["timestamp", "person_id", "name", "similarity", "camera"])

    def load_gallery(self) -> Gallery:
        return Gallery.load(self.gallery_path)

    def refresh_gallery(self, gallery: Gallery) -> bool:
        return False

    def heartbeat(self, stats: dict | None = None) -> dict | None:
        return None

    def flush(self) -> int:
        return 0

    def pending(self) -> int:
        return 0

    def send(self, event: Confirmed) -> str:
        if event.person_id is None:
            return "unknown"
        now = time.time()
        last = self._last_logged.get(event.person_id)
        if last is not None and now - last < self.cooldown_s:
            return "duplicate"
        self._last_logged[event.person_id] = now
        with self.log_path.open("a", newline="") as f:
            csv.writer(f).writerow(
                [datetime.now().isoformat(timespec="seconds"), event.person_id, event.name,
                 f"{event.similarity:.3f}", self.camera_name]
            )
        return "checked_in"

    def close(self) -> None:
        pass


class ApiSink:
    """Connected mode. Events are written to the outbox first, then sent by flush() on a
    background thread, so a slow or offline backend never freezes the video loop or loses events."""

    queued = True

    def __init__(self, api_url: str, api_key: str, camera_name: str, source_label: str, data_dir: Path):
        self.base = api_url.rstrip("/")
        self.camera_name = camera_name
        self.source_label = source_label
        self.session = requests.Session()
        self.session.headers["X-Worker-Key"] = api_key
        self._gallery_version: str | None = None
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in camera_name)
        self.cache_path = data_dir / f"gallery_cache_{safe}.json"
        self.outbox = Outbox(data_dir / f"outbox_{safe}.sqlite")
        self.results: list[dict] = []  # recent send results, for logs/stats
        self.online = False

    def _url(self, path: str) -> str:
        return f"{self.base}/api{path}"

    # gallery ------------------------------------------------------------------
    def load_gallery(self) -> Gallery:
        g = Gallery()
        if not self.refresh_gallery(g, force=True):
            if self.cache_path.exists():
                cached = Gallery.load(self.cache_path)
                g.set([(pid, cached.people[pid], cached._matrix[i]) for i, pid in enumerate(cached._ids)])
                log.warning("Backend unreachable: using the cached gallery (%d people)", len(g))
            else:
                log.warning("Backend unreachable and no cached gallery yet: faces will show as Unknown")
        return g

    def refresh_gallery(self, gallery: Gallery, force: bool = False) -> bool:
        try:
            r = self.session.get(self._url("/worker/gallery"), timeout=10)
            if r.status_code == 401:
                log.error("The backend rejected the worker key: check WORKER_API_KEY / the camera key")
                return False
            r.raise_for_status()
        except requests.RequestException as e:
            log.warning("Could not fetch the gallery: %s", e)
            self.online = False
            return False
        self.online = True
        data = r.json()
        if not force and data["version"] == self._gallery_version:
            return False
        gallery.set([(e["person_id"], e["name"], np.array(e["embedding"])) for e in data["entries"]])
        self._gallery_version = data["version"]
        gallery.save(self.cache_path)
        log.info("Gallery updated: %d people, %d face samples", len(gallery), gallery.samples)
        return True

    # heartbeat ------------------------------------------------------------------
    def heartbeat(self, stats: dict | None = None) -> dict | None:
        try:
            r = self.session.post(self._url("/worker/heartbeat"), timeout=5,
                                  json={"camera_name": self.camera_name, "source": self.source_label, "stats": stats})
            r.raise_for_status()
            self.online = True
            return r.json()
        except requests.RequestException as e:
            self.online = False
            log.warning("Heartbeat failed: %s", e)
            return None

    # events ---------------------------------------------------------------------
    def send(self, event: Confirmed) -> str:
        self.outbox.put({
            "event_id": uuid.uuid4().hex,
            "camera_name": self.camera_name,
            "person_id": event.person_id,
            "similarity": round(event.similarity, 4),
            "timestamp": datetime.now().astimezone().isoformat(),
        })
        return "queued"

    def flush(self, max_items: int = 200) -> int:
        """Sends queued events in order. Stops at the first network failure (retried later)."""
        sent = 0
        while sent < max_items:
            batch = self.outbox.peek(50)
            if not batch:
                break
            for item_id, payload in batch:
                try:
                    r = self.session.post(self._url("/worker/events"), json=payload, timeout=5)
                except requests.RequestException as e:
                    self.online = False
                    log.warning("Backend unreachable (%s); %d event(s) waiting", e.__class__.__name__,
                                len(self.outbox))
                    return sent
                if r.status_code >= 500 or r.status_code == 429:
                    log.warning("Backend error %s; will retry", r.status_code)
                    return sent
                self.online = True
                if r.status_code >= 400:
                    # Would never succeed (bad key, deleted person...): log it and drop it.
                    log.error("Event rejected (%s): %s", r.status_code, r.text[:200])
                    result = f"rejected_{r.status_code}"
                else:
                    result = r.json().get("result", "ok")
                self.outbox.remove(item_id)
                self.results = (self.results + [{"person_id": payload["person_id"], "result": result}])[-50:]
                log.info("Event for %s -> %s", payload["person_id"] or "unknown face", result)
                sent += 1
        return sent

    def pending(self) -> int:
        return len(self.outbox)

    def enroll(self, name: str, employee_code: str, images: list[tuple[str, bytes]], department: str | None,
               consent_by: str) -> dict:
        r = self.session.post(
            self._url("/worker/enroll"),
            data={"name": name, "employee_code": employee_code, "department": department or "",
                  "consent_by": consent_by},
            files=[("photos", (fname, data, "image/jpeg")) for fname, data in images],
            timeout=60,
        )
        if r.status_code >= 400:
            raise RuntimeError(f"Backend refused enrolment ({r.status_code}): {r.text[:300]}")
        return r.json()

    def close(self) -> None:
        self.outbox.close()
