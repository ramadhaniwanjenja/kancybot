"""Run the scalper v2 measurement matrix (spec §9).

Usage::

    goldai-scalper-matrix path/to/goldai_history --specs goldai_specs.json

Signal models x exit modes, every cell on identical data, in-sample and
out-of-sample, against the frozen v1 baseline.

**Headline metric is net expectancy per trade**, with trade count, win rate and
drawdown beside it. Spec §7.1 predicts mode C will show a high win rate and poor
expectancy — ranking on win rate would make the worst approach look like the
best, which is precisely why it is not the headline.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from pathlib import Path

from goldai.analysis.sr_context import HigherTimeframeContext
from goldai.backtest.basket_engine import (
    BasketParams,
    BasketResult,
    ExitMode,
    run_basket_backtest,
)
from goldai.backtest.engine import run_backtest, split_in_out_of_sample
from goldai.core.candles import Candle, load_manifest, load_series
from goldai.core.risk import RiskConfig
from goldai.core.symbols import SymbolSpec, load_spec_dump
from goldai.strategies.momentum_v1 import MomentumParams
from goldai.strategies.scalper_v2 import EntryModel, ScalperV2Params

_RULE = "=" * 104

#: Oil is excluded: spread is 29 % of a median M1 bar (10-DATA-REPORT §4), so it
#: is not scalpable and including it would only dilute the matrix.
SCALPABLE = ("XAUUSDm", "BTCUSDm", "USTECm")

SIGNAL_MODELS: dict[str, EntryModel] = {
    "S0 breakout": EntryModel.BREAKOUT,
    "S1 pullback": EntryModel.PULLBACK,
    "S2 breakout+SR": EntryModel.BREAKOUT_SR,
}


@dataclasses.dataclass(slots=True)
class Cell:
    """One matrix cell, pooled across symbols."""

    label: str
    split: str
    trades: int = 0
    wins: int = 0
    net: float = 0.0
    max_drawdown_pct: float = 0.0
    refused_risk: int = 0
    refused_context: int = 0
    halts: int = 0

    @property
    def win_rate(self) -> float | None:
        return self.wins / self.trades if self.trades else None

    @property
    def expectancy(self) -> float | None:
        return self.net / self.trades if self.trades else None

    def add(self, result: BasketResult) -> None:
        self.trades += result.trade_count
        self.wins += result.wins
        self.net += result.net_pnl
        self.max_drawdown_pct = max(
            self.max_drawdown_pct, result.max_drawdown_percent
        )
        self.refused_risk += result.signals_refused_by_risk
        self.refused_context += result.signals_refused_by_context
        if result.halted_at is not None:
            self.halts += 1


def _fmt(value: float | None, width: int = 8, places: int = 3) -> str:
    return "n/a".rjust(width) if value is None else f"{value:>{width}.{places}f}"


def _print_table(cells: list[Cell], title: str) -> None:
    print()
    print(_RULE)
    print(title)
    print(_RULE)
    print(
        f"  {'configuration':<28} {'split':<14} {'trades':>7} "
        f"{'net':>10} {'expectancy':>11} {'win%':>7} {'maxDD%':>8} {'halts':>6}"
    )
    for cell in cells:
        win = (
            "    n/a" if cell.win_rate is None else f"{cell.win_rate * 100:6.1f}%"
        )
        print(
            f"  {cell.label:<28} {cell.split:<14} {cell.trades:>7,} "
            f"{cell.net:>10.2f} {_fmt(cell.expectancy, 11, 4)} {win:>7} "
            f"{cell.max_drawdown_pct:>7.1f}% {cell.halts:>6}"
        )


def _load(
    folder: Path, symbol: str, timeframe: str, offset: int, manifest: object
) -> list[Candle] | None:
    entry = next(
        (
            s
            for s in manifest.symbols[symbol]["series"]  # type: ignore[attr-defined]
            if s["timeframe"] == timeframe
        ),
        None,
    )
    if entry is None or not (folder / entry["file"]).exists():
        return None
    return list(
        load_series(folder / entry["file"], symbol, timeframe, offset).candles
    )


def _baseline(
    data: list[Candle], spec: SymbolSpec, label: str
) -> tuple[int, int, float]:
    """The frozen v1 result, for the comparison row."""
    result = run_backtest(data, spec, MomentumParams(), RiskConfig(), label=label)
    closed = result.closed_trades
    wins = sum(1 for t in closed if t.net_pnl > 0)
    return len(closed), wins, result.net_pnl


def report(folder: Path, specs_path: Path, max_bars: int | None) -> int:
    manifest_path = folder / "manifest.json"
    if not manifest_path.exists():
        print(f"error: no manifest.json in {folder}", file=sys.stderr)
        return 2

    manifest = load_manifest(manifest_path)
    dump = load_spec_dump(specs_path)
    risk = RiskConfig()

    print(_RULE)
    print("GOLD AI TRADER — Scalper v2 measurement matrix (spec §9)")
    print(_RULE)
    print(f"Broker        : {manifest.broker} ({manifest.server})")
    print(f"Symbols       : {', '.join(SCALPABLE)}  (oil excluded — unscalpable)")
    print("Session       : 13:00-17:00 UTC, rollover 20:00-23:00 excluded")
    print("Target / stop : 2.0 x ATR / 1.5 x ATR, target >= 4 x round-trip cost")
    print("Protections   : 60 s minimum hold, 60 min maximum, 35 % drawdown halt")
    print("Headline      : NET EXPECTANCY per trade — not win rate (spec §7.1)")
    if max_bars:
        print(f"Bar cap       : last {max_bars:,} bars per series")

    cells: dict[tuple[str, str], Cell] = {}
    baseline: dict[str, Cell] = {
        split: Cell("v1 baseline (frozen)", split)
        for split in ("in-sample", "out-of-sample")
    }

    for symbol in SCALPABLE:
        m1 = _load(folder, symbol, "M1", manifest.server_gmt_offset_sec, manifest)
        m5 = _load(folder, symbol, "M5", manifest.server_gmt_offset_sec, manifest)
        if m1 is None:
            print(f"\nskipping {symbol}: no M1 series", file=sys.stderr)
            continue
        if max_bars and len(m1) > max_bars:
            m1 = m1[-max_bars:]

        in_sample, out_sample = split_in_out_of_sample(m1, 0.3)
        print(f"\n  {symbol}: {len(in_sample):,} in-sample / "
              f"{len(out_sample):,} out-of-sample M1 bars", flush=True)

        for split, data in (("in-sample", in_sample), ("out-of-sample", out_sample)):
            trades, wins, net = _baseline(data, dump[symbol], split)
            cell = baseline[split]
            cell.trades += trades
            cell.wins += wins
            cell.net += net

            window: list[Candle] = []
            if m5 is not None:
                lo, hi = data[0].open_time, data[-1].open_time
                window = [c for c in m5 if lo <= c.open_time <= hi]

            for name, model in SIGNAL_MODELS.items():
                params = ScalperV2Params(entry_model=model)
                for mode in ExitMode:
                    context = (
                        HigherTimeframeContext(window, "M5")
                        if model is EntryModel.BREAKOUT_SR and window
                        else None
                    )
                    result = run_basket_backtest(
                        data, dump[symbol], params, risk,
                        BasketParams(exit_mode=mode),
                        label=split, sr_context=context,
                    )
                    key = (f"{name} x {mode.value}", split)
                    cells.setdefault(key, Cell(key[0], split)).add(result)

    ordered: list[Cell] = []
    for split in ("in-sample", "out-of-sample"):
        ordered.append(baseline[split])
    _print_table(ordered, "BASELINE — frozen v1, for comparison")

    for split in ("in-sample", "out-of-sample"):
        rows = sorted(
            (c for (_, s), c in cells.items() if s == split),
            key=lambda c: (c.expectancy is None, -(c.expectancy or 0.0)),
        )
        _print_table(rows, f"MATRIX — {split}, ranked by net expectancy")

    _print_verdict(cells)
    return 0


def _print_verdict(cells: dict[tuple[str, str], Cell]) -> None:
    """Spec §9.1's acceptance criteria, applied mechanically."""
    print()
    print(_RULE)
    print("ACCEPTANCE (spec §9.1) — all four must hold for demo deployment")
    print(_RULE)
    print("  1. positive net expectancy OUT-OF-SAMPLE")
    print("  2. at least 100 out-of-sample trades")
    print("  3. maximum drawdown below 35 %")
    print("  4. in-sample and out-of-sample agree in sign")
    print()

    passed: list[str] = []
    for (label, split), cell in cells.items():
        if split != "out-of-sample":
            continue
        twin = cells.get((label, "in-sample"))
        expectancy = cell.expectancy
        if expectancy is None or twin is None or twin.expectancy is None:
            continue
        if (
            expectancy > 0
            and cell.trades >= 100
            and cell.max_drawdown_pct < 35.0
            and (twin.expectancy > 0) == (expectancy > 0)
        ):
            passed.append(label)

    if passed:
        print(f"  {len(passed)} configuration(s) pass all four:")
        for label in sorted(passed):
            cell = cells[(label, "out-of-sample")]
            print(f"    {label}: expectancy {cell.expectancy:+.4f} "
                  f"over {cell.trades:,} trades")
        print()
        print("  A pass here is a candidate for DEMO testing only. It is not")
        print("  approval to trade real money, and nothing goes live without")
        print("  your explicit authorisation.")
    else:
        print("  NO configuration passes all four criteria.")
        print()
        print("  That is a legitimate finding, not a reason to re-tune. Spec §9.1")
        print("  said in advance this was the expected outcome, given the cost")
        print("  arithmetic in §0 and the v1 result. The scalping module should")
        print("  not be deployed in any of these configurations.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="goldai-scalper-matrix",
        description="Measure scalper v2 signal models against exit modes.",
    )
    parser.add_argument("folder", type=Path, help="HistoryExport output folder")
    parser.add_argument(
        "--specs", type=Path, required=True, help="goldai_specs.json"
    )
    parser.add_argument("--max-bars", type=int, default=None)
    args = parser.parse_args(argv)
    return report(args.folder, args.specs, args.max_bars)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
