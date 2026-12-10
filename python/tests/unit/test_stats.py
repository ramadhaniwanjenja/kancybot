"""Volatility, spread and correlation statistics tests.

The unit-conversion tests exist because the first version of the history report
compared spread in *points* against true range in *price* and produced a ratio
off by 1000x. That number is the one deciding whether a symbol is scalpable, so
it gets pinned here.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from goldai.core.candles import Candle, CandleSeries, QualityReport
from goldai.core.stats import (
    MIN_CORRELATION_SAMPLES,
    correlation,
    spread_stats,
    true_ranges,
    volatility_stats,
)


def make_series(
    bars: list[tuple[float, float, float, float]],
    *,
    symbol: str = "TEST",
    timeframe: str = "M1",
    spreads: list[int] | None = None,
    start: datetime | None = None,
    step_minutes: int = 1,
) -> CandleSeries:
    """Build a series from (open, high, low, close) tuples."""
    begin = start or datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    delta = timedelta(minutes=step_minutes)
    candles = []
    for i, (o, h, lo, c) in enumerate(bars):
        open_time = begin + i * delta
        candles.append(
            Candle(
                open_time=open_time,
                available_at=open_time + delta,
                open=o,
                high=h,
                low=lo,
                close=c,
                tick_volume=10,
                spread=(spreads[i] if spreads else 0),
            )
        )
    return CandleSeries(
        symbol=symbol,
        timeframe=timeframe,
        candles=tuple(candles),
        quality=QualityReport(symbol=symbol, timeframe=timeframe, bars=len(candles)),
    )


class TestTrueRange:
    def test_uses_bar_range_when_no_gap(self) -> None:
        series = make_series([(100, 102, 98, 101), (101, 103, 99, 102)])
        assert true_ranges(series) == [pytest.approx(4.0)]

    def test_includes_gap_above_previous_close(self) -> None:
        """A bar that gaps up must count the gap, not just its own range.

        These instruments gap over weekends and the daily rollover, so ignoring
        gaps understates volatility exactly where a stop is most at risk.
        """
        series = make_series([(100, 101, 99, 100), (110, 112, 109, 111)])
        # high-low = 3, but high - prev_close = 12
        assert true_ranges(series) == [pytest.approx(12.0)]

    def test_includes_gap_below_previous_close(self) -> None:
        series = make_series([(100, 101, 99, 100), (90, 91, 88, 89)])
        # high-low = 3, but prev_close - low = 12
        assert true_ranges(series) == [pytest.approx(12.0)]

    def test_one_fewer_range_than_bars(self) -> None:
        series = make_series([(100, 101, 99, 100)] * 5)
        assert len(true_ranges(series)) == 4

    def test_single_bar_has_no_range(self) -> None:
        assert true_ranges(make_series([(100, 101, 99, 100)])) == []


class TestVolatilityStats:
    def test_percentiles_over_the_whole_series(self) -> None:
        # Ranges of 1..10 by construction.
        bars = [(100.0, 100.0, 100.0, 100.0)]
        for i in range(1, 11):
            bars.append((100.0, 100.0 + i, 100.0, 100.0))
        stats = volatility_stats(make_series(bars))
        assert stats.bars == 10
        assert stats.median == pytest.approx(5.5)
        assert stats.p25 == pytest.approx(3.25)
        assert stats.p75 == pytest.approx(7.75)

    def test_median_percent_of_price_is_comparable_across_symbols(self) -> None:
        """The cross-symbol comparison: price scale spans four orders of magnitude."""
        cheap = volatility_stats(make_series([(100, 100, 100, 100), (100, 101, 100, 100)]))
        rich = volatility_stats(
            make_series([(50000, 50000, 50000, 50000), (50000, 50500, 50000, 50000)])
        )
        assert cheap.median == pytest.approx(1.0)
        assert rich.median == pytest.approx(500.0)
        # 1% of 100 and 1% of 50000 — same relative volatility.
        assert cheap.median_pct_of_price == pytest.approx(rich.median_pct_of_price, rel=1e-6)

    def test_stop_distance_scales_the_chosen_percentile(self) -> None:
        bars = [(100.0, 100.0, 100.0, 100.0)]
        for i in range(1, 11):
            bars.append((100.0, 100.0 + i, 100.0, 100.0))
        stats = volatility_stats(make_series(bars))
        assert stats.stop_distance(1.5) == pytest.approx(1.5 * stats.median)
        assert stats.stop_distance(1.5, percentile="p75") == pytest.approx(1.5 * stats.p75)

    def test_empty_series_is_safe(self) -> None:
        stats = volatility_stats(make_series([]))
        assert stats.bars == 0
        assert stats.median == 0.0
        assert stats.median_pct_of_price == 0.0


class TestSpreadUnits:
    """The bug this module exists to prevent."""

    def test_points_are_converted_to_price(self) -> None:
        """Gold quotes 3 digits, so 240 points is $0.24 — not $240."""
        series = make_series([(3800, 3801, 3799, 3800)] * 3, spreads=[240, 240, 240])
        stats = spread_stats(series, point=0.001)
        assert stats.median_points == pytest.approx(240.0)
        assert stats.median_price == pytest.approx(0.24)

    def test_ratio_compares_price_to_price(self) -> None:
        """spread/TR must be ~0.13 for gold M1, not ~88.

        With median TR of $1.812 and a $0.24 spread the real ratio is 0.132.
        Comparing 240 points against 1.812 price gives 132 — the original bug.
        """
        series = make_series(
            [(3800.0, 3800.0, 3800.0, 3800.0), (3800.0, 3801.812, 3800.0, 3800.0)],
            spreads=[240, 240],
        )
        vol = volatility_stats(series)
        sp = spread_stats(series, point=0.001)
        assert vol.median == pytest.approx(1.812)
        assert sp.ratio_to(vol) == pytest.approx(0.1324, abs=1e-3)

    def test_ratio_is_dimensionless_across_symbols(self) -> None:
        """A 2-digit symbol and a 3-digit symbol with equal relative cost must
        produce the same ratio — otherwise the verdict depends on quoting."""
        gold = make_series([(3800.0, 3800.0, 3800.0, 3800.0), (3800.0, 3802.0, 3800.0, 3800.0)],
                           spreads=[200, 200])
        btc = make_series([(50000.0, 50000.0, 50000.0, 50000.0),
                           (50000.0, 50020.0, 50000.0, 50000.0)], spreads=[200, 200])
        # gold: 200 * 0.001 = 0.20 spread vs 2.0 TR  -> 0.10
        # btc:  200 * 0.01  = 2.00 spread vs 20.0 TR -> 0.10
        assert spread_stats(gold, 0.001).ratio_to(volatility_stats(gold)) == pytest.approx(0.10)
        assert spread_stats(btc, 0.01).ratio_to(volatility_stats(btc)) == pytest.approx(0.10)

    def test_cost_per_lot_uses_contract_value(self) -> None:
        """Oil's 1000-barrel contract makes a tiny spread expensive."""
        series = make_series([(81.5, 81.6, 81.4, 81.5)] * 3, spreads=[20, 20, 20])
        stats = spread_stats(series, point=0.001)
        assert stats.median_price == pytest.approx(0.02)
        # 1.00 lot of oil is 1000 bbl -> $1000 per $1 of price.
        assert stats.cost_per_lot(1000.0) == pytest.approx(20.0)

    def test_tail_is_reported_separately_from_median(self) -> None:
        """A stable median can hide a wide tail; p99 is what a stop must survive."""
        spreads = [100] * 99 + [900]
        series = make_series([(100, 101, 99, 100)] * 100, spreads=spreads)
        stats = spread_stats(series, point=0.01)
        assert stats.median_price == pytest.approx(1.0)
        assert stats.max_price == pytest.approx(9.0)
        assert stats.p99_price > stats.median_price

    def test_hourly_breakdown_captures_the_rollover(self) -> None:
        """Spread per hour is what the session filter needs."""
        series = make_series(
            [(100, 101, 99, 100)] * 4,
            spreads=[100, 100, 500, 500],
            start=datetime(2026, 12, 1, 21, 0, tzinfo=UTC),
            step_minutes=60,
        )
        stats = spread_stats(series, point=0.01)
        assert stats.by_hour_median_price[21] == pytest.approx(1.0)
        assert stats.by_hour_median_price[22] == pytest.approx(1.0)
        assert stats.by_hour_median_price[23] == pytest.approx(5.0)

    def test_zero_spreads_are_excluded(self) -> None:
        series = make_series([(100, 101, 99, 100)] * 3, spreads=[0, 0, 0])
        stats = spread_stats(series, point=0.01)
        assert stats.bars == 0
        assert stats.median_price == 0.0


def walk(closes: list[float]) -> list[tuple[float, float, float, float]]:
    """OHLC bars that simply close at each given price."""
    return [(c, c, c, c) for c in closes]


class TestCorrelation:
    def test_perfectly_correlated_returns(self) -> None:
        # 30 alternating moves, b exactly proportional to a.
        a_closes = [100.0]
        b_closes = [50.0]
        for i in range(30):
            factor = 1.01 if i % 2 == 0 else 0.99
            a_closes.append(a_closes[-1] * factor)
            b_closes.append(b_closes[-1] * factor)
        corr, n = correlation(make_series(walk(a_closes)), make_series(walk(b_closes)))
        assert n >= MIN_CORRELATION_SAMPLES
        assert corr == pytest.approx(1.0, abs=1e-6)

    def test_perfectly_anticorrelated_returns(self) -> None:
        a_closes = [100.0]
        b_closes = [100.0]
        for i in range(30):
            up = i % 2 == 0
            a_closes.append(a_closes[-1] * (1.01 if up else 0.99))
            b_closes.append(b_closes[-1] * (0.99 if up else 1.01))
        corr, _ = correlation(make_series(walk(a_closes)), make_series(walk(b_closes)))
        assert corr < -0.9

    def test_small_sample_reports_zero_with_its_count(self) -> None:
        """Two points always correlate at exactly +/-1; that is not a measurement.

        The function must refuse rather than hand the portfolio cap a confident
        number drawn from noise.
        """
        a = make_series(walk([100.0, 110.0, 121.0]))
        b = make_series(walk([50.0, 55.0, 60.5]))
        corr, n = correlation(a, b)
        assert n == 2
        assert n < MIN_CORRELATION_SAMPLES
        assert corr == 0.0

    def test_uses_returns_not_price_levels(self) -> None:
        """Two series both trending up can have unrelated day-to-day moves.

        Correlating price *levels* here would report near +1.0 because both end
        far above where they started. On returns the moves are independent, and
        the portfolio cap depends on the latter.
        """
        import random

        rng = random.Random(11)
        a_closes = [100.0]
        b_closes = [100.0]
        for _ in range(60):
            # Both drift upward, but each step is drawn independently.
            a_closes.append(a_closes[-1] * (1.002 + rng.uniform(-0.01, 0.01)))
            b_closes.append(b_closes[-1] * (1.002 + rng.uniform(-0.01, 0.01)))
        a, b = make_series(walk(a_closes)), make_series(walk(b_closes))
        assert a_closes[-1] > a_closes[0] and b_closes[-1] > b_closes[0]
        corr, n = correlation(a, b)
        assert n >= MIN_CORRELATION_SAMPLES
        assert abs(corr) < 0.5  # independent steps, despite a shared uptrend

    def test_only_overlapping_timestamps_are_used(self) -> None:
        """Bitcoin trades weekends; the others do not. Only shared bars count."""
        a = make_series(walk([100.0 + i for i in range(40)]))
        b = make_series(
            walk([100.0 + i for i in range(10)]),
            start=datetime(2026, 12, 1, 0, 30, tzinfo=UTC),
        )
        _, n = correlation(a, b)
        # b starts 30 minutes in and runs 10 bars, so at most 10 can overlap.
        assert n <= 10

    def test_insufficient_overlap_returns_zero(self) -> None:
        a = make_series([(100, 100, 100, 100)] * 2)
        b = make_series([(100, 100, 100, 100)] * 2,
                        start=datetime(2027, 1, 1, tzinfo=UTC))
        corr, n = correlation(a, b)
        assert corr == 0.0
        assert n == 0

    def test_flat_series_does_not_raise(self) -> None:
        """Zero variance is flat data, not an error — must not crash the report."""
        flat = make_series(walk([100.0] * 40))
        moving = make_series(walk([100.0 + i * 0.5 for i in range(40)]))
        corr, n = correlation(flat, moving)
        assert n >= MIN_CORRELATION_SAMPLES
        assert corr == 0.0
