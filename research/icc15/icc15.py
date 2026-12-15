"""ICC research harness: 1H analysis / 15m entry (and 4H/1H), with stop/target/filter variants.

Research only. Run from python/ with the repo venv:
    ../.venv/bin/python3 icc15.py DUKA_DIR
"""
from __future__ import annotations

import os
import statistics
import struct
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from goldai.analysis.icc import Direction, ICCParams, Signal, SwingTracker, run_icc
from goldai.core.candles import Candle

UTC = timezone.utc
LON = ZoneInfo("Europe/London")
NY = ZoneInfo("America/New_York")

# instrument: (dukascopy name, price scale, spread in price)
INST = {
    "XAUUSD": ("XAUUSD", 1000, 0.24),
    "XAGUSD": ("XAGUSD", 1000, 0.03),
    "NAS100": ("USATECHIDXUSD", 1000, 2.2),
    "USOIL": ("LIGHTCMDUSD", 1000, 0.02),
    "BTCUSD": ("BTCUSD", 10, 6.4),
}


def load_minutes(root: str, name: str, scale: int) -> list[tuple[int, float, float, float, float]]:
    d = os.path.join(root, name)
    out = []
    for f in sorted(os.listdir(d)):
        if not f.endswith(".bin"):
            continue
        day = datetime.fromisoformat(f[:-4]).replace(tzinfo=UTC)
        t0 = int(day.timestamp())
        b = open(os.path.join(d, f), "rb").read()
        for k in range(0, len(b) - 23, 24):
            t, o, c, lo, hi, v = struct.unpack(">IIIIIf", b[k:k + 24])
            if v <= 0:
                continue  # flat filler minutes when the market is closed
            out.append((t0 + t, o / scale, hi / scale, lo / scale, c / scale))
    return out


def aggregate(mins, seconds: int) -> list[Candle]:
    bars: list[Candle] = []
    cur = None
    for t, o, h, lo, c in mins:
        start = t - t % seconds
        if cur is None or cur[0] != start:
            if cur is not None:
                bars.append(_mk(cur, seconds))
            cur = [start, o, h, lo, c]
        else:
            cur[2] = max(cur[2], h)
            cur[3] = min(cur[3], lo)
            cur[4] = c
    if cur is not None:
        bars.append(_mk(cur, seconds))
    return bars


def _mk(cur, seconds) -> Candle:
    ot = datetime.fromtimestamp(cur[0], UTC)
    return Candle(open_time=ot, available_at=ot + timedelta(seconds=seconds), open=cur[1],
                  high=cur[2], low=cur[3], close=cur[4], tick_volume=1, spread=0)


def atr_series(bars: list[Candle], n: int = 14) -> list[float | None]:
    out: list[float | None] = [None] * len(bars)
    a = None
    seed: list[float] = []
    for i in range(1, len(bars)):
        b, pc = bars[i], bars[i - 1].close
        tr = max(b.high - b.low, abs(b.high - pc), abs(b.low - pc))
        if a is None:
            seed.append(tr)
            if len(seed) == n:
                a = sum(seed) / n
        else:
            a = (a * (n - 1) + tr) / n
        out[i] = a
    return out


def session_of(t: datetime) -> str | None:
    """London = 08:00-12:00 London time, New York = 08:00-12:00 New York time (DST-aware).
    NY wins in the overlap hour, which only happens around DST changes."""
    ny = t.astimezone(NY)
    if 8 <= ny.hour < 12:
        return "NY"
    lo = t.astimezone(LON)
    if 8 <= lo.hour < 12:
        return "LON"
    return None


@dataclass
class Trade:
    sig: Signal
    session: str
    r: float | None
    planned_r: float
    risk: float
    hours: float


@dataclass
class Ctx:
    sym: str
    lo: list[Candle]   # entry timeframe
    mid: list[Candle]  # markup timeframe
    hi: list[Candle]   # trend timeframe
    res: object
    atr: list[float | None]
    spread: float
    mid_swings: list  # (available_at, swing) of the markup tracker


def build(sym: str, lo, mid, hi, spread, params: ICCParams) -> Ctx:
    res = run_icc(lo, mid, hi, params)
    t = SwingTracker(params.pivot_strength_h4)
    sw = []
    for b in mid:
        for s in t.add(b):
            sw.append((b.available_at, s))
    return Ctx(sym, lo, mid, hi, res, atr_series(lo), spread, sw)


def plan(ctx: Ctx, s: Signal, stop_kind: str, tp_kind: str, min_r: float, max_r: float):
    buy = s.direction is Direction.BUY
    d = 1.0 if buy else -1.0
    bar = ctx.lo[s.entry_index_h1]
    entry = bar.open + d * ctx.spread
    if stop_kind == "corr":
        stop = s.sl_tight
    elif stop_kind == "corr_atr":  # end of correction, but at least 1 ATR(entry TF) away
        a = ctx.atr[s.entry_index_h1 - 1] or 0.0
        stop = s.sl_tight
        if abs(entry - stop) < a:
            stop = entry - d * a
    else:
        stop = s.sl_wide
    risk = abs(entry - stop)
    if risk <= 0 or (stop - entry) * d >= 0:
        return None
    if tp_kind == "fixed":
        tp = entry + d * min_r * risk
    elif tp_kind == "peak":
        if s.tp1 is None:
            return None
        tp = s.tp1
        if abs(tp - entry) / risk < min_r:
            return None  # the area is too close to be worth it: skip the trade
    else:  # structure: nearest markup swing level (or the indication peak) >= min_r, cap max_r
        lv = [w.level for (at, w) in ctx.mid_swings if at <= s.signal_time and w.is_high is buy]
        if s.tp1 is not None:
            lv.append(s.tp1)
        lo_, hi_ = entry + d * min_r * risk, entry + d * max_r * risk
        ok = [x for x in lv if (x - lo_) * d >= 0]
        best = (min(ok) if buy else max(ok)) if ok else None
        tp = hi_ if best is None or (best - hi_) * d > 0 else best
    return entry, stop, tp


def simulate(ctx: Ctx, s: Signal, entry, stop, tp, max_hours: float | None) -> tuple[float | None, float]:
    buy = s.direction is Direction.BUY
    risk = abs(entry - stop)
    t0 = ctx.lo[s.entry_index_h1].open_time
    for k in range(s.entry_index_h1, len(ctx.lo)):
        b = ctx.lo[k]
        hrs = (b.available_at - t0).total_seconds() / 3600
        if (buy and b.low <= stop) or (not buy and b.high >= stop):
            return -1.0, hrs
        if (buy and b.high >= tp) or (not buy and b.low <= tp):
            return abs(tp - entry) / risk, hrs
        if max_hours is not None and hrs >= max_hours:
            ex = b.close  # one spread is charged at entry for both directions, as in icc_report
            return ((ex - entry) if buy else (entry - ex)) / risk, hrs
    return None, 0.0


def trades(ctx: Ctx, stop_kind="corr", tp_kind="struct", min_r=1.5, max_r=3.0, max_hours=8.0,
           sessions=("LON", "NY"), trend=False, retest=False, first_only=False) -> list[Trade]:
    out = []
    seen: set = set()
    for s in ctx.res.signals:
        ses = session_of(s.signal_time)
        if ses not in sessions:
            continue
        buy = s.direction is Direction.BUY
        if trend and s.d1_trend != ("up" if buy else "down"):
            continue
        if retest:
            # the correction came back to the indication level (within 0.5 ATR of the entry TF)
            a = ctx.atr[s.entry_index_h1 - 1] or 0.0
            corr = s.sl_tight  # correction extreme minus a 0.1 ATR buffer
            if buy and corr > s.key_level + 0.5 * a:
                continue
            if not buy and corr < s.key_level - 0.5 * a:
                continue
        key = (s.signal_time.astimezone(NY).date(), ses)
        if first_only and key in seen:
            continue
        p = plan(ctx, s, stop_kind, tp_kind, min_r, max_r)
        if p is None:
            continue
        seen.add(key)
        r, hrs = simulate(ctx, s, *p, max_hours)
        out.append(Trade(s, ses, r, abs(p[2] - p[0]) / abs(p[0] - p[1]), abs(p[0] - p[1]), hrs))
    return out


def summary(ts: list[Trade]) -> dict:
    rs = [t.r for t in ts if t.r is not None]
    if not rs:
        return {"n": 0, "win": 0.0, "avg": 0.0, "total": 0.0, "pf": 0.0}
    g = sum(r for r in rs if r > 0)
    l = -sum(r for r in rs if r <= 0)
    return {"n": len(rs), "win": sum(r > 0 for r in rs) / len(rs), "avg": statistics.fmean(rs),
            "total": sum(rs), "pf": g / l if l else float("inf"),
            "hold": statistics.median([t.hours for t in ts if t.r is not None])}
