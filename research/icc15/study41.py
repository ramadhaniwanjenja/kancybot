import sys; sys.path.insert(0, __import__("os").path.dirname(__file__))
from study15 import *
mk = []
for sym, name, sp in (("XAUUSDm", "GOLD", 0.24), ("USTECm", "NAS100", 2.2), ("USOILm", "OIL", 0.02)):
    mk.append(Market(name, exness(sym), sp, datetime(2026, 8, 1, tzinfo=UTC), "H1", "H4", "D1", ICCParams()))
mk.append(Market("BTC", binance(), 6.4, datetime(2026, 1, 1, tzinfo=UTC), "H1", "H4", "D1", ICCParams()))
base = dict(stop="corr", tp="struct", min_r=1.5, max_r=3.0, hours=None, session_filter=False)
combos = {
  "SL corr / TP 4H level 1.5-3R": {},
  "SL corr / TP 4H level 2-4R": dict(min_r=2.0, max_r=4.0),
  "SL corr / TP 4H level 1-3R": dict(min_r=1.0),
  "SL corr / TP indication peak (>=1R)": dict(tp="peak", min_r=1.0),
  "SL corr+0.5ATR / TP 1.5-3R": dict(stop_pad=0.5),
  "SL corr / strong ind / TP 1.5-3R": dict(strong=True),
  "SL corr / strong ind / TP 2-4R": dict(strong=True, min_r=2.0, max_r=4.0),
  "SL corr / strong / pad0.5 / TP 1.5-3R": dict(strong=True, stop_pad=0.5),
  "SL corr / Daily agrees / TP 1.5-3R": dict(trendD=True),
  "SL corr / retest / TP 1.5-3R": dict(retest=True),
  "SL wide / TP 2-4R (current)": dict(stop="wide", min_r=2.0, max_r=4.0),
  "SL wide / strong / TP 2-4R": dict(stop="wide", min_r=2.0, max_r=4.0, strong=True),
}
for name, kw in combos.items():
    tr, _ = pooled(mk, period="train", **{**base, **kw})
    te, per = pooled(mk, period="test", **{**base, **kw})
    print(f"{name:38s} TRAIN {fmt(tr)} | TEST {fmt(te)}")
    print("     test:", "  ".join(f"{k} {v['avg']:+.2f} (n={v['n']})" for k, v in per.items()))
