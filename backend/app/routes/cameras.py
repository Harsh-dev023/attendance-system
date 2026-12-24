from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import Camera, User
from ..repositories import cameras as repo
from ..schemas import CameraIn, CameraKeyOut, CameraOut
from ..security import hash_key, new_camera_key, require_admin, require_staff
from ..services import audit
from ..utils.time import now_local

router = APIRouter(prefix="/cameras", tags=["cameras"])


def out(c: Camera) -> CameraOut:
    cutoff = now_local() - timedelta(seconds=get_settings().camera_offline_after_s)
    return CameraOut.model_validate(c).model_copy(update={"online": bool(c.last_seen and c.last_seen >= cutoff)})


def _get(db: Session, camera_id: int) -> Camera:
    c = db.get(Camera, camera_id)
    if not c:
        raise HTTPException(404, "Camera not found")
    return c


@router.get("", response_model=list[CameraOut])
def list_cameras(db: Session = Depends(get_db), _=Depends(require_staff)):
    return [out(c) for c in repo.list_cameras(db)]


@router.post("", response_model=CameraOut, status_code=201)
def create_camera(body: CameraIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    c = Camera(**body.model_dump())
    db.add(c)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A camera with that name exists")
    audit.log(db, audit.actor_of(admin), "manual", "camera_create", new=body.model_dump())
    db.commit()
    return out(c)


@router.patch("/{camera_id}", response_model=CameraOut)
def update_camera(camera_id: int, body: CameraIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    c = _get(db, camera_id)
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    try:
        audit.log(db, audit.actor_of(admin), "manual", "camera_update", new=body.model_dump())
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A camera with that name exists")
    return out(c)


@router.post("/{camera_id}/key", response_model=CameraKeyOut)
def rotate_key(camera_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Issues a new key for this camera's worker. The old key stops working. The key is shown only once."""
    c = _get(db, camera_id)
    key = new_camera_key()
    c.api_key_hash, c.api_key_prefix = hash_key(key), key[:10]
    audit.log(db, audit.actor_of(admin), "manual", "camera_key_issued", new={"camera": c.name})
    db.commit()
    return CameraKeyOut(camera_id=c.id, api_key=key)


@router.delete("/{camera_id}/key", status_code=204)
def revoke_key(camera_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    c = _get(db, camera_id)
    c.api_key_hash = c.api_key_prefix = None
    audit.log(db, audit.actor_of(admin), "manual", "camera_key_revoked", new={"camera": c.name})
    db.commit()


@router.delete("/{camera_id}", status_code=204)
def delete_camera(camera_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    c = _get(db, camera_id)
    audit.log(db, audit.actor_of(admin), "manual", "camera_delete", old={"name": c.name})
    db.delete(c)
    db.commit()
