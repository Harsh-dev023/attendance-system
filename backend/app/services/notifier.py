"""Daily absentee summary for class teachers. Off unless SMTP_HOST is set (otherwise it only logs)."""
from __future__ import annotations

import logging
import smtplib
from collections import defaultdict
from datetime import date
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import User
from .reports import grid

log = logging.getLogger(__name__)


class Notifier:
    def send(self, to: str, subject: str, body: str) -> None:
        raise NotImplementedError


class LogNotifier(Notifier):
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append((to, subject, body))
        log.info("Would e-mail %s: %s\n%s", to, subject, body)


class SmtpNotifier(Notifier):
    def send(self, to: str, subject: str, body: str) -> None:
        s = get_settings()
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, subject
        msg.set_content(body)
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
            smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password or "")
            smtp.send_message(msg)


def default_notifier() -> Notifier:
    return SmtpNotifier() if get_settings().smtp_host else LogNotifier()


def notify_absentees(db: Session, day: date, notifier: Notifier | None = None) -> int:
    """E-mails each teacher the absentees in their groups. Returns the number of e-mails sent."""
    notifier = notifier or default_notifier()
    absent_by_group: dict[int, list[str]] = defaultdict(list)
    for c in grid(db, day, day):
        if c.status == "absent" and c.person.group_id:
            absent_by_group[c.person.group_id].append(f"{c.person.name} ({c.person.employee_code})")
    sent = 0
    teachers = db.scalars(select(User).where(User.role == "teacher", User.active.is_(True), User.email.is_not(None)))
    for t in teachers:
        lines = []
        for g in t.groups:
            names = absent_by_group.get(g.id)
            if names:
                lines.append(f"{g.name}: " + ", ".join(sorted(names)))
        if lines:
            notifier.send(t.email, f"Absent on {day.isoformat()}", "\n".join(lines))
            sent += 1
    return sent
