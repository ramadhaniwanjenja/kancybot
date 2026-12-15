"""Feasibility study: can anything known 2h before NFP/CPI/PPI/FOMC predict gold?

Run:  python -m gna.research.study
Writes gna/data/study_results.json (read by the engine's publishing gate) and
prints a summary. Every number in docs/05-STUDY-REPORT.md comes from this run.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from gna import blsdata
from gna.engine.features import FEATURES, MarketPanel, build_dataset, daily_by_ny_date
from gna.engine.model import EVENTS, Gate, make_model, score, walk_forward
from gna.events import NY, load_history
from gna.marketdata import SYMBOLS, fetch_bars

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "study_results.json"
CACHE = ROOT.parent / ".cache"
FIRST_TEST_YEAR = 2015
ALPHA = 0.05 / 4  # Bonferroni: four event types are tested


def load_panel(start=dt.datetime(2009, 1, 1), end=None) -> MarketPanel:
    end = end or dt.datetime.now(dt.timezone.utc)
    s = {k: daily_by_ny_date(fetch_bars(sym, start, end).frame) for k, sym in SYMBOLS.items()}
    return MarketPanel(s["gold"], s["dxy"], s["us10y"], s["us3m"], s["vix"])


def load_series() -> dict[str, pd.Series]:
    return blsdata.fetch(
        [blsdata.SERIES[k] for k in ("core_cpi", "ppi", "payrolls")], 2008, dt.date.today().year, CACHE
    )


def intraday_outcomes(events, start) -> pd.DataFrame:
    """Gold from the signal time (T-2h) to T+2h, from hourly bars (~2 years free)."""
    bars = fetch_bars(SYMBOLS["gold"], start, dt.datetime.now(dt.timezone.utc), "1h").frame
    rows = []
    for ev in events:
        if ev.release_utc < bars.index[0] or ev.release_utc > bars.index[-1]:
            continue
        t0, t1 = ev.analysis_utc, ev.release_utc + dt.timedelta(hours=2)
        a = bars[bars.index + pd.Timedelta(hours=1) <= t0]  # last COMPLETED bar before signal
        b = bars[bars.index + pd.Timedelta(hours=1) <= t1]
        if a.empty or b.empty or (t0 - (a.index[-1] + pd.Timedelta(hours=1))) > pd.Timedelta(hours=3):
            continue
        r = b["close"].iloc[-1] / a["close"].iloc[-1] - 1
        rows.append({"key": ev.key, "ret_window": float(r), "up_window": float(r > 0)})
    return pd.DataFrame(rows)


def run() -> dict:
    events = [e for e in load_history() if e.release_utc <= dt.datetime.now(dt.timezone.utc)]
    print(f"events: {len(events)}  ({events[0].release_ny:%Y-%m-%d} .. {events[-1].release_ny:%Y-%m-%d})")
    panel = load_panel()
    series = load_series()
    df = build_dataset(events, panel, series)
    df = df[df["date"] >= dt.date(2010, 1, 1)]
    print(f"rows with outcome: {df['up'].notna().sum()}  up-rate {df['up'].mean():.3f}")

    pred = walk_forward(df, FIRST_TEST_YEAR)
    overall = score(pred)
    per_event = {ev: score(pred[pred["event"] == ev]) for ev in EVENTS}
    gate = Gate.from_walk_forward(pred, alpha=ALPHA)

    # Does the daily-trained signal also call the T-2h -> T+2h window?
    intr = intraday_outcomes(events, dt.datetime.now() - dt.timedelta(days=725))
    window = None
    if not intr.empty:
        m = pred.merge(intr, on="key")
        if len(m):
            hits = int(((m["p_up"] >= 0.5) == (m["up_window"] == 1)).sum())
            from gna.engine.model import _binom_sf
            window = {"n": len(m), "accuracy": hits / len(m), "p_value": _binom_sf(hits, len(m)),
                      "up_rate": float(m["up_window"].mean())}

    # Event-day vs ordinary-day volatility: does the news matter at all? (it should)
    g = panel.gold
    r = np.log(g).diff().dropna()
    ev_days = set(df["date"])
    abs_ev = r[[d in ev_days for d in r.index]].abs().mean()
    abs_other = r[[d not in ev_days for d in r.index]].abs().mean()

    final = make_model().fit(df.dropna(subset=["up"])[FEATURES + ["event"]], df.dropna(subset=["up"])["up"].astype(int))
    coefs = dict(zip(list(FEATURES) + [f"event={e}" for e in EVENTS], final.named_steps["lr"].coef_[0].round(4).tolist()))

    def s2d(s):
        return {
            "n": s.n, "accuracy": s.accuracy, "base_accuracy": s.base_accuracy, "brier": s.brier,
            "brier_base": s.brier_base, "brier_skill": s.brier_skill, "logloss": s.logloss,
            "logloss_base": s.logloss_base, "p_value": s.p_value, "precision_up": s.precision_up,
            "recall_up": s.recall_up,
            "selective": {str(k): {"coverage": v[0], "accuracy": v[1], "n": v[2], "p_value": v[3]} for k, v in s.selective.items()},
            "calibration": [{"bin": c[0], "mean_p": c[1], "hit_rate": c[2], "n": c[3]} for c in s.calibration],
        }

    yearly = {int(y): s2d(score(pred[pred["year"] == y]))["accuracy"] for y in sorted(pred["year"].unique())}
    result = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "method": "walk-forward, refit each January, logistic regression C=0.1",
        "outcome": "gold (COMEX GC=F) close on release day vs previous close",
        "test_period": f"{FIRST_TEST_YEAR}-01-01 .. {pred['date'].max()}",
        "alpha": ALPHA,
        "n_events": int(df["up"].notna().sum()),
        "up_rate": float(df["up"].mean()),
        "event_day_abs_return": float(abs_ev),
        "other_day_abs_return": float(abs_other),
        "overall": s2d(overall),
        "per_event": {k: s2d(v) for k, v in per_event.items()},
        "yearly_accuracy": yearly,
        "intraday_window": window,
        "gate": {"validated": gate.validated, "min_margin": gate.min_margin},
        "coefficients": coefs,
    }
    OUT.write_text(json.dumps(result, indent=2, default=float))
    _print(result)
    return result


def _print(r):
    o = r["overall"]
    print(f"\nOUT-OF-SAMPLE {r['test_period']}  n={o['n']}")
    print(f"  accuracy {o['accuracy']:.3f}  (always-majority {o['base_accuracy']:.3f}, p vs coin {o['p_value']:.3f})")
    print(f"  brier {o['brier']:.4f} vs base {o['brier_base']:.4f}  skill {o['brier_skill']:+.3f}")
    for ev, s in r["per_event"].items():
        print(f"  {ev:5s} n={s['n']:3d} acc={s['accuracy']:.3f} base={s['base_accuracy']:.3f} "
              f"skill={s['brier_skill']:+.3f} p={s['p_value']:.3f} validated={r['gate']['validated'][ev]}")
    print("  selective (overall):", {k: (round(v['coverage'], 2), round(v['accuracy'], 3), v['n']) for k, v in o["selective"].items()})
    print("  calibration:", [(round(c['mean_p'], 3), round(c['hit_rate'], 3), c['n']) for c in o["calibration"]])
    print("  intraday window:", r["intraday_window"])
    print(f"  |ret| event days {r['event_day_abs_return']:.4f} vs other {r['other_day_abs_return']:.4f}")
    print("  yearly:", {y: round(a, 3) for y, a in r["yearly_accuracy"].items()})


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
