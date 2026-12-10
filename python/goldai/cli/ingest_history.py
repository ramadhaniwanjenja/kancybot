"""Ingest a HistoryExport folder: validate, report, and optionally load to the DB.

Usage::

    goldai-ingest-history path/to/goldai_history [--atr] [--specs goldai_specs.json]

Reads ``manifest.json`` plus every exported CSV, converts timestamps to UTC using
the manifest's broker offset, runs the data-quality checks, and prints a report.

This is the gate before any backtesting. A series with blocking issues is
reported and refused rather than silently used — bad data produces confident,
wrong results, which is worse than no result (risk S-2, S-3).

With ``--atr`` it also reports measured volatility, spread (converted to price
using the SpecDump's point sizes) and inter-symbol return correlation — which is
what converts the risk thresholds in ``docs/07-RISK-POLICY.md`` from estimates
into arithmetic.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from goldai.core.candles import CandleSeries, load_manifest, load_series
from goldai.core.stats import VolatilityStats, correlation, spread_stats, volatility_stats
from goldai.core.symbols import load_spec_dump

_RULE = "=" * 104


def report(folder: Path, show_atr: bool, specs_path: Path | None = None) -> int:
    manifest_path = folder / "manifest.json"
    if not manifest_path.exists():
        print(f"error: no manifest.json in {folder}", file=sys.stderr)
        print(
            "Run mql5/Scripts/GoldAiTrader/HistoryExport.mq5 in MetaTrader 5; it writes\n"
            "the CSVs and manifest.json into MQL5\\Files\\goldai_history\\.",
            file=sys.stderr,
        )
        return 2

    manifest = load_manifest(manifest_path)

    print(_RULE)
    print("GOLD AI TRADER — Historical Data Quality Report")
    print(_RULE)
    print(f"Broker            : {manifest.broker} ({manifest.server})")
    print(
        f"Server time offset: GMT{manifest.server_gmt_offset_sec / 3600:+.1f} "
        "— all timestamps converted to UTC on load"
    )
    if manifest.unresolved:
        print(f"Unresolved symbols: {', '.join(manifest.unresolved)}")

    loaded: list[CandleSeries] = []
    blocked: list[CandleSeries] = []
    missing_files: list[str] = []

    print()
    print("SERIES")
    print("-" * 104)
    for symbol, entry in manifest.symbols.items():
        for item in entry.get("series", []):
            timeframe = str(item["timeframe"])
            csv_path = folder / str(item["file"])
            if not csv_path.exists():
                missing_files.append(str(item["file"]))
                print(f"{symbol:<12} {timeframe:<4} FILE MISSING: {item['file']}")
                continue
            series = load_series(
                csv_path, symbol, timeframe, manifest.server_gmt_offset_sec
            )
            print(series.quality.summary())
            (blocked if not series.quality.ok else loaded).append(series)

    # ------------------------------------------------------------------ gaps
    worst = [
        (s.symbol, s.timeframe, gap)
        for s in loaded + blocked
        for gap in s.quality.gaps[:1]
    ]
    if worst:
        worst.sort(key=lambda row: row[2][2], reverse=True)
        print()
        print("LARGEST GAP PER SERIES (top 10) — weekends and session closures are expected")
        print("-" * 104)
        for symbol, timeframe, (start, end, count) in worst[:10]:
            print(
                f"{symbol:<12} {timeframe:<4} {count:>7,} bars missing  "
                f"{start:%Y-%m-%d %H:%M} -> {end:%Y-%m-%d %H:%M} UTC"
            )

    # ------------------------------------------------------- volatility/spread
    if show_atr and loaded:
        # Point sizes come from the SpecDump when available. Without them spread
        # cannot be converted from points to price, and comparing the two raw
        # numbers is wrong by a factor of 1/point — the bug this guards against.
        points: dict[str, float] = {}
        value_per_lot: dict[str, float] = {}
        if specs_path and specs_path.exists():
            dump = load_spec_dump(specs_path)
            for name, spec in dump.specs.items():
                points[name] = spec.point
                value_per_lot[name] = spec.value_per_price_unit(1.0)

        print()
        print("MEASURED VOLATILITY — true range across the FULL series, in price units")
        print("-" * 104)
        print(
            f"{'symbol':<12}{'tf':<5}{'bars':>8}{'median TR':>12}{'p75':>11}{'p90':>11}"
            f"{'median %':>11}{'1.5x p75 stop':>15}"
        )
        print("-" * 104)
        vol: dict[tuple[str, str], VolatilityStats] = {}
        for series in loaded:
            if series.timeframe not in {"M1", "H1", "H4"}:
                continue
            v = volatility_stats(series)
            vol[(series.symbol, series.timeframe)] = v
            print(
                f"{v.symbol:<12}{v.timeframe:<5}{v.bars:>8,}{v.median:>12.4f}"
                f"{v.p75:>11.4f}{v.p90:>11.4f}{v.median_pct_of_price:>10.3f}%"
                f"{v.stop_distance(1.5, percentile='p75'):>15.4f}"
            )
        print("  Distribution over the whole series, not a trailing window — a threshold set")
        print("  from the last 14 bars encodes whatever regime was running that day.")

        if not points:
            print()
            print("  ! No SpecDump supplied, so spread cannot be converted from points to")
            print("    price. Re-run with --specs <goldai_specs.json> for the spread analysis.")
        else:
            print()
            print("SPREAD vs VOLATILITY — can this symbol be scalped at all?")
            print("-" * 104)
            print(
                f"{'symbol':<12}{'tf':<5}{'med pts':>9}{'med price':>12}{'p99 price':>12}"
                f"{'$/0.01 lot':>12}{'spread/TR':>11}   verdict"
            )
            print("-" * 104)
            for series in loaded:
                key = (series.symbol, series.timeframe)
                if key not in vol or series.symbol not in points:
                    continue
                v = vol[key]
                sp = spread_stats(series, points[series.symbol])
                ratio = sp.ratio_to(v)
                cost = sp.cost_per_lot(value_per_lot.get(series.symbol, 0.0)) * 0.01
                if ratio <= 0.10:
                    verdict = "good"
                elif ratio <= 0.25:
                    verdict = "marginal"
                else:
                    verdict = "NOT VIABLE - cost exceeds the move"
                print(
                    f"{series.symbol:<12}{series.timeframe:<5}{sp.median_points:>9.0f}"
                    f"{sp.median_price:>12.4f}{sp.p99_price:>12.4f}{cost:>12.4f}"
                    f"{ratio:>11.3f}   {verdict}"
                )
            print("  'spread/TR' = median spread / median true range, BOTH in price units.")
            print("  It is the share of a typical bar's entire range eaten by crossing the")
            print("  spread once. Above ~0.25 a round trip costs more than half an average")
            print("  bar, so that timeframe is not realistically scalpable (risk F-3).")

            print()
            print("MEDIAN M1 SPREAD BY UTC HOUR — drives the session filter")
            print("-" * 104)
            m1 = [s for s in loaded if s.timeframe == "M1" and s.symbol in points]
            if m1:
                print(f"{'hour':<6}" + "".join(f"{s.symbol:>14}" for s in m1))
                stats_by_symbol = {s.symbol: spread_stats(s, points[s.symbol]) for s in m1}
                for hour in range(24):
                    cells = ""
                    for s in m1:
                        val = stats_by_symbol[s.symbol].by_hour_median_price.get(hour)
                        cells += f"{val:>14.4f}" if val is not None else f"{'-':>14}"
                    print(f"{hour:02d}:00 " + cells)
                print("  Server time is GMT+0, so these hours are also broker hours.")
                print("  London ~08-17, New York ~13-21, rollover ~22-23 (spreads widen there).")

        # --------------------------------------------------------- correlation
        h1 = {s.symbol: s for s in loaded if s.timeframe == "H1"}
        if len(h1) > 1:
            print()
            print("H1 RETURN CORRELATION — sizes the portfolio risk cap")
            print("-" * 104)
            names = sorted(h1)
            print(f"{'':<12}" + "".join(f"{n:>12}" for n in names))
            for a in names:
                row = f"{a:<12}"
                for b in names:
                    if a == b:
                        row += f"{1.0:>12.2f}"
                    else:
                        corr, _ = correlation(h1[a], h1[b])
                        row += f"{corr:>12.2f}"
                print(row)
            print("  Computed on bar-to-bar RETURNS, not price levels. Positions in")
            print("  positively-correlated symbols are not independent bets, so four trades")
            print("  at 10 % each can put far more than 10 % at risk (risk F-12).")

    # --------------------------------------------------------------- summary
    total_bars = sum(len(s) for s in loaded)
    print()
    print(_RULE)
    print(f"Usable series : {len(loaded)}  ({total_bars:,} bars)")
    if blocked:
        print(f"BLOCKED series: {len(blocked)} — must be fixed before backtesting")
        for series in blocked:
            print(f"  ! {series.symbol} {series.timeframe}: "
                  f"{'; '.join(series.quality.blocking_issues)}")
    if missing_files:
        print(f"Missing files : {len(missing_files)} — {', '.join(missing_files[:5])}")
    if not blocked and not missing_files and loaded:
        print("All series passed the data-quality checks.")
    print(_RULE)

    return 1 if (blocked or missing_files or not loaded) else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="goldai-ingest-history",
        description="Validate an exported history folder and report data quality.",
    )
    parser.add_argument("folder", type=Path, help="HistoryExport output folder")
    parser.add_argument(
        "--atr", action="store_true", help="Also report measured volatility, spread and correlation"
    )
    parser.add_argument(
        "--specs",
        type=Path,
        default=None,
        help="Path to goldai_specs.json. Required for the spread analysis, because "
        "converting spread from points to price needs each symbol's point size.",
    )
    args = parser.parse_args(argv)

    if not args.folder.is_dir():
        print(f"error: {args.folder} is not a directory", file=sys.stderr)
        return 2

    return report(args.folder, args.atr, args.specs)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
