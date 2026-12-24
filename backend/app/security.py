"""Authentication and authorisation.

- Dashboard users sign in with a password (scrypt hash). They get a short-lived
  access token (sent as a Bearer header, kept in memory by the dashboard) and a
  long-lived refresh token in an httpOnly cookie.
- Camera workers send X-Worker-Key: a per-camera key (stored as a SHA-256 hash),
  or the shared WORKER_API_KEY if one is configured.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .database import get_db
from .models import Camera, User

bearer = HTTPBearer(auto_error=False)
REFRESH_COOKIE = "att_refresh"


# Passwords -------------------------------------------------------------------
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
    except ValueError:
        return False
    test = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(test.hex(), digest)


def validate_password(password: str) -> None:
    if len(password) < 8:
        raise HTTPException(422, "Password must be at least 8 characters")


# Tokens ----------------------------------------------------------------------
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _sign(payload: bytes, key: str) -> str:
    return _b64(hmac.new(key.encode(), payload, hashlib.sha256).digest())


def make_token(user: User, kind: str, ttl: timedelta, settings: Settings) -> tuple[str, datetime]:
    exp = datetime.now(timezone.utc) + ttl
    payload = json.dumps(
        {"sub": user.id, "typ": kind, "ver": user.token_version, "exp": int(exp.timestamp())}
    ).encode()
    return f"{_b64(payload)}.{_sign(payload, settings.secret_key)}", exp


def read_token(token: str, kind: str, settings: Settings) -> dict | None:
    try:
        body, sig = token.split(".", 1)
        payload = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        if not hmac.compare_digest(sig, _sign(payload, settings.secret_key)):
            return None
        data = json.loads(payload)
    except (ValueError, TypeError, json.JSONDecodeError):
        return None
    if data.get("typ") != kind or data.get("exp", 0) < time.time():
        return None
    return data


def user_from_token(db: Session, token: str, kind: str, settings: Settings) -> User | None:
    data = read_token(token, kind, settings)
    if not data:
        return None
    user = db.get(User, data["sub"])
    if not user or not user.active or user.token_version != data.get("ver"):
        return None
    return user


# Login rate limiting ---------------------------------------------------------
class LoginLimiter:
    """Blocks a username/IP pair after too many failures in a time window (per process)."""

    def __init__(self) -> None:
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _key(self, ip: str, username: str) -> str:
        return f"{ip}|{username.lower()}"

    def check(self, ip: str, username: str, settings: Settings) -> None:
        now = time.time()
        with self._lock:
            fails = [t for t in self._fails.get(self._key(ip, username), []) if now - t < settings.login_window_s]
            self._fails[self._key(ip, username)] = fails
            if len(fails) >= settings.login_max_failures:
                wait = int(settings.login_window_s - (now - fails[0])) + 1
                raise HTTPException(429, f"Too many failed sign-ins. Try again in {wait} s.")

    def fail(self, ip: str, username: str) -> None:
        with self._lock:
            self._fails.setdefault(self._key(ip, username), []).append(time.time())

    def reset(self, ip: str, username: str) -> None:
        with self._lock:
            self._fails.pop(self._key(ip, username), None)


login_limiter = LoginLimiter()


# Dependencies ----------------------------------------------------------------
def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    user = user_from_token(db, creds.credentials, "access", settings) if creds else None
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in", headers={"WWW-Authenticate": "Bearer"})
    return user


def require_roles(*roles: str):
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You don't have permission for this")
        return user

    return dep


require_admin = require_roles("admin")
require_staff = require_roles("admin", "teacher", "viewer")  # anyone who can read reports
require_editor = require_roles("admin", "teacher")  # can mark attendance manually
require_kiosk = require_roles("admin", "kiosk")


def allowed_group_ids(user: User) -> set[int] | None:
    """None means every group. Teachers only see their own groups."""
    if user.role == "teacher":
        return {g.id for g in user.groups}
    return None


# Camera workers --------------------------------------------------------------
def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_camera_key() -> str:
    return "cam_" + secrets.token_urlsafe(32)


@dataclass
class WorkerAuth:
    camera: Camera | None  # set when a per-camera key was used


def require_worker(
    x_worker_key: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> WorkerAuth:
    if x_worker_key:
        cam = db.scalar(select(Camera).where(Camera.api_key_hash == hash_key(x_worker_key)))
        if cam:
            return WorkerAuth(camera=cam)
        if settings.worker_api_key and secrets.compare_digest(x_worker_key, settings.worker_api_key):
            return WorkerAuth(camera=None)
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad worker key")


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"
