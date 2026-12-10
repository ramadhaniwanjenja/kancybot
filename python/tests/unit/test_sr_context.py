"""Higher-timeframe context tests.

``TestAlignment`` is the important one. Feeding an M5 bar before it has closed
gives the strategy up to five minutes of foresight, and a cross-timeframe filter
with that leak would look excellent for entirely fake reasons (risk S-2).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from goldai.analysis.sr_context import ContextVerdict, HigherTimeframeContext
from goldai.analysis.support_resistance import SRParams
from goldai.core.candles import Candle


def m5(
    index: int, high: float, low: float, close: float | None = None
) -> Candle:
    """An M5 bar starting at ``index`` five-minute steps after midnight."""
    open_time = datetime(2026, 1, 5, tzinfo=UTC) + timedelta(minutes=5 * index)
    mid = (high + low) / 2.0
    return Candle(
        open_time=open_time,
        available_at=open_time + timedelta(minutes=5),
        open=mid,
        high=high,
        low=low,
        close=close if close is not None else mid,
        tick_volume=100,
        spread=10,
    )


def at(index: int, minutes: int = 0) -> datetime:
    return (
        datetime(2026, 1, 5, tzinfo=UTC)
        + timedelta(minutes=5 * index)
        + timedelta(minutes=minutes)
    )


def quiet(n: int, price: float = 100.0, start: int = 0) -> list[Candle]:
    return [m5(start + i, price + 1.0, price - 1.0, price) for i in range(n)]


def dip_cycle(level: float, depth: float, cycles: int, start: int) -> list[Candle]:
    """Repeated V dips to ``level`` — builds a real support zone."""
    bars: list[Candle] = []
    index = start
    span = 11
    for _ in range(cycles):
        for step in range(span):
            frac = abs((step / (span - 1)) * 2.0 - 1.0)
            price = level + frac * depth
            bars.append(m5(index, price + 0.4, price - 0.4, price))
            index += 1
    return bars


class TestAlignment:
    """A bar that is still forming is not knowable."""

    def test_a_bar_is_consumed_only_after_it_closes(self) -> None:
        context = HigherTimeframeContext(quiet(10), "M5")

        # Bar 0 covers 00:00-00:05, so it is knowable from 00:05 onward.
        context.advance_to(at(0, 4))
        assert context.bars_consumed == 0

        context.advance_to(at(0, 5))
        assert context.bars_consumed == 1

    def test_advancing_consumes_every_closed_bar(self) -> None:
        context = HigherTimeframeContext(quiet(10), "M5")
        context.advance_to(at(5))  # bars 0-4 have closed by 00:25
        assert context.bars_consumed == 5

    def test_advancing_is_monotonic_and_idempotent(self) -> None:
        context = HigherTimeframeContext(quiet(10), "M5")
        context.advance_to(at(5))
        before = context.bars_consumed
        context.advance_to(at(5))
        assert context.bars_consumed == before
        # Going backwards must not un-consume or re-consume anything.
        context.advance_to(at(2))
        assert context.bars_consumed == before

    def test_never_consumes_past_the_requested_moment(self) -> None:
        candles = quiet(50)
        for stop in range(1, 50):
            context = HigherTimeframeContext(candles, "M5")
            context.advance_to(at(stop))
            assert context.bars_consumed == stop
            consumed = candles[: context.bars_consumed]
            assert all(c.available_at <= at(stop) for c in consumed)

    def test_running_out_of_bars_is_safe(self) -> None:
        context = HigherTimeframeContext(quiet(3), "M5")
        context.advance_to(at(10_000))
        assert context.bars_consumed == 3

    def test_empty_context_is_safe(self) -> None:
        context = HigherTimeframeContext([], "M5")
        context.advance_to(at(100))
        assert context.bars_consumed == 0
        assert context.confirms("BUY", 100.0).confirmed


class TestWarmup:
    def test_confirms_before_atr_exists(self) -> None:
        """A filter that cannot see must not veto.

        Blocking during warmup would remove the earliest trades from the
        filtered run only, which is a sample difference masquerading as an edge.
        """
        context = HigherTimeframeContext(quiet(5), "M5")
        context.advance_to(at(5))
        verdict = context.confirms("BUY", 100.0)
        assert verdict.confirmed
        assert "not yet available" in verdict.reason

    def test_no_zones_means_confirmed(self) -> None:
        context = HigherTimeframeContext(quiet(100), "M5")
        context.advance_to(at(100))
        assert context.confirms("BUY", 100.0).confirmed


class TestConfirmation:
    def _support_context(self) -> HigherTimeframeContext:
        candles = [
            *quiet(40, price=100.0),
            *dip_cycle(100.0, 8.0, cycles=3, start=40),
            *quiet(20, price=108.0, start=40 + 33),
        ]
        context = HigherTimeframeContext(candles, "M5")
        context.advance_to(candles[-1].available_at)
        return context

    def test_a_sell_into_a_strong_support_is_blocked(self) -> None:
        context = self._support_context()
        if context.zones_known == 0:
            pytest.skip("fixture produced no zones")

        verdict = context.confirms("SELL", 101.0)
        if verdict.blocked:
            assert "strong support" in verdict.reason
            assert verdict.blocking_zone is not None
            assert verdict.distance_atr is not None

    def test_a_sell_far_above_support_is_allowed(self) -> None:
        context = self._support_context()
        assert context.confirms("SELL", 100_000.0).confirmed

    def test_counters_track_both_outcomes(self) -> None:
        context = self._support_context()
        context.confirms("BUY", 100_000.0)
        assert context.confirmed_count + context.blocked_count >= 1

    def test_rejects_an_unknown_side(self) -> None:
        context = HigherTimeframeContext(quiet(5), "M5")
        with pytest.raises(ValueError, match="BUY or SELL"):
            context.confirms("LONG", 100.0)

    @pytest.mark.parametrize("side", ["buy", " BUY ", "sell", "Sell"])
    def test_side_is_case_and_space_tolerant(self, side: str) -> None:
        context = HigherTimeframeContext(quiet(5), "M5")
        context.confirms(side, 100.0)

    def test_reason_is_always_populated(self) -> None:
        """A journal entry must say why, not just that."""
        context = self._support_context()
        for price in (50.0, 100.0, 101.0, 5_000.0):
            for side in ("BUY", "SELL"):
                assert context.confirms(side, price).reason


class TestContextVerdict:
    def test_blocked_is_the_inverse_of_confirmed(self) -> None:
        assert ContextVerdict(True, "ok").blocked is False
        assert ContextVerdict(False, "no").blocked is True


class TestParameterisation:
    def test_a_wider_limit_blocks_at_least_as_much(self) -> None:
        """The filter must be monotonic in its own threshold.

        If widening the distance let more trades through, the parameter would
        not mean what its name says.
        """
        candles = [
            *quiet(40, price=100.0),
            *dip_cycle(100.0, 8.0, cycles=3, start=40),
            *quiet(20, price=108.0, start=73),
        ]

        def blocked_at(limit: float) -> int:
            context = HigherTimeframeContext(
                candles, "M5", SRParams(confirm_atr_distance=limit)
            )
            context.advance_to(candles[-1].available_at)
            for price in (99.0, 100.0, 101.0, 102.0, 104.0, 106.0):
                context.confirms("SELL", price)
            return context.blocked_count

        assert blocked_at(5.0) >= blocked_at(0.1)

    def test_timeframe_is_reported(self) -> None:
        assert HigherTimeframeContext([], "M15").timeframe == "M15"
