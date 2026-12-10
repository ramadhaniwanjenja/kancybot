"""Technical indicators, implemented from scratch.

Deliberately not from a library. "EMA 14" and "RSI 14" each have several
conventions in circulation, and a strategy built on one convention then
validated against another is comparing two different things. Each function here
has exactly one definition, specified in ``docs/specs/momentum-spec.md`` §2 and
unit-tested against hand-computed fixtures.

Avoiding a dependency is a side benefit (dev rule §11.7); the real reason is
that the definition has to be pinned.

**Every function is causal.** Index *i* of the output depends only on inputs at
indices ≤ *i*. Nothing looks forward. This is the property that makes a backtest
mean anything (risk S-2), so it is property-tested rather than assumed.

Values before an indicator has enough data are ``None``, not 0.0 and not
back-filled. A zero would be silently treated as a real reading by any
comparison downstream; ``None`` forces the caller to handle the warm-up.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from itertools import pairwise

__all__ = [
    "Candlestick",
    "atr",
    "body_ratio",
    "donchian_high",
    "donchian_low",
    "ema",
    "rsi",
    "true_range",
]


@dataclass(frozen=True, slots=True)
class Candlestick:
    """The minimal OHLC a bar needs for these indicators.

    Deliberately narrower than ``core.candles.Candle``: indicators must not see
    timestamps or spread, so they cannot accidentally depend on them.
    """

    open: float
    high: float
    low: float
    close: float


def ema(values: list[float], period: int) -> list[float | None]:
    """Exponential moving average, SMA-seeded.

    ``alpha = 2 / (period + 1)``, seeded with the simple average of the first
    ``period`` values.

    Seeding from an SMA rather than from ``values[0]`` matters: a single-price
    seed leaves a visible transient for roughly ``3 x period`` bars, which on M1
    is long enough to manufacture false signals at the start of every backtest
    window.

    Returns a list the same length as ``values``, with ``None`` for the first
    ``period - 1`` entries.
    """
    if period < 1:
        raise ValueError("period must be at least 1")

    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out

    alpha = 2.0 / (period + 1.0)
    current = statistics.fmean(values[:period])
    out[period - 1] = current

    for i in range(period, len(values)):
        current = values[i] * alpha + current * (1.0 - alpha)
        out[i] = current
    return out


def rsi(closes: list[float], period: int = 14) -> list[float | None]:
    """Relative Strength Index, **Wilder** smoothing.

    Not a simple moving average of gains — the two give materially different
    values, and "RSI 14" without saying which is ambiguous.

    Specified edge cases (spec §2.2), which matter because a flat M1 series is
    common on thin symbols:

    * no gains and no losses → **50.0** (flat is neutral, not overbought)
    * no losses but some gains → **100.0**
    """
    if period < 1:
        raise ValueError("period must be at least 1")

    out: list[float | None] = [None] * len(closes)
    # period+1 closes are needed to produce `period` changes.
    if len(closes) < period + 1:
        return out

    gains: list[float] = []
    losses: list[float] = []
    for previous, current in pairwise(closes):
        change = current - previous
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))

    avg_gain = statistics.fmean(gains[:period])
    avg_loss = statistics.fmean(losses[:period])
    out[period] = _rsi_from_averages(avg_gain, avg_loss)

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        # gains[i] is the change from closes[i] to closes[i+1].
        out[i + 1] = _rsi_from_averages(avg_gain, avg_loss)
    return out


def _rsi_from_averages(avg_gain: float, avg_loss: float) -> float:
    if avg_loss == 0.0:
        return 50.0 if avg_gain == 0.0 else 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def true_range(bars: list[Candlestick]) -> list[float | None]:
    """True range per bar, in price units.

    ``max(high-low, |high - prev_close|, |low - prev_close|)``.

    Including the previous close is what makes gaps count. These instruments gap
    over weekends and the daily rollover, and ignoring that understates
    volatility exactly where a stop is most exposed.

    The first bar has no previous close, so it is ``None`` rather than
    ``high-low`` — using the bar range there would quietly bias the first ATR
    value downward.
    """
    out: list[float | None] = [None] * len(bars)
    for i in range(1, len(bars)):
        previous_close = bars[i - 1].close
        out[i] = max(
            bars[i].high - bars[i].low,
            abs(bars[i].high - previous_close),
            abs(bars[i].low - previous_close),
        )
    return out


def atr(bars: list[Candlestick], period: int = 14) -> list[float | None]:
    """Average True Range, **Wilder** smoothing. Units: price."""
    if period < 1:
        raise ValueError("period must be at least 1")

    ranges = true_range(bars)
    out: list[float | None] = [None] * len(bars)

    # ranges[0] is None, so `period` usable ranges end at index `period`.
    if len(bars) < period + 1:
        return out

    usable = [r for r in ranges[1 : period + 1] if r is not None]
    if len(usable) < period:
        return out

    current = statistics.fmean(usable)
    out[period] = current

    for i in range(period + 1, len(bars)):
        bar_range = ranges[i]
        if bar_range is None:  # pragma: no cover - only index 0 is None
            continue
        current = (current * (period - 1) + bar_range) / period
        out[i] = current
    return out


def body_ratio(bar: Candlestick) -> float:
    """Candle body as a fraction of its full range, 0.0 to 1.0.

    A decisive directional bar is near 1.0; a doji is near 0.0. This is SRS
    §3.2's "short-term candle momentum" made measurable.

    A zero-range bar returns 0.0 — it has no direction to confirm, so treating it
    as maximally decisive would be exactly wrong.
    """
    span = bar.high - bar.low
    if span <= 0.0:
        return 0.0
    return abs(bar.close - bar.open) / span


def donchian_high(bars: list[Candlestick], period: int) -> list[float | None]:
    """Highest high of the ``period`` bars **before** each bar.

    Excluding the current bar is essential. Including it would make "close above
    the recent high" true on nearly every up bar — an arithmetic identity, not a
    breakout.
    """
    if period < 1:
        raise ValueError("period must be at least 1")
    out: list[float | None] = [None] * len(bars)
    for i in range(period, len(bars)):
        out[i] = max(b.high for b in bars[i - period : i])
    return out


def donchian_low(bars: list[Candlestick], period: int) -> list[float | None]:
    """Lowest low of the ``period`` bars **before** each bar."""
    if period < 1:
        raise ValueError("period must be at least 1")
    out: list[float | None] = [None] * len(bars)
    for i in range(period, len(bars)):
        out[i] = min(b.low for b in bars[i - period : i])
    return out
