"""Request and response shapes. Face embeddings appear only in GalleryOut (camera workers)."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..utils.time import valid_hhmm

Role = Literal["admin", "teacher", "viewer", "kiosk"]
ManualStatus = Literal["present", "late", "absent", "excused"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# Auth & users ------------------------------------------------------------------
class LoginIn(BaseModel):
    username: str
    password: str


class UserOut(ORM):
    id: int
    username: str
    role: str
    email: str | None
    active: bool
    group_ids: list[int] = []


class TokenOut(BaseModel):
    access_token: str
    expires_at: datetime
    user: UserOut


class UserIn(BaseModel):
    username: str = Field(min_length=2, max_length=80, pattern=r"^[A-Za-z0-9_.@-]+$")
    password: str
    role: Role
    email: str | None = None
    group_ids: list[int] = []


class UserUpdate(BaseModel):
    password: str | None = None
    role: Role | None = None
    email: str | None = None
    active: bool | None = None
    group_ids: list[int] | None = None


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


# Groups & holidays ---------------------------------------------------------------
class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["class", "department"] = "class"
    on_time_until: str = "09:00"
    late_until: str = "11:00"
    weekdays: str = Field("01234", pattern=r"^[0-6]{1,7}$")

    @field_validator("on_time_until", "late_until")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        if not valid_hhmm(v):
            raise ValueError("use HH:MM, for example 08:30")
        return v


class GroupOut(ORM):
    id: int
    name: str
    kind: str
    on_time_until: str
    late_until: str
    weekdays: str
    member_count: int = 0


class HolidayIn(BaseModel):
    day: date
    name: str = Field(min_length=1, max_length=120)


class HolidayOut(ORM):
    id: int
    day: date
    name: str


# People --------------------------------------------------------------------------
class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    employee_code: str = Field(min_length=1, max_length=60)
    person_type: Literal["student", "staff"] = "student"
    department: str | None = None
    group_id: int | None = None
    consent_given: bool = False
    consent_by: str | None = None

    @field_validator("name", "employee_code")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class PersonUpdate(BaseModel):
    name: str | None = None
    person_type: Literal["student", "staff"] | None = None
    department: str | None = None
    group_id: int | None = None
    active: bool | None = None
    consent_given: bool | None = None
    consent_by: str | None = None


class PersonOut(ORM):
    id: int
    name: str
    employee_code: str
    person_type: str
    department: str | None
    group_id: int | None
    group_name: str | None = None
    active: bool
    consent_given: bool
    consent_by: str | None
    consent_at: datetime | None
    created_at: datetime
    face_count: int = 0


class FaceOut(ORM):
    id: int
    created_at: datetime
    has_photo: bool
    quality: float | None


class EnrollResult(BaseModel):
    person_id: int
    name: str
    faces_added: int
    errors: list[str] = []
    warnings: list[str] = []


class ImportResult(BaseModel):
    created: int
    updated: int
    faces_added: int
    errors: list[str]
    warnings: list[str]


# Cameras -------------------------------------------------------------------------
class CameraIn(BaseModel):
    name: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.-]+$")
    location: str | None = None
    source: str | None = None
    role: Literal["entry", "exit", "both"] = "both"
    kind: Literal["worker", "kiosk"] = "worker"
    match_threshold: float | None = Field(None, ge=0.2, le=0.9)


class CameraOut(ORM):
    id: int
    name: str
    location: str | None
    source: str | None
    role: str
    kind: str
    match_threshold: float | None
    api_key_prefix: str | None
    stats: dict | None
    last_seen: datetime | None
    online: bool = False


class CameraKeyOut(BaseModel):
    camera_id: int
    api_key: str  # shown once


# Attendance ------------------------------------------------------------------------
class AttendanceOut(BaseModel):
    person_id: int
    name: str
    employee_code: str
    department: str | None
    group: str | None
    person_type: str
    day: date
    status: str  # present | late | absent | excused | holiday | off | pending
    check_in: datetime | None
    check_out: datetime | None
    hours: float | None
    missing_check_out: bool
    camera: str | None
    check_out_camera: str | None
    confidence: float | None
    source: str | None
    note: str | None


class ManualIn(BaseModel):
    person_id: int
    day: date
    status: ManualStatus
    check_in: datetime | None = None
    check_out: datetime | None = None
    reason: str = Field(min_length=3, max_length=300)


class ClearIn(BaseModel):
    person_id: int
    day: date
    reason: str = Field(min_length=3, max_length=300)


class EventOut(BaseModel):
    id: int
    timestamp: datetime
    person_id: int | None
    name: str | None
    camera: str | None
    similarity: float
    result: str
    liveness: str | None


class Summary(BaseModel):
    day: date
    total_people: int
    expected: int
    present: int
    late: int
    absent: int
    excused: int
    pending: int
    unknown_faces: int
    liveness_flags: int
    arrivals_by_hour: dict[int, int]
    cameras_online: int
    cameras_total: int


class AuditOut(ORM):
    id: int
    timestamp: datetime
    actor: str
    source: str
    action: str
    person_id: int | None
    person_name: str | None = None
    day: date | None
    old: dict | None
    new: dict | None
    reason: str | None


# Workers & kiosk ---------------------------------------------------------------------
class WorkerEvent(BaseModel):
    camera_name: str | None = None
    person_id: str | None = None
    similarity: float = Field(0.0, ge=-1, le=1)
    timestamp: datetime | None = None
    event_id: str | None = Field(None, max_length=64)
    liveness: Literal["live", "suspected"] | None = None


class Heartbeat(BaseModel):
    camera_name: str | None = None
    source: str | None = None
    stats: dict | None = None


class GalleryEntry(BaseModel):
    person_id: str
    name: str
    embedding: list[float]


class GalleryOut(BaseModel):
    version: str
    entries: list[GalleryEntry]
