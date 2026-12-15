"""Admin API (/api/admin/*). Every route requires an ADMIN token; every change is audited."""
from __future__ import annotations

import datetime as dt
import json
import secrets

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from gna import service
from gna.api import signal_summary
from gna.db import SessionLocal, get_db
from gna.engine.pipeline import STUDY
from gna.events import EventType
from gna.models import (
    DEFAULT_SETTINGS, AuditLog, CalendarEvent, EngineError, LoginEvent, Role, Setting, Signal, SignalState, Status,
    User, utcnow,
)
from gna.security import admin_user, hash_password

router = APIRouter(prefix="/api/admin", dependencies=[Depends(admin_user)])

ACTIONS = {
    "approve": ({Status.PENDING, Status.REJECTED}, Status.APPROVED),
    "reject": ({Status.PENDING}, Status.REJECTED),
    "suspend": ({Status.APPROVED}, Status.SUSPENDED),
    "reactivate": ({Status.SUSPENDED, Status.DEACTIVATED, Status.REJECTED}, Status.APPROVED),
    "deactivate": ({Status.PENDING, Status.APPROVED, Status.SUSPENDED, Status.REJECTED}, Status.DEACTIVATED),
}


def user_row(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role.value, "status": u.status.value,
            "created_at": u.created_at, "status_changed_at": u.status_changed_at, "last_login_at": u.last_login_at,
            "notifications_enabled": u.notifications_enabled}


@router.get("/users")
def users(q: str | None = None, status: Status | None = None, db: Session = Depends(get_db),
          limit: int = Query(200, le=500)) -> list[dict]:
    query = select(User)
    if q:
        like = f"%{q.lower()}%"
        query = query.where(or_(func.lower(User.email).like(like), func.lower(User.name).like(like)))
    if status:
        query = query.where(User.status == status)
    rows = db.execute(query.order_by(User.created_at.desc()).limit(limit)).scalars().all()
    return [user_row(u) for u in rows]


@router.post("/users/{user_id}/{action}")
def user_action(user_id: int, action: str, admin: User = Depends(admin_user), db: Session = Depends(get_db)) -> dict:
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "No such user")
    if u.id == admin.id:
        raise HTTPException(400, "You cannot change your own account here.")
    if action == "reset-access":
        # Signs the user out everywhere and sets a one-time temporary password to pass on privately.
        temp = secrets.token_urlsafe(9)
        u.password_hash = hash_password(temp)
        u.token_version += 1
        service.audit(db, admin.id, "user_reset_access", u.email)
        db.commit()
        return {"user": user_row(u), "temporary_password": temp}
    if action == "delete":
        service.audit(db, admin.id, "user_deleted", u.email)
        db.delete(u)
        db.commit()
        return {"deleted": user_id}
    if action not in ACTIONS:
        raise HTTPException(404, "Unknown action")
    allowed, new = ACTIONS[action]
    if u.status not in allowed:
        raise HTTPException(409, f"Cannot {action} a {u.status.value} account")
    u.status, u.status_changed_at = new, utcnow()
    if new in (Status.SUSPENDED, Status.DEACTIVATED, Status.REJECTED):
        u.token_version += 1  # takes effect immediately, not when the token expires
    service.audit(db, admin.id, f"user_{action}", u.email)
    db.commit()
    return {"user": user_row(u)}


@router.get("/logins")
def logins(user_id: int | None = None, db: Session = Depends(get_db), limit: int = Query(100, le=500)) -> list[dict]:
    q = select(LoginEvent)
    if user_id:
        q = q.where(LoginEvent.user_id == user_id)
    rows = db.execute(q.order_by(LoginEvent.at.desc()).limit(limit)).scalars().all()
    return [{"at": r.at, "email": r.email, "success": r.success, "ip": r.ip} for r in rows]


@router.get("/status")
def system_status(db: Session = Depends(get_db)) -> dict:
    count = lambda st: db.scalar(select(func.count()).select_from(User).where(User.status == st))  # noqa: E731
    last_ok = db.execute(select(Signal).where(Signal.state.in_([SignalState.PUBLISHED, SignalState.WITHHELD]))
                         .order_by(Signal.finished_at.desc()).limit(1)).unique().scalar_one_or_none()
    nxt = db.execute(select(CalendarEvent).where(CalendarEvent.release_utc > utcnow())
                     .order_by(CalendarEvent.release_utc).limit(1)).scalar_one_or_none()
    study = json.loads(STUDY.read_text()) if STUDY.exists() else None
    from gna.config import get_settings
    return {
        "time": utcnow(),
        "users": {s.value: count(s) for s in Status},
        "last_successful_run": last_ok.finished_at if last_ok else None,
        "next_event": {"key": nxt.key, "release_utc": nxt.release_utc} if nxt else None,
        "errors_24h": db.scalar(select(func.count()).select_from(EngineError)
                                .where(EngineError.at > utcnow() - dt.timedelta(hours=24))),
        "push_mode": "fcm" if get_settings().fcm_service_account_file else "polling",
        "validation": None if not study else {
            "generated_at": study["generated_at"], "validated": study["gate"]["validated"],
            "overall_accuracy": study["overall"]["accuracy"], "n": study["overall"]["n"],
            "rule": study.get("signal_rule", {}).get("all"),
            "rule_since_2018": study.get("signal_rule", {}).get("since_2018", {}).get("hit_rate"),
            "trader_1h": study.get("signal_rule", {}).get("trader_window", {}).get("1h"),
        },
    }


@router.get("/signals")
def all_signals(db: Session = Depends(get_db), limit: int = Query(100, le=500)) -> list[dict]:
    rows = db.execute(select(Signal).order_by(Signal.id.desc()).limit(limit)).unique().scalars().all()
    return [{**signal_summary(s), "state": s.state.value, "run_no": s.run_no, "trigger": s.trigger,
             "started_at": s.started_at, "error": s.error, "model_p_up": s.model_p_up} for s in rows]


@router.get("/signals/{signal_id}")
def signal_detail(signal_id: int, db: Session = Depends(get_db)) -> dict:
    s = db.get(Signal, signal_id)
    if s is None:
        raise HTTPException(404, "No such signal")
    return {**signal_summary(s), "state": s.state.value, "error": s.error, "report": s.report}


@router.post("/signals/{signal_id}/{action}")
def signal_action(signal_id: int, action: str, admin: User = Depends(admin_user), db: Session = Depends(get_db)) -> dict:
    s = db.get(Signal, signal_id)
    if s is None:
        raise HTTPException(404, "No such signal")
    if action == "publish":
        if s.state not in (SignalState.WITHHELD,) or s.decision is None:
            raise HTTPException(409, "Only a completed, withheld signal can be published.")
        service.publish(db, s, admin.id)
    elif action == "withhold":
        if s.state != SignalState.PUBLISHED:
            raise HTTPException(409, "Only a published signal can be withheld.")
        s.state = SignalState.WITHHELD
        service.audit(db, admin.id, "signal_withheld", str(s.id))
        db.commit()
    else:
        raise HTTPException(404, "Unknown action")
    return {"id": s.id, "state": s.state.value}


def _run_in_background(event_id: int, actor: int) -> None:
    db = SessionLocal()
    try:
        row = db.get(CalendarEvent, event_id)
        sig = service.run_research(db, row, "manual")
        service.audit(db, actor, "manual_run", row.key, {"signal": sig.id, "state": sig.state.value})
        db.commit()
    finally:
        db.close()


@router.post("/research/{event_key}", status_code=202)
def trigger(event_key: str, tasks: BackgroundTasks, admin: User = Depends(admin_user), db: Session = Depends(get_db)) -> dict:
    row = db.execute(select(CalendarEvent).where(CalendarEvent.key == event_key)).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "No such event")
    tasks.add_task(_run_in_background, row.id, admin.id)
    return {"queued": event_key}


@router.get("/events")
def admin_events(db: Session = Depends(get_db), days: int = Query(60, le=400)) -> list[dict]:
    now = utcnow()
    rows = db.execute(select(CalendarEvent).where(CalendarEvent.release_utc > now - dt.timedelta(days=14),
                                                  CalendarEvent.release_utc < now + dt.timedelta(days=days))
                      .order_by(CalendarEvent.release_utc)).scalars().all()
    return [{"key": r.key, "type": r.type, "release_utc": r.release_utc, "reference_month": r.reference_month,
             "source": r.source, "forecast": r.forecast, "previous": r.previous} for r in rows]


class EventIn(BaseModel):
    type: EventType
    release_utc: dt.datetime
    reference_month: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    press_conference: bool = False


@router.put("/events")
def upsert_event(body: EventIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)) -> dict:
    """Correct or add a release time when an official calendar changes."""
    if body.release_utc.tzinfo is None:
        raise HTTPException(422, "release_utc needs a timezone (use Z for UTC)")
    when = body.release_utc.astimezone(dt.timezone.utc)
    key = f"{body.type.value}-{when:%Y%m%d}"
    row = db.execute(select(CalendarEvent).where(CalendarEvent.key == key)).scalar_one_or_none()
    if row is None:
        row = CalendarEvent(key=key, type=body.type.value, source="admin")
        db.add(row)
    row.release_utc, row.reference_month, row.press_conference = when, body.reference_month, body.press_conference
    row.source = "admin"
    service.audit(db, admin.id, "event_upsert", key, {"release_utc": when.isoformat()})
    db.commit()
    return {"key": key, "release_utc": when}


@router.post("/calendar/sync")
def calendar_sync(admin: User = Depends(admin_user), db: Session = Depends(get_db)) -> dict:
    res = service.sync_calendar(db)
    service.audit(db, admin.id, "calendar_sync", None, res)
    db.commit()
    return res


@router.get("/errors")
def errors(db: Session = Depends(get_db), limit: int = Query(100, le=500)) -> list[dict]:
    rows = db.execute(select(EngineError).order_by(EngineError.at.desc()).limit(limit)).scalars().all()
    return [{"id": r.id, "at": r.at, "where": r.where, "message": r.message, "signal_id": r.signal_id} for r in rows]


@router.get("/audit")
def audit_log(db: Session = Depends(get_db), limit: int = Query(200, le=1000)) -> list[dict]:
    rows = db.execute(select(AuditLog).order_by(AuditLog.at.desc()).limit(limit)).scalars().all()
    return [{"at": r.at, "actor_id": r.actor_id, "action": r.action, "target": r.target, "detail": r.detail} for r in rows]


@router.get("/settings")
def get_settings_(db: Session = Depends(get_db)) -> dict:
    return {k: service.get_setting(db, k) for k in DEFAULT_SETTINGS}


class SettingsIn(BaseModel):
    auto_publish: bool | None = None
    notify_research_started: bool | None = None
    notify_new_signal: bool | None = None
    sessions_enabled: bool | None = None
    notify_session_signal: bool | None = None


@router.put("/settings")
def put_settings(body: SettingsIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)) -> dict:
    for k, v in body.model_dump(exclude_none=True).items():
        row = db.get(Setting, k)
        if row is None:
            db.add(Setting(key=k, value={"value": v}))
        else:
            row.value = {"value": v}
        service.audit(db, admin.id, "setting_changed", k, {"value": v})
    db.commit()
    return get_settings_(db)


@router.get("/study")
def study() -> dict:
    if not STUDY.exists():
        raise HTTPException(404, "Run python -m gna.research.study first")
    return json.loads(STUDY.read_text())
