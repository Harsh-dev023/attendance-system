"""Real models, real photos. Skipped unless the models and test photos are present."""
import uuid
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.config import get_settings
from app.main import app
from app.routes.persons import engine_dep

from .conftest import person

FIX = Path(__file__).parent / "fixtures" / "faces"
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (FIX / "lena.jpg").exists(), reason="run scripts/fetch_test_faces.py"),
    pytest.mark.skipif(not (get_settings().models_dir / "face_recognition_sface_2021dec.onnx").exists(),
                       reason="run python -m app.download_models"),
]


def jpg(img) -> bytes:
    return cv2.imencode(".jpg", img)[1].tobytes()


@pytest.fixture()
def real(admin):
    app.dependency_overrides.pop(engine_dep, None)  # use the real engine
    return admin


@pytest.fixture()
def lena():
    return cv2.imread(str(FIX / "lena.jpg"))


def test_enrolment_quality_checks(real, lena):
    p = person(real)
    messi = (FIX / "messi5.jpg").read_bytes()
    r = real.post(f"/api/persons/{p['id']}/faces", files=[
        ("photos", ("lena.jpg", jpg(lena), "image/jpeg")),
        ("photos", ("small.jpg", messi, "image/jpeg")),
        ("photos", ("dark.jpg", jpg((lena * 0.25).astype(np.uint8)), "image/jpeg")),
        ("photos", ("two.jpg", jpg(np.hstack([lena, lena])), "image/jpeg")),
    ]).json()
    assert r["faces_added"] == 1
    errs = " ".join(r["errors"])
    assert "move closer" in errs and "Too dark" in errs and "one person at a time" in errs


def test_kiosk_recognises_and_flags_a_photo(real, lena):
    real.post("/api/cameras", json={"name": "door-kiosk", "kind": "kiosk"})
    p = person(real)
    real.post(f"/api/persons/{p['id']}/faces", files=[("photos", ("a.jpg", jpg(cv2.flip(lena, 1)), "image/jpeg"))])
    sid = uuid.uuid4().hex

    def send(img):
        r = real.post("/api/kiosk/frame", data={"camera_name": "door-kiosk", "session_id": sid},
                      files={"image": ("f.jpg", jpg(img), "image/jpeg")})
        assert r.status_code == 200, r.text
        return r.json()

    assert send(np.full((480, 640, 3), 90, np.uint8))["state"] == "scanning"
    assert send(np.hstack([lena, lena]))["message"] == "One person at a time"
    small = np.full((720, 960, 3), 60, np.uint8)
    small[260:450, 380:570] = cv2.resize(lena, (190, 190))  # face about 55 px: found, but too far away
    far = send(small)
    assert far["state"] == "adjust" and far["message"].startswith("Face too small"), far

    canvas = np.full((600, 800, 3), 60, np.uint8)

    def frame(i):  # the same printed photo, moved a little each frame
        f = canvas.copy()
        f[40:552, 100 + i % 10 * 3:612 + i % 10 * 3] = lena
        return f

    states = [send(frame(i)) for i in range(3)]
    assert [s["state"] for s in states] == ["verifying", "verifying", "challenge"], states
    assert states[-1]["name"] == "Asha" and "turn your head" in states[-1]["message"]
    # A flat photo can't turn its head: the challenge runs out and the check-in is flagged.
    out = None
    for i in range(3, 60):
        out = send(frame(i))
        if out["state"] != "challenge":
            break
    assert out["state"] == "recognized" and out["liveness"] == "suspected", out
    assert "flagged" in out["message"]
    assert send(frame(0))["state"] in ("recognized", "already")  # shown again, not recorded again
    events = real.get("/api/attendance/events").json()
    assert sum(e["result"] == "checked_in" for e in events) == 1


def test_kiosk_enforce_blocks_failed_challenge(real, lena, settings, monkeypatch):
    monkeypatch.setattr(settings, "liveness_action", "enforce")
    monkeypatch.setattr(settings, "challenge_max_frames", 4)
    p = person(real)
    real.post(f"/api/persons/{p['id']}/faces", files=[("photos", ("a.jpg", jpg(cv2.flip(lena, 1)), "image/jpeg"))])
    sid = uuid.uuid4().hex
    out = None
    for _ in range(12):
        out = real.post("/api/kiosk/frame", data={"camera_name": "k1", "session_id": sid},
                        files={"image": ("f.jpg", jpg(lena), "image/jpeg")}).json()
        if out["state"] not in ("verifying", "challenge"):
            break
    assert out["state"] == "spoof", out


def test_kiosk_requires_kiosk_or_admin_role(client):
    r = client.post("/api/kiosk/frame", data={"camera_name": "k", "session_id": "x" * 10},
                    files={"image": ("f.jpg", b"x", "image/jpeg")})
    assert r.status_code == 401
