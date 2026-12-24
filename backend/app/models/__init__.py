"""Database tables.

All datetimes are naive local time in settings.timezone: attendance is a local-day idea.
"""
from datetime import date, datetime

from sqlalchemy import (JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, String, Table, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base
from ..utils.time import now_local

user_groups = Table(
    "user_groups",
    Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("group_id", ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True),
)

ROLES = ("admin", "teacher", "viewer", "kiosk")
STATUSES = ("present", "late", "absent", "excused")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="viewer")
    email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Bumped on password change or "sign out everywhere": old tokens stop working.
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_local)
    groups: Mapped[list["Group"]] = relationship(secondary=user_groups)


class Group(Base):
    """A class/section (students) or a department (staff), with its own attendance window."""

    __tablename__ = "groups"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    kind: Mapped[str] = mapped_column(String(20), default="class")  # class | department
    on_time_until: Mapped[str] = mapped_column(String(5))  # "08:00": check-in by then is on time
    late_until: Mapped[str] = mapped_column(String(5))  # "09:00": by then is late, after that absent
    weekdays: Mapped[str] = mapped_column(String(7), default="01234")  # days this group attends
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_local)


class Person(Base):
    __tablename__ = "persons"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    employee_code: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    person_type: Mapped[str] = mapped_column(String(20), default="student")  # student | staff
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id", ondelete="SET NULL"), nullable=True, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    consent_given: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_by: Mapped[str | None] = mapped_column(String(120), nullable=True)  # self, or the guardian's name
    consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_local)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now_local, onupdate=now_local)
    group: Mapped[Group | None] = relationship()
    faces: Mapped[list["FaceEmbedding"]] = relationship(back_populates="person", cascade="all, delete-orphan")


class FaceEmbedding(Base):
    __tablename__ = "face_embeddings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("persons.id", ondelete="CASCADE"), index=True)
    vector: Mapped[list[float]] = mapped_column(JSON)
    quality: Mapped[float | None] = mapped_column(Float, nullable=True)
    image_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    encrypted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_local)
    person: Mapped[Person] = relationship(back_populates="faces")


class Camera(Base):
    __tablename__ = "cameras"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source: Mapped[str | None] = mapped_column(String(200), nullable=True)
    role: Mapped[str] = mapped_column(String(10), default="both")  # entry | exit | both
    kind: Mapped[str] = mapped_column(String(10), default="worker")  # worker | kiosk
    match_threshold: Mapped[float | None] = mapped_column(Float, nullable=True)  # per-camera override
    api_key_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    api_key_prefix: Mapped[str | None] = mapped_column(String(12), nullable=True)
    stats: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # fps, reconnects, last_error...
    last_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_local)


class AttendanceRecord(Base):
    """One row per person per day."""

    __tablename__ = "attendance_records"
    __table_args__ = (UniqueConstraint("person_id", "day", name="uq_person_day"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("persons.id", ondelete="CASCADE"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    check_in: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    check_out: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(20))  # present | late | absent | excused
    source: Mapped[str] = mapped_column(String(10), default="auto")  # auto | manual
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"), nullable=True)
    check_out_camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    person: Mapped[Person] = relationship()
    camera: Mapped[Camera | None] = relationship(foreign_keys=[camera_id])
    check_out_camera: Mapped[Camera | None] = relationship(foreign_keys=[check_out_camera_id])


class RecognitionEvent(Base):
    """Every confirmed sighting reported by a camera, including unknown faces and suspected spoofs."""

    __tablename__ = "recognition_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Client-generated ID so a replayed event (worker offline queue) is counted once.
    event_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, index=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("persons.id", ondelete="SET NULL"), nullable=True)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"), nullable=True)
    similarity: Mapped[float] = mapped_column(Float)
    liveness: Mapped[str | None] = mapped_column(String(12), nullable=True)  # live | suspected | None (not checked)
    # checked_in | checked_out | duplicate | unknown | ignored | spoof_suspected | manual_locked
    result: Mapped[str] = mapped_column(String(20))
    person: Mapped[Person | None] = relationship()
    camera: Mapped[Camera | None] = relationship()


class Holiday(Base):
    __tablename__ = "holidays"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day: Mapped[date] = mapped_column(Date, unique=True)
    name: Mapped[str] = mapped_column(String(120))


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=now_local, index=True)
    actor: Mapped[str] = mapped_column(String(120))  # "user:alice" or "camera:gate"
    source: Mapped[str] = mapped_column(String(10))  # auto | manual | import | system
    action: Mapped[str] = mapped_column(String(40), index=True)
    person_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    day: Mapped[date | None] = mapped_column(Date, nullable=True)
    old: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    new: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
