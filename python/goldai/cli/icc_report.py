"""ICC backtest report: what the ICC signals would have done (spec §8, ADR-007).

Usage::

    goldai-icc-report path/to/goldai_history [--symbol XAUUSDm] [--csv out.csv]

Measured in **R multiples** (profit or loss divided by the amount risked), so
the result does not depend on account size or lot size. Each trade pays the
spread recorded on its entry bar. Fills are at the NEXT 1H open after the
signal. When a bar touches both stop and target, the **stop wins**: ambiguity
is resolved against the strategy, never for it.

Nothing is tuned here. The pivot-strength table is a sensitivity check, not a
search for the best number: with tens of trades, picking the best of four
would be fitting noise.
"""

from __future__ import annotations

import argparse
import csv
import math
import statistics
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from goldai.analysis.icc import Direction, ICCParams, Signal, run_icc
from goldai.core.candles import Candle, load_manifest, load_series


@dataclass(frozen=True, slots=True)
class TradeResult:
    signal: Signal
    entry: float
    stop: float
    target: float
    exit_time: datetime | None
    r: float | None
    """None = still open at end of data (excluded from stats, counted)."""

    @property
    def risk_price(self) -> float:
        return abs(self.entry - self.stop)


def structure_target(
    sig: Signal, entry: float, stop: float, levels: list[float], *,
    min_r: float = 2.0, max_r: float = 4.0,
) -> float:
    """The TradingView plan (docs/18 section 3b): the nearest 4H swing level or the
    indication peak at least ``min_r`` away; if none before ``max_r``, ``max_r``.
    ``levels`` = body levels of the 4H swings on the target side known at the signal."""
    buy = sig.direction is Direction.BUY
    d = 1.0 if buy else -1.0
    risk = abs(entry - stop)
    lo, hi = entry + d * min_r * risk, entry + d * max_r * risk
    cands = list(levels) + ([sig.tp1] if sig.tp1 is not None else [])
    ok = [x for x in cands if (x - lo) * d >= 0]
    best = (min(ok) if buy else max(ok)) if ok else None
    return hi if best is None or (best - hi) * d > 0 else best


def simulate(
    sig: Signal, h1: list[Candle], point: float, *, sl: str, tp: str,
    max_hours: float | None = None,
) -> TradeResult | None:
    """``tp`` is ``tp1``/``tp2`` (structure levels) or ``r2``/``r3`` (a fixed 1:2 or
    1:3 target measured from the fill). ``max_hours`` closes the trade at the bar
    close once it has been open that long."""
    buy = sig.direction is Direction.BUY
    bar = h1[sig.entry_index_h1]
    spread = bar.spread * point
    entry = bar.open + spread if buy else bar.open - spread
    stop = sig.sl_tight if sl == "tight" else sig.sl_wide
    target: float | None
    if tp in ("r2", "r3"):
        k = float(tp[1])
        target = entry + k * (entry - stop)
    else:
        first, second = (sig.tp1, sig.tp2) if tp == "tp1" else (sig.tp2, sig.tp1)
        target = first if first is not None else second
    if target is None:
        return None
    wrong_way = (target <= entry or stop >= entry) if buy else (target >= entry or stop <= entry)
    if wrong_way:
        return None
    risk = abs(entry - stop)

    def done(at: datetime, price: float) -> TradeResult:
        r = (price - entry) / risk if buy else (entry - price) / risk
        return TradeResult(sig, entry, stop, target, at, r)

    for k in range(sig.entry_index_h1, len(h1)):
        b = h1[k]
        # Stop first: when one bar touches both, assume the worse outcome.
        if (buy and b.low <= stop) or (not buy and b.high >= stop):
            return done(b.available_at, stop)
        if (buy and b.high >= target) or (not buy and b.low <= target):
            return done(b.available_at, target)
        held = (b.open_time - bar.open_time).total_seconds() / 3600
        if max_hours is not None and held >= max_hours:
            return done(b.available_at, b.close)
    return TradeResult(sig, entry, stop, target, None, None)


@dataclass(frozen=True, slots=True)
class Stats:
    n: int
    wins: int
    total_r: float
    avg_r: float
    profit_factor: float
    max_losing_streak: int
    median_risk: float
    open_at_end: int

    @property
    def win_rate(self) -> float:
        return self.wins / self.n if self.n else 0.0


def stats(trades: list[TradeResult]) -> Stats:
    closed = [t for t in trades if t.r is not None]
    rs = [t.r for t in closed if t.r is not None]
    gains = sum(r for r in rs if r > 0)
    losses = -sum(r for r in rs if r <= 0)
    streak = worst = 0
    for r in rs:
        streak = streak + 1 if r <= 0 else 0
        worst = max(worst, streak)
    return Stats(
        n=len(rs),
        wins=sum(1 for r in rs if r > 0),
        total_r=sum(rs),
        avg_r=statistics.fmean(rs) if rs else 0.0,
        profit_factor=(gains / losses) if losses > 0 else math.inf,
        max_losing_streak=worst,
        median_risk=statistics.median(t.risk_price for t in closed) if closed else 0.0,
        open_at_end=len(trades) - len(closed),
    )


def _row(name: str, s: Stats) -> str:
    pf = "inf" if math.isinf(s.profit_factor) else f"{s.profit_factor:.2f}"
    return (f"| {name} | {s.n} | {s.win_rate:.0%} | {s.avg_r:+.2f} | {s.total_r:+.1f} | "
            f"{pf} | {s.max_losing_streak} | ${s.median_risk:.2f} |")


def _struct(s: Signal, h1: list[Candle], point: float, levels: list[float],
            min_r: float, max_r: float) -> TradeResult | None:
    buy = s.direction is Direction.BUY
    bar = h1[s.entry_index_h1]
    entry = bar.open + (bar.spread * point if buy else -bar.spread * point)
    target = structure_target(s, entry, s.sl_wide, levels, min_r=min_r, max_r=max_r)
    return _fixed(s, h1, point, s.sl_wide, target)


def _fixed(
    s: Signal, h1: list[Candle], point: float, stop: float, target: float,
) -> TradeResult | None:
    buy = s.direction is Direction.BUY
    bar = h1[s.entry_index_h1]
    spread = bar.spread * point
    entry = bar.open + spread if buy else bar.open - spread
    if (target <= entry or stop >= entry) if buy else (target >= entry or stop <= entry):
        return None
    risk = abs(entry - stop)
    for k in range(s.entry_index_h1, len(h1)):
        b = h1[k]
        if (buy and b.low <= stop) or (not buy and b.high >= stop):
            return TradeResult(s, entry, stop, target, b.available_at, -1.0)
        if (buy and b.high >= target) or (not buy and b.low <= target):
            r = (target - entry) / risk if buy else (entry - target) / risk
            return TradeResult(s, entry, stop, target, b.available_at, r)
    return TradeResult(s, entry, stop, target, None, None)


_TP_NAMES = {"tp1": "TP1", "tp2": "TP2", "r2": "1:2", "r3": "1:3"}

HEADER = ("| Variant | Trades | Win rate | Avg R | Total R | Profit factor | "
          "Worst losing streak | Median stop distance |\n|---|---|---|---|---|---|---|---|")


def load(history: Path, symbol: str) -> tuple[list[Candle], list[Candle], list[Candle], float]:
    manifest = load_manifest(history / "manifest.json")
    offset = manifest.server_gmt_offset_sec
    digits = int(manifest.symbols.get(symbol, {}).get("digits", 3))
    out = []
    for tf in ("H1", "H4", "D1"):
        series = load_series(history / f"{symbol}_{tf}.csv", symbol, tf, offset)
        # The export's last bar was still forming when it was written.
        out.append(list(series.candles[:-1]))
    return out[0], out[1], out[2], 10.0 ** -digits


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("history", type=Path)
    ap.add_argument("--symbol", default="XAUUSDm")
    ap.add_argument("--csv", type=Path, help="write every default-variant signal here")
    ap.add_argument("--split", type=float, default=0.70, help="in-sample fraction by time")
    args = ap.parse_args(argv)

    h1, h4, d1, point = load(args.history, args.symbol)
    res = run_icc(h1, h4, d1, ICCParams())
    span0, span1 = h1[0].open_time, h1[-1].open_time
    cut = span0 + (span1 - span0) * args.split

    print(f"# ICC backtest - {args.symbol}\n")
    print(f"Data: {span0:%Y-%m-%d} to {span1:%Y-%m-%d} - "
          f"{len(h1)} 1H, {len(h4)} 4H, {len(d1)} D1 bars")
    print(f"In-sample before {cut:%Y-%m-%d}, out-of-sample after.\n")
    print(f"4H indications (setups started): {res.setups_started}")
    print(f"Setup endings: {res.setup_ends}")
    print(f"Crosses filtered: {res.filtered}")
    print(f"Signals: {len(res.signals)} "
          f"({sum(1 for s in res.signals if s.direction is Direction.BUY)} buy, "
          f"{sum(1 for s in res.signals if s.direction is Direction.SELL)} sell)\n")

    def agrees(s: Signal) -> bool:
        return (s.direction is Direction.BUY and s.d1_trend == "up") or (
            s.direction is Direction.SELL and s.d1_trend == "down")

    for period, keep in (("ALL", lambda s: True),
                         ("IN-SAMPLE", lambda s: s.signal_time < cut),
                         ("OUT-OF-SAMPLE", lambda s: s.signal_time >= cut)):
        print(f"## {period}\n\n{HEADER}")
        for d1f in (False, True):
            for sl in ("tight", "wide"):
                for tp in ("tp1", "tp2", "r2", "r3"):
                    sigs = [s for s in res.signals if keep(s) and (not d1f or agrees(s))]
                    trades = [t for s in sigs if (t := simulate(s, h1, point, sl=sl, tp=tp))]
                    name = f"SL {sl} / {_TP_NAMES[tp]}" + (" / Daily agrees" if d1f else "")
                    print(_row(name, stats(trades)))
        print()

    print("## Fixed 1:2 / 1:3 with a time exit (SL wide), all data\n")
    print(HEADER)
    for tp in ("r2", "r3"):
        for hours in (None, 120.0, 240.0):
            trades = [t for s in res.signals
                      if (t := simulate(s, h1, point, sl="wide", tp=tp, max_hours=hours))]
            cap = "no time exit" if hours is None else f"exit after {hours:.0f}h"
            print(_row(f"SL wide / {_TP_NAMES[tp]} / {cap}", stats(trades)))
    print()

    print("## Structure target (SL wide): nearest 4H level at least min R, else max R, all data\n")
    print("This is what the TradingView indicator draws (default 2 / 4).\n")
    print(HEADER)

    def side_levels(s: Signal) -> list[float]:
        buy = s.direction is Direction.BUY
        return [w.level for w in res.h4_swings
                if w.is_high is buy and h4[w.confirmed_at].available_at <= s.signal_time]

    for lo, hi in ((1.5, 3.0), (1.5, 4.0), (2.0, 3.0), (2.0, 4.0), (2.0, 5.0), (2.5, 4.0)):
        trades = [t for s in res.signals
                  if (t := _struct(s, h1, point, side_levels(s), lo, hi))]
        print(_row(f"SL wide / structure {lo:g}-{hi:g}R", stats(trades)))
    for period, keep in (("in-sample", lambda s: s.signal_time < cut),
                         ("out-of-sample", lambda s: s.signal_time >= cut)):
        trades = [t for s in res.signals
                  if keep(s) and (t := _struct(s, h1, point, side_levels(s), 2.0, 4.0))]
        print(_row(f"SL wide / structure 2-4R, {period}", stats(trades)))
    print()

    print("## Pivot strength sensitivity (4H), SL tight / TP1, all data\n")
    print(HEADER)
    for n in (2, 3, 4, 5):
        r = run_icc(h1, h4, d1, ICCParams(pivot_strength_h4=n))
        trades = [t for s in r.signals if (t := simulate(s, h1, point, sl="tight", tp="tp1"))]
        print(_row(f"N = {n}", stats(trades)))

    if args.csv:
        with args.csv.open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["signal_time_utc", "direction", "key_level", "creator", "lower_high_level",
                        "sl_tight", "sl_wide", "tp1", "tp2", "d1_trend", "h4_trend",
                        "entry", "r_tight_tp1", "r_wide_tp1", "r_tight_tp2", "r_wide_tp2"])
            for s in res.signals:
                rr = []
                combos = (("tight", "tp1"), ("wide", "tp1"), ("tight", "tp2"), ("wide", "tp2"))
                for sl, tp in combos:
                    t = simulate(s, h1, point, sl=sl, tp=tp)
                    rr.append("" if t is None or t.r is None else f"{t.r:.3f}")
                entry = h1[s.entry_index_h1].open
                w.writerow([f"{s.signal_time:%Y-%m-%d %H:%M}", s.direction.value,
                            f"{s.key_level:.3f}", f"{s.creator:.3f}", f"{s.lower_high_level:.3f}",
                            f"{s.sl_tight:.3f}", f"{s.sl_wide:.3f}",
                            "" if s.tp1 is None else f"{s.tp1:.3f}",
                            "" if s.tp2 is None else f"{s.tp2:.3f}",
                            s.d1_trend, s.h4_trend, f"{entry:.3f}", *rr])
        print(f"\nwrote {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
