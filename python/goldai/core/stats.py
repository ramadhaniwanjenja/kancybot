"""Volatility, spread and correlation statistics measured from real history.

This is what converts the outstanding risk thresholds in
``docs/07-RISK-POLICY.md`` from estimates into arithmetic.

Three things here are easy to get wrong, and getting them wrong is expensive:

**1. Spread must be converted to price before comparing with ATR.** The terminal
records spread in *points*; ATR is in *price*. With gold at 3 digits a point is
0.001, so comparing the two raw numbers is off by 1000x. The first version of
this report did exactly that and reported a spread/ATR ratio of 87 where the
real figure is 0.09.

**2. ATR over "the last 14 bars" is not a volatility estimate.** It is one
sample of a noisy quantity. These functions report the distribution across the
whole series — median and percentiles — because a threshold set from a single
recent window silently encodes whatever regime happened to be running that day.

**3. Spread is not constant through the day.** It widens enormously at the
rollover and in thin sessions. A single median hides that, so spread is also
reported per hour, which is what the session filter needs.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from itertools import pairwise

from goldai.core.candles import CandleSeries

MIN_CORRELATION_SAMPLES = 20
"""Fewest return observations that may produce a reported correlation.

Pearson correlation on two points is always exactly ±1, and on a handful of
points it is dominated by noise. Since this figure sizes the portfolio risk cap
— deciding how much simultaneous exposure is acceptable — a confident-looking
number from a tiny sample would be worse than no number. Below this threshold
the function returns 0.0 and the caller reports the sample count instead.
"""

__all__ = [
    "MIN_CORRELATION_SAMPLES",
    "SpreadStats",
    "VolatilityStats",
    "correlation",
    "pearson",
    "spread_stats",
    "true_ranges",
    "volatility_stats",
]


def _percentile(sorted_values: list[float], fraction: float) -> float:
    """Linear-interpolated percentile of an already-sorted list."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = fraction * (len(sorted_values) - 1)
    low = int(position)
    high = min(low + 1, len(sorted_values) - 1)
    weight = position - low
    return sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight


def true_ranges(series: CandleSeries) -> list[float]:
    """Wilder true range per bar, in price units.

    Includes the previous close so that gaps — which on these instruments span
    weekends and the daily rollover — count toward volatility rather than being
    invisible.
    """
    candles = series.candles
    out: list[float] = []
    for previous, current in pairwise(candles):
        out.append(
            max(
                current.high - current.low,
                abs(current.high - previous.close),
                abs(current.low - previous.close),
            )
        )
    return out


@dataclass(frozen=True, slots=True)
class VolatilityStats:
    """Distribution of true range across a whole series, in PRICE units."""

    symbol: str
    timeframe: str
    bars: int
    median: float
    p25: float
    p75: float
    p90: float
    mean: float
    last_close: float

    @property
    def median_pct_of_price(self) -> float:
        """Median true range as a percentage of price — comparable across symbols."""
        if self.last_close <= 0.0:
            return 0.0
        return 100.0 * self.median / self.last_close

    def stop_distance(self, atr_multiple: float, *, percentile: str = "median") -> float:
        """A volatility-scaled stop distance, in price units.

        ``percentile`` selects the volatility baseline. ``"p75"`` gives a stop
        that survives a busier-than-usual bar, which is the conservative choice
        for a stop that must not be hit by noise.
        """
        base = {"median": self.median, "p25": self.p25, "p75": self.p75, "p90": self.p90}[
            percentile
        ]
        return base * atr_multiple


def volatility_stats(series: CandleSeries) -> VolatilityStats:
    """True-range distribution for a series.

    Uses the entire series rather than a trailing window, so the result reflects
    every regime present in the data instead of the most recent one.
    """
    ranges = sorted(true_ranges(series))
    last_close = series.candles[-1].close if series.candles else 0.0
    if not ranges:
        return VolatilityStats(
            series.symbol, series.timeframe, 0, 0.0, 0.0, 0.0, 0.0, 0.0, last_close
        )
    return VolatilityStats(
        symbol=series.symbol,
        timeframe=series.timeframe,
        bars=len(ranges),
        median=_percentile(ranges, 0.50),
        p25=_percentile(ranges, 0.25),
        p75=_percentile(ranges, 0.75),
        p90=_percentile(ranges, 0.90),
        mean=statistics.fmean(ranges),
        last_close=last_close,
    )


@dataclass(frozen=True, slots=True)
class SpreadStats:
    """Spread distribution for a series, in PRICE units and in cost terms."""

    symbol: str
    timeframe: str
    bars: int
    median_points: float
    median_price: float
    p90_price: float
    p99_price: float
    max_price: float
    by_hour_median_price: dict[int, float]
    """UTC hour -> median spread in price. Drives the session filter."""

    def cost_per_lot(self, value_per_price_unit_at_one_lot: float) -> float:
        """One-way spread cost for 1.00 lot, in account currency."""
        return self.median_price * value_per_price_unit_at_one_lot

    def ratio_to(self, volatility: VolatilityStats) -> float:
        """Median spread as a fraction of median true range.

        Both operands are in PRICE units, which is the whole point of this
        method existing — it is the comparison the first report got wrong.

        Interpretation: this is the share of a typical bar's entire range
        consumed by crossing the spread once. Above roughly 0.25 the instrument
        is not realistically scalpable on that timeframe, because a round trip
        costs more than half of an average bar.
        """
        if volatility.median <= 0.0:
            return 0.0
        return self.median_price / volatility.median


def spread_stats(series: CandleSeries, point: float) -> SpreadStats:
    """Spread distribution for a series.

    Args:
        series: Loaded candles; each carries the terminal's recorded spread.
        point: The symbol's point size, used to convert points to price. This
            argument is mandatory precisely because forgetting the conversion is
            the bug this module documents.
    """
    values = [c.spread for c in series.candles if c.spread > 0]
    if not values:
        return SpreadStats(series.symbol, series.timeframe, 0, 0.0, 0.0, 0.0, 0.0, 0.0, {})

    ordered = sorted(float(v) for v in values)
    by_hour: dict[int, list[float]] = {}
    for candle in series.candles:
        if candle.spread > 0:
            by_hour.setdefault(candle.open_time.hour, []).append(float(candle.spread))

    median_points = _percentile(ordered, 0.50)
    return SpreadStats(
        symbol=series.symbol,
        timeframe=series.timeframe,
        bars=len(ordered),
        median_points=median_points,
        median_price=median_points * point,
        p90_price=_percentile(ordered, 0.90) * point,
        p99_price=_percentile(ordered, 0.99) * point,
        max_price=ordered[-1] * point,
        by_hour_median_price={
            hour: _percentile(sorted(vals), 0.50) * point for hour, vals in sorted(by_hour.items())
        },
    )


def correlation(left: CandleSeries, right: CandleSeries) -> tuple[float, int]:
    """Pearson correlation of bar-to-bar returns on the overlapping timestamps.

    Returns ``(correlation, sample_count)`` where ``sample_count`` is the number
    of paired returns actually used. Correlation is ``0.0`` whenever
    ``sample_count < MIN_CORRELATION_SAMPLES``, so always check the count before
    trusting the coefficient.

    Computed on *returns* rather than prices, because correlated price levels
    can be an artefact of two series both trending while their day-to-day moves
    are unrelated.

    This is what sizes the portfolio risk cap: four positions at 10 % each are
    only four independent bets if their returns are independent, and gold,
    nasdaq and bitcoin frequently are not.
    """
    left_by_time = {c.open_time: c.close for c in left.candles}
    shared = sorted(t for t in (c.open_time for c in right.candles) if t in left_by_time)
    if len(shared) < 2:
        return 0.0, 0

    right_by_time = {c.open_time: c.close for c in right.candles}
    left_returns: list[float] = []
    right_returns: list[float] = []
    for previous, current in pairwise(shared):
        left_prev, left_cur = left_by_time[previous], left_by_time[current]
        right_prev, right_cur = right_by_time[previous], right_by_time[current]
        if left_prev <= 0.0 or right_prev <= 0.0:
            continue
        left_returns.append(left_cur / left_prev - 1.0)
        right_returns.append(right_cur / right_prev - 1.0)

    return pearson(left_returns, right_returns)


def pearson(xs: list[float], ys: list[float]) -> tuple[float, int]:
    """Pearson correlation of two paired lists, as ``(coefficient, count)``.

    Returns ``0.0`` whenever the sample is smaller than
    :data:`MIN_CORRELATION_SAMPLES`, so the caller can say "insufficient data"
    instead of presenting noise as a measurement. Two points always correlate at
    exactly ±1, which is why the floor exists at all.

    Zero variance in either list also returns ``0.0``: a constant carries no
    information about the other variable, which is a finding rather than an
    error.
    """
    if len(xs) != len(ys):
        raise ValueError(
            f"paired lists must be the same length, got {len(xs)} and {len(ys)}"
        )
    if len(xs) < MIN_CORRELATION_SAMPLES:
        return 0.0, len(xs)
    try:
        return statistics.correlation(xs, ys), len(xs)
    except statistics.StatisticsError:
        return 0.0, len(xs)
