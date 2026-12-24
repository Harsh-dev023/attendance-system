from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..repositories import cameras as cam_repo
from ..security import require_kiosk
from ..services import kiosk
from ..services.face_engine import PhotoRejected
from .persons import engine_dep

router = APIRouter(prefix="/kiosk", tags=["kiosk"])
MAX_FRAME = 2 * 1024 * 1024


@router.post("/frame")
async def frame(camera_name: str = Form(..., pattern=r"^[A-Za-z0-9_.-]{1,120}$"),
                session_id: str = Form(..., min_length=8, max_length=64),
                image: UploadFile = File(...), db: Session = Depends(get_db), engine=Depends(engine_dep),
                _: User = Depends(require_kiosk)):
    data = await image.read(MAX_FRAME + 1)
    if len(data) > MAX_FRAME:
        raise HTTPException(413, "Frame too large: send a smaller JPEG")
    cam = cam_repo.get_or_create(db, camera_name, kind="kiosk")
    try:
        return kiosk.handle_frame(db, engine, cam, session_id, data)
    except PhotoRejected:
        raise HTTPException(422, "Not a readable image")
