"""Endpoints the camera workers call (X-Worker-Key)."""
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Camera, Person
from ..repositories import cameras as cam_repo
from ..repositories import persons as person_repo
from ..schemas import EnrollResult, GalleryEntry, GalleryOut, Heartbeat, WorkerEvent
from ..security import WorkerAuth, require_worker
from ..services.attendance import process_sighting
from ..services.enrollment import add_photos
from ..utils.time import now_local
from .persons import engine_dep

router = APIRouter(prefix="/worker", tags=["worker"])


def _camera(db: Session, auth: WorkerAuth, name: str | None) -> Camera:
    if auth.camera is not None:
        if name and name != auth.camera.name:
            raise HTTPException(403, f"This key belongs to camera '{auth.camera.name}', not '{name}'")
        return auth.camera
    if not name:
        raise HTTPException(422, "camera_name is required with the shared worker key")
    return cam_repo.get_or_create(db, name)


@router.get("/gallery", response_model=GalleryOut)
def gallery(db: Session = Depends(get_db), _=Depends(require_worker)):
    version, rows = person_repo.gallery(db)
    return GalleryOut(
        version=version,
        entries=[GalleryEntry(person_id=str(p.id), name=p.name, embedding=f.vector) for p, f in rows],
    )


@router.post("/events")
def event(body: WorkerEvent, db: Session = Depends(get_db), auth: WorkerAuth = Depends(require_worker)):
    pid = None
    if body.person_id is not None:
        try:
            pid = int(body.person_id)
        except ValueError:
            raise HTTPException(422, "person_id must be a backend person ID")
    cam = _camera(db, auth, body.camera_name)
    return {"result": process_sighting(db, cam, pid, body.similarity, body.timestamp, body.event_id, body.liveness)}


@router.post("/heartbeat")
def heartbeat(body: Heartbeat, db: Session = Depends(get_db), auth: WorkerAuth = Depends(require_worker)):
    cam = _camera(db, auth, body.camera_name)
    cam.last_seen = now_local()
    if body.source:
        cam.source = body.source
    if body.stats is not None:
        cam.stats = {k: v for k, v in body.stats.items() if isinstance(v, (int, float, str, type(None)))}
    db.commit()
    return {"ok": True, "camera": cam.name, "role": cam.role, "match_threshold": cam.match_threshold}


@router.post("/enroll", response_model=EnrollResult)
async def enroll(
    name: str = Form(...), employee_code: str = Form(...), department: str = Form(""),
    consent_by: str = Form(""), photos: list[UploadFile] = File(...), db: Session = Depends(get_db),
    engine=Depends(engine_dep), auth: WorkerAuth = Depends(require_worker),
):
    """Enrolment from a worker's camera. Requires consent_by (who gave consent) for new people."""
    p = person_repo.get_by_code(db, employee_code)
    if p is None:
        p = Person(name=name, employee_code=employee_code, department=department or None)
        if consent_by:
            p.consent_given, p.consent_by, p.consent_at = True, consent_by, now_local()
        db.add(p)
        db.commit()
    elif consent_by and not p.consent_given:
        p.consent_given, p.consent_by, p.consent_at = True, consent_by, now_local()
        db.commit()
    res = await add_photos(db, p, photos, engine, actor_name=auth.camera.name if auth.camera else "worker")
    return EnrollResult(person_id=p.id, name=p.name, faces_added=res.added, errors=res.errors, warnings=res.warnings)
