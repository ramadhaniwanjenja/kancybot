"""Calendar sync, research runs, outcomes. Called by the scheduler and the admin API."""
from __future__ import annotations

import datetime as dt
import logging
import pickle
import threading
from pathlib import Path

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from gna import calendar_feed, marketdata, notify
from gna.config import get_settings
from gna.engine import pipeline
from gna.events import LEAD_TIME, Event, EventType, load_all, load_history
from gna.models import (
    DEFAULT_SETTINGS, AuditLog, CalendarEvent, Decision, EngineError, Outcome, Setting, Signal, SignalState, utcnow,
)

log = logging.getLogger("gna.service")
_run_lock = threading.Lock()


def cache_dir() -> Path:
    p = Path(get_settings().cache_dir)
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_setting(db: Session, key: str):
    row = db.get(Setting, key)
    return (row.value if row else DEFAULT_SETTINGS[key])["value"]


def audit(db: Session, actor_id: int | None, action: str, target: str | None = None, detail: dict | None = None):
    db.add(AuditLog(actor_id=actor_id, action=action, target=target, detail=detail))


def log_error(db: Session, where: str, message: str, signal_id: int | None = None):
    log.error("%s: %s", where, message)
    db.add(EngineError(where=where, message=message[:4000], signal_id=signal_id))
    db.commit()


# ------------------------------------------------------------------ calendar

def to_event(row: CalendarEvent) -> Event:
    return Event(EventType(row.type), row.release_utc, row.reference_month, row.press_conference)


def sync_calendar(db: Session, now: dt.datetime | None = None, use_feed: bool = True) -> dict:
    """Load official dates (last 400 days + future) and apply the weekly feed's corrections."""
    now = now or dt.datetime.now(dt.timezone.utc)
    added = changed = 0
    for ev in load_all():
        if ev.release_utc < now - dt.timedelta(days=400):
            continue
        row = db.execute(select(CalendarEvent).where(CalendarEvent.key == ev.key)).scalar_one_or_none()
        if row is None:
            db.add(CalendarEvent(key=ev.key, type=ev.type.value, release_utc=ev.release_utc,
                                 reference_month=ev.reference_month, press_conference=ev.press_conference,
                                 source="official schedule"))
            added += 1
    db.commit()
    feed_status = "skipped"
    if use_feed:
        try:
            feed, _ = calendar_feed.fetch(cache_dir())
            feed_status = "ok"
            for f in feed:
                rows = db.execute(select(CalendarEvent).where(
                    CalendarEvent.type == f.type.value,
                    CalendarEvent.release_utc.between(f.release_utc - dt.timedelta(days=3), f.release_utc + dt.timedelta(days=3)),
                )).scalars().all()
                for row in rows:
                    if row.release_utc != f.release_utc:
                        audit(db, None, "calendar_time_changed", row.key,
                              {"from": row.release_utc.isoformat(), "to": f.release_utc.isoformat()})
                        row.release_utc = f.release_utc
                        changed += 1
                    row.forecast, row.previous, row.source = f.forecast or None, f.previous or None, "official + weekly feed"
            db.commit()
        except calendar_feed.FeedError as exc:
            feed_status = f"failed: {exc}"
            log_error(db, "calendar_feed", str(exc))
    return {"added": added, "changed": changed, "feed": feed_status}


# ------------------------------------------------------------------ model

_model = {"obj": None, "day": None}


def live_model():
    """The shadow model, refit once a day on all released events (cached on disk)."""
    today = dt.date.today()
    if _model["day"] == today:
        return _model["obj"]
    path = cache_dir() / f"model_{today.isoformat()}.pkl"
    if path.exists():
        obj = pickle.loads(path.read_bytes())
    else:
        from gna.research.study import load_panel, load_series
        obj = pipeline.train_live_model(load_history(), load_panel(), load_series())
        path.write_bytes(pickle.dumps(obj))
    _model.update(obj=obj, day=today)
    return obj


# ------------------------------------------------------------------ research

def run_research(db: Session, row: CalendarEvent, trigger: str = "schedule", now: dt.datetime | None = None,
                 collect=pipeline.collect, model_fn=live_model) -> Signal:
    now = now or dt.datetime.now(dt.timezone.utc)
    with _run_lock:
        run_no = (db.scalar(select(func.max(Signal.run_no)).where(Signal.event_id == row.id)) or 0) + 1
        sig = Signal(event_id=row.id, run_no=run_no, state=SignalState.RUNNING, trigger=trigger, started_at=now)
        db.add(sig)
        db.commit()
        if trigger == "schedule" and run_no == 1 and get_setting(db, "notify_research_started"):
            notify.broadcast(db, f"UPCOMING {row.type}", "AI research is in progress.", {"event": row.key})
        try:
            inputs = collect(to_event(row), now, cache_dir())
            try:
                model = model_fn()
            except Exception as exc:  # the research model is optional: the signal does not depend on it
                log_error(db, "model", repr(exc), sig.id)
                model = None
            a = pipeline.analyse(inputs, pipeline.load_record(EventType(row.type)), model)
        except pipeline.ResearchFailed as exc:
            sig.state, sig.error, sig.finished_at = SignalState.FAILED, str(exc), utcnow()
            db.commit()
            log_error(db, "research", str(exc), sig.id)
            return sig
        except Exception as exc:
            sig.state, sig.error, sig.finished_at = SignalState.FAILED, repr(exc), utcnow()
            db.commit()
            log_error(db, "research", repr(exc), sig.id)
            return sig
        sig.decision, sig.confidence, sig.confidence_status = Decision(a.decision), a.confidence, a.confidence_status
        sig.model_p_up, sig.headline, sig.report, sig.finished_at = a.model_p_up, a.headline, a.report, utcnow()
        for p in inputs.problems:
            log_error(db, "research_source", p, sig.id)
        # Manual runs are checks for the admin: held back, never pushed to users automatically.
        if trigger == "schedule" and get_setting(db, "auto_publish"):
            publish(db, sig)
        else:
            sig.state = SignalState.WITHHELD
            db.commit()
        return sig


def publish(db: Session, sig: Signal, actor_id: int | None = None) -> None:
    # Supersede any earlier published run for the same event, so users see one signal per event.
    for old in db.execute(select(Signal).where(Signal.event_id == sig.event_id, Signal.id != sig.id,
                                               Signal.state == SignalState.PUBLISHED)).scalars():
        old.state = SignalState.WITHHELD
    sig.state, sig.published_at = SignalState.PUBLISHED, utcnow()
    audit(db, actor_id, "signal_published", str(sig.id))
    db.commit()
    if get_setting(db, "notify_new_signal"):
        label = "NO TRADE" if sig.decision == "NO_TRADE" else sig.decision
        move = ((sig.report or {}).get("move") or {}).get("kind")
        tail = (f"{round(sig.confidence * 100)}% confidence" if sig.confidence is not None else "see the report") + (
            f" · likely {'wick' if move == 'wick' else 'sustained move' if move == 'sustained' else 'choppy'}"
            if move in ("wick", "sustained", "choppy") else "")
        when = sig.event.release_utc.astimezone(dt.timezone.utc).strftime("%H:%M UTC")
        notify.broadcast(db, f"GOLD {label}: {sig.event.type} at {when}", tail, {"signal_id": sig.id})


# ------------------------------------------------------------------ outcomes

def record_outcomes(db: Session, now: dt.datetime | None = None, bars: pd.DataFrame | None = None) -> int:
    """Gold from the trader's entry (last price before the release) to 2h after the release."""
    now = now or dt.datetime.now(dt.timezone.utc)
    due = db.execute(select(Signal).join(CalendarEvent).where(
        Signal.state == SignalState.PUBLISHED, ~Signal.outcome.has(),
        CalendarEvent.release_utc <= now - dt.timedelta(hours=2, minutes=15),
    )).unique().scalars().all()
    if not due:
        return 0
    if bars is None:
        start = min(s.event.release_utc for s in due) - dt.timedelta(days=1)
        bars = marketdata.fetch_bars(marketdata.SYMBOLS["gold"], start, now, "1h").frame
    n = 0
    for s in due:
        end = s.event.release_utc + dt.timedelta(hours=2)
        after = bars[bars.index + pd.Timedelta(hours=1) <= end]
        if after.empty or after.index[-1] + pd.Timedelta(hours=1) < end - dt.timedelta(hours=1):
            continue  # data not in yet; try again next tick
        before = bars[bars.index + pd.Timedelta(hours=1) <= s.event.release_utc]
        p0 = float(before["close"].iloc[-1]) if len(before) else (s.report or {}).get("gold_at_analysis")
        p1 = float(after["close"].iloc[-1])
        ret = (p1 / p0 - 1) if p0 else None
        up = ret is not None and ret > 0
        db.add(Outcome(
            signal_id=s.id, gold_at_signal=p0, gold_after=p1, gold_return=ret,
            decision_correct=None if s.decision == "NO_TRADE" or ret is None else (s.decision == "BUY") == up,
            shadow_correct=None if s.model_p_up is None or ret is None else (s.model_p_up >= 0.5) == up,
        ))
        n += 1
    db.commit()
    return n


# ------------------------------------------------------------------ the tick

def due_events(db: Session, now: dt.datetime) -> list[CalendarEvent]:
    """Events inside their analysis window with no successful signal yet."""
    rows = db.execute(select(CalendarEvent).where(
        CalendarEvent.release_utc > now,
        CalendarEvent.release_utc <= now + LEAD_TIME,
    )).scalars().all()
    out = []
    for r in rows:
        # Only runs inside the window count: an early manual run must not replace the scheduled one.
        window_start = r.release_utc - LEAD_TIME - dt.timedelta(minutes=10)
        runs = db.execute(select(Signal).where(Signal.event_id == r.id, Signal.started_at >= window_start)).unique().scalars().all()
        ok = [s for s in runs if s.state != SignalState.FAILED]
        if not ok and len(runs) < 3:  # retry a failed run up to twice
            out.append(r)
    return out


def tick(db: Session, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    result = {"ran": [], "outcomes": 0}
    if now.minute < 5 or not db.scalar(select(func.count()).select_from(CalendarEvent)):
        result["calendar"] = sync_calendar(db, now)
    for row in due_events(db, now):
        sig = run_research(db, row, "schedule", now)
        result["ran"].append((row.key, sig.state.value, sig.decision))
    try:
        result["outcomes"] = record_outcomes(db, now)
    except marketdata.MarketDataError as exc:
        log_error(db, "outcomes", str(exc))
    return result
