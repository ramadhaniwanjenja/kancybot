"""Session signals: ICC with 1H analysis and 15-minute entries, London and New York windows.

The rule is the one measured in docs/10-SESSION-SIGNALS.md (study on 2024-2026 data):

    Indication  a 1H candle closes beyond the latest unbroken 1H swing level
    Filter      that candle is STRONG: body >= 60 % of its range
    Correction  on 15m, a lower high (buys) / higher low (sells) after the indication, seen with a
                2-candle swing so short corrections count too (docs/20, flexible ICC)
    Entry       a 15m close back through that correction level - or, if the correction went back
                through the indication level, the close back over the indication level - inside a window:
                London 08:00-12:00 London time, New York 08:00-12:00 New York time
    Stop        the end of the correction + 0.1 x 15m ATR
    Target      the nearest 1H swing level (or the indication peak) at least 1.5R away,
                capped at 3R when no level is near
    Exit        after 8 hours if neither is hit (short term)

Analysis only: nothing here can place a trade.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from gna.icc.candles import Candle, aggregate
from gna.icc.engine import Direction, ICCParams, Signal, run_icc

LON = ZoneInfo("Europe/London")
NY = ZoneInfo("America/New_York")
PARAMS = ICCParams(session_start_hour_utc=0, session_end_hour_utc=24, correction_pivot_strength=2, entry_mode="flex")
STRONG_BODY = 0.6
MIN_R, MAX_R = 1.5, 3.0
HOLD = dt.timedelta(hours=8)
BAR = dt.timedelta(minutes=15)


def window(t: dt.datetime) -> str | None:
    """'NY', 'LON' or None for a 15m close time. NY wins the rare DST overlap (as measured)."""
    if 8 <= t.astimezone(NY).hour < 12:
        return "NY"
    if 8 <= t.astimezone(LON).hour < 12:
        return "LON"
    return None


def next_windows(now: dt.datetime) -> dict:
    """Open/close times (UTC) of today's or the next London and New York windows."""
    out = {}
    for code, tz in (("LON", LON), ("NY", NY)):
        local = now.astimezone(tz)
        for add in range(0, 8):
            day = (local + dt.timedelta(days=add)).date()
            start = dt.datetime.combine(day, dt.time(8), tz)
            end = dt.datetime.combine(day, dt.time(12), tz)
            if end > now:
                out[code] = {"open": start <= now, "start": start.astimezone(dt.timezone.utc),
                             "end": end.astimezone(dt.timezone.utc)}
                break
    return out


@dataclass
class Trade:
    direction: str
    session: str
    signal_time: dt.datetime   # close of the trigger 15m candle
    entry_time: dt.datetime    # open of the fill candle
    entry: float
    estimate: bool             # the fill candle has not opened yet: entry = trigger close
    sl: float
    tp: float
    r_planned: float
    key_level: float
    correction: float
    status: str = "OPEN"       # OPEN | WIN | LOSS | TIME
    result_r: float | None = None
    closed_at: dt.datetime | None = None


def _complete(bars: list[Candle], last: dt.datetime) -> list[Candle]:
    """Higher-timeframe bars whose whole period is inside the closed 15m data."""
    return [b for b in bars if b.available_at <= last]


def _strong(h1: list[Candle], t: dt.datetime) -> bool:
    for b in h1:
        if b.open_time == t:
            rng = b.high - b.low
            return rng > 0 and abs(b.close - b.open) / rng >= STRONG_BODY
    return False


def _target(sig: Signal, entry: float, stop: float, levels: list[float]) -> float:
    buy = sig.direction is Direction.BUY
    d = 1.0 if buy else -1.0
    risk = abs(entry - stop)
    lo, hi = entry + d * MIN_R * risk, entry + d * MAX_R * risk
    cands = list(levels) + ([sig.tp1] if sig.tp1 is not None else [])
    ok = [x for x in cands if (x - lo) * d >= 0]
    best = (min(ok) if buy else max(ok)) if ok else None
    return hi if best is None or (best - hi) * d > 0 else best


def _settle(t: Trade, bars: list[Candle], start: int) -> None:
    buy = t.direction == "BUY"
    risk = abs(t.entry - t.sl)
    for b in bars[start:]:
        if (buy and b.low <= t.sl) or (not buy and b.high >= t.sl):
            t.status, t.result_r, t.closed_at = "LOSS", -1.0, b.available_at
            return
        if (buy and b.high >= t.tp) or (not buy and b.low <= t.tp):
            t.status, t.result_r, t.closed_at = "WIN", abs(t.tp - t.entry) / risk, b.available_at
            return
        if b.available_at - t.entry_time >= HOLD:
            r = (b.close - t.entry) / risk if buy else (t.entry - b.close) / risk
            t.status, t.result_r, t.closed_at = "TIME", r, b.available_at
            return


def analyse(m15: list[Candle], spread: float = 0.0) -> tuple[list[Trade], dict]:
    """All filtered trades in the data (oldest first) and the live state after the last bar."""
    if len(m15) < 300:
        return [], {"stage": "NO_DATA", "text": "Not enough data yet."}
    last = m15[-1].available_at
    h1 = _complete(aggregate(m15, 3600), last)
    h4 = _complete(aggregate(m15, 14400), last)
    # A placeholder fill candle so a trigger on the newest bar is reported now, not 15 min later.
    ph = Candle(last, last + BAR, m15[-1].close, m15[-1].close, m15[-1].close, m15[-1].close)
    bars = m15 + [ph]
    res = run_icc(bars, h1, h4, PARAMS)
    trades: list[Trade] = []
    for s in res.signals:
        ses = window(s.signal_time)
        if ses is None or not _strong(h1, s.indication_time):
            continue
        buy = s.direction is Direction.BUY
        d = 1.0 if buy else -1.0
        estimate = s.entry_index_h1 == len(bars) - 1
        entry = bars[s.entry_index_h1].open + d * spread
        stop = s.sl_tight
        if (stop - entry) * d >= 0:
            continue
        levels = [w.level for w in res.h4_swings
                  if w.is_high is buy and h1[w.confirmed_at].available_at <= s.signal_time]
        tp = _target(s, entry, stop, levels)
        t = Trade("BUY" if buy else "SELL", ses, s.signal_time, bars[s.entry_index_h1].open_time, entry, estimate,
                  stop, tp, abs(tp - entry) / abs(entry - stop), s.key_level, s.sl_tight)
        if not estimate:
            _settle(t, m15, s.entry_index_h1)
        trades.append(t)

    # The live stage comes from the real candles only (the placeholder could confirm a swing early).
    live = run_icc(m15, h1, h4, PARAMS)
    cur = live.current
    if cur is None:
        state = {"stage": "WAITING_INDICATION", "text": "Waiting for a 1H candle to close beyond the last swing."}
    else:
        side = "BUY" if cur["direction"] == "buy" else "SELL"
        strong = _strong(h1, cur["indication_time"])
        state = {"stage": "", "direction": side, "key_level": cur["key_level"], "invalid_level": cur["creator"],
                 "correction_level": cur["correction_level"], "strong": strong}
        word = "above" if side == "BUY" else "below"
        inv = f"Invalid if 15m closes {'below' if side == 'BUY' else 'above'} {cur['creator']:.2f}."
        if not strong:
            state["stage"] = "WEAK_INDICATION"
            state["text"] = f"{side} indication, but the 1H candle was weak: no trade from it."
        elif cur["correction_level"] is None and not cur["deep"]:
            state["stage"] = "WAITING_CORRECTION"
            state["text"] = f"{side} indication done. Waiting for the correction on 15m. {inv}"
        else:
            state["stage"] = "WAITING_ENTRY"
            trig = cur["key_level"] if cur["deep"] else cur["correction_level"]
            if trig is None:  # deep pullback, correction swing not confirmed yet
                state["stage"] = "WAITING_CORRECTION"
                state["text"] = f"{side} indication done; price pulled back through it. Waiting for the correction to finish. {inv}"
            else:
                how = "back over the indication level" if cur["deep"] else "through the correction"
                state["text"] = (f"{side} setup: indication + correction done. Entry when a 15m candle closes "
                                 f"{word} {trig:.2f} ({how}) inside a London/New York window. {inv}")
            state["correction_level"] = trig
    state["structure"] = {"1H": [w.label for w in live.h4_swings if w.label][-4:],
                          "15m": [w.label for w in live.entry_swings if w.label][-4:]}
    state["price"] = m15[-1].close
    state["last_bar_close"] = last
    return trades, state


def summarise(trades: list[Trade]) -> dict:
    done = [t for t in trades if t.result_r is not None]
    if not done:
        return {"n": 0}
    rs = [t.result_r for t in done]
    return {"n": len(rs), "win_rate": round(sum(r > 0 for r in rs) / len(rs), 3),
            "avg_r": round(sum(rs) / len(rs), 3), "total_r": round(sum(rs), 2)}
