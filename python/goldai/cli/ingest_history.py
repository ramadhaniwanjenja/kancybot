"""Ingest a HistoryExport folder: validate, report, and optionally load to the DB.

Usage::

    goldai-ingest-history path/to/goldai_history [--db] [--atr]

Reads ``manifest.json`` plus every exported CSV, converts timestamps to UTC using
the manifest's broker offset, runs the data-quality checks, and prints a report.

This is the gate before any backtesting. A series with blocking issues is
reported and refused rather than silently used — bad data produces confident,
wrong results, which is worse than no result (risk S-2, S-3).

With ``--atr`` it also reports measured ATR and spread per symbol, which is what
converts the risk thresholds in ``docs/07-RISK-POLICY.md`` from estimates into
arithmetic.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

from goldai.core.candles import CandleSeries, load_manifest, load_series

_RULE = "=" * 104


def _atr(series: CandleSeries, period: int = 14) -> float:
    """Average True Range over the most recent ``period`` bars, in price units.

    Wilder's true range, including the previous close so gaps are counted. ATR
    is the unit every threshold in this project is expressed in, because price
    scale differs by four orders of magnitude across the four instruments.
    """
    candles = series.candles
    if len(candles) < period + 1:
        return 0.0
    ranges: list[float] = []
    for prev, cur in zip(candles[-(period + 1) : -1], candles[-period:], strict=True):
        ranges.append(
            max(
                cur.high - cur.low,
                abs(cur.high - prev.close),
                abs(cur.low - prev.close),
            )
        )
    return statistics.fmean(ranges)


def report(folder: Path, show_atr: bool) -> int:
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

    # ------------------------------------------------------------------- ATR
    if show_atr and loaded:
        print()
        print("MEASURED VOLATILITY & SPREAD (latest 14 bars) — the basis for risk thresholds")
        print("-" * 104)
        print(
            f"{'symbol':<12}{'tf':<5}{'ATR(14)':>12}{'ATR %':>9}"
            f"{'median spread':>15}{'spread/ATR':>12}{'last close':>14}"
        )
        print("-" * 104)
        for series in loaded:
            if series.timeframe not in {"M1", "H1", "H4"}:
                continue
            atr = _atr(series)
            last = series.candles[-1]
            spreads = [c.spread for c in series.candles[-500:] if c.spread > 0]
            median_spread_points = statistics.median(spreads) if spreads else 0.0
            atr_pct = 100.0 * atr / last.close if last.close else 0.0
            ratio = (median_spread_points / atr) if atr > 0 else 0.0
            print(
                f"{series.symbol:<12}{series.timeframe:<5}{atr:>12.4f}{atr_pct:>8.3f}%"
                f"{median_spread_points:>15.1f}{ratio:>12.4f}{last.close:>14.4f}"
            )
        print()
        print("  ATR is in PRICE units; 'median spread' is in POINTS as recorded by the terminal.")
        print("  'spread/ATR' is the key ratio: the higher it is, the more of each move is lost")
        print("  to cost, and the less viable scalping that symbol is (risk F-3).")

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
        "--atr", action="store_true", help="Also report measured ATR and spread per symbol"
    )
    args = parser.parse_args(argv)

    if not args.folder.is_dir():
        print(f"error: {args.folder} is not a directory", file=sys.stderr)
        return 2

    return report(args.folder, args.atr)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
