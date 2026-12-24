"""Maintenance commands.

  python -m app.cli create-user alice --role teacher --password '...'
  python -m app.cli purge-inactive            # uses RETENTION_INACTIVE_DAYS
  python -m app.cli notify-absentees [--day 2026-12-22]
"""
import argparse
import getpass
import sys
from datetime import date, timedelta

from sqlalchemy import select

from .config import get_settings
from .database import SessionLocal
from .main import bootstrap_admin, init_db
from .models import Person, User
from .security import hash_password
from .services import audit, storage
from .services.notifier import notify_absentees
from .utils.time import now_local


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("create-user")
    u.add_argument("username")
    u.add_argument("--role", choices=["admin", "teacher", "viewer", "kiosk"], default="admin")
    u.add_argument("--password")
    u.add_argument("--email")
    pi = sub.add_parser("purge-inactive", help="delete people inactive for longer than the retention period")
    pi.add_argument("--days", type=int)
    pi.add_argument("--dry-run", action="store_true")
    n = sub.add_parser("notify-absentees")
    n.add_argument("--day", type=date.fromisoformat)
    args = p.parse_args(argv)

    init_db()
    bootstrap_admin()
    with SessionLocal() as db:
        if args.cmd == "create-user":
            pw = args.password or getpass.getpass("Password: ")
            if len(pw) < 8:
                sys.exit("Password must be at least 8 characters")
            db.add(User(username=args.username, password_hash=hash_password(pw), role=args.role, email=args.email))
            db.commit()
            print(f"Created {args.role} {args.username}")
        elif args.cmd == "purge-inactive":
            days = args.days or get_settings().retention_inactive_days
            cutoff = now_local() - timedelta(days=days)
            people = list(db.scalars(select(Person).where(Person.active.is_(False), Person.updated_at < cutoff)))
            for person in people:
                print(("Would delete" if args.dry_run else "Deleting"), person.employee_code, person.name)
                if not args.dry_run:
                    audit.log(db, "system", "system", "retention_purge", person.id,
                              old={"employee_code": person.employee_code}, reason=f"inactive > {days} days")
                    db.delete(person)
                    storage.delete_person_files(person.id)
            db.commit()
            print(f"{len(people)} people {'would be' if args.dry_run else ''} deleted")
        elif args.cmd == "notify-absentees":
            sent = notify_absentees(db, args.day or now_local().date())
            print(f"Sent {sent} e-mail(s)")


if __name__ == "__main__":
    main()
