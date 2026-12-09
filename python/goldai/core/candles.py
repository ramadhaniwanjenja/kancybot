"""Candle loading and data-quality validation.

Loads the CSVs produced by ``mql5/Scripts/GoldAiTrader/HistoryExport.mq5`` and
checks them before anything is allowed to train or backtest on them.

Two design decisions matter more than the rest:

**1. Timestamps become UTC immediately.** The exporter writes *broker server
time*, which is typically GMT+2/+3 and shifts with DST. Every daily-loss
boundary, session window and news blackout depends on getting this right
(risk P-5), so the conversion happens once, here, using the offset recorded in
the export manifest — never re-derived later from a guess.

**2. Every bar carries ``available_at``.** This is the moment the bar was
*actually knowable*: its close time, not its open time. A strategy that reads a
bar's close at the bar's open time is looking into the future. Making this a
column rather than a convention is what turns look-ahead bias from a code-review
item into something the query layer prevents (risk S-2).
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from goldai.core.symbols import normalize_gmt_offset

__all__ = [
    "TIMEFRAME_SECONDS",
    "Candle",
    "CandleSeries",
    "HistoryManifest",
    "QualityReport",
    "load_manifest",
    "load_series",
]

# Bar duration per timeframe. Used for gap detection and for `available_at`.
TIMEFRAME_SECONDS: dict[str, int] = {
    "M1": 60,
    "M2": 120,
    "M3": 180,
    "M5": 300,
    "M10": 600,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "H12": 43200,
    "D1": 86400,
    "W1": 604800,
}


@dataclass(frozen=True, slots=True)
class Candle:
    """One OHLCV bar, with timestamps already normalised to UTC."""

    open_time: datetime
    """Bar open, UTC. The bar covers [open_time, open_time + timeframe)."""

    available_at: datetime
    """When this bar was knowable: ``open_time + timeframe``.

    Any decision made at time *t* may only read bars where
    ``available_at <= t``. This is the leakage guard (risk S-2).
    """

    open: float
    high: float
    low: float
    close: float
    tick_volume: int
    spread: int
    """Spread in POINTS at bar close, as recorded by the terminal.

    Valuable: it gives a real measured spread distribution per symbol and
    session, which is what the backtest cost model needs instead of the
    broker's advertised figure (risk F-3, P-9).
    """
    real_volume: int = 0

    @property
    def is_valid_ohlc(self) -> bool:
        """Whether the bar's OHLC relationships are internally consistent."""
        return (
            self.high >= self.low
            and self.high >= self.open
            and self.high >= self.close
            and self.low <= self.open
            and self.low <= self.close
            and self.open > 0.0
            and self.low > 0.0
        )


@dataclass(slots=True)
class QualityReport:
    """Data-quality findings for one series.

    A series with ``blocking_issues`` must not be used for training or
    backtesting — bad data produces confident, wrong results, which is worse
    than no result at all.
    """

    symbol: str
    timeframe: str
    bars: int = 0
    first_time: datetime | None = None
    last_time: datetime | None = None

    duplicates: int = 0
    out_of_order: int = 0
    invalid_ohlc: int = 0
    zero_volume: int = 0
    gaps: list[tuple[datetime, datetime, int]] = field(default_factory=list)
    """(gap start, gap end, missing bar count), largest first."""

    expected_bars: int = 0
    coverage_pct: float = 0.0
    """Bars present as a percentage of bars expected across the span.

    Low coverage is normal and not an error: weekends close every market except
    crypto, and nasdaq only trades its cash session. It is reported so the
    *shape* of the gaps can be eyeballed rather than assumed.
    """

    @property
    def blocking_issues(self) -> list[str]:
        """Problems that must be fixed before this series is usable."""
        issues: list[str] = []
        if self.bars == 0:
            issues.append("no bars")
        if self.duplicates:
            issues.append(f"{self.duplicates} duplicate timestamps")
        if self.out_of_order:
            issues.append(f"{self.out_of_order} out-of-order timestamps")
        if self.invalid_ohlc:
            issues.append(f"{self.invalid_ohlc} bars with impossible OHLC")
        return issues

    @property
    def ok(self) -> bool:
        return not self.blocking_issues

    def summary(self) -> str:
        span = ""
        if self.first_time and self.last_time:
            span = f"{self.first_time:%Y-%m-%d} -> {self.last_time:%Y-%m-%d}"
        status = "OK" if self.ok else "BLOCKED: " + "; ".join(self.blocking_issues)
        return (
            f"{self.symbol:<12} {self.timeframe:<4} {self.bars:>8,} bars  {span:<26} "
            f"coverage {self.coverage_pct:5.1f}%  gaps {len(self.gaps):>4}  {status}"
        )


@dataclass(frozen=True, slots=True)
class CandleSeries:
    """A validated series of candles for one symbol and timeframe."""

    symbol: str
    timeframe: str
    candles: tuple[Candle, ...]
    quality: QualityReport

    def __len__(self) -> int:
        return len(self.candles)

    def visible_at(self, when: datetime) -> tuple[Candle, ...]:
        """Bars knowable at ``when`` — the leakage-safe accessor.

        Prefer this over slicing ``candles`` directly in any code path that
        simulates a decision, because it enforces ``available_at <= when``
        rather than trusting the caller to remember (risk S-2).
        """
        return tuple(c for c in self.candles if c.available_at <= when)


@dataclass(frozen=True, slots=True)
class HistoryManifest:
    """The manifest written alongside the exported CSVs."""

    server_gmt_offset_sec: int
    broker: str
    server: str
    symbols: dict[str, dict[str, Any]]
    """Resolved symbol name -> its manifest entry."""

    unresolved: tuple[str, ...]

    @property
    def server_tz(self) -> timezone:
        return timezone(timedelta(seconds=self.server_gmt_offset_sec))

    def series_for(self, symbol: str) -> list[str]:
        entry = self.symbols.get(symbol, {})
        return [s["timeframe"] for s in entry.get("series", [])]


def load_manifest(path: str | Path) -> HistoryManifest:
    """Load ``manifest.json`` from a HistoryExport output folder."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    symbols: dict[str, dict[str, Any]] = {}
    unresolved: list[str] = []
    for entry in raw.get("symbols", []):
        if entry.get("resolved"):
            symbols[str(entry["symbol"])] = entry
        else:
            unresolved.append(str(entry.get("pattern", "?")))
    return HistoryManifest(
        server_gmt_offset_sec=normalize_gmt_offset(int(raw.get("server_gmt_offset_sec", 0))),
        broker=str(raw.get("broker", "")),
        server=str(raw.get("server", "")),
        symbols=symbols,
        unresolved=tuple(unresolved),
    )


def _parse_server_time(value: str, server_tz: timezone) -> datetime:
    """Parse MQL5's ``YYYY.MM.DD HH:MM:SS`` and convert to UTC.

    MQL5 omits the seconds field when it is zero, so both forms must be handled.
    """
    text = value.strip()
    for fmt in ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M"):
        try:
            naive = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return naive.replace(tzinfo=server_tz).astimezone(UTC)
    raise ValueError(f"unrecognised timestamp: {value!r}")


def load_series(
    csv_path: str | Path,
    symbol: str,
    timeframe: str,
    server_gmt_offset_sec: int,
    *,
    max_gaps_reported: int = 20,
) -> CandleSeries:
    """Load and validate one exported CSV.

    Args:
        csv_path: Path to ``<SYMBOL>_<TF>.csv`` from HistoryExport.
        symbol: Resolved broker symbol name.
        timeframe: Timeframe key, e.g. ``"M1"``.
        server_gmt_offset_sec: From the export manifest. Converts server time
            to UTC — do not guess this value.
        max_gaps_reported: Cap on gaps retained in the report, largest first.

    Returns:
        A :class:`CandleSeries` with its :class:`QualityReport` attached. Loading
        never raises on *data* problems; it records them so they can be reviewed.
    """
    if timeframe not in TIMEFRAME_SECONDS:
        raise ValueError(f"unknown timeframe {timeframe!r}")

    server_tz = timezone(timedelta(seconds=server_gmt_offset_sec))
    bar_seconds = TIMEFRAME_SECONDS[timeframe]
    bar_delta = timedelta(seconds=bar_seconds)

    report = QualityReport(symbol=symbol, timeframe=timeframe)
    candles: list[Candle] = []
    seen: set[datetime] = set()
    previous: datetime | None = None
    all_gaps: list[tuple[datetime, datetime, int]] = []

    with Path(csv_path).open(newline="", encoding="utf-8", errors="replace") as handle:
        for row in csv.DictReader(handle):
            raw_time = row.get("time")
            if not raw_time:
                continue
            try:
                open_time = _parse_server_time(raw_time, server_tz)
            except ValueError:
                report.invalid_ohlc += 1  # unparseable row, counted as unusable
                continue

            if open_time in seen:
                report.duplicates += 1
                continue
            seen.add(open_time)

            if previous is not None:
                if open_time < previous:
                    report.out_of_order += 1
                else:
                    missing = int((open_time - previous).total_seconds() // bar_seconds) - 1
                    if missing > 0:
                        all_gaps.append((previous + bar_delta, open_time, missing))
            previous = open_time

            candle = Candle(
                open_time=open_time,
                available_at=open_time + bar_delta,
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                tick_volume=int(row.get("tick_volume") or 0),
                spread=int(row.get("spread") or 0),
                real_volume=int(row.get("real_volume") or 0),
            )
            if not candle.is_valid_ohlc:
                report.invalid_ohlc += 1
            if candle.tick_volume == 0:
                report.zero_volume += 1
            candles.append(candle)

    report.bars = len(candles)
    if candles:
        report.first_time = candles[0].open_time
        report.last_time = candles[-1].open_time
        span = (report.last_time - report.first_time).total_seconds()
        report.expected_bars = int(span // bar_seconds) + 1
        if report.expected_bars > 0:
            report.coverage_pct = 100.0 * report.bars / report.expected_bars

    all_gaps.sort(key=lambda g: g[2], reverse=True)
    report.gaps = all_gaps[:max_gaps_reported]

    return CandleSeries(
        symbol=symbol,
        timeframe=timeframe,
        candles=tuple(candles),
        quality=report,
    )
