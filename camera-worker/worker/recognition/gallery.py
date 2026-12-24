"""Known faces and matching by cosine similarity, with a margin over the next-best person."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class Match:
    person_id: str
    name: str
    similarity: float
    runner_up: float = 0.0  # best similarity of any other person

    @property
    def margin(self) -> float:
        return self.similarity - self.runner_up


class Gallery:
    """Holds one or more normalised embeddings per person."""

    def __init__(self) -> None:
        # (ids, names, matrix) is replaced as one object, so a background refresh can't be
        # seen half-done by a match running at the same moment.
        self._state: tuple[list[str], dict[str, str], np.ndarray] = ([], {}, np.zeros((0, 128), dtype=np.float32))

    @property
    def _ids(self) -> list[str]:
        return self._state[0]

    @property
    def _names(self) -> dict[str, str]:
        return self._state[1]

    @property
    def _matrix(self) -> np.ndarray:
        return self._state[2]

    def __len__(self) -> int:
        return len(self._names)

    @property
    def people(self) -> dict[str, str]:
        return dict(self._names)

    @property
    def samples(self) -> int:
        return len(self._ids)

    def set(self, entries: list[tuple[str, str, np.ndarray]]) -> None:
        """Replace the whole gallery with (person_id, name, embedding) rows."""
        ids, names, vecs = [], {}, []
        for pid, name, vec in entries:
            v = np.asarray(vec, dtype=np.float32).flatten()
            v = v / (np.linalg.norm(v) + 1e-9)
            ids.append(str(pid))
            names[str(pid)] = name
            vecs.append(v)
        matrix = np.vstack(vecs) if vecs else np.zeros((0, 128), dtype=np.float32)
        self._state = (ids, names, matrix)

    def add(self, person_id: str, name: str, embedding: np.ndarray) -> None:
        rows = [(pid, self._names[pid], self._matrix[i]) for i, pid in enumerate(self._ids)]
        rows.append((person_id, name, embedding))
        self.set(rows)

    def remove(self, person_id: str) -> int:
        rows = [(pid, self._names[pid], self._matrix[i]) for i, pid in enumerate(self._ids) if pid != person_id]
        removed = len(self._ids) - len(rows)
        self.set(rows)
        return removed

    def best(self, embedding: np.ndarray, exclude: str | None = None) -> Match | None:
        """Best person (and the runner-up's score), regardless of threshold."""
        ids, names, matrix = self._state
        if not ids:
            return None
        v = np.asarray(embedding, dtype=np.float32).flatten()
        v = v / (np.linalg.norm(v) + 1e-9)
        sims = matrix @ v
        per_person: dict[str, float] = {}
        for pid, s in zip(ids, sims.tolist()):
            if pid != exclude and s > per_person.get(pid, -1.0):
                per_person[pid] = s
        if not per_person:
            return None
        ranked = sorted(per_person.items(), key=lambda kv: kv[1], reverse=True)
        pid, score = ranked[0]
        runner = ranked[1][1] if len(ranked) > 1 else 0.0
        return Match(person_id=pid, name=names[pid], similarity=float(score), runner_up=float(runner))

    def match(self, embedding: np.ndarray, threshold: float, margin: float = 0.0) -> Match | None:
        m = self.best(embedding)
        if m is None or m.similarity < threshold or m.margin < margin:
            return None
        return m

    # persistence (local mode, and the API-mode offline cache) -----------------
    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = [
            {"person_id": pid, "name": self._names[pid], "embedding": self._matrix[i].tolist()}
            for i, pid in enumerate(self._ids)
        ]
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, path)  # atomic: a crash never leaves a half-written gallery
        try:
            os.chmod(path, 0o600)  # biometric data: owner-only
        except OSError:
            pass

    @classmethod
    def load(cls, path: Path) -> "Gallery":
        g = cls()
        if path.exists():
            data = json.loads(path.read_text())
            g.set([(d["person_id"], d["name"], np.array(d["embedding"])) for d in data])
        return g
