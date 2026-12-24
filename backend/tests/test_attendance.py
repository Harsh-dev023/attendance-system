import threading
from datetime import timedelta

from app.utils.time import now_local

from .conftest import WORKER, event, login, person

# 2026-12-01 is a Tuesday; 2026-12-05/06 are a weekend.


def day_row(c, day, pid=None):
    rows = c.get(f"/api/attendance/day?day={day}").json()
    return rows if pid is None else next(r for r in rows if r["person_id"] == pid)


def test_core_rules(admin):
    p = person(admin)
    pid = p["id"]
    assert event(admin, pid, "2026-12-01T09:00:00") == "checked_in"
    assert event(admin, pid, "2026-12-01T09:05:00") == "duplicate"
    assert event(admin, pid, "2026-12-01T17:30:00") == "checked_out"
    assert event(admin, None, "2026-12-01T10:00:00") == "unknown"
    assert event(admin, pid, "2026-12-02T09:45:00") == "checked_in"  # after 09:30 -> late
    assert event(admin, pid, "2026-12-03T12:30:00") == "checked_in"  # after 12:00 -> absent

    r1 = day_row(admin, "2026-12-01", pid)
    assert r1["status"] == "present" and r1["hours"] == 8.5 and r1["check_out"].startswith("2026-12-01T17:30")
    assert day_row(admin, "2026-12-02", pid)["status"] == "late"
    assert day_row(admin, "2026-12-02", pid)["missing_check_out"] is True
    assert day_row(admin, "2026-12-03", pid)["status"] == "absent"
    assert day_row(admin, "2026-12-04", pid)["status"] == "absent"
    assert day_row(admin, "2026-12-05", pid)["status"] == "off"  # Saturday


def test_timezone_aware_timestamps_are_converted(admin):
    p = person(admin)
    # 03:30 UTC == 09:00 in Asia/Kolkata
    assert event(admin, p["id"], "2026-12-01T03:30:00+00:00") == "checked_in"
    assert day_row(admin, "2026-12-01", p["id"])["check_in"].startswith("2026-12-01T09:00")


def test_inactive_and_unknown_ids(admin):
    p = person(admin)
    admin.patch(f"/api/persons/{p['id']}", json={"active": False})
    assert event(admin, p["id"], "2026-12-01T09:00:00") == "ignored"
    r = admin.post("/api/worker/events", headers=WORKER, json={"camera_name": "g", "person_id": "abc"})
    assert r.status_code == 422


def test_concurrent_first_sightings_make_one_check_in(admin):
    p = person(admin)
    results, codes = [], []

    def hit():
        r = admin.post("/api/worker/events", headers=WORKER, json={
            "camera_name": "gate", "person_id": str(p["id"]), "similarity": 0.7,
            "timestamp": "2026-12-01T09:00:00"})
        codes.append(r.status_code)
        results.append(r.json().get("result"))

    threads = [threading.Thread(target=hit) for _ in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert set(codes) == {200}
    assert results.count("checked_in") == 1 and results.count("duplicate") == 19


def test_event_id_makes_replays_idempotent(admin):
    p = person(admin)
    assert event(admin, p["id"], "2026-12-01T09:00:00", event_id="evt-1") == "checked_in"
    assert event(admin, p["id"], "2026-12-01T17:00:00", event_id="evt-2") == "checked_out"
    assert event(admin, p["id"], "2026-12-01T17:00:00", event_id="evt-2") == "checked_out"  # replay
    events = admin.get("/api/attendance/events").json()
    assert sum(e["result"] == "checked_out" for e in events) == 1
    # an older event delivered late must not move check-out backwards
    assert event(admin, p["id"], "2026-12-01T12:00:00", event_id="evt-3") == "duplicate"
    assert day_row(admin, "2026-12-01", p["id"])["check_out"].startswith("2026-12-01T17:00")


def test_concurrent_same_event_id(admin):
    p = person(admin)
    out = []
    threads = [threading.Thread(target=lambda: out.append(
        event(admin, p["id"], "2026-12-01T09:00:00", event_id="same"))) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert set(out) == {"checked_in"}
    assert len([e for e in admin.get("/api/attendance/events").json()]) == 1


def test_group_windows_holidays_and_weekdays(admin):
    g = admin.post("/api/groups", json={"name": "Grade 8-B", "on_time_until": "08:00", "late_until": "08:45",
                                        "weekdays": "012345"}).json()  # Mon-Sat
    assert admin.post("/api/groups", json={"name": "X", "on_time_until": "09:00", "late_until": "08:00"}
                      ).status_code == 422
    p = person(admin, group_id=g["id"])
    assert event(admin, p["id"], "2026-12-01T08:10:00") == "checked_in"
    assert day_row(admin, "2026-12-01", p["id"])["status"] == "late"
    assert day_row(admin, "2026-12-05", p["id"])["status"] == "absent"  # Saturday is a school day here
    assert day_row(admin, "2026-12-06", p["id"])["status"] == "off"
    admin.post("/api/holidays", json={"day": "2026-12-04", "name": "Founders' Day"})
    assert day_row(admin, "2026-12-04", p["id"])["status"] == "holiday"
    assert admin.post("/api/holidays", json={"day": "2026-12-04", "name": "again"}).status_code == 409


def test_pending_until_late_window_closes(admin):
    p = person(admin)
    today = now_local().date()
    if today.weekday() < 5 and now_local().time().hour < 12:
        assert day_row(admin, today.isoformat(), p["id"])["status"] == "pending"
    tomorrow = (today + timedelta(days=1)).isoformat()
    assert day_row(admin, tomorrow, p["id"])["status"] in ("pending", "off", "holiday")


def test_entry_and_exit_cameras(admin):
    admin.post("/api/cameras", json={"name": "in", "role": "entry"})
    admin.post("/api/cameras", json={"name": "out", "role": "exit"})
    p = person(admin)
    assert event(admin, p["id"], "2026-12-01T09:00:00", cam="in") == "checked_in"
    assert event(admin, p["id"], "2026-12-01T13:00:00", cam="in") == "duplicate"  # entry camera: no check-out
    assert event(admin, p["id"], "2026-12-01T16:00:00", cam="out") == "checked_out"
    row = day_row(admin, "2026-12-01", p["id"])
    assert row["check_out"].startswith("2026-12-01T16:00") and row["check_out_camera"] == "out"
    q = person(admin, "E2", "Ravi")
    assert event(admin, q["id"], "2026-12-01T16:00:00", cam="out") == "checked_out"  # exit with no entry
    assert day_row(admin, "2026-12-01", q["id"])["check_in"] is None


def test_manual_marking_locks_and_audits(admin):
    p = person(admin)
    pid = p["id"]
    body = {"person_id": pid, "day": "2026-12-01", "status": "excused", "reason": "Medical leave"}
    assert admin.put("/api/attendance/manual", json=body).json()["status"] == "excused"
    assert event(admin, pid, "2026-12-01T09:00:00") == "manual_locked"
    assert day_row(admin, "2026-12-01", pid)["source"] == "manual"
    bad = {**body, "status": "present"}
    assert admin.put("/api/attendance/manual", json=bad).status_code == 422  # needs a check-in time
    bad = {**body, "status": "present", "check_in": "2026-12-02T09:00:00"}
    assert admin.put("/api/attendance/manual", json=bad).status_code == 422  # wrong day
    assert admin.put("/api/attendance/manual", json={**body, "reason": ""}).status_code == 422
    future = (now_local().date() + timedelta(days=2)).isoformat()
    assert admin.put("/api/attendance/manual", json={**body, "day": future}).status_code == 422

    assert admin.post("/api/attendance/clear", json={"person_id": pid, "day": "2026-12-01",
                                                     "reason": "Entered by mistake"}).status_code == 204
    assert event(admin, pid, "2026-12-01T09:00:00") == "checked_in"
    actions = [a["action"] for a in admin.get(f"/api/audit?person_id={pid}").json()]
    assert {"manual_set", "manual_delete", "auto_check_in", "person_create"} <= set(actions)
    manual = admin.get("/api/audit?source=manual&action=manual_set").json()[0]
    assert manual["actor"] == "user:admin" and manual["reason"] == "Medical leave"


def test_liveness_flag_vs_enforce(admin, settings, monkeypatch):
    p = person(admin)
    assert event(admin, p["id"], "2026-12-01T09:00:00", liveness="suspected") == "checked_in"
    assert admin.get("/api/attendance/summary?day=2026-12-01").json()["liveness_flags"] == 1
    monkeypatch.setattr(settings, "liveness_action", "enforce")
    q = person(admin, "E2", "Ravi")
    assert event(admin, q["id"], "2026-12-01T09:00:00", liveness="suspected") == "spoof_suspected"
    assert day_row(admin, "2026-12-01", q["id"])["status"] == "absent"


def test_per_camera_keys(admin):
    cam = admin.post("/api/cameras", json={"name": "gate"}).json()
    key = admin.post(f"/api/cameras/{cam['id']}/key").json()["api_key"]
    assert key.startswith("cam_")
    p = person(admin)
    hdr = {"X-Worker-Key": key}
    assert event(admin, p["id"], "2026-12-01T09:00:00", cam=None, headers=hdr) == "checked_in"
    r = admin.post("/api/worker/events", headers=hdr, json={"camera_name": "other", "person_id": str(p["id"])})
    assert r.status_code == 403
    hb = admin.post("/api/worker/heartbeat", headers=hdr, json={"stats": {"fps": 7.5, "bad": {"x": 1}}})
    assert hb.json()["camera"] == "gate"
    cams = admin.get("/api/cameras").json()
    assert cams[0]["stats"] == {"fps": 7.5} and cams[0]["online"] and "api_key_hash" not in cams[0]
    admin.delete(f"/api/cameras/{cam['id']}/key")
    assert admin.get("/api/worker/gallery", headers=hdr).status_code == 401


def test_teacher_sees_only_own_groups(admin):
    g1 = admin.post("/api/groups", json={"name": "8-A"}).json()
    g2 = admin.post("/api/groups", json={"name": "8-B"}).json()
    a = person(admin, "S1", "In Group", group_id=g1["id"])
    b = person(admin, "S2", "Other Group", group_id=g2["id"])
    admin.post("/api/users", json={"username": "teach", "password": "password-123", "role": "teacher",
                                   "group_ids": [g1["id"]]})
    login(admin, "teach", "password-123")
    assert [r["name"] for r in admin.get("/api/attendance/day?day=2026-12-01").json()] == ["In Group"]
    assert [x["name"] for x in admin.get("/api/groups").json()] == ["8-A"]
    assert admin.get(f"/api/attendance/day?day=2026-12-01&group_id={g2['id']}").status_code == 403
    ok = {"person_id": a["id"], "day": "2026-12-01", "status": "excused", "reason": "Sports meet"}
    assert admin.put("/api/attendance/manual", json=ok).status_code == 200
    assert admin.put("/api/attendance/manual", json={**ok, "person_id": b["id"]}).status_code == 403


def test_summary_counts(admin):
    p = person(admin)
    person(admin, "E2", "Ravi")
    event(admin, p["id"], "2026-12-01T09:00:00")
    event(admin, None, "2026-12-01T09:01:00")
    s = admin.get("/api/attendance/summary?day=2026-12-01").json()
    assert (s["present"], s["absent"], s["unknown_faces"], s["cameras_total"]) == (1, 1, 1, 1)
    assert s["arrivals_by_hour"] == {"9": 1}


def test_live_websocket(admin):
    token = admin.headers["Authorization"].split()[1]
    p = person(admin)
    with admin.websocket_connect("/api/ws/live") as ws:
        ws.send_json({"token": token})
        assert ws.receive_json()["type"] == "ready"
        event(admin, p["id"], "2026-12-01T09:00:00")
        msg = ws.receive_json()
        assert msg["event"]["name"] == "Asha" and msg["event"]["result"] == "checked_in"


def test_live_websocket_rejects_bad_token(client):
    with client.websocket_connect("/api/ws/live") as ws:
        ws.send_json({"token": "nope"})
        try:
            ws.receive_json()
            raise AssertionError("should be closed")
        except Exception as e:
            assert not isinstance(e, AssertionError)
