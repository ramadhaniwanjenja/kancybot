"""Calibrate and validate the V2 freshness scorer.

Usage::

    goldai-sr-calibrate path/to/goldai_history [--split 0.3]
                                               [--timeframes M5,M15,H1,H4]
                                               [--boundaries 1,2,5]

Splits each series by bar index, **calibrates on the earlier part only**, then
scores the later part with that calibration and asks whether the numbers hold
up. Nothing from the out-of-sample period touches the calibration.

This is the discipline `docs/11-BACKTEST-REPORT.md` already used for momentum.
It matters more here: V2's score is a *fitted* hold rate, so measuring it on the
data it was fitted to would be guaranteed to look good and mean nothing.

Both models are scored on the identical approach set, which is possible in one
pass because V1's score is a function of the stored components and V2's is a
function of the touch count — both are recorded on every approach.
"""

from __future__ import annotations

import argparse
import sys
from itertools import pairwise
from pathlib import Path

from goldai.analysis.sr_scoring import (
    FRESHNESS_V2,
    FreshnessCalibration,
    calibrate,
    calibration_error,
    discrimination,
    score_composite_v1,
)
from goldai.analysis.sr_validation import (
    DEFAULT_HORIZON_BARS,
    Approach,
    collect_approaches,
    resolve,
    wilson_interval,
)
from goldai.analysis.support_resistance import TIMEFRAME_WEIGHTS, SRParams
from goldai.core.candles import load_manifest, load_series
from goldai.core.indicators import Candlestick

_RULE = "=" * 100


def _v1_score(approach: Approach) -> float:
    """Recompute the frozen V1 index from the stored components."""
    return score_composite_v1(
        touch_count=approach.score.touch_count,
        reaction_quality=approach.score.reaction_quality,
        timeframe=approach.score.timeframe,
        recency=approach.score.recency,
        maturity=approach.score.maturity,
    )


def _gather(
    folder: Path,
    timeframes: tuple[str, ...],
    horizon: int,
    max_bars: int | None,
    split: float,
) -> tuple[list[Approach], list[Approach]]:
    """Collect resolved approaches, partitioned into in- and out-of-sample.

    The engine streams each series continuously — the split is applied to the
    *approaches*, not the bars. Splitting the bars instead would throw away
    every zone formed before the boundary, which is most of them, and would
    measure a different thing: cold-start behaviour rather than held-out
    performance.
    """
    manifest = load_manifest(folder / "manifest.json")
    params = SRParams()

    in_sample: list[Approach] = []
    out_of_sample: list[Approach] = []

    for symbol in sorted(manifest.symbols):
        for timeframe in timeframes:
            entry = next(
                (
                    s
                    for s in manifest.symbols[symbol]["series"]
                    if s["timeframe"] == timeframe
                ),
                None,
            )
            if entry is None or not (folder / entry["file"]).exists():
                continue

            series = load_series(
                folder / entry["file"],
                symbol,
                timeframe,
                manifest.server_gmt_offset_sec,
            )
            bars: list[Candlestick] = [
                Candlestick(open=c.open, high=c.high, low=c.low, close=c.close)
                for c in series.candles
            ]
            if max_bars and len(bars) > max_bars:
                bars = bars[-max_bars:]

            raw, _, _ = collect_approaches(
                bars,
                symbol,
                timeframe,
                params,
                horizon=horizon,
                include_unpublished=True,
            )
            resolved = [
                a for a in (resolve(a, bars, params, horizon=horizon) for a in raw)
                if a.resolved
            ]
            split_index = int(len(bars) * (1.0 - split))
            for approach in resolved:
                if approach.bar_index < split_index:
                    in_sample.append(approach)
                else:
                    out_of_sample.append(approach)
            print(
                f"  {symbol:<9} {timeframe:<4} {len(bars):>8,} bars "
                f"-> {len(resolved):>6,} resolved approaches",
                flush=True,
            )

    return in_sample, out_of_sample


def _print_bins(
    calibration: FreshnessCalibration, approaches: list[Approach], label: str
) -> None:
    print(f"\n  {label}")
    print(
        f"  {'bin':<14} {'predicted':>10} {'actual':>10} {'n':>8}"
        f"   95% CI             error"
    )
    for cell in calibration.bins:
        matching = [a for a in approaches if calibration.bin_for(a.touches) is cell]
        held = sum(1 for a in matching if a.reacted)
        total = len(matching)
        if not total:
            print(f"  {cell.label:<14} {cell.hold_rate * 100:9.1f}%"
                  f" {'-':>10} {0:>8}")
            continue
        actual = held / total
        low, high = wilson_interval(held, total)
        print(
            f"  {cell.label:<14} {cell.hold_rate * 100:9.1f}%"
            f" {actual * 100:9.1f}% {total:>8,}"
            f"   {low * 100:5.1f}-{high * 100:5.1f}%"
            f"   {(actual - cell.hold_rate) * 100:+6.1f} pp"
        )


def _compare_models(
    approaches: list[Approach], calibration: FreshnessCalibration
) -> None:
    """Head-to-head on identical out-of-sample approaches."""
    actual = [a.reacted for a in approaches]
    v2 = [calibration.hold_rate(a.touches) for a in approaches]
    v1 = [_v1_score(a) for a in approaches]

    print()
    print(_RULE)
    print("V1 versus V2 on identical out-of-sample approaches")
    print(_RULE)
    print(f"  approaches: {len(approaches):,}")
    print()
    print(f"  {'model':<24} {'AUC':>8} {'cal.error':>11} {'Brier':>9}")

    for name, predictions in (("V1 composite (frozen)", v1), ("V2 freshness", v2)):
        auc = discrimination(predictions, actual)
        error, brier = calibration_error(predictions, actual)
        print(
            f"  {name:<24} {auc:>8.3f} {error * 100:>10.1f}% {brier:>9.4f}"
        )

    print()
    print("  AUC 0.500 is a coin flip. BELOW 0.500 means the score is actively")
    print("  misleading — it ranks backwards. Calibration error only means")
    print("  something for V2, whose score is stated as a probability; V1's is")
    print("  an index with no units, so its error column is not a fair charge")
    print("  against it and is shown only for completeness.")


def report(
    folder: Path,
    timeframes: tuple[str, ...],
    split: float,
    boundaries: tuple[int, ...],
    horizon: int,
    max_bars: int | None,
) -> int:
    manifest_path = folder / "manifest.json"
    if not manifest_path.exists():
        print(f"error: no manifest.json in {folder}", file=sys.stderr)
        return 2

    print(_RULE)
    print("GOLD AI TRADER — S/R freshness scorer: calibration and validation")
    print(_RULE)
    print(f"Split          : first {(1 - split) * 100:.0f}% in-sample, "
          f"last {split * 100:.0f}% out-of-sample, per series by bar index")
    print(f"Touch bins     : lower bounds {list(boundaries)}")
    print(f"Horizon        : {horizon} bars")
    print(f"Timeframes     : {', '.join(timeframes)}")
    print()
    print("Collecting approaches (this streams every bar; several minutes):")

    in_sample, out_of_sample = _gather(
        folder, timeframes, horizon, max_bars, split
    )

    if not in_sample or not out_of_sample:
        print("\nnot enough resolved approaches to calibrate", file=sys.stderr)
        return 1

    fitted = calibrate(
        [(a.touches, a.reacted) for a in in_sample],
        boundaries,
        source=(
            f"Exness export, {len(timeframes)} timeframes, "
            f"in-sample = first {(1 - split) * 100:.0f}% by bar index"
        ),
    )

    print()
    print(_RULE)
    print("CALIBRATION — fitted on in-sample data only")
    print(_RULE)
    print(f"  in-sample resolved approaches : {len(in_sample):,}")
    print(f"  out-of-sample                 : {len(out_of_sample):,}")
    _print_bins(fitted, in_sample, "in-sample (fitted here, so agreement is "
                                   "expected and proves nothing)")
    _print_bins(fitted, out_of_sample, "OUT-OF-SAMPLE — this is the real test")

    rates = [
        (
            cell,
            [a for a in out_of_sample if fitted.bin_for(a.touches) is cell],
        )
        for cell in fitted.bins
    ]
    observed = [
        sum(1 for a in group if a.reacted) / len(group)
        for _, group in rates
        if group
    ]
    falling = all(a >= b for a, b in pairwise(observed))
    verdict = (
        "FALLS monotonically with touch count"
        if falling
        else "does NOT fall monotonically"
    )
    print()
    print(f"  -> out-of-sample hold rate {verdict}")
    if len(observed) >= 2:
        print(f"  -> fresh-minus-stale gap: "
              f"{(observed[0] - observed[-1]) * 100:+.1f} pp")

    _compare_models(out_of_sample, fitted)

    print()
    print(_RULE)
    print("Calibration as code — paste into goldai/analysis/sr_scoring.py")
    print(_RULE)
    print("FRESHNESS_V2 = FreshnessCalibration(")
    print("    bins=(")
    for cell in fitted.bins:
        print(
            f"        TouchBin(min_touches={cell.min_touches}, "
            f"hold_rate={cell.hold_rate:.3f}, samples={cell.samples:_}, "
            f'label="{cell.label}"),'
        )
    print("    ),")
    print(f'    source=(\n        "{fitted.source}"\n    ),')
    print(f"    total_samples={fitted.total_samples:_},")
    print(")")

    shipped = FRESHNESS_V2
    drift = [
        (a.label, a.hold_rate, b.hold_rate)
        for a, b in zip(shipped.bins, fitted.bins, strict=False)
        if abs(a.hold_rate - b.hold_rate) > 0.005
    ]
    if drift:
        print()
        print("  ⚠ the SHIPPED calibration differs from what this run measured:")
        for label, was, now in drift:
            print(f"      {label}: shipped {was:.3f}, measured {now:.3f}")
        print("    Update sr_scoring.py, or explain the difference.")
    else:
        print()
        print("  ✓ the shipped calibration matches this run")

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="goldai-sr-calibrate",
        description="Calibrate and out-of-sample validate the freshness scorer.",
    )
    parser.add_argument("folder", type=Path, help="HistoryExport output folder")
    parser.add_argument(
        "--split",
        type=float,
        default=0.3,
        help="fraction of each series held out for testing (default 0.3)",
    )
    parser.add_argument(
        "--timeframes", default="M5,M15,H1,H4", help="comma-separated"
    )
    parser.add_argument(
        "--boundaries",
        default="1,2,5",
        help="inclusive lower bounds of the touch bins (default 1,2,5)",
    )
    parser.add_argument("--horizon", type=int, default=DEFAULT_HORIZON_BARS)
    parser.add_argument("--max-bars", type=int, default=None)
    args = parser.parse_args(argv)

    if not 0.05 <= args.split <= 0.9:
        parser.error("--split must be between 0.05 and 0.9")

    timeframes = tuple(t.strip() for t in args.timeframes.split(",") if t.strip())
    unknown = [t for t in timeframes if t not in TIMEFRAME_WEIGHTS]
    if unknown:
        parser.error(f"unknown timeframe(s) {unknown}")

    try:
        boundaries = tuple(
            int(b.strip()) for b in args.boundaries.split(",") if b.strip()
        )
    except ValueError:
        parser.error("--boundaries must be comma-separated integers")

    return report(
        args.folder,
        timeframes,
        args.split,
        boundaries,
        args.horizon,
        args.max_bars,
    )


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
