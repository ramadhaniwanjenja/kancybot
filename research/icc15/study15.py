"""ICC 1H/15m study across markets: baseline (owner's rule), one twist at a time on TRAIN, combo on TEST."""
from __future__ import annotations

import csv
import glob
import json
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, __import__("os").path.dirname(__file__))
from icc15 import (Ctx, ICCParams, Direction, SwingTracker, aggregate, build, load_minutes, plan, session_of,
                   simulate, summary, Trade, NY)
from goldai.core.candles import load_manifest, load_series

UTC = timezone.utc
import os
SCR = Path(os.environ.get("ICC15_DATA", "."))  # folder holding binance/ and duka/
H = Path(os.environ.get("GOLDAI_HISTORY", "~/.mt5/drive_c/Program Files/MetaTrader 5/MQL5/Files/goldai_history")).expanduser()


def exness(sym):
    off = load_manifest(H / "manifest.json").server_gmt_offset_sec
    return {tf: list(load_series(H / f"{sym}_{tf}.csv", sym, tf, off).candles[:-1]) for tf in ("M15", "H1", "H4", "D1")}


def binance():
    mins = []
    for f in sorted(glob.glob(str(SCR / "binance/BTCUSDT-15m-*.csv"))):
        for r in csv.reader(open(f)):
            t = int(r[0])
            t = t // 1000 if t > 10**14 else t  # 2025+ files are in microseconds
            mins.append((t // 1000, float(r[1]), float(r[2]), float(r[3]), float(r[4])))
    return {"M15": aggregate(mins, 900), "H1": aggregate(mins, 3600), "H4": aggregate(mins, 14400),
            "D1": aggregate(mins, 86400)}


def duka(name, scale):
    m = load_minutes(str(SCR / "duka"), name, scale)
    return {"M15": aggregate(m, 900), "H1": aggregate(m, 3600), "H4": aggregate(m, 14400), "D1": aggregate(m, 86400)}


def d1_trend_at(d1, t):
    tr = SwingTracker(3)
    for b in d1:
        if b.available_at > t:
            break
        tr.add(b)
    return tr.trend()


class Market:
    def __init__(self, name, ser, spread, split, entry="M15", mid="H1", hi="H4", params=None):
        self.name, self.split = name, split
        p = params or ICCParams(session_start_hour_utc=0, session_end_hour_utc=24)
        self.ctx = build(name, ser[entry], ser[mid], ser[hi], spread, p)
        self.mid = ser[mid]
        self.midx = {b.open_time: b for b in ser[mid]}
        # daily trend per signal (cheap enough: few hundred signals)
        d1 = ser["D1"]
        self.dtrend = {}
        tr = SwingTracker(3)
        k = 0
        for s in sorted(self.ctx.res.signals, key=lambda s: s.signal_time):
            while k < len(d1) and d1[k].available_at <= s.signal_time:
                tr.add(d1[k])
                k += 1
            self.dtrend[s.signal_time] = tr.trend()


def run(m: Market, *, stop="corr", tp="struct", min_r=1.5, max_r=3.0, hours=8.0, sessions=("LON", "NY"),
        trend4=False, trendD=False, retest=False, strong=False, first=False, fresh=None, stop_pad=0.0,
        period="all", session_filter=True):
    ctx = m.ctx
    out = []
    seen = set()
    for s in ctx.res.signals:
        if period == "train" and s.signal_time >= m.split:
            continue
        if period == "test" and s.signal_time < m.split:
            continue
        ses = session_of(s.signal_time) if session_filter else "ALL"
        if ses not in sessions and session_filter:
            continue
        buy = s.direction is Direction.BUY
        want = "up" if buy else "down"
        if trend4 and s.d1_trend != want:  # third timeframe tracker (H4 here, D1 on the 4H/1H study)
            continue
        if trendD and m.dtrend.get(s.signal_time) != want:
            continue
        a = ctx.atr[s.entry_index_h1 - 1] or 0.0
        if retest:
            if buy and s.sl_tight > s.key_level + 0.5 * a:
                continue
            if not buy and s.sl_tight < s.key_level - 0.5 * a:
                continue
        if strong:
            b = m.midx.get(s.indication_time)
            if b is None or (b.high - b.low) <= 0 or abs(b.close - b.open) / (b.high - b.low) < 0.6:
                continue
        if fresh is not None and (s.signal_time - s.indication_time).total_seconds() / 3600 > fresh:
            continue
        key = (s.signal_time.astimezone(NY).date(), ses)
        if first and key in seen:
            continue
        sig = s
        if stop_pad:
            d = 1 if buy else -1
            sig = replace(s, sl_tight=s.sl_tight - d * stop_pad * a)
        p = plan(ctx, sig, stop, tp, min_r, max_r)
        if p is None:
            continue
        seen.add(key)
        r, hrs = simulate(ctx, sig, *p, hours)
        out.append(Trade(sig, ses, r, abs(p[2] - p[0]) / abs(p[0] - p[1]), abs(p[0] - p[1]), hrs))
    return out


def pooled(markets, **kw):
    allt = []
    per = {}
    for m in markets:
        t = run(m, **kw)
        per[m.name] = summary(t)
        allt += t
    return summary(allt), per


def fmt(s):
    if not s["n"]:
        return "n=0"
    return f"n={s['n']:4d} win={s['win']:.0%} avg={s['avg']:+.3f} pf={s['pf']:.2f}"


if __name__ == "__main__":
    mk = []
    for sym, name, sp in (("XAUUSDm", "GOLD", 0.24), ("USTECm", "NAS100", 2.2), ("USOILm", "OIL", 0.02)):
        mk.append(Market(name, exness(sym), sp, datetime(2026, 8, 1, tzinfo=UTC)))
    mk.append(Market("BTC", binance(), 6.4, datetime(2026, 1, 1, tzinfo=UTC)))
    if (SCR / "duka/XAGUSD").exists() and len(list((SCR / "duka/XAGUSD").glob("*.bin"))) > 200:
        mk.append(Market("SILVER", duka("XAGUSD", 1000), 0.03, datetime(2026, 8, 1, tzinfo=UTC)))
    for m in mk:
        sig = m.ctx.res.signals
        print(m.name, "signals", len(sig), sig[0].signal_time.date(), "->", sig[-1].signal_time.date())

    base = dict(stop="corr", tp="struct", min_r=1.5, max_r=3.0, hours=8.0)
    print("\n== BASELINE (owner's rule: SL end of correction, TP nearest 1H level >=1.5R cap 3R, exit 8h)")
    for period in ("train", "test", "all"):
        s, per = pooled(mk, period=period, **base)
        print(f"{period:5s} ALL {fmt(s)}")
        for k, v in per.items():
            print(f"        {k:7s} {fmt(v)}")

    twists = {
        "4H trend agrees": dict(trend4=True),
        "Daily trend agrees": dict(trendD=True),
        "correction retests the I level": dict(retest=True),
        "strong indication candle": dict(strong=True),
        "first signal per session": dict(first=True),
        "London only": dict(sessions=("LON",)),
        "New York only": dict(sessions=("NY",)),
        "setup <= 6h old": dict(fresh=6),
        "SL + 0.5 ATR pad": dict(stop_pad=0.5),
        "SL + 1 ATR pad": dict(stop_pad=1.0),
        "TP struct 2-3R": dict(min_r=2.0),
        "TP struct 1-3R": dict(min_r=1.0),
        "TP fixed 1.5R": dict(tp="fixed", min_r=1.5),
        "TP fixed 2R": dict(tp="fixed", min_r=2.0),
        "TP fixed 1R": dict(tp="fixed", min_r=1.0),
        "exit 4h": dict(hours=4.0),
        "exit 24h": dict(hours=24.0),
        "SL wide (1H swing)": dict(stop="wide"),
    }
    print("\n== ONE TWIST AT A TIME, TRAIN only (pooled)")
    base_train = pooled(mk, period="train", **base)[0]
    print(f"{'baseline':34s} {fmt(base_train)}")
    res = {}
    for name, kw in twists.items():
        s, per = pooled(mk, period="train", **{**base, **kw})
        res[name] = (s, per)
        agree = sum(1 for v in per.values() if v["n"] and v["avg"] > 0)
        print(f"{name:34s} {fmt(s)}  markets>0: {agree}/{len(per)}")
    json.dump({k: v[0] for k, v in res.items()}, open(SCR / "study15_train.json", "w"), default=str)
