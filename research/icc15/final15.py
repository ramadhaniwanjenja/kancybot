import sys, json; sys.path.insert(0, __import__("os").path.dirname(__file__))
from study15 import *
import icc15
mk = []
for sym, name, sp in (("XAUUSDm", "GOLD", 0.24), ("USTECm", "NAS100", 2.2), ("USOILm", "OIL", 0.02)):
    mk.append(Market(name, exness(sym), sp, datetime(2026, 8, 1, tzinfo=UTC)))
mk.append(Market("BTC", binance(), 6.4, datetime(2026, 1, 1, tzinfo=UTC)))
if len(list((SCR / "duka/XAGUSD").glob("*.bin"))) > 150:
    mk.append(Market("SILVER", duka("XAGUSD", 1000), 0.03, datetime(2026, 8, 1, tzinfo=UTC)))
rule = dict(stop="corr", tp="struct", min_r=1.5, max_r=3.0, hours=8.0, strong=True)
out = {}
for m in mk:
    out[m.name] = {}
    for ses in ("LON", "NY"):
        s = summary(run(m, sessions=(ses,), **rule))
        t = summary(run(m, sessions=(ses,), period="test", **rule))
        out[m.name][ses] = {"n": s["n"], "win": round(s["win"], 3), "avg_r": round(s["avg"], 3),
                            "test_n": t["n"], "test_avg_r": round(t["avg"], 3)}
        print(m.name, ses, fmt(s), "| test", fmt(t))
print(json.dumps(out))
json.dump(out, open(SCR / "final15.json", "w"), indent=1)
# delay: enter one 15m bar later (the app's data is 10-15 min late)
orig = icc15.simulate
def late(ctx, s, entry, stop, tp, mh):
    from dataclasses import replace
    d = 1 if s.direction is Direction.BUY else -1
    s2 = replace(s, entry_index_h1=s.entry_index_h1 + 1)
    e2 = ctx.lo[s2.entry_index_h1].open + d * ctx.spread
    if (stop - e2) * d >= 0 or (tp - e2) * d <= 0: return -1.0 if (stop - e2) * d >= 0 else 0.0, 0.0
    return orig(ctx, s2, e2, stop, tp, mh)
import study15; study15.simulate = late
s, per = pooled(mk, **rule)
print("entry 15 min late, all data:", fmt(s), {k: round(v["avg"], 2) for k, v in per.items()})
study15.simulate = orig
s, per = pooled(mk, **rule)
print("on time, all data:          ", fmt(s), {k: round(v["avg"], 2) for k, v in per.items()})
