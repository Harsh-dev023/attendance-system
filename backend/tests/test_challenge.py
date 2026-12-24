import numpy as np

from app.services.quality import HeadTurnChallenge


def row_with_yaw(yaw: float) -> np.ndarray:
    """A YuNet-style row whose landmarks give the requested yaw ratio."""
    r = np.zeros(15, dtype=np.float32)
    r[:4] = [100, 100, 120, 120]
    r[4:6] = [130, 150]  # right eye
    r[6:8] = [190, 150]  # left eye (eye distance 60)
    r[8:10] = [160 + yaw * 60, 180]  # nose
    r[10:12] = [140, 210]
    r[12:14] = [180, 210]
    return r


def test_passes_with_both_turns_in_order():
    c = HeadTurnChallenge(["left", "right"])
    for y in (0.0, 0.1, 0.3, 0.1, -0.1):
        c.add(row_with_yaw(y))
    assert not c.passed and c.current.direction == "right"
    c.add(row_with_yaw(-0.3))
    assert c.passed and not c.failed


def test_order_matters_and_flat_photo_jitter_fails():
    c = HeadTurnChallenge(["right", "left"], max_frames=20)
    c.add(row_with_yaw(0.4))  # turning the wrong way first doesn't count
    assert c.current.direction == "right"
    # yaw drifting 0.27 -> 0.12, as measured for a photo slid in front of the camera
    for y in np.linspace(0.27, 0.12, 19):
        c.add(row_with_yaw(float(y)))
    assert c.failed and not c.passed
