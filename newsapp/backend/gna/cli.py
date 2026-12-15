"""Command line: python -m gna.cli <command>

  create-admin     create the administrator from ADMIN_EMAIL / ADMIN_PASSWORD in .env
  sync-calendar    load the official schedule and this week's feed into the database
  run EVENT_KEY    run the research for one event now (e.g. CPI-20270113)
  tick             one scheduler pass
"""
from __future__ import annotations

import sys

from sqlalchemy import select

from gna import service
from gna.config import get_settings
from gna.db import SessionLocal
from gna.models import CalendarEvent, Role, Status, User, utcnow
from gna.security import hash_password, password_problems


def create_admin() -> int:
    s = get_settings()
    if not s.admin_email or not s.admin_password:
        print("Set ADMIN_EMAIL and ADMIN_PASSWORD in .env first.")
        return 1
    db = SessionLocal()
    email = s.admin_email.lower()
    u = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if u is None:
        u = User(email=email, name="Administrator", password_hash=hash_password(s.admin_password))
        db.add(u)
        print(f"Created administrator {email}")
    else:
        u.password_hash = hash_password(s.admin_password)
        u.token_version += 1
        print(f"Updated administrator {email} (password reset, other sessions signed out)")
    u.role, u.status, u.status_changed_at = Role.ADMIN, Status.APPROVED, utcnow()
    service.audit(db, None, "admin_bootstrap", email)
    db.commit()
    problem = password_problems(s.admin_password)
    if problem:
        print(f"WARNING: weak admin password. {problem} Change it in the dashboard (Account > Change password).")
    print("Now remove ADMIN_PASSWORD from .env.")
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    cmd = argv[0]
    if cmd == "create-admin":
        return create_admin()
    db = SessionLocal()
    if cmd == "sync-calendar":
        print(service.sync_calendar(db))
    elif cmd == "tick":
        print(service.tick(db))
    elif cmd == "run" and len(argv) == 2:
        row = db.execute(select(CalendarEvent).where(CalendarEvent.key == argv[1])).scalar_one_or_none()
        if row is None:
            print("No such event. Run sync-calendar first.")
            return 1
        sig = service.run_research(db, row, "manual")
        print(sig.state.value, sig.decision, sig.headline or sig.error)
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
