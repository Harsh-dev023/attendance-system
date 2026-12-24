from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..database import get_db
from ..models import User
from ..schemas import LoginIn, PasswordChange, TokenOut, UserOut
from ..security import (REFRESH_COOKIE, client_ip, current_user, hash_password, login_limiter, make_token,
                        user_from_token, validate_password, verify_password)
from ..services import audit

router = APIRouter(prefix="/auth", tags=["auth"])


def user_out(u: User) -> UserOut:
    return UserOut.model_validate(u).model_copy(update={"group_ids": [g.id for g in u.groups]})


def _issue(response: Response, user: User, settings: Settings) -> TokenOut:
    access, exp = make_token(user, "access", timedelta(minutes=settings.access_token_minutes), settings)
    refresh, _ = make_token(user, "refresh", timedelta(days=settings.refresh_token_days), settings)
    response.set_cookie(
        REFRESH_COOKIE, refresh, max_age=settings.refresh_token_days * 86400, httponly=True,
        secure=settings.cookie_secure, samesite="strict", path="/api/auth",
    )
    return TokenOut(access_token=access, expires_at=exp, user=user_out(user))


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db),
          settings: Settings = Depends(get_settings)):
    ip = client_ip(request)
    login_limiter.check(ip, body.username, settings)
    user = db.scalar(select(User).where(User.username == body.username))
    if not user or not user.active or not verify_password(body.password, user.password_hash):
        login_limiter.fail(ip, body.username)
        raise HTTPException(401, "Wrong username or password")
    login_limiter.reset(ip, body.username)
    return _issue(response, user, settings)


@router.post("/refresh", response_model=TokenOut)
def refresh(request: Request, response: Response, db: Session = Depends(get_db),
            settings: Settings = Depends(get_settings)):
    token = request.cookies.get(REFRESH_COOKIE)
    user = user_from_token(db, token, "refresh", settings) if token else None
    if not user:
        response.delete_cookie(REFRESH_COOKIE, path="/api/auth")
        raise HTTPException(401, "Session expired: sign in again")
    return _issue(response, user, settings)


@router.post("/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth")


@router.post("/logout-everywhere", status_code=204)
def logout_everywhere(response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    user.token_version += 1
    db.commit()
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user_out(user)


@router.post("/password", status_code=204)
def change_password(body: PasswordChange, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is wrong")
    validate_password(body.new_password)
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1  # signs out other sessions
    audit.log(db, audit.actor_of(user), "manual", "password_change")
    db.commit()
