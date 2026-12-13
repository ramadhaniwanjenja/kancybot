"""Check the MQL5 ICC indicator against the Python engine the backtest measured.

Usage::

    goldai-icc-parity path/to/goldai_history path/to/goldai_icc_signals.csv

The indicator writes ``goldai_icc_signals.csv`` to ``MQL5/Files`` when it is
attached to a chart. The two engines start from different first bars (the
indicator looks back a fixed number of 1H bars from today), so signals are
compared only after both have had ``--warmup-days`` of history, and only up to
the last bar the exported history contains.

Exit code 0 = every signal in the overlap matches; 1 = a mismatch, listed.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path

from goldai.analysis.icc import ICCParams, run_icc
from goldai.cli.icc_report import load

FIELDS = ("key_level", "creator", "lower_high_level", "sl_tight", "sl_wide", "tp1", "tp2")


def _num(v: str) -> float | None:
    return float(v) if v.strip() else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("history", type=Path)
    ap.add_argument("mt5_csv", type=Path)
    ap.add_argument("--symbol", default="XAUUSDm")
    ap.add_argument("--warmup-days", type=int, default=30)
    ap.add_argument("--tol", type=float, default=0.05,
                    help="price tolerance (SL buffers use ATR, which depends on the first bar)")
    args = ap.parse_args(argv)

    h1, h4, d1, _ = load(args.history, args.symbol)
    py = run_icc(h1, h4, d1, ICCParams()).signals

    with args.mt5_csv.open(newline="", encoding="utf-8", errors="replace") as fh:
        mt = list(csv.DictReader(fh))
    if not mt:
        print("the MT5 file has no signals")
        return 1

    def ts(s: str) -> datetime:
        return datetime.strptime(s.strip(), "%Y-%m-%d %H:%M")

    mt_first = ts(mt[0]["signal_time_utc"])
    start = max(h1[0].open_time.replace(tzinfo=None), mt_first) + timedelta(days=args.warmup_days)
    end = h1[-2].available_at.replace(tzinfo=None)

    py_by_t = {s.signal_time.replace(tzinfo=None): s for s in py
               if start <= s.signal_time.replace(tzinfo=None) <= end}
    mt_by_t = {ts(r["signal_time_utc"]): r for r in mt
               if start <= ts(r["signal_time_utc"]) <= end}

    print(f"Comparing {start:%Y-%m-%d} to {end:%Y-%m-%d}: "
          f"{len(py_by_t)} Python signals, {len(mt_by_t)} MT5 signals")
    bad = 0
    for t in sorted(set(py_by_t) | set(mt_by_t)):
        p, m = py_by_t.get(t), mt_by_t.get(t)
        if p is None or m is None:
            print(f"  {t:%Y-%m-%d %H:%M}  only in {'MT5' if p is None else 'Python'}")
            bad += 1
            continue
        diffs = []
        if p.direction.value != m["direction"]:
            diffs.append(f"direction {p.direction.value} vs {m['direction']}")
        pv = {"key_level": p.key_level, "creator": p.creator,
              "lower_high_level": p.lower_high_level,
              "sl_tight": p.sl_tight, "sl_wide": p.sl_wide, "tp1": p.tp1, "tp2": p.tp2}
        for f in FIELDS:
            a, b = pv[f], _num(m[f])
            if a is None or b is None or (isinstance(a, float) and math.isnan(a)):
                if (a is None) != (b is None):
                    diffs.append(f"{f} {a} vs {b}")
                continue
            if abs(a - b) > args.tol:
                diffs.append(f"{f} {a:.3f} vs {b:.3f}")
        if diffs:
            bad += 1
            print(f"  {t:%Y-%m-%d %H:%M}  " + "; ".join(diffs))
    print("PARITY OK" if bad == 0 else f"PARITY FAILED: {bad} mismatching signal(s)")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
