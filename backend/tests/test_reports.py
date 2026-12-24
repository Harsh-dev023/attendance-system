import io

from openpyxl import load_workbook

from app.database import SessionLocal
from app.services.notifier import LogNotifier, notify_absentees

from .conftest import event, person


def _setup(admin):
    g = admin.post("/api/groups", json={"name": "8-A"}).json()
    a = person(admin, "S1", "Asha", group_id=g["id"])
    b = person(admin, "S2", "Ravi", group_id=g["id"])
    for d in ("01", "02", "03", "04"):
        event(admin, a["id"], f"2026-12-{d}T09:00:00")
        event(admin, a["id"], f"2026-12-{d}T15:00:00")
    event(admin, b["id"], "2026-12-01T10:00:00")
    return g, a, b


def test_summary_absentees_and_history(admin):
    g, a, b = _setup(admin)
    s = admin.get("/api/reports/summary?start=2026-12-01&end=2026-12-07").json()
    assert s["overall"]["expected"] == 10 and s["overall"]["present"] == 5 and s["overall"]["rate"] == 0.5
    assert len(s["by_day"]) == 7 and s["by_group"][0]["group"] == "8-A"
    absent = admin.get("/api/reports/absentees?start=2026-12-01&end=2026-12-07&below=0.75").json()
    assert [x["name"] for x in absent] == ["Ravi"] and absent[0]["rate"] == 0.2
    h = admin.get(f"/api/reports/person/{a['id']}?start=2026-12-01&end=2026-12-07").json()
    assert h["rate"] == 0.8 and h["total_hours"] == 24.0 and h["average_hours"] == 6.0
    assert admin.get("/api/reports/summary?start=2026-12-07&end=2026-12-01").status_code == 400
    assert admin.get("/api/reports/summary?start=2020-01-01&end=2026-12-01").status_code == 400


def test_exports(admin):
    _setup(admin)
    csv = admin.get("/api/reports/export?start=2026-12-01&end=2026-12-02&format=csv")
    lines = csv.content.decode("utf-8-sig").strip().splitlines()
    assert lines[0].startswith("Date,ID,Name") and len(lines) == 5
    x = admin.get("/api/reports/export?start=2026-12-01&end=2026-12-02&format=xlsx")
    wb = load_workbook(io.BytesIO(x.content))
    assert wb["Attendance"].max_row == 5 and wb["Summary"]["A2"].value == "8-A"
    pdf = admin.get("/api/reports/register.pdf?month=2026-12")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert admin.get("/api/reports/register.pdf?month=2026-13").status_code == 422


def test_notify_absentees(admin):
    g, a, b = _setup(admin)
    admin.post("/api/users", json={"username": "teacher1", "password": "password-123", "role": "teacher",
                                   "email": "t@school.test", "group_ids": [g["id"]]})
    from datetime import date
    n = LogNotifier()
    with SessionLocal() as db:
        assert notify_absentees(db, date(2026, 12, 2), n) == 1
    to, subject, body = n.sent[0]
    assert to == "t@school.test" and "Ravi" in body and "Asha" not in body


def test_days_before_enrolment_dont_count(client, admin):
    """Someone enrolled today was not absent for the month before (found in the end-to-end run)."""
    from datetime import date, timedelta

    from app.utils.time import now_local

    r = client.post("/api/persons", json={"name": "New", "employee_code": "NEW1", "consent_given": True,
                                          "consent_by": "self"})
    assert r.status_code == 201
    today = now_local().date()
    start = today - timedelta(days=29)
    summary = client.get(f"/api/reports/summary?start={start}&end={today}").json()
    assert summary["overall"]["absent"] <= 1  # at most today, if the late window has closed
    rows = client.get(f"/api/attendance/day?day={today - timedelta(days=3)}").json()
    assert rows == []
    # A manual mark on an earlier day still shows (records always count).
    earlier = today - timedelta(days=3)
    m = client.put("/api/attendance/manual", json={"person_id": r.json()["id"], "day": str(earlier),
                                                   "status": "present", "check_in": f"{earlier}T08:50:00",
                                                   "reason": "came before enrolment"})
    assert m.status_code == 200 and m.json()["status"] == "present"
    assert isinstance(date.fromisoformat(m.json()["day"]), date)
