from datetime import datetime
import os
import tempfile
from pathlib import Path

import numpy as np
import pytest

_tmp = Path(tempfile.mkdtemp())
os.environ.update({
    "DATABASE_URL": f"sqlite:///{_tmp / 'test.db'}",
    "DB_INIT": "create",
    "MEDIA_DIR": str(_tmp / "media"),
    "WORKER_API_KEY": "test-key",
    "ADMIN_PASSWORD": "secret-password",
    "ON_TIME_UNTIL": "09:30",
    "LATE_AFTER": "09:30",
    "LATE_UNTIL": "12:00",
    "COOLDOWN_MINUTES": "10",
    "LIVENESS_ACTION": "flag",
    "REQUIRE_CONSENT": "true",
})

from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.routes.persons import engine_dep  # noqa: E402
from app.security import login_limiter  # noqa: E402
from app.services.face_engine import PhotoRejected  # noqa: E402
from app.services.gallery import gallery_cache  # noqa: E402
from app.services.quality import Quality  # noqa: E402

WORKER = {"X-Worker-Key": "test-key"}


def vec_for(data: bytes) -> np.ndarray:
    v = np.random.default_rng(sum(data)).normal(size=128).astype(np.float32)
    return v / np.linalg.norm(v)


class FakeEngine:
    """Photo bytes decide the outcome: b'no-face'/b'blurry' are rejected, anything else is a face
    whose embedding is seeded by the bytes, so equal bytes give equal embeddings."""

    def enrol_photo(self, data: bytes):
        if data == b"no-face":
            raise PhotoRejected(["no_face"])
        if data == b"blurry":
            raise PhotoRejected(["blurry"])
        return vec_for(data), Quality(ok=True, score=0.8)


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    login_limiter._fails.clear()
    gallery_cache.version = None
    app.dependency_overrides[engine_dep] = lambda: FakeEngine()
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def login(c, username="admin", password="secret-password"):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return c


@pytest.fixture()
def admin(client):
    return login(client)


@pytest.fixture()
def settings():
    return get_settings()


def person(c, code="E1", name="Asha", consent=True, **kw):
    r = c.post("/api/persons", json={"name": name, "employee_code": code, "consent_given": consent,
                                     "consent_by": "self" if consent else None, **kw})
    assert r.status_code == 201, r.text
    # Tests mark attendance on past days, so pretend everyone was enrolled long ago
    # (days before enrolment are left out of attendance: see test_days_before_enrolment_dont_count).
    with engine.begin() as conn:
        conn.execute(text("UPDATE persons SET created_at = :t WHERE id = :id"),
                     {"t": datetime(2020, 1, 1), "id": r.json()["id"]})
    return r.json()


def event(c, pid, ts, sim=0.7, cam="gate", headers=WORKER, **kw):
    r = c.post("/api/worker/events", headers=headers,
               json={"camera_name": cam, "person_id": None if pid is None else str(pid), "similarity": sim,
                     "timestamp": ts, **kw})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def photo(name: str, data: bytes, ctype="image/jpeg"):
    return ("photos", (name, data, ctype))
