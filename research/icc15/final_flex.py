"""Chosen flexible settings: strong filter check, per market / window numbers (docs/20)."""
import json, sys
from dataclasses import replace
sys.path.insert(0, __import__("os").path.dirname(__file__))
import study_flex as sf
from study_flex import ICCParams, pooled, fmt, trades, summary, build
from icc15 import session_of
from study15 import binance, exness
sf.SER = {s: exness(s) for s in ("XAUUSDm", "USTECm", "USOILm")}
sf.SER["BTC"] = binance()
CHOSEN = {"1h": ICCParams(correction_pivot_strength=1, entry_mode="flex"),
          "15m": ICCParams(session_start_hour_utc=0, session_end_hour_utc=24, correction_pivot_strength=2, entry_mode="flex")}
out = {}
for mode, p in CHOSEN.items():
    ms = build(mode, p)
    print(f"== {mode}")
    for st in (True, False):
        print(f"  strong={st}: TRAIN {fmt(pooled(ms, stop='corr', use_strong=st, period='train'))} | TEST {fmt(pooled(ms, stop='corr', use_strong=st, period='test'))}")
    out[mode] = {}
    for m in ms:
        if mode == "15m":
            row = {}
            for ses in ("LON", "NY"):
                keep = [s for s in m.res.signals]
                ts_all = trades(m, stop="corr")
                # split by window
            sig_ses = {}
            for ses in ("LON", "NY"):
                m2 = m
                orig = m2.res.signals
                m2.res.signals = [s for s in orig if session_of(s.signal_time) == ses]
                a, t = summary(trades(m2, stop="corr")), summary(trades(m2, stop="corr", period="test"))
                m2.res.signals = orig
                row[ses] = {"n": a["n"], "win": round(a["win"], 3), "avg_r": round(a["avg"], 3), "test_n": t["n"], "test_avg_r": round(t["avg"], 3)}
                print(f"   {m.name:7s} {ses}: {fmt(a)} | test {fmt(t)}")
            out[mode][m.name] = row
        else:
            a, t = summary(trades(m, stop="corr")), summary(trades(m, stop="corr", period="test"))
            out[mode][m.name] = {"n": a["n"], "win": round(a["win"], 3), "avg_r": round(a["avg"], 3), "test_n": t["n"], "test_avg_r": round(t["avg"], 3)}
            print(f"   {m.name:7s}: {fmt(a)} | test {fmt(t)}")
print(json.dumps(out))
