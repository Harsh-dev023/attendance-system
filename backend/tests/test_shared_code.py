"""The backend and camera worker must preprocess and judge faces identically, or embeddings
made at enrolment won't match those made at the camera. They carry copies of the same file."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKER_COPY = ROOT / "camera-worker" / "worker" / "recognition" / "quality.py"


@pytest.mark.skipif(not WORKER_COPY.exists(), reason="camera-worker not checked out next to backend")
def test_quality_module_is_identical_in_backend_and_worker():
    backend = (ROOT / "backend" / "app" / "services" / "quality.py").read_text()
    assert backend == WORKER_COPY.read_text(), "copy camera-worker/worker/recognition/quality.py to backend/app/services/"
