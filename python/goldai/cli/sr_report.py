"""Run the Support & Resistance validation and print the §7 report.

Usage::

    goldai-sr-report path/to/goldai_history [--timeframes M5,M15,H1,H4]
                                            [--symbols XAUUSDm,BTCUSDm]
                                            [--max-bars 60000]

Answers one question: **does the zone strength score predict how often price
actually reacts there?** (``docs/specs/support-resistance-spec.md`` §7.)

The output is deliberately blunt about sample sizes and confidence intervals.
A hit rate computed from a handful of approaches is not a measurement, and
``docs/11-BACKTEST-REPORT.md`` set the precedent that a negative result gets
reported as the finding rather than quietly re-run with different parameters.
"""

from __future__ import annotations

import argparse
import csv
import sys
from itertools import pairwise
from pathlib import Path

from goldai.analysis.sr_scoring import ScoringModel
from goldai.analysis.sr_validation import (
    DEFAULT_HORIZON_BARS,
    ValidationResult,
    validate,
)
from goldai.analysis.support_resistance import TIMEFRAME_WEIGHTS, SRParams
from goldai.core.candles import load_manifest, load_series
from goldai.core.indicators import Candlestick

_RULE = "=" * 100
_THIN = "-" * 100

DEFAULT_TIMEFRAMES = ("M5", "M15", "H1", "H4")
"""M1 is excluded by default.

Not for cost: at M1 a 120-bar resolution horizon is two hours, so most
approaches resolve inside the noise rather than against the level. M1 is
available with ``--timeframes`` and reported separately, because the §4.2
timeframe-weight hypothesis is specifically about M1 being the weakest.
"""


def _format_rate(value: float | None) -> str:
    return "    n/a" if value is None else f"{value * 100:6.1f}%"


def _print_result(result: ValidationResult) -> None:
    print()
    print(f"{result.symbol}  {result.timeframe}")
    print(_THIN)
    print(
        f"  bars {result.bars:>8,}   zones {result.zones_formed:>6,}"
        f"   pruned {result.zones_pruned:>6,}"
        f"   approaches {len(result.approaches):>6,}"
    )

    if not result.approaches:
        print("  no approaches recorded — nothing to measure")
        return

    span = result.score_range
    if span is not None:
        print(
            f"  score range {span[0]:.3f} to {span[1]:.3f}"
            f"   zones measured: "
            + ("all, incl. unpublished" if result.include_unpublished
               else "published only")
        )

    unresolved_pct = result.unresolved / len(result.approaches) * 100
    print(
        f"  resolved {result.resolved:>6,}"
        f"   unresolved {result.unresolved:>6,} ({unresolved_pct:.0f}%)"
        f"   overall hit rate {_format_rate(result.hit_rate)}"
    )

    print()
    print("  score bucket     reacted    broke  unresolved   hit rate   95% CI")
    for bucket in result.buckets:
        interval = bucket.interval
        ci = (
            "      -"
            if interval is None
            else f"{interval[0] * 100:5.1f}-{interval[1] * 100:5.1f}%"
        )
        print(
            f"  {bucket.label:<12} {bucket.reacted:>10,} {bucket.broke:>8,}"
            f" {bucket.unresolved:>11,}   {_format_rate(bucket.hit_rate)}"
            f"   {ci}"
        )

    verdict = "RISES with score" if result.monotonic else "does NOT rise with score"
    spread = result.spread
    spread_text = "n/a" if spread is None else f"{spread * 100:+.1f} pp"
    print(f"  -> hit rate {verdict}; top-minus-bottom bucket: {spread_text}")

    print()
    print("  component correlation with reacting (point-biserial):")
    for component in (*result.components, result.overall_correlation):
        note = "" if component.trustworthy else "   (sample too small)"
        print(
            f"    {component.name:<22} {component.coefficient:+.3f}"
            f"   n={component.samples:,}{note}"
        )


def _print_timeframe_summary(results: list[ValidationResult]) -> None:
    """§7.3: do H4 zones really react more than M1 zones?

    This tests the §4.2 weights directly. They are a stated hypothesis about
    higher timeframes having authority, and nothing measured them until now.
    """
    print()
    print(_RULE)
    print("Per-timeframe hit rate — tests the §4.2 timeframe-weight hypothesis")
    print(_RULE)
    print("  timeframe   assumed weight   resolved   hit rate   95% CI")

    for timeframe in sorted(
        {r.timeframe for r in results}, key=lambda t: -TIMEFRAME_WEIGHTS[t]
    ):
        matching = [r for r in results if r.timeframe == timeframe]
        reacted = sum(r.reacted for r in matching)
        resolved = sum(r.resolved for r in matching)
        rate = reacted / resolved if resolved else None

        if resolved:
            from goldai.analysis.sr_validation import wilson_interval

            low, high = wilson_interval(reacted, resolved)
            ci = f"{low * 100:5.1f}-{high * 100:5.1f}%"
        else:
            ci = "      -"

        print(
            f"  {timeframe:<11} {TIMEFRAME_WEIGHTS[timeframe]:>13.2f}"
            f"   {resolved:>8,}   {_format_rate(rate)}   {ci}"
        )

    ordered = [
        (TIMEFRAME_WEIGHTS[t], _pooled_rate(results, t))
        for t in {r.timeframe for r in results}
    ]
    usable = [(w, r) for w, r in ordered if r is not None]
    if len(usable) >= 2:
        usable.sort(key=lambda pair: pair[0])
        rising = all(a[1] <= b[1] for a, b in pairwise(usable))
        print()
        print(
            "  -> hit rate "
            + ("DOES" if rising else "does NOT")
            + " increase with the assumed timeframe weight"
        )


def _pooled_rate(results: list[ValidationResult], timeframe: str) -> float | None:
    matching = [r for r in results if r.timeframe == timeframe]
    reacted = sum(r.reacted for r in matching)
    resolved = sum(r.resolved for r in matching)
    return reacted / resolved if resolved else None


def report(
    folder: Path,
    timeframes: tuple[str, ...],
    symbols: tuple[str, ...] | None,
    max_bars: int | None,
    horizon: int,
    include_unpublished: bool,
    dump: Path | None = None,
    model: ScoringModel = ScoringModel.FRESHNESS_V2,
) -> int:
    manifest_path = folder / "manifest.json"
    if not manifest_path.exists():
        print(f"error: no manifest.json in {folder}", file=sys.stderr)
        print(
            "Run mql5/Scripts/GoldAiTrader/HistoryExport.mq5 in MetaTrader 5 first.",
            file=sys.stderr,
        )
        return 2

    manifest = load_manifest(manifest_path)
    params = SRParams(scoring=model)

    print(_RULE)
    print("GOLD AI TRADER — Support & Resistance Validation (Phase 4, spec §7)")
    print(_RULE)
    print(f"Broker        : {manifest.broker} ({manifest.server})")
    print(f"Scoring model : {model.value}")
    if model is ScoringModel.FRESHNESS_V2:
        print(f"Calibration   : {params.calibration.describe()}")
        print(f"                {params.calibration.source}")
        print(f"Bands         : STRONG >= {params.v2_strong_threshold:.2f}, "
              f"MODERATE >= {params.v2_moderate_threshold:.2f} "
              "(hold-probability units)")
    else:
        print("                FROZEN and FALSIFIED — kept only to reproduce "
              "docs/13-SR-REPORT.md")
    print(f"Pivot strength: {params.pivot_strength} (confirmation lag "
          f"{params.pivot_strength} bars)")
    print(f"Clustering    : {params.cluster_atr_multiple:.2f} x ATR"
          f"({params.atr_period}), edges +/-{params.edge_atr_multiple:.2f} x ATR")
    print(f"Publish filter: >= {params.min_touches} touches and score >= "
          f"{params.min_publish_score:.2f}")
    print(f"Approach      : within {params.approach_atr:.2f} x ATR; "
          f"resolution horizon {horizon} bars")
    print(f"Reaction      : > {params.reaction_atr_mult:.2f} x ATR away; "
          f"break: close > {params.break_atr_multiple:.2f} x ATR beyond")
    if max_bars:
        print(f"Bar cap       : last {max_bars:,} bars per series")
    if include_unpublished:
        print(
            "Zone set      : ALL zones including §4.5-suppressed ones, so the\n"
            "                0.0-0.3 score bucket can be populated at all"
        )
    else:
        print(
            "Zone set      : published only — note the 0.0-0.3 bucket is "
            "EMPTY by\n                construction, since min_publish_score "
            "is 0.30"
        )

    # V2 scores are probabilities clustered near the base rate, so §7.2's
    # fixed edges would put every one of them in a single bucket. The band
    # thresholds are the meaningful cut points for that model.
    buckets: tuple[tuple[float, float], ...] | None = None
    if model is ScoringModel.FRESHNESS_V2:
        buckets = (
            (0.0, params.v2_moderate_threshold),
            (params.v2_moderate_threshold, params.v2_strong_threshold),
            (params.v2_strong_threshold, 1.01),
        )

    wanted = symbols or tuple(sorted(manifest.symbols))
    results: list[ValidationResult] = []

    for symbol in wanted:
        if symbol not in manifest.symbols:
            print(f"\nskipping {symbol}: not in the manifest", file=sys.stderr)
            continue

        for timeframe in timeframes:
            entry = next(
                (
                    s
                    for s in manifest.symbols[symbol]["series"]
                    if s["timeframe"] == timeframe
                ),
                None,
            )
            if entry is None:
                continue

            path = folder / entry["file"]
            if not path.exists():
                print(f"\nskipping {symbol} {timeframe}: {path.name} missing",
                      file=sys.stderr)
                continue

            series = load_series(
                path, symbol, timeframe, manifest.server_gmt_offset_sec
            )
            bars: list[Candlestick] = [
                Candlestick(
                    open=c.open, high=c.high, low=c.low, close=c.close
                )
                for c in series.candles
            ]
            if max_bars and len(bars) > max_bars:
                bars = bars[-max_bars:]

            result = validate(
                bars,
                symbol,
                timeframe,
                params,
                horizon=horizon,
                include_unpublished=include_unpublished,
                buckets=buckets,
            )
            results.append(result)
            _print_result(result)

    if not results:
        print("\nno series validated", file=sys.stderr)
        return 1

    _print_timeframe_summary(results)
    _print_overall(results)

    if dump is not None:
        _dump_approaches(results, dump)
        print(f"\n  approach-level records written to {dump}")
    return 0


_DUMP_FIELDS = (
    "symbol", "timeframe", "zone_id", "kind", "bar_index", "outcome",
    "bars_to_outcome", "score_total", "band",
    "c1_touch_count", "c2_reaction_quality", "c3_timeframe",
    "c4_recency", "c5_maturity",
    "lower", "upper", "atr_at_approach",
)


def _dump_approaches(results: list[ValidationResult], destination: Path) -> None:
    """Write every approach as a row, for analysis the summary cannot answer.

    The pooled tables answer "does the total score predict reactions". They
    cannot answer "which component is driving the sign", or "is the effect the
    same for support and resistance" — and a negative result is only worth
    reporting if those follow-ups were actually checked rather than guessed at.
    """
    with destination.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(_DUMP_FIELDS)
        for result in results:
            for a in result.approaches:
                writer.writerow([
                    a.symbol, a.timeframe, a.zone_id, a.kind.value,
                    a.bar_index, a.outcome.value,
                    "" if a.bars_to_outcome is None else a.bars_to_outcome,
                    f"{a.score.total:.6f}", a.score.band.value,
                    f"{a.score.touch_count:.6f}",
                    f"{a.score.reaction_quality:.6f}",
                    f"{a.score.timeframe:.6f}",
                    f"{a.score.recency:.6f}",
                    f"{a.score.maturity:.6f}",
                    f"{a.lower:.6f}", f"{a.upper:.6f}",
                    f"{a.atr_at_approach:.6f}",
                ])


def _print_overall(results: list[ValidationResult]) -> None:
    """The one conclusion the Phase 4 exit gate turns on."""
    print()
    print(_RULE)
    print("VERDICT — does the score predict reactions? (spec §7.2)")
    print(_RULE)

    total_resolved = sum(r.resolved for r in results)
    rising = [r for r in results if r.monotonic]
    measurable = [r for r in results if r.spread is not None]

    print(f"  series validated      : {len(results)}")
    print(f"  resolved approaches   : {total_resolved:,}")
    print(f"  series where rate rises monotonically: "
          f"{len(rising)}/{len(measurable)}")

    spreads = [r.spread for r in measurable if r.spread is not None]
    if spreads:
        mean_spread = sum(spreads) / len(spreads)
        print(f"  mean top-minus-bottom bucket spread  : "
              f"{mean_spread * 100:+.1f} pp")
        print(f"  range                                : "
              f"{min(spreads) * 100:+.1f} to {max(spreads) * 100:+.1f} pp")

    coefficients = [
        r.overall_correlation.coefficient
        for r in results
        if r.overall_correlation.trustworthy
    ]
    if coefficients:
        mean_coefficient = sum(coefficients) / len(coefficients)
        print(f"  mean score-outcome correlation       : {mean_coefficient:+.3f}"
              f" (over {len(coefficients)} series)")

    print()
    print("  Read this against spec §7.2: a flat hit rate across buckets means")
    print("  the score does not predict anything and must not be used for")
    print("  signal confirmation. The numbers above are the finding either way.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="goldai-sr-report",
        description="Validate whether S/R zone scores predict price reactions.",
    )
    parser.add_argument("folder", type=Path, help="HistoryExport output folder")
    parser.add_argument(
        "--timeframes",
        default=",".join(DEFAULT_TIMEFRAMES),
        help=f"comma-separated (default: {','.join(DEFAULT_TIMEFRAMES)})",
    )
    parser.add_argument(
        "--symbols", default=None, help="comma-separated; default is all"
    )
    parser.add_argument(
        "--max-bars",
        type=int,
        default=None,
        help="use only the most recent N bars per series",
    )
    parser.add_argument(
        "--model",
        choices=[m.value for m in ScoringModel],
        default=ScoringModel.FRESHNESS_V2.value,
        help=(
            "which scorer to evaluate (default freshness_v2); "
            "composite_v1 reproduces docs/13-SR-REPORT.md"
        ),
    )
    parser.add_argument(
        "--dump",
        type=Path,
        default=None,
        help="write approach-level records to this CSV for further analysis",
    )
    parser.add_argument(
        "--include-unpublished",
        action="store_true",
        help=(
            "also measure zones the publish filter suppresses, so the lowest "
            "score bucket is populated (see spec section 7.2)"
        ),
    )
    parser.add_argument(
        "--horizon",
        type=int,
        default=DEFAULT_HORIZON_BARS,
        help=f"bars allowed for an approach to resolve (default {DEFAULT_HORIZON_BARS})",
    )
    args = parser.parse_args(argv)

    timeframes = tuple(t.strip() for t in args.timeframes.split(",") if t.strip())
    unknown = [t for t in timeframes if t not in TIMEFRAME_WEIGHTS]
    if unknown:
        parser.error(
            f"unknown timeframe(s) {unknown}; "
            f"expected from {sorted(TIMEFRAME_WEIGHTS)}"
        )

    symbols = (
        tuple(s.strip() for s in args.symbols.split(",") if s.strip())
        if args.symbols
        else None
    )
    return report(
        args.folder,
        timeframes,
        symbols,
        args.max_bars,
        args.horizon,
        args.include_unpublished,
        args.dump,
        ScoringModel(args.model),
    )


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
