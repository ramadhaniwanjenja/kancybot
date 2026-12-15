"""The study behind every signal. Run: python -m gna.research.study

1. Direction model: walk-forward test 2015 → today on release days (16 years of daily data),
   then on the window a trader actually uses: entry just before the release → +1h and +4h.
2. Calibration: how often calls at each probability were right (this becomes the app's %).
3. Reaction profiles: per event, how often the release-day candle was a sustained move
   or a wick (spike and reversal), how big the move usually is, and whether the first
   hour's direction lasted - split by today's volatility regime.

Writes gna/data/study_results.json, which the live engine reads.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from gna import blsdata, nowcast
from gna.engine.features import FEATURES, MODEL_FEATURES, MarketPanel, build_dataset, reversal_score
from gna.engine.model import EVENTS, Calibration, Gate, _binom_sf, make_model, score, walk_forward
from gna.events import load_history
from gna.marketdata import SYMBOLS, fetch_bars, load_panel as _load_panel

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "study_results.json"
CACHE = ROOT.parent / ".cache"
FIRST_TEST_YEAR = 2015
ALPHA = 0.05 / 4  # Bonferroni: four event types


def load_panel(start=dt.datetime(2009, 1, 1), end=None) -> MarketPanel:
    panel, failed = _load_panel(start, end or dt.datetime.now(dt.timezone.utc))
    if failed:
        print("confirming markets unavailable:", failed)
    return panel


def load_series() -> dict[str, pd.Series]:
    return blsdata.fetch([blsdata.SERIES[k] for k in ("core_cpi", "ppi", "payrolls")], 2008,
                         dt.date.today().year, CACHE)


def load_nowcasts() -> dict:
    try:
        return nowcast.fetch(CACHE)
    except nowcast.NowcastError as exc:
        print("nowcast unavailable:", exc)
        return {}


def hourly_gold(days: int = 725) -> pd.DataFrame:
    return fetch_bars(SYMBOLS["gold"], dt.datetime.now() - dt.timedelta(days=days),
                      dt.datetime.now(dt.timezone.utc), "1h").frame


def intraday_reactions(events, bars: pd.DataFrame) -> pd.DataFrame:
    """Entry = last hourly close at/before the release (the closest free proxy for
    "one minute before"); exits 1h and 4h after the release."""
    rows = []
    end_of = bars.index + pd.Timedelta(hours=1)
    for ev in events:
        t = ev.release_utc
        if t < bars.index[0] or t + dt.timedelta(hours=4) > end_of[-1]:
            continue
        a = bars[end_of <= t]
        if a.empty or t - (a.index[-1] + pd.Timedelta(hours=1)) > pd.Timedelta(hours=2):
            continue
        p0 = a["close"].iloc[-1]
        win = bars[(bars.index >= a.index[-1] + pd.Timedelta(hours=1)) & (end_of <= t + dt.timedelta(hours=4))]
        b1 = bars[end_of <= t + dt.timedelta(hours=1)]
        if win.empty or b1.empty:
            continue
        r1, r4 = b1["close"].iloc[-1] / p0 - 1, win["close"].iloc[-1] / p0 - 1
        rows.append({"key": ev.key, "event": ev.type.value, "ret_1h": float(r1), "ret_4h": float(r4),
                     "up_1h": float(r1 > 0), "up_4h": float(r4 > 0),
                     "max_up": float(win["high"].max() / p0 - 1), "max_down": float(win["low"].min() / p0 - 1),
                     "held": bool(np.sign(r1) == np.sign(r4) and abs(r4) >= abs(r1)),
                     "reversed": bool(np.sign(r1) != np.sign(r4))})
    return pd.DataFrame(rows)


def profiles(df: pd.DataFrame, intr: pd.DataFrame) -> dict:
    """Per event and volatility regime: candle shapes, typical range, first-hour persistence."""
    out = {}
    d = df.dropna(subset=["shape"]).copy()
    # Regime = volatility vs the median of the previous ~50 releases (about one year), known beforehand
    ref = d["gold_vol_20d"].shift(1).rolling(50, min_periods=20).median()
    d["regime"] = np.where(d["gold_vol_20d"] > ref, "high", "low")
    for ev in EVENTS:
        e = d[d["event"] == ev]
        prof = {}
        for regime in ("all", "high", "low"):
            sub = e if regime == "all" else e[e["regime"] == regime]
            if len(sub) < 15:
                continue
            shares = sub["shape"].value_counts(normalize=True).to_dict()
            prof[regime] = {
                "n": int(len(sub)),
                "trend_up": round(shares.get("trend_up", 0), 3),
                "trend_down": round(shares.get("trend_down", 0), 3),
                "wick": round(shares.get("wick", 0), 3),
                "mixed": round(shares.get("mixed", 0), 3),
                "median_range_pct": round(float(sub["range_pct"].median()), 5),
            }
        i = intr[intr["event"] == ev] if len(intr) else intr
        if len(i) >= 8:
            prof["intraday"] = {
                "n": int(len(i)),
                "held_4h": round(float(i["held"].mean()), 3),
                "reversed_4h": round(float(i["reversed"].mean()), 3),
                "median_abs_1h_pct": round(float(i["ret_1h"].abs().median()), 5),
                "median_abs_4h_pct": round(float(i["ret_4h"].abs().median()), 5),
                "median_max_up_pct": round(float(i["max_up"].median()), 5),
                "median_max_down_pct": round(float(i["max_down"].median()), 5),
            }
        out[ev] = prof
    return out


PRIOR = 10  # shrink each hit rate towards 50% as if 10 right + 10 wrong had been seen first


def signal_rule(df: pd.DataFrame, intr: pd.DataFrame) -> dict:
    """Track record of the direction rule (reversal vote, tie -> BUY) on every release day."""
    d = df.dropna(subset=["up"]).copy()
    d["score"] = [reversal_score(r) for r in d.to_dict("records")]
    d["buy"] = d["score"] >= 0
    d["hit"] = d["buy"] == (d["up"] == 1)
    d["year"] = [x.year for x in d["date"]]

    def cell(x):
        n, h = int(len(x)), int(x["hit"].sum())
        return {"n": n, "hits": h, "hit_rate": h / n if n else None, "confidence": (h + PRIOR) / (n + 2 * PRIOR),
                "p_value": _binom_sf(h, n) if n else None}

    out = {"rule": "reversal vote of 16 checks; tie -> BUY", "prior": PRIOR,
           "all": cell(d), "since_2018": cell(d[d["year"] >= 2018]), "per_event": {},
           "yearly": {int(y): round(float(g["hit"].mean()), 3) for y, g in d.groupby("year")}}
    for ev in EVENTS:
        e = d[d["event"] == ev]
        out["per_event"][ev] = {"all": cell(e), "BUY": cell(e[e["buy"]]), "SELL": cell(e[~e["buy"]])}
    if len(intr):
        m = d.merge(intr, on="key")
        out["trader_window"] = {}
        for h in ("1h", "4h"):
            hit = m["buy"] == (m[f"up_{h}"] == 1)
            out["trader_window"][h] = {"n": int(len(m)), "hits": int(hit.sum()),
                                       "hit_rate": float(hit.mean()) if len(m) else None,
                                       "p_value": _binom_sf(int(hit.sum()), len(m)) if len(m) else None}
    return out


def _s2d(s):
    return {
        "n": s.n, "accuracy": s.accuracy, "base_accuracy": s.base_accuracy, "brier": s.brier,
        "brier_base": s.brier_base, "brier_skill": s.brier_skill, "logloss": s.logloss,
        "logloss_base": s.logloss_base, "p_value": s.p_value, "precision_up": s.precision_up,
        "recall_up": s.recall_up,
        "selective": {str(k): {"coverage": v[0], "accuracy": v[1], "n": v[2], "p_value": v[3]} for k, v in s.selective.items()},
        "calibration": [{"bin": c[0], "mean_p": c[1], "hit_rate": c[2], "n": c[3]} for c in s.calibration],
    }


def run() -> dict:
    events = load_history()
    print(f"events: {len(events)}  ({events[0].release_ny:%Y-%m-%d} .. {events[-1].release_ny:%Y-%m-%d})")
    panel, series, nows = load_panel(), load_series(), load_nowcasts()
    df = build_dataset(events, panel, series, nows)
    df = df[df["date"] >= dt.date(2010, 1, 1)]
    print(f"rows with outcome: {df['up'].notna().sum()}  up-rate {df['up'].mean():.3f}")
    print("feature coverage:", {f: round(df[f].notna().mean(), 2) for f in FEATURES if df[f].notna().mean() < 0.95})

    pred = walk_forward(df, FIRST_TEST_YEAR)
    overall, per_event = score(pred), {ev: score(pred[pred["event"] == ev]) for ev in EVENTS}
    gate = Gate.from_walk_forward(pred, alpha=ALPHA)
    cal = Calibration.fit(pred)
    pred["p_cal"] = [cal(p) for p in pred["p_up"]]

    # The trader's window: entry just before the release -> +1h / +4h
    bars = hourly_gold()
    intr = intraday_reactions(events, bars)
    window = {}
    if len(intr):
        m = pred.merge(intr, on="key")
        for h in ("1h", "4h"):
            hits = int(((m["p_up"] >= 0.5) == (m[f"up_{h}"] == 1)).sum())
            window[h] = {"n": len(m), "accuracy": hits / len(m) if len(m) else None,
                         "p_value": _binom_sf(hits, len(m)) if len(m) else None,
                         "up_rate": float(m[f"up_{h}"].mean()) if len(m) else None}

    # Robustness: the same model with all 21 inputs, and gradient boosting on all 21
    expanded = score(walk_forward(df, FIRST_TEST_YEAR, features=FEATURES))
    gbm = _gbm_walk_forward(df)

    d_all = df.dropna(subset=["up"])
    final = make_model().fit(d_all[MODEL_FEATURES + ["event"]], d_all["up"].astype(int))
    coefs = dict(zip(list(MODEL_FEATURES) + [f"event={e}" for e in EVENTS], final.named_steps["lr"].coef_[0].round(4).tolist()))

    result = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "method": "walk-forward, refit each January, logistic regression (L2), 10 features + event type",
        "outcome": "gold (COMEX GC=F) close on release day vs previous close",
        "test_period": f"{FIRST_TEST_YEAR}-01-01 .. {pred['date'].max()}",
        "alpha": ALPHA,
        "n_events": int(df["up"].notna().sum()),
        "up_rate": float(df["up"].mean()),
        "overall": _s2d(overall),
        "per_event": {k: _s2d(v) for k, v in per_event.items()},
        "yearly_accuracy": {int(y): score(pred[pred["year"] == y]).accuracy for y in sorted(pred["year"].unique())},
        "trader_window": window,
        "gbm_accuracy": gbm,
        "expanded_model": {"features": len(FEATURES), "accuracy": expanded.accuracy, "brier_skill": expanded.brier_skill,
                           "p_value": expanded.p_value},
        "calibration": {"a": cal.a, "b": cal.b},
        "calibrated_hit_rates": _cal_table(pred),
        "gate": {"validated": gate.validated, "min_margin": gate.min_margin},
        "profiles": profiles(df, intr),
        "signal_rule": signal_rule(df, intr),
        "coefficients": coefs,
    }
    OUT.write_text(json.dumps(result, indent=2, default=float))
    _print(result)
    return result


def _gbm_walk_forward(df: pd.DataFrame) -> float | None:
    from sklearn.ensemble import HistGradientBoostingClassifier
    d = df.dropna(subset=["up"]).copy()
    d["year"] = [x.year for x in d["date"]]
    X = lambda t: pd.get_dummies(t[FEATURES + ["event"]], columns=["event"]).reindex(  # noqa: E731
        columns=FEATURES + [f"event_{e}" for e in EVENTS], fill_value=0).astype(float)
    hits = n = 0
    for y in sorted(v for v in d["year"].unique() if v >= FIRST_TEST_YEAR):
        tr, te = d[d["year"] < y], d[d["year"] == y]
        m = HistGradientBoostingClassifier(max_depth=2, max_iter=150, learning_rate=0.05, random_state=0).fit(X(tr), tr["up"])
        hits += int(((m.predict_proba(X(te))[:, 1] >= 0.5) == (te["up"] == 1)).sum())
        n += len(te)
    return hits / n if n else None


def _cal_table(pred: pd.DataFrame) -> list[dict]:
    """How often the CALLED direction was right, by calibrated confidence."""
    conf = np.where(pred["p_up"] >= 0.5, pred["p_cal"], 1 - pred["p_cal"])
    right = (pred["p_up"] >= 0.5) == (pred["up"] == 1)
    out = []
    for lo, hi in ((0, 0.48), (0.48, 0.5), (0.5, 0.52), (0.52, 0.55), (0.55, 1.0)):
        m = (conf >= lo) & (conf < hi)
        if m.sum():
            out.append({"confidence": f"{lo:.2f}-{hi:.2f}", "n": int(m.sum()), "mean_conf": float(conf[m].mean()),
                        "hit_rate": float(right[m].mean())})
    return out


def _print(r):
    o = r["overall"]
    print(f"\nOUT-OF-SAMPLE {r['test_period']}  n={o['n']}")
    print(f"  accuracy {o['accuracy']:.3f}  (always-majority {o['base_accuracy']:.3f}, p vs coin {o['p_value']:.3f})")
    print(f"  brier {o['brier']:.4f} vs base {o['brier_base']:.4f}  skill {o['brier_skill']:+.3f}   GBM acc {r['gbm_accuracy']:.3f}")
    for ev, s in r["per_event"].items():
        print(f"  {ev:5s} n={s['n']:3d} acc={s['accuracy']:.3f} base={s['base_accuracy']:.3f} "
              f"skill={s['brier_skill']:+.3f} p={s['p_value']:.3f} validated={r['gate']['validated'][ev]}")
    print("  expanded 21-input model:", r["expanded_model"])
    print("  trader window:", r["trader_window"])
    print("  calibration:", r["calibration"], r["calibrated_hit_rates"])
    print("  yearly:", {y: round(a, 3) for y, a in r["yearly_accuracy"].items()})
    sr = r["signal_rule"]
    print("  DIRECTION RULE:", {k: round(sr[k]["hit_rate"], 3) for k in ("all", "since_2018")},
          "trader window:", sr.get("trader_window"))
    for ev, c in sr["per_event"].items():
        print(f"    {ev}: BUY {c['BUY']['hits']}/{c['BUY']['n']} -> shows {c['BUY']['confidence']:.0%}   "
              f"SELL {c['SELL']['hits']}/{c['SELL']['n']} -> shows {c['SELL']['confidence']:.0%}")
    for ev, p in r["profiles"].items():
        print(f"  profile {ev}: {p}")


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
