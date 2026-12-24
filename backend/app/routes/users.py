from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Group, User
from ..schemas import UserIn, UserOut, UserUpdate
from ..security import hash_password, require_admin, validate_password
from ..services import audit
from .auth import user_out

router = APIRouter(prefix="/users", tags=["users"])


def _groups(db: Session, ids: list[int]) -> list[Group]:
    groups = list(db.scalars(select(Group).where(Group.id.in_(ids)))) if ids else []
    if len(groups) != len(set(ids)):
        raise HTTPException(422, "Unknown group in group_ids")
    return groups


@router.get("", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _=Depends(require_admin)):
    return [user_out(u) for u in db.scalars(select(User).order_by(User.username))]


@router.post("", response_model=UserOut, status_code=201)
def create_user(body: UserIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    validate_password(body.password)
    u = User(username=body.username, password_hash=hash_password(body.password), role=body.role, email=body.email,
             groups=_groups(db, body.group_ids))
    db.add(u)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "That username is taken")
    audit.log(db, audit.actor_of(admin), "manual", "user_create", new={"username": u.username, "role": u.role})
    db.commit()
    return user_out(u)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    data = body.model_dump(exclude_unset=True)
    demoting = ("role" in data and data["role"] != "admin") or data.get("active") is False
    if u.role == "admin" and demoting and _admin_count(db) <= 1:
        raise HTTPException(409, "Keep at least one active admin")
    if "password" in data and data["password"]:
        validate_password(data.pop("password"))
        u.password_hash = hash_password(body.password)
        u.token_version += 1
    data.pop("password", None)
    if "group_ids" in data:
        u.groups = _groups(db, data.pop("group_ids") or [])
    if "role" in data or data.get("active") is False:
        u.token_version += 1  # permissions changed: make them sign in again
    for k, v in data.items():
        setattr(u, k, v)
    audit.log(db, audit.actor_of(admin), "manual", "user_update", new={"username": u.username, **{
        k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "password"}})
    db.commit()
    return user_out(u)


@router.delete("/{user_id}", status_code=204)
def delete_user(user_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    if u.id == admin.id:
        raise HTTPException(409, "You can't delete your own account")
    if u.role == "admin" and _admin_count(db) <= 1:
        raise HTTPException(409, "Keep at least one active admin")
    audit.log(db, audit.actor_of(admin), "manual", "user_delete", old={"username": u.username})
    db.delete(u)
    db.commit()


def _admin_count(db: Session) -> int:
    return db.scalar(select(func.count(User.id)).where(User.role == "admin", User.active.is_(True))) or 0
