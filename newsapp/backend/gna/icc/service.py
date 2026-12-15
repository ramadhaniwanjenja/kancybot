"""Scan the five markets, store session signals, keep the live state for the app."""
from __future__ import annotations

import datetime as dt
import json
import logging
from importlib import resources
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from gna import notify
from gna.icc import feed, scanner
from gna.models import SessionSignal, Setting

log = logging.getLogger("gna.sessions")
STATE_KEY = "sessions_state"


def study() -> dict:
    """Measured results per market and window (docs/10-SESSION-SIGNALS.md)."""
    return json.loads(resources.files("gna").joinpath("data/session_study.json").read_text())


def scan_due(now: dt.datetime) -> bool:
    """Scan from 30 min before a window opens until 9 h after it closes (open trades need settling)."""
    w = scanner.next_windows(now - dt.timedelta(hours=9))
    for code in ("LON", "NY"):
        if code in w and w[code]["start"] - dt.timedelta(minutes=30) <= now <= w[code]["end"] + dt.timedelta(hours=9):
            return True
    return False


def _upsert(db: Session, market: str, t: scanner.Trade, now: dt.datetime, delay_min: int) -> SessionSignal | None:
    """Insert or update. Returns the row when it is a NEW live signal (to notify)."""
    row = db.execute(select(SessionSignal).where(
        SessionSignal.market == market, SessionSignal.signal_time == t.signal_time,
        SessionSignal.direction == t.direction)).scalar_one_or_none()
    fields = dict(session=t.session, entry_time=t.entry_time, entry=t.entry, estimate=t.estimate, sl=t.sl, tp=t.tp,
                  r_planned=t.r_planned, key_level=t.key_level, status=t.status, result_r=t.result_r,
                  closed_at=t.closed_at)
    if row is None:
        # "live" = seen within the delay plus two scan intervals of the trigger candle closing
        live = now - t.signal_time <= dt.timedelta(minutes=delay_min + 20)
        row = SessionSignal(market=market, direction=t.direction, signal_time=t.signal_time, live=live, **fields)
        db.add(row)
        return row if live else None
    if row.status == "OPEN" or row.estimate:
        for k, v in fields.items():
            setattr(row, k, v)
    return None


def scan(db: Session, cache_dir: Path, now: dt.datetime | None = None, fetch=feed.fetch) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    stats = study()
    markets, new = [], []
    for m in feed.MARKETS:
        entry: dict = {"code": m.code, "name": m.name, "delayed_min": m.delayed_min, "note": m.note,
                       "study": stats.get("markets", {}).get(m.code)}
        try:
            bars = fetch(m, cache_dir, now)
            trades, state = scanner.analyse(bars, m.spread)
        except Exception as exc:  # one market failing must not stop the others
            log.warning("session scan %s: %r", m.code, exc)
            entry.update(stage="ERROR", text="Price data unavailable right now.")
            markets.append(entry)
            continue
        for t in trades:
            row = _upsert(db, m.code, t, now, m.delayed_min)
            if row is not None:
                new.append((m, row))
        entry.update({k: (v.isoformat() if isinstance(v, dt.datetime) else v) for k, v in state.items()})
        entry["recent"] = scanner.summarise([t for t in trades])
        markets.append(entry)
    db.commit()
    payload = {"scanned_at": now.isoformat(), "markets": markets}
    row = db.get(Setting, STATE_KEY)
    if row is None:
        db.add(Setting(key=STATE_KEY, value=payload))
    else:
        row.value = payload
    db.commit()
    from gna.service import get_setting  # late import: gna.service imports heavy research modules
    if new and get_setting(db, "notify_session_signal"):
        for m, s in new:
            ses = "London" if s.session == "LON" else "New York"
            notify.broadcast(db, f"{m.name} {s.direction} ({ses} session)",
                             f"Entry ~{s.entry:.2f} · SL {s.sl:.2f} · TP {s.tp:.2f} (1:{s.r_planned:.1f}) · close within 8h",
                             {"session_signal_id": s.id})
    return {"markets": len(markets), "new": len(new)}


def state(db: Session) -> dict | None:
    row = db.get(Setting, STATE_KEY)
    return row.value if row else None
