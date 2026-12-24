import csv
import json
import io
import re

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import AttendanceRecord, AuditLog, FaceEmbedding, Group, Person, User
from ..repositories import persons as repo
from ..schemas import EnrollResult, FaceOut, ImportResult, PersonIn, PersonOut, PersonUpdate
from ..security import allowed_group_ids, require_admin, require_staff
from ..services import audit, storage
from ..services.enrollment import add_photos
from ..services.face_engine import get_engine
from ..utils.time import now_local
from .common import person_in_scope

router = APIRouter(prefix="/persons", tags=["persons"])


def out(p: Person, n: int) -> PersonOut:
    data = {k: getattr(p, k) for k in PersonOut.model_fields if hasattr(p, k) and k != "group_name"}
    return PersonOut(**data, face_count=n, group_name=p.group.name if p.group else None)


def engine_dep():
    try:
        return get_engine()
    except FileNotFoundError as e:
        raise HTTPException(503, str(e))


def _get(db: Session, person_id: int) -> Person:
    p = repo.get(db, person_id)
    if not p:
        raise HTTPException(404, "Person not found")
    return p


def _check_group(db: Session, group_id: int | None) -> None:
    if group_id is not None and not db.get(Group, group_id):
        raise HTTPException(422, "Unknown group")


def _consent_fields(p: Person, given: bool | None, by: str | None) -> None:
    if given is None:
        return
    if given and not p.consent_given:
        p.consent_at = now_local()
    if not given:
        p.consent_at = None
    p.consent_given = given
    if by is not None:
        p.consent_by = by


@router.get("", response_model=list[PersonOut])
def list_persons(search: str | None = None, group_id: int | None = None, db: Session = Depends(get_db),
                 user: User = Depends(require_staff)):
    return [out(p, n) for p, n in repo.list_persons(db, search, allowed_group_ids(user), group_id)]


@router.post("", response_model=PersonOut, status_code=201)
def create_person(body: PersonIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    _check_group(db, body.group_id)
    data = body.model_dump()
    p = Person(**{k: v for k, v in data.items() if k not in ("consent_given", "consent_by")})
    _consent_fields(p, body.consent_given, body.consent_by)
    db.add(p)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, f"ID {body.employee_code} is already used")
    audit.log(db, audit.actor_of(admin), "manual", "person_create", p.id, new=data)
    db.commit()
    return out(p, 0)


@router.get("/{person_id}", response_model=PersonOut)
def get_person(person_id: int, db: Session = Depends(get_db), user: User = Depends(require_staff)):
    p = person_in_scope(db, user, person_id)
    return out(p, repo.face_count(db, p.id))


@router.patch("/{person_id}", response_model=PersonOut)
def update_person(person_id: int, body: PersonUpdate, db: Session = Depends(get_db),
                  admin: User = Depends(require_admin)):
    p = _get(db, person_id)
    data = body.model_dump(exclude_unset=True)
    if "group_id" in data:
        _check_group(db, data["group_id"])
    _consent_fields(p, data.pop("consent_given", None), data.pop("consent_by", None))
    if body.consent_given is False and get_settings().require_consent and p.faces:
        raise HTTPException(409, "Delete this person's face photos before withdrawing consent")
    for k, v in data.items():
        setattr(p, k, v)
    audit.log(db, audit.actor_of(admin), "manual", "person_update", p.id, new=body.model_dump(exclude_unset=True))
    db.commit()
    return out(p, repo.face_count(db, p.id))


@router.delete("/{person_id}", status_code=204)
def delete_person(person_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Deletes the person, their face data, photos and attendance history."""
    p = _get(db, person_id)
    audit.log(db, audit.actor_of(admin), "manual", "person_delete", p.id,
              old={"name": p.name, "employee_code": p.employee_code})
    db.delete(p)
    db.commit()
    storage.delete_person_files(person_id)


@router.get("/{person_id}/export")
def export_person(person_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Everything stored about one person (for data-access requests). Face embeddings are summarised, not included."""
    p = _get(db, person_id)
    records = db.scalars(select(AttendanceRecord).where(AttendanceRecord.person_id == p.id)
                         .order_by(AttendanceRecord.day))
    logs = db.scalars(select(AuditLog).where(AuditLog.person_id == p.id).order_by(AuditLog.timestamp))
    data = {
        "person": out(p, len(p.faces)).model_dump(mode="json"),
        "face_samples": [{"id": f.id, "created_at": f.created_at.isoformat(), "has_photo": bool(f.image_path)}
                         for f in p.faces],
        "attendance": [{"day": r.day.isoformat(), "status": r.status, "check_in": _iso(r.check_in),
                        "check_out": _iso(r.check_out), "source": r.source, "note": r.note} for r in records],
        "audit_log": [{"timestamp": a.timestamp.isoformat(), "actor": a.actor, "action": a.action,
                       "reason": a.reason} for a in logs],
    }
    audit.log(db, audit.actor_of(admin), "manual", "person_export", p.id)
    db.commit()
    return Response(json.dumps(data, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="person_{p.employee_code}.json"'})


def _iso(dt):
    return dt.isoformat() if dt else None


@router.post("/{person_id}/faces", response_model=EnrollResult)
async def upload_faces(person_id: int, photos: list[UploadFile] = File(...), db: Session = Depends(get_db),
                       engine=Depends(engine_dep), admin: User = Depends(require_admin)):
    p = _get(db, person_id)
    res = await add_photos(db, p, photos, engine, actor=admin)
    if res.added == 0:
        raise HTTPException(422, {"message": "No usable face in the photos", "errors": res.errors})
    return EnrollResult(person_id=p.id, name=p.name, faces_added=res.added, errors=res.errors, warnings=res.warnings)


@router.get("/{person_id}/faces", response_model=list[FaceOut])
def list_faces(person_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    p = _get(db, person_id)
    return [FaceOut(id=f.id, created_at=f.created_at, has_photo=bool(f.image_path), quality=f.quality)
            for f in p.faces]


@router.get("/{person_id}/faces/{face_id}/photo")
def face_photo(person_id: int, face_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    f = db.get(FaceEmbedding, face_id)
    if not f or f.person_id != person_id or not f.image_path:
        raise HTTPException(404, "Photo not found")
    try:
        data = storage.read_photo(f.image_path, f.encrypted)
    except FileNotFoundError:
        raise HTTPException(404, "Photo file is missing")
    except RuntimeError as e:
        raise HTTPException(500, str(e))
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@router.delete("/{person_id}/faces/{face_id}", status_code=204)
def delete_face(person_id: int, face_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    f = db.get(FaceEmbedding, face_id)
    if not f or f.person_id != person_id:
        raise HTTPException(404, "Face not found")
    storage.delete_photo(f.image_path)
    audit.log(db, audit.actor_of(admin), "manual", "face_delete", person_id)
    db.delete(f)
    db.commit()


# Bulk import ---------------------------------------------------------------------
TRUE = {"1", "true", "yes", "y"}
CODE_RE = re.compile(r"^([^_.\s]+)")


@router.post("/import", response_model=ImportResult)
async def bulk_import(request: Request, csv_file: UploadFile = File(...),
                      photos: list[UploadFile] = File(default=[]), db: Session = Depends(get_db),
                      admin: User = Depends(require_admin)):
    """CSV columns: employee_code, name, group, person_type, department, consent_given, consent_by.
    Photos are matched by file name: ABC123.jpg, ABC123_2.jpg ..."""
    raw = (await csv_file.read(5 * 1024 * 1024 + 1))
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, "CSV larger than 5 MB")
    try:
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    except UnicodeDecodeError:
        raise HTTPException(422, "The CSV must be UTF-8")
    if not rows or not {"employee_code", "name"} <= set(rows[0].keys()):
        raise HTTPException(422, "The CSV needs at least the columns employee_code and name")

    created = updated = 0
    errors: list[str] = []
    groups = {g.name: g for g in db.scalars(select(Group))}
    s = get_settings()
    for i, r in enumerate(rows, start=2):
        code, name = (r.get("employee_code") or "").strip(), (r.get("name") or "").strip()
        if not code or not name:
            errors.append(f"line {i}: employee_code and name are required")
            continue
        gname = (r.get("group") or "").strip()
        group = None
        if gname:
            group = groups.get(gname)
            if group is None:
                group = Group(name=gname, on_time_until=s.on_time_until, late_until=s.late_until,
                              weekdays=s.school_days)
                db.add(group)
                db.flush()
                groups[gname] = group
        ptype = (r.get("person_type") or "student").strip().lower()
        if ptype not in ("student", "staff"):
            errors.append(f"line {i}: person_type must be student or staff")
            continue
        p = repo.get_by_code(db, code)
        if p is None:
            p = Person(employee_code=code, name=name)
            db.add(p)
            created += 1
        else:
            updated += 1
        p.name, p.person_type = name, ptype
        p.department = (r.get("department") or "").strip() or None
        p.group_id = group.id if group else p.group_id
        if (r.get("consent_given") or "").strip().lower() in TRUE:
            _consent_fields(p, True, (r.get("consent_by") or "").strip() or None)
    db.flush()
    audit.log(db, audit.actor_of(admin), "import", "bulk_import", new={"created": created, "updated": updated})
    db.commit()

    faces = 0
    warnings: list[str] = []
    by_code: dict[str, list[UploadFile]] = {}
    for ph in photos:
        m = CODE_RE.match(ph.filename or "")
        if m:
            by_code.setdefault(m.group(1), []).append(ph)
        else:
            errors.append(f"{ph.filename}: can't tell whose photo this is from the file name")
    # Load the engine only when there are photos (so a CSV-only import works without the models).
    engine = request.app.dependency_overrides.get(engine_dep, engine_dep)() if by_code else None
    for code, files in by_code.items():
        p = repo.get_by_code(db, code)
        if p is None:
            errors.append(f"{code}: photos given but no such ID in the CSV or database")
            continue
        try:
            res = await add_photos(db, p, files, engine, actor=admin)
        except HTTPException as e:
            errors.append(f"{code}: {e.detail}")
            continue
        faces += res.added
        errors += [f"{code}: {e}" for e in res.errors]
        warnings += [f"{code}: {w}" for w in res.warnings]
    return ImportResult(created=created, updated=updated, faces_added=faces, errors=errors, warnings=warnings)
