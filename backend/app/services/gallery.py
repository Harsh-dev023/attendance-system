"""Matching against all enrolled faces, cached until the gallery changes."""
from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np
from sqlalchemy.orm import Session

from ..repositories import persons as person_repo


@dataclass
class Match:
    person_id: int
    name: str
    similarity: float
    runner_up: float  # best similarity of any *other* person

    @property
    def margin(self) -> float:
        return self.similarity - self.runner_up


class GalleryCache:
    def __init__(self) -> None:
        self.version: str | None = None
        self.ids = np.zeros(0, dtype=np.int64)
        self.names: dict[int, str] = {}
        self.matrix = np.zeros((0, 128), dtype=np.float32)
        self._lock = threading.Lock()

    def refresh(self, db: Session) -> None:
        version, rows = person_repo.gallery(db)
        if version == self.version:
            return
        with self._lock:
            self.ids = np.array([p.id for p, _ in rows], dtype=np.int64)
            self.names = {p.id: p.name for p, _ in rows}
            vecs = [np.asarray(f.vector, dtype=np.float32) for _, f in rows]
            self.matrix = np.vstack(vecs) if vecs else np.zeros((0, 128), dtype=np.float32)
            self.version = version

    def best(self, vec: np.ndarray, exclude: int | None = None) -> Match | None:
        with self._lock:
            if len(self.ids) == 0:
                return None
            sims = self.matrix @ vec
            ids = self.ids
        per_person: dict[int, float] = {}
        for pid, s in zip(ids.tolist(), sims.tolist()):
            if pid != exclude and s > per_person.get(pid, -1.0):
                per_person[pid] = s
        if not per_person:
            return None
        ranked = sorted(per_person.items(), key=lambda kv: kv[1], reverse=True)
        pid, sim = ranked[0]
        runner = ranked[1][1] if len(ranked) > 1 else 0.0
        return Match(person_id=pid, name=self.names[pid], similarity=float(sim), runner_up=float(runner))


gallery_cache = GalleryCache()
