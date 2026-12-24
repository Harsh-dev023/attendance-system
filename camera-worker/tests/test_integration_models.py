"""Runs the real models through the whole worker pipeline on a generated video."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from worker.config import Settings
from worker.recognition import quality as q
from worker.recognition.engine import FaceEngine
from worker.runner import run
from worker.sinks import LocalSink

FIX = Path(__file__).parent / "fixtures" / "faces"
MODELS = Path(__file__).resolve().parent.parent / "models"
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (FIX / "lena.jpg").exists(), reason="run scripts/fetch_test_faces.py"),
    pytest.mark.skipif(not (MODELS / "face_recognition_sface_2021dec.onnx").exists(),
                       reason="run python -m worker download-models"),
]


def make_video(path: Path, lena, messi) -> None:
    W, H = 960, 540
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 15, (W, H))

    def put(img, dx, scale=1.0):
        f = np.full((H, W, 3), 40, np.uint8)
        s = min(400 / img.shape[0], 500 / img.shape[1]) * scale
        im = cv2.resize(img, None, fx=s, fy=s)
        y, x = (H - im.shape[0]) // 2, 100 + dx
        f[y:y + im.shape[0], x:x + im.shape[1]] = im
        return f

    rows = FaceEngine(MODELS).detect(messi, min_size=10)
    x, y, w, h = max(rows, key=lambda f: f.box[2] * f.box[3]).box
    messi_face = messi[max(0, y - h):y + 2 * h, max(0, x - w):x + 2 * w]
    for i in range(30):
        out.write(put(lena, i * 2))
    for _ in range(15):
        out.write(np.full((H, W, 3), 40, np.uint8))
    for i in range(30):
        out.write(put(messi_face, i * 2))
    out.release()


def test_pipeline_recognises_enrolled_and_rejects_stranger(tmp_path):
    lena, messi = cv2.imread(str(FIX / "lena.jpg")), cv2.imread(str(FIX / "messi5.jpg"))
    video = tmp_path / "t.mp4"
    make_video(video, lena, messi)

    s = Settings()
    s.models_dir, s.data_dir, s.source, s.mode = MODELS, tmp_path / "data", str(video), "local"
    engine = FaceEngine(MODELS)
    emb, quality = engine.enrol_image(cv2.flip(lena, 1))  # enrol from a mirrored photo
    assert quality.ok
    sink = LocalSink(s.data_dir, "cam", 5)
    g = sink.load_gallery()
    g.add("EMP001", "Lena", emb)
    g.save(sink.gallery_path)

    stats = run(s, LocalSink(s.data_dir, "cam", 5))
    names = [e["name"] for e in stats["events"]]
    assert names.count("Lena") == 1 and "Unknown face" in names
    assert stats["events"][0]["similarity"] > 0.6
    assert stats["timings"]["detect_ms"] > 0


def test_enrol_quality_rejections():
    engine = FaceEngine(MODELS)
    lena = cv2.imread(str(FIX / "lena.jpg"))
    with pytest.raises(ValueError, match="Too dark"):
        engine.enrol_image((lena * 0.25).astype(np.uint8))
    with pytest.raises(ValueError, match="one person at a time"):
        engine.enrol_image(np.hstack([lena, lena]))
    with pytest.raises(ValueError, match="move closer"):
        engine.enrol_image(cv2.imread(str(FIX / "messi5.jpg")))


def test_pose_estimate_on_real_face():
    engine = FaceEngine(MODELS)
    lena = cv2.imread(str(FIX / "lena.jpg"))
    yaw = q.estimate_pose(engine.detect(lena)[0].raw).yaw
    yaw_mirrored = q.estimate_pose(engine.detect(cv2.flip(lena, 1))[0].raw).yaw
    assert yaw > 0.1 and yaw_mirrored < -0.1  # mirroring flips the direction the head is turned
