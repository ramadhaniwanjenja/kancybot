"""REST API for the phone app: /api/auth, /api/me, /api/events, /api/signals."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from gna.db import get_db
from gna.events import LEAD_TIME, EventType
from gna.models import CalendarEvent, DeviceToken, LoginEvent, Outcome, Role, Signal, SignalState, Status, User, utcnow
from gna.security import (
    api_limit, approved_user, auth_limit, current_user, dummy_verify, hash_password, issue_token, password_problems,
    verify_password,
)

router = APIRouter(prefix="/api")


# ------------------------------------------------------------------ schemas

class RegisterIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=10, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class MeOut(BaseModel):
    id: int
    email: str
    name: str
    role: str
    status: str
    notifications_enabled: bool
    created_at: dt.datetime


class TokenOut(BaseModel):
    token: str
    user: MeOut


class PrefsIn(BaseModel):
    notifications_enabled: bool


class DeviceIn(BaseModel):
    token: str = Field(min_length=10, max_length=512)


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


def me_out(u: User) -> MeOut:
    return MeOut(id=u.id, email=u.email, name=u.name, role=u.role.value, status=u.status.value,
                 notifications_enabled=u.notifications_enabled, created_at=u.created_at)


# ------------------------------------------------------------------ auth

@router.post("/auth/register", status_code=201, dependencies=[Depends(auth_limit)])
def register(body: RegisterIn, db: Session = Depends(get_db)) -> dict:
    problem = password_problems(body.password)
    if problem:
        raise HTTPException(422, problem)
    email = body.email.lower()
    if db.execute(select(User).where(User.email == email)).scalar_one_or_none():
        raise HTTPException(409, "An account with this email already exists.")
    db.add(User(email=email, name=body.name.strip(), password_hash=hash_password(body.password),
                role=Role.USER, status=Status.PENDING))
    db.commit()
    return {"status": "PENDING", "message": "Registration received. An administrator will review it."}


@router.post("/auth/login", dependencies=[Depends(auth_limit)])
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)) -> TokenOut:
    email = body.email.lower()
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    ip = request.client.host if request.client else None
    ok = verify_password(body.password, user.password_hash) if user else (dummy_verify(body.password) or False)
    if not ok or user.status in (Status.DEACTIVATED,):
        db.add(LoginEvent(user_id=user.id if user else None, email=email, success=False, ip=ip))
        db.commit()
        raise HTTPException(401, "Wrong email or password.")
    db.add(LoginEvent(user_id=user.id, email=email, success=True, ip=ip))
    user.last_login_at = utcnow()
    db.commit()
    # Pending, rejected and suspended users can sign in to see their status, and nothing else.
    return TokenOut(token=issue_token(user), user=me_out(user))


@router.get("/me")
def me(user: User = Depends(current_user)) -> MeOut:
    return me_out(user)


@router.patch("/me/preferences")
def prefs(body: PrefsIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> MeOut:
    user.notifications_enabled = body.notifications_enabled
    db.commit()
    return me_out(user)


@router.post("/me/password", dependencies=[Depends(auth_limit)])
def change_password(body: PasswordIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> TokenOut:
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(401, "Current password is wrong.")
    problem = password_problems(body.new_password)
    if problem:
        raise HTTPException(422, problem)
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1  # signs out every other device
    db.commit()
    return TokenOut(token=issue_token(user), user=me_out(user))


@router.post("/me/devices", status_code=204)
def add_device(body: DeviceIn, user: User = Depends(approved_user), db: Session = Depends(get_db)) -> None:
    row = db.execute(select(DeviceToken).where(DeviceToken.token == body.token)).scalar_one_or_none()
    if row:
        row.user_id = user.id
    else:
        db.add(DeviceToken(user_id=user.id, token=body.token))
    db.commit()


# ------------------------------------------------------------------ events and signals

def signal_summary(s: Signal) -> dict:
    o: Outcome | None = s.outcome
    r = s.report or {}
    return {
        "id": s.id,
        "event_key": s.event.key,
        "event_type": s.event.type,
        "event_title": EventType(s.event.type).title,
        "release_utc": s.event.release_utc,
        "decision": s.decision.value if s.decision else None,
        "confidence": s.confidence,
        "confidence_status": s.confidence_status,
        "bias": r.get("bias"),
        "headline": s.headline,
        "summary": r.get("summary"),
        "generated_at": s.finished_at,
        "published_at": s.published_at,
        "outcome": None if o is None else {
            "gold_return": o.gold_return, "gold_at_signal": o.gold_at_signal, "gold_after": o.gold_after,
            "decision_correct": o.decision_correct, "shadow_correct": o.shadow_correct, "actual": o.actual,
        },
    }


def _published(db: Session):
    return select(Signal).where(Signal.state == SignalState.PUBLISHED)


@router.get("/events", dependencies=[Depends(api_limit)])
def events(user: User = Depends(approved_user), db: Session = Depends(get_db), limit: int = Query(12, le=50)) -> list[dict]:
    now = utcnow()
    rows = db.execute(select(CalendarEvent).where(CalendarEvent.release_utc > now - dt.timedelta(hours=3))
                      .order_by(CalendarEvent.release_utc).limit(limit)).scalars().all()
    out = []
    for r in rows:
        sigs = db.execute(select(Signal).where(Signal.event_id == r.id).order_by(Signal.id.desc())).unique().scalars().all()
        pub = next((s for s in sigs if s.state == SignalState.PUBLISHED), None)
        if pub:
            st = "PUBLISHED"
        elif any(s.state == SignalState.RUNNING for s in sigs):
            st = "RESEARCHING"
        elif sigs and all(s.state == SignalState.FAILED for s in sigs):
            st = "FAILED"
        elif sigs:
            st = "UNDER_REVIEW"
        elif r.release_utc <= now:
            st = "RELEASED"
        else:
            st = "SCHEDULED"
        out.append({
            "key": r.key, "type": r.type, "title": EventType(r.type).title, "release_utc": r.release_utc,
            "analysis_utc": r.release_utc - LEAD_TIME, "reference_month": r.reference_month,
            "press_conference": r.press_conference, "forecast": r.forecast, "previous": r.previous,
            "signal_status": st, "signal_id": pub.id if pub else None,
            "decision": pub.decision.value if pub and pub.decision else None,
        })
    return out


@router.get("/signals/latest")
def latest(user: User = Depends(approved_user), db: Session = Depends(get_db)) -> dict | None:
    s = db.execute(_published(db).order_by(Signal.published_at.desc()).limit(1)).unique().scalar_one_or_none()
    return signal_summary(s) if s else None


@router.get("/signals", dependencies=[Depends(api_limit)])
def history(user: User = Depends(approved_user), db: Session = Depends(get_db),
            limit: int = Query(30, le=100), before_id: int | None = None) -> list[dict]:
    q = _published(db)
    if before_id:
        q = q.where(Signal.id < before_id)
    rows = db.execute(q.order_by(Signal.id.desc()).limit(limit)).unique().scalars().all()
    return [signal_summary(s) for s in rows]


@router.get("/signals/feed")
def feed(since: dt.datetime, user: User = Depends(approved_user), db: Session = Depends(get_db)) -> list[dict]:
    """For the app's background check: signals published after `since`."""
    if since.tzinfo is None:
        since = since.replace(tzinfo=dt.timezone.utc)
    rows = db.execute(_published(db).where(Signal.published_at > since).order_by(Signal.published_at)).unique().scalars().all()
    return [signal_summary(s) for s in rows]


@router.get("/signals/{signal_id}")
def detail(signal_id: int, user: User = Depends(approved_user), db: Session = Depends(get_db)) -> dict:
    s = db.get(Signal, signal_id)
    if s is None or s.state != SignalState.PUBLISHED:
        raise HTTPException(404, "Signal not found")
    return {**signal_summary(s), "report": s.report}


@router.get("/performance")
def performance(user: User = Depends(approved_user), db: Session = Depends(get_db)) -> dict:
    rows = db.execute(_published(db)).unique().scalars().all()
    calls = [s for s in rows if s.outcome and s.outcome.decision_correct is not None]
    shadow = [s for s in rows if s.outcome and s.outcome.shadow_correct is not None]
    return {
        "signals": len(rows),
        "no_trade": sum(1 for s in rows if s.decision and s.decision.value == "NO_TRADE"),
        "directional_calls": len(calls),
        "directional_correct": sum(1 for s in calls if s.outcome.decision_correct),
        "shadow_tracked": len(shadow),
        "shadow_correct": sum(1 for s in shadow if s.outcome.shadow_correct),
    }


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(select(func.count()).select_from(User))
    return {"ok": True, "time": utcnow()}
