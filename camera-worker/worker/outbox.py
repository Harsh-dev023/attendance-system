"""A small on-disk queue for events the backend hasn't accepted yet.

Every event gets a UUID when it is created. If the backend is down, events wait
here (they survive a worker restart) and are replayed in order later; the backend
ignores an event_id it has already recorded, so nothing is counted twice.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path


class Outbox:
    def __init__(self, path: Path, max_items: int = 100_000):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.max_items = max_items
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT)")

    def put(self, payload: dict) -> None:
        with self._lock:
            self._db.execute("INSERT INTO outbox (payload) VALUES (?)", (json.dumps(payload),))
            n = self._count()
            if n > self.max_items:  # bounded: drop the oldest rather than fill the disk
                self._db.execute("DELETE FROM outbox WHERE id IN (SELECT id FROM outbox ORDER BY id LIMIT ?)",
                                 (n - self.max_items,))

    def peek(self, limit: int = 50) -> list[tuple[int, dict]]:
        with self._lock:
            rows = self._db.execute("SELECT id, payload FROM outbox ORDER BY id LIMIT ?", (limit,)).fetchall()
        return [(i, json.loads(p)) for i, p in rows]

    def remove(self, item_id: int) -> None:
        with self._lock:
            self._db.execute("DELETE FROM outbox WHERE id = ?", (item_id,))

    def _count(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def __len__(self) -> int:
        with self._lock:
            return self._count()

    def close(self) -> None:
        with self._lock:
            self._db.close()
