"""REST API for the Sessions screen: /api/sessions."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from gna.db import get_db
from gna.icc import scanner
from gna.icc import service as sessions
from gna.models import SessionSignal, User, utcnow
from gna.security import api_limit, approved_user

router = APIRouter(prefix="/api/sessions")


def row_out(s: SessionSignal) -> dict:
    return {
        "id": s.id, "market": s.market, "direction": s.direction, "session": s.session,
        "signal_time": s.signal_time, "entry_time": s.entry_time, "entry": s.entry, "estimate": s.estimate,
        "sl": s.sl, "tp": s.tp, "r_planned": round(s.r_planned, 2), "sl_distance": round(abs(s.entry - s.sl), 4),
        "tp_distance": round(abs(s.tp - s.entry), 4), "close_by": s.entry_time + scanner.HOLD,
        "status": s.status, "result_r": None if s.result_r is None else round(s.result_r, 2),
        "closed_at": s.closed_at, "live": s.live,
    }


def _windows(now: dt.datetime) -> dict:
    return {k: {"open": v["open"], "start": v["start"], "end": v["end"]} for k, v in scanner.next_windows(now).items()}


@router.get("", dependencies=[Depends(api_limit)])
def overview(user: User = Depends(approved_user), db: Session = Depends(get_db)) -> dict:
    """Windows, each market's stage, open trades and the last signals."""
    now = utcnow()
    st = sessions.state(db) or {"scanned_at": None, "markets": []}
    open_rows = db.execute(select(SessionSignal).where(SessionSignal.status == "OPEN")
                           .order_by(SessionSignal.signal_time.desc())).scalars().all()
    active = {}
    for r in open_rows:
        active.setdefault(r.market, row_out(r))
    markets = []
    for m in st["markets"]:
        a = active.get(m["code"])
        markets.append({**m, "decision": a["direction"] if a else "NO_TRADE", "trade": a})
    recent = db.execute(select(SessionSignal).order_by(SessionSignal.signal_time.desc()).limit(30)).scalars().all()
    study = sessions.study()
    return {"now": now, "windows": _windows(now), "scanned_at": st["scanned_at"], "markets": markets,
            "recent": [row_out(r) for r in recent], "rule": study["rule"], "verdict": study["verdict"]}


@router.get("/feed")
def feed(after_id: int = Query(0, ge=0), user: User = Depends(approved_user), db: Session = Depends(get_db)) -> list[dict]:
    """For the app's background check: live signals with id > after_id."""
    q = select(SessionSignal).where(SessionSignal.id > after_id, SessionSignal.live.is_(True))
    if after_id == 0:  # a phone's first check: only where we are now, nothing to replay
        rows = db.execute(q.order_by(SessionSignal.id.desc()).limit(1)).scalars().all()
    else:
        rows = db.execute(q.order_by(SessionSignal.id).limit(20)).scalars().all()
    return [row_out(r) for r in rows]
