"""Flexible ICC (docs/20): correction swing size, entry style, stop placement, trailing stop.

Both modes: 1h chart (4H/1H/D1) and 15m chart (1H/15m/4H, London/NY windows, 8h exit).
Train first, then the unseen period, pooled over gold, Nasdaq, oil (Exness 2026) and BTC (Binance).
"""
from __future__ import annotations

import sys
from dataclasses import replace
from datetime import datetime, timezone

sys.path.insert(0, __import__("os").path.dirname(__file__))
from icc15 import SwingTracker, session_of, summary  # noqa: E402
from study15 import binance, exness  # noqa: E402

from goldai.analysis.icc import Direction, ICCParams, run_icc  # noqa: E402

UTC = timezone.utc


class M:
    def __init__(self, name, ser, spread, split, mode, params):
        self.name, self.spread, self.split, self.mode = name, spread, split, mode
        lo, mid, hi = ("M15", "H1", "H4") if mode == "15m" else ("H1", "H4", "D1")
        self.lo, self.mid = ser[lo], ser[mid]
        self.res = run_icc(self.lo, self.mid, ser[hi], params)
        self.midx = {b.open_time: b for b in self.mid}
        cs = params.correction_pivot_strength or params.pivot_strength_h1
        t = SwingTracker(cs)
        self.sw_lo = []  # (confirm index, swing) on the entry TF
        for i, b in enumerate(self.lo):
            for s in t.add(b):
                self.sw_lo.append((i, s))
        t4 = SwingTracker(params.pivot_strength_h4)
        self.sw_mid = []
        for b in self.mid:
            for s in t4.add(b):
                self.sw_mid.append((b.available_at, s))
        # entry-TF ATR for the trailing buffer
        self.atr = [None] * len(self.lo)
        a = None
        seed = []
        for i in range(1, len(self.lo)):
            b, pc = self.lo[i], self.lo[i - 1].close
            tr = max(b.high - b.low, abs(b.high - pc), abs(b.low - pc))
            if a is None:
                seed.append(tr)
                if len(seed) == 14:
                    a = sum(seed) / 14
            else:
                a = (a * 13 + tr) / 14
            self.atr[i] = a


def strong(m, s):
    b = m.midx.get(s.indication_time)
    return b is not None and b.high > b.low and abs(b.close - b.open) / (b.high - b.low) >= 0.6


def target(m, s, entry, stop, min_r, max_r):
    buy = s.direction is Direction.BUY
    d = 1.0 if buy else -1.0
    risk = abs(entry - stop)
    lv = [w.level for (at, w) in m.sw_mid if at <= s.signal_time and w.is_high is buy]
    if s.tp1 is not None:
        lv.append(s.tp1)
    lo, hi = entry + d * min_r * risk, entry + d * max_r * risk
    ok = [x for x in lv if (x - lo) * d >= 0]
    best = (min(ok) if buy else max(ok)) if ok else None
    return hi if best is None or (best - hi) * d > 0 else best


def sim(m, s, entry, stop, tp, max_hours, trail):
    buy = s.direction is Direction.BUY
    risk = abs(entry - stop)
    sl = stop
    t0 = m.lo[s.entry_index_h1].open_time
    k0 = s.entry_index_h1
    swi = 0
    while swi < len(m.sw_lo) and m.sw_lo[swi][0] < k0:
        swi += 1
    for k in range(k0, len(m.lo)):
        b = m.lo[k]
        if (buy and b.low <= sl) or (not buy and b.high >= sl):
            return (sl - entry) / risk if buy else (entry - sl) / risk
        if (buy and b.high >= tp) or (not buy and b.low <= tp):
            return abs(tp - entry) / risk
        hrs = (b.available_at - t0).total_seconds() / 3600
        if max_hours is not None and hrs >= max_hours:
            return ((b.close - entry) if buy else (entry - b.close)) / risk
        if trail:
            # Koddz: "when the market created another lower high, I moved my stop loss"
            while swi < len(m.sw_lo) and m.sw_lo[swi][0] <= k:
                _, w = m.sw_lo[swi]
                swi += 1
                if w.index < k0:
                    continue
                buf = 0.1 * (m.atr[k] or 0.0)
                if buy and not w.is_high and w.price - buf > sl and w.price - buf < b.close:
                    sl = w.price - buf
                if not buy and w.is_high and w.price + buf < sl and w.price + buf > b.close:
                    sl = w.price + buf
    return None


def trades(m, stop="recent", trail=False, min_r=None, max_r=None, use_strong=True, period="all"):
    min_r = min_r or (1.5 if m.mode == "15m" else 2.0)
    max_r = max_r or (3.0 if m.mode == "15m" else 4.0)
    hours = 8.0 if m.mode == "15m" else None
    out = []
    for s in m.res.signals:
        if period == "train" and s.signal_time >= m.split:
            continue
        if period == "test" and s.signal_time < m.split:
            continue
        if m.mode == "15m" and session_of(s.signal_time) is None:
            continue
        if use_strong and not strong(m, s):
            continue
        buy = s.direction is Direction.BUY
        d = 1.0 if buy else -1.0
        entry = m.lo[s.entry_index_h1].open + d * m.spread
        sl = {"recent": s.sl_recent, "corr": s.sl_tight, "wide": s.sl_wide}[stop]
        if (sl - entry) * d >= 0:
            continue
        tp = target(m, s, entry, sl, min_r, max_r)
        r = sim(m, s, entry, sl, tp, hours, trail)
        out.append(type("T", (), {"r": r, "hours": 0.0})())
    return out


def pooled(ms, **kw):
    allt = []
    for m in ms:
        allt += trades(m, **kw)
    return summary(allt)


def fmt(s):
    return f"n={s['n']:4d} win={s['win']:.0%} avg={s['avg']:+.3f}" if s["n"] else "n=0"


def build(mode, params):
    ms = []
    for sym, name, sp in (("XAUUSDm", "GOLD", 0.24), ("USTECm", "NAS100", 2.2), ("USOILm", "OIL", 0.02)):
        ms.append(M(name, SER[sym], sp, datetime(2026, 8, 1, tzinfo=UTC), mode, params))
    ms.append(M("BTC", SER["BTC"], 6.4, datetime(2026, 1, 1, tzinfo=UTC), mode, params))
    return ms


if __name__ == "__main__":
    SER = {s: exness(s) for s in ("XAUUSDm", "USTECm", "USOILm")}
    SER["BTC"] = binance()
    for mode in ("1h", "15m"):
        base_p = ICCParams() if mode == "1h" else ICCParams(session_start_hour_utc=0, session_end_hour_utc=24)
        print(f"\n===== {mode} chart =====")
        print(f"{'correction pivot / entry':28s} {'stop':7s} {'trail':5s} | TRAIN | TEST")
        rows = []
        for cps in (1, 2, 3):
            for em in ("swing", "flex"):
                ms = build(mode, replace(base_p, correction_pivot_strength=cps, entry_mode=em))
                for stop in ("corr", "recent"):
                    for trail in (False, True):
                        tr = pooled(ms, stop=stop, trail=trail, period="train")
                        te = pooled(ms, stop=stop, trail=trail, period="test")
                        rows.append((cps, em, stop, trail, tr, te))
                        print(f"pivot {cps} / {em:5s}              {stop:7s} {str(trail):5s} | {fmt(tr)} | {fmt(te)}")
        best = max(rows, key=lambda r: r[4]["avg"] if r[4]["n"] >= 80 else -9)
        print("best on TRAIN:", best[:4], "-> TEST", fmt(best[5]))
