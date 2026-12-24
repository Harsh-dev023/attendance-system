import threading
import time

import numpy as np

from worker.camera.source import VideoSource


class FakeCap:
    """Gives `good` frames, then stalls (read fails) until reopened."""

    opened = 0

    def __init__(self, good):
        FakeCap.opened += 1
        self.good, self.released = good, False

    def isOpened(self):
        return not self.released

    def read(self):
        if self.good > 0:
            self.good -= 1
            time.sleep(0.005)
            return True, np.zeros((4, 4, 3), np.uint8)
        time.sleep(0.01)
        return False, None

    def release(self):
        self.released = True


def test_live_source_reconnects_after_stall_and_cleans_up(monkeypatch):
    FakeCap.opened = 0
    src = VideoSource("rtsp://cam/stream", stall_timeout_s=0.2)
    caps = []

    def fake_open(self):
        self.cap = FakeCap(good=5)
        caps.append(self.cap)
        return True

    monkeypatch.setattr(VideoSource, "open", fake_open)
    got = 0
    for _ in src.frames():
        got += 1
        if src.stats.reconnects >= 1 and got >= 6:
            break
    assert got >= 6 and src.stats.reconnects >= 1 and FakeCap.opened >= 2
    assert "no frames" in src.stats.last_error
    time.sleep(0.1)
    assert all(c.released for c in caps)  # no leaked captures
    assert not any(t.name == "frame-grabber" and t.is_alive() for t in threading.enumerate())


def test_stop_unblocks_a_waiting_consumer(monkeypatch):
    src = VideoSource("rtsp://cam/stream", stall_timeout_s=60)
    monkeypatch.setattr(VideoSource, "open", lambda self: setattr(self, "cap", FakeCap(good=0)) or True)
    threading.Timer(0.3, src.stop).start()
    t0 = time.time()
    assert list(src.frames()) == []
    assert time.time() - t0 < 3
