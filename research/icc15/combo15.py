import sys; sys.path.insert(0, __import__("os").path.dirname(__file__))
from study15 import *
mk = []
for sym, name, sp in (("XAUUSDm", "GOLD", 0.24), ("USTECm", "NAS100", 2.2), ("USOILm", "OIL", 0.02)):
    mk.append(Market(name, exness(sym), sp, datetime(2026, 8, 1, tzinfo=UTC)))
mk.append(Market("BTC", binance(), 6.4, datetime(2026, 1, 1, tzinfo=UTC)))
base = dict(stop="corr", tp="struct", min_r=1.5, max_r=3.0, hours=8.0)
combos = {
  "baseline": {},
  "strong": dict(strong=True),
  "strong+London": dict(strong=True, sessions=("LON",)),
  "strong+pad0.5": dict(strong=True, stop_pad=0.5),
  "strong+TP1-3": dict(strong=True, min_r=1.0),
  "strong+pad0.5+TP1-3": dict(strong=True, stop_pad=0.5, min_r=1.0),
  "strong+London+pad0.5": dict(strong=True, sessions=("LON",), stop_pad=0.5),
  "strong+London+pad0.5+TP1-3": dict(strong=True, sessions=("LON",), stop_pad=0.5, min_r=1.0),
  "ALL4 + exit24h": dict(strong=True, sessions=("LON",), stop_pad=0.5, min_r=1.0, hours=24.0),
}
for name, kw in combos.items():
    tr, _ = pooled(mk, period="train", **{**base, **kw})
    te, per = pooled(mk, period="test", **{**base, **kw})
    print(f"{name:30s} TRAIN {fmt(tr)} | TEST {fmt(te)}")
    print("     test per market:", "  ".join(f"{k} {v['avg']:+.2f} (n={v['n']})" for k, v in per.items()))
