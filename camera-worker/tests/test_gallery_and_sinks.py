import csv

import numpy as np
import requests

from worker.camera.presets import build_url
from worker.camera.source import parse_source, redact
from worker.outbox import Outbox
from worker.recognition.gallery import Gallery
from worker.sinks import ApiSink, LocalSink
from worker.tracking.tracker import Confirmed


def _vec(seed):
    return np.random.default_rng(seed).normal(size=128).astype(np.float32)


def test_match_threshold_and_margin():
    g = Gallery()
    a, b = _vec(1), _vec(2)
    g.set([("p1", "Asha", a), ("p2", "Ravi", b)])
    assert g.match(a + 0.1 * _vec(3), threshold=0.5).person_id == "p1"
    assert g.match(_vec(99), threshold=0.5) is None
    # a face halfway between two people: similar to both, so no margin -> no match
    mid = (a / np.linalg.norm(a) + b / np.linalg.norm(b))
    m = g.best(mid)
    assert m.margin < 0.05 and g.match(mid, threshold=0.3, margin=0.05) is None


def test_multiple_samples_save_load_and_remove(tmp_path):
    g = Gallery()
    g.add("p1", "Asha", _vec(1))
    g.add("p1", "Asha", _vec(2))
    g.add("p2", "Ravi", _vec(3))
    assert len(g) == 2 and g.samples == 3
    g.save(tmp_path / "g.json")
    g2 = Gallery.load(tmp_path / "g.json")
    assert g2.match(_vec(2), 0.9).person_id == "p1"
    assert g2.remove("p1") == 2 and len(g2) == 1


def test_local_sink_cooldown(tmp_path):
    sink = LocalSink(tmp_path, "cam", cooldown_minutes=5)
    ev = Confirmed(track_id=1, person_id="p1", name="Asha", similarity=0.8, box=(0, 0, 1, 1))
    assert sink.send(ev) == "checked_in"
    assert sink.send(ev) == "duplicate"
    assert sink.send(Confirmed(2, None, None, 0.0, (0, 0, 1, 1))) == "unknown"
    rows = list(csv.reader(sink.log_path.open()))
    assert len(rows) == 2 and rows[1][2] == "Asha"


def test_outbox_survives_restart_and_is_bounded(tmp_path):
    ob = Outbox(tmp_path / "o.sqlite", max_items=3)
    for i in range(5):
        ob.put({"n": i})
    ob.close()
    ob = Outbox(tmp_path / "o.sqlite", max_items=3)
    assert [p["n"] for _, p in ob.peek()] == [2, 3, 4]


class FakeResponse:
    def __init__(self, status, body=None):
        self.status_code, self._body, self.text = status, body or {}, str(body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def test_api_sink_queues_when_offline_and_replays_in_order(tmp_path, monkeypatch):
    sink = ApiSink("http://backend", "k", "gate", "webcam #0", tmp_path)
    calls, mode = [], {"up": False}

    def post(url, json=None, timeout=None, **kw):
        if not mode["up"]:
            raise requests.ConnectionError("down")
        calls.append(json)
        return FakeResponse(200, {"result": "checked_in"})

    monkeypatch.setattr(sink.session, "post", post)
    for i in range(3):
        assert sink.send(Confirmed(i, f"p{i}", "X", 0.8, (0, 0, 1, 1))) == "queued"
    assert sink.flush() == 0 and sink.pending() == 3  # backend down: nothing lost
    mode["up"] = True
    assert sink.flush() == 3 and sink.pending() == 0
    assert [c["person_id"] for c in calls] == ["p0", "p1", "p2"]
    assert len({c["event_id"] for c in calls}) == 3  # every event has its own ID
    sink.close()


def test_api_sink_drops_events_the_backend_rejects(tmp_path, monkeypatch):
    sink = ApiSink("http://backend", "k", "gate", "x", tmp_path)
    monkeypatch.setattr(sink.session, "post", lambda *a, **k: FakeResponse(422, {"detail": "bad"}))
    sink.send(Confirmed(1, "p1", "X", 0.8, (0, 0, 1, 1)))
    assert sink.flush() == 1 and sink.pending() == 0 and sink.results[-1]["result"] == "rejected_422"
    monkeypatch.setattr(sink.session, "post", lambda *a, **k: FakeResponse(503))
    sink.send(Confirmed(2, "p2", "X", 0.8, (0, 0, 1, 1)))
    assert sink.flush() == 0 and sink.pending() == 1  # server error: kept for retry
    sink.close()


def test_api_sink_falls_back_to_cached_gallery(tmp_path, monkeypatch):
    sink = ApiSink("http://backend", "k", "gate", "x", tmp_path)
    entries = [{"person_id": "1", "name": "Asha", "embedding": _vec(1).tolist()}]
    monkeypatch.setattr(sink.session, "get", lambda *a, **k: FakeResponse(200, {"version": "v1", "entries": entries}))
    assert len(sink.load_gallery()) == 1
    def down(*a, **k):
        raise requests.ConnectionError("down")
    monkeypatch.setattr(sink.session, "get", down)
    g = ApiSink("http://backend", "k", "gate", "x", tmp_path).load_gallery()
    assert g.people == {"1": "Asha"}
    sink.close()


def test_presets_and_redaction():
    assert build_url("hikvision", "10.0.0.5", "admin", "p@ss", 1) == \
        "rtsp://admin:p%40ss@10.0.0.5:554/Streaming/Channels/101"
    assert build_url("hikvision", "10.0.0.5", channel=5, stream="sub").endswith("/Streaming/Channels/502")
    assert build_url("cpplus", "10.0.0.6", "u", "p", 2, "sub").endswith("channel=2&subtype=1")
    assert redact("rtsp://admin:secret@10.0.0.5:554/x") == "rtsp://admin:***@10.0.0.5:554/x"
    assert parse_source("0") == 0 and parse_source("rtsp://x") == "rtsp://x"
