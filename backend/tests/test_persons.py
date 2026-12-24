import json

from .conftest import WORKER, person, photo, vec_for


def test_create_validation_and_duplicates(admin):
    assert admin.post("/api/persons", json={"name": "A"}).status_code == 422  # missing ID
    assert admin.post("/api/persons", json={"name": "  ", "employee_code": "E1"}).status_code == 422
    assert admin.post("/api/persons", json={"name": "A", "employee_code": "E1", "group_id": 999}).status_code == 422
    person(admin)
    assert admin.post("/api/persons", json={"name": "B", "employee_code": "E1"}).status_code == 409


def test_crud_search_and_delete(admin):
    p = person(admin)
    assert admin.patch(f"/api/persons/{p['id']}", json={"department": "Ops"}).json()["department"] == "Ops"
    assert [x["name"] for x in admin.get("/api/persons?search=ash").json()] == ["Asha"]
    assert admin.delete(f"/api/persons/{p['id']}").status_code == 204
    assert admin.get("/api/persons").json() == []


def test_consent_required_before_photos(admin):
    p = person(admin, consent=False)
    r = admin.post(f"/api/persons/{p['id']}/faces", files=[photo("a.jpg", b"photo-1")])
    assert r.status_code == 409
    admin.patch(f"/api/persons/{p['id']}", json={"consent_given": True, "consent_by": "Parent: R. Rao"})
    assert admin.post(f"/api/persons/{p['id']}/faces", files=[photo("a.jpg", b"photo-1")]).status_code == 200
    got = admin.get(f"/api/persons/{p['id']}").json()
    assert got["consent_by"] == "Parent: R. Rao" and got["consent_at"]
    # can't withdraw consent while face data exists
    assert admin.patch(f"/api/persons/{p['id']}", json={"consent_given": False}).status_code == 409


def test_photo_rejections(admin, settings, monkeypatch):
    p = person(admin)
    monkeypatch.setattr(settings, "max_photo_mb", 1)
    r = admin.post(f"/api/persons/{p['id']}/faces", files=[
        photo("good.jpg", b"photo-1"),
        photo("noface.jpg", b"no-face"),
        photo("blur.jpg", b"blurry"),
        photo("doc.pdf", b"%PDF", "application/pdf"),
        photo("huge.jpg", b"x" * (1024 * 1024 + 10)),
        photo("again.jpg", b"photo-1"),  # identical to the first: adds nothing
    ])
    body = r.json()
    assert r.status_code == 200 and body["faces_added"] == 1
    joined = " ".join(body["errors"])
    for text in ("No face", "Blurry", "Not a readable image", "too large", "almost identical"):
        assert text in joined, text


def test_all_bad_photos_is_422(admin):
    p = person(admin)
    r = admin.post(f"/api/persons/{p['id']}/faces", files=[photo("a.jpg", b"no-face")])
    assert r.status_code == 422


def test_warns_when_photo_matches_someone_else(admin):
    a = person(admin, "E1", "Asha")
    b = person(admin, "E2", "Ravi")
    admin.post(f"/api/persons/{a['id']}/faces", files=[photo("a.jpg", b"same-face")])
    r = admin.post(f"/api/persons/{b['id']}/faces", files=[photo("b.jpg", b"same-face")]).json()
    assert r["faces_added"] == 1 and "Asha" in r["warnings"][0]


def test_gallery_and_deactivation(admin):
    p = person(admin)
    admin.post(f"/api/persons/{p['id']}/faces", files=[photo("a.jpg", b"photo-1")])
    assert admin.get("/api/worker/gallery").status_code == 401
    g = admin.get("/api/worker/gallery", headers=WORKER).json()
    assert g["entries"][0]["person_id"] == str(p["id"])
    admin.patch(f"/api/persons/{p['id']}", json={"active": False})
    g2 = admin.get("/api/worker/gallery", headers=WORKER).json()
    assert g2["entries"] == [] and g2["version"] != g["version"]


def test_embeddings_never_in_admin_responses(admin):
    p = person(admin)
    admin.post(f"/api/persons/{p['id']}/faces", files=[photo("a.jpg", b"photo-1")])
    for url in ("/api/persons", f"/api/persons/{p['id']}", f"/api/persons/{p['id']}/faces",
                f"/api/persons/{p['id']}/export", "/api/audit", "/api/attendance/day"):
        text = admin.get(url).text
        assert "vector" not in text and "embedding" not in text, url
        first = f"{float(vec_for(b'photo-1')[0]):.6f}"[:7]
        assert first not in text, url


def test_photo_served_and_encrypted_at_rest(admin, settings, monkeypatch, tmp_path):
    from cryptography.fernet import Fernet

    monkeypatch.setattr(settings, "photo_encryption_key", Fernet.generate_key().decode())
    p = person(admin)
    admin.post(f"/api/persons/{p['id']}/faces", files=[photo("a.jpg", b"photo-bytes")])
    face = admin.get(f"/api/persons/{p['id']}/faces").json()[0]
    from app.database import SessionLocal
    from app.models import FaceEmbedding
    with SessionLocal() as db:
        f = db.get(FaceEmbedding, face["id"])
        assert f.encrypted and b"photo-bytes" not in open(f.image_path, "rb").read()
    r = admin.get(f"/api/persons/{p['id']}/faces/{face['id']}/photo")
    assert r.content == b"photo-bytes" and r.headers["cache-control"] == "private, no-store"


def test_export_person_data(admin):
    p = person(admin)
    data = json.loads(admin.get(f"/api/persons/{p['id']}/export").content)
    assert data["person"]["employee_code"] == "E1" and "audit_log" in data


def test_bulk_import(admin):
    csv_data = ("employee_code,name,group,person_type,consent_given,consent_by\n"
                "S1,Asha Rao,Grade 8-B,student,yes,Parent\n"
                "S2,Ravi K,Grade 8-B,student,no,\n"
                ",Missing ID,,,,\n"
                "T1,Mrs Iyer,Staff,staff,yes,self\n").encode()
    r = admin.post("/api/persons/import", files=[
        ("csv_file", ("people.csv", csv_data, "text/csv")),
        photo("S1.jpg", b"s1-a"), photo("S1_2.jpg", b"s1-b"),
        photo("S2.jpg", b"s2-a"),  # no consent: rejected
        photo("ZZ9.jpg", b"zz"),  # unknown ID
    ])
    body = r.json()
    assert r.status_code == 200, body
    assert (body["created"], body["faces_added"]) == (3, 2)
    errs = " ".join(body["errors"])
    assert "line 4" in errs and "S2" in errs and "ZZ9" in errs
    groups = {g["name"]: g["member_count"] for g in admin.get("/api/groups").json()}
    assert groups == {"Grade 8-B": 2, "Staff": 1}
