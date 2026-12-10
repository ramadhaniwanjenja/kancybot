"""Scalper v2 signal tests.

``TestSessionGate`` and ``TestCostFloor`` carry the weight — they are the two
things v2 adds that v1 lacked, and both are claims about *cost* rather than
about prediction, so they have to be exactly right.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta

import pytest

from goldai.core.indicators import Candlestick
from goldai.strategies.momentum_v1 import Predicate, Side
from goldai.strategies.scalper_v2 import (
    EntryModel,
    ScalperV2Params,
    V2Predicate,
    evaluate_series_v2,
    in_session,
)


def at_hour(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 1, 5, hour, minute, tzinfo=UTC)


def trending(
    n: int,
    start: float = 100.0,
    up: float = 0.6,
    down: float = 0.48,
    up_run: int = 2,
    body: float = 0.85,
    sign: int = 1,
) -> list[Candlestick]:
    """A REALISTIC trend: two bars up, one pullback, repeating.

    The pullbacks are the point. A monotonic rise pins Wilder RSI at exactly
    100, which is *above* the buy band's ceiling, so the strategy correctly
    declines every entry — a monotonic fixture tests the RSI ceiling, not
    signal firing. Same shape and measured defaults as
    ``test_momentum_v1.py``, which settle RSI at roughly 69-74.
    """
    bars: list[Candlestick] = []
    price = start
    for i in range(n):
        rising_bar = (i % (up_run + 1)) != up_run
        step = (up if rising_bar else -down) * sign
        o = price
        c = price + step
        span = abs(step) / body if body > 0 else abs(step)
        pad = (span - abs(step)) / 2.0
        bars.append(
            Candlestick(open=o, high=max(o, c) + pad, low=min(o, c) - pad, close=c)
        )
        price = c
    return bars


def vertical(n: int, start: float = 100.0, step: float = 0.5) -> list[Candlestick]:
    """A MONOTONIC rise, for testing that the RSI ceiling refuses the top."""
    bars: list[Candlestick] = []
    price = start
    for _ in range(n):
        o = price
        c = price + step
        bars.append(Candlestick(open=o, high=c + 0.05, low=o - 0.05, close=c))
        price = c
    return bars


def moments_from(
    count: int, start_hour: int = 14, step_minutes: int = 1
) -> list[datetime]:
    base = at_hour(start_hour)
    return [base + timedelta(minutes=step_minutes * i) for i in range(count)]


#: Params with the ATR-percentage band opened out, so a fixture can use whatever
#: step size reads clearly without tripping the volatility gate. Same device as
#: ``test_momentum_v1.py``'s ``WIDE``. The real band is tested on its own.
WIDE = ScalperV2Params(atr_min_pct=0.0, atr_max_pct=100.0)


def wide(**overrides: object) -> ScalperV2Params:
    """``WIDE`` with fields replaced, so the ATR band stays open."""
    return dataclasses.replace(WIDE, **overrides)  # type: ignore[arg-type]


class TestParams:
    def test_defaults_match_the_spec(self) -> None:
        p = ScalperV2Params()
        assert (p.session_start_utc, p.session_end_utc) == (13, 17)
        assert (p.rollover_start_utc, p.rollover_end_utc) == (20, 23)
        assert p.target_atr_multiple == 2.0
        assert p.cost_floor_multiple == 4.0
        assert p.stop_atr_multiple == 1.5
        assert p.entry_model is EntryModel.BREAKOUT

    def test_validate_accepts_the_defaults(self) -> None:
        assert ScalperV2Params().validate() == []

    @pytest.mark.parametrize(
        ("kwargs", "fragment"),
        [
            ({"ema_fast_period": 30}, "ema_fast_period"),
            ({"rsi_buy_min": 90.0}, "rsi buy band"),
            ({"rsi_sell_min": 90.0}, "rsi sell band"),
            ({"min_body_ratio": 2.0}, "min_body_ratio"),
            ({"atr_min_pct": 0.9}, "atr_min_pct"),
            ({"stop_atr_multiple": 0.0}, "stop_atr_multiple"),
            ({"target_atr_multiple": -1.0}, "target_atr_multiple"),
            ({"cost_floor_multiple": -0.5}, "cost_floor_multiple"),
            ({"session_start_utc": 25}, "session_start_utc"),
            ({"warmup_bars": 5}, "warmup_bars"),
        ],
    )
    def test_validate_catches_bad_values(
        self, kwargs: dict[str, float], fragment: str
    ) -> None:
        problems = ScalperV2Params(**kwargs).validate()  # type: ignore[arg-type]
        assert any(fragment in p for p in problems), problems

    def test_evaluate_refuses_invalid_params(self) -> None:
        with pytest.raises(ValueError, match="invalid ScalperV2Params"):
            evaluate_series_v2(
                trending(60), moments_from(60),
                ScalperV2Params(stop_atr_multiple=0.0),
            )

    def test_evaluate_refuses_misaligned_inputs(self) -> None:
        with pytest.raises(ValueError, match="must align"):
            evaluate_series_v2(trending(60), moments_from(59), WIDE)


class TestSessionGate:
    """Spec §2.1 — the cheapest improvement available, so it must be exact."""

    @pytest.mark.parametrize("hour", [13, 14, 15, 16])
    def test_inside_the_window(self, hour: int) -> None:
        assert in_session(at_hour(hour), ScalperV2Params())

    @pytest.mark.parametrize("hour", [0, 8, 12, 17, 18, 19])
    def test_outside_the_window(self, hour: int) -> None:
        assert not in_session(at_hour(hour), ScalperV2Params())

    def test_window_is_half_open(self) -> None:
        """13:00 trades, 17:00 does not. An off-by-one here is a silent hour."""
        params = ScalperV2Params()
        assert in_session(at_hour(13, 0), params)
        assert in_session(at_hour(16, 59), params)
        assert not in_session(at_hour(17, 0), params)

    @pytest.mark.parametrize("hour", [20, 21, 22])
    def test_rollover_is_excluded(self, hour: int) -> None:
        """Around rollover, true range collapses while spread does not."""
        params = ScalperV2Params(session_start_utc=0, session_end_utc=24)
        assert not in_session(at_hour(hour), params)
        assert in_session(at_hour(23), params)

    def test_rollover_wins_over_the_session_window(self) -> None:
        params = ScalperV2Params(session_start_utc=19, session_end_utc=23)
        assert in_session(at_hour(19), params)
        assert not in_session(at_hour(21), params)

    def test_a_wrapping_window_is_supported(self) -> None:
        params = ScalperV2Params(session_start_utc=23, session_end_utc=3)
        assert in_session(at_hour(23), params)
        assert in_session(at_hour(1), params)
        assert not in_session(at_hour(12), params)

    def test_equal_bounds_disable_the_filter(self) -> None:
        params = ScalperV2Params(session_start_utc=0, session_end_utc=0)
        assert params.session_enabled is False
        assert in_session(at_hour(3), params)

    def test_out_of_session_bars_are_rejected_before_anything_else(self) -> None:
        """Ordering matters for the report, not just for speed.

        A bar rejected for the clock must not also be counted as an RSI
        rejection, or the rejection histogram stops being readable.
        """
        series = evaluate_series_v2(
            trending(120), moments_from(120, start_hour=2), WIDE
        )
        assert series.fired == []
        assert series.rejection_counts.get(V2Predicate.OUTSIDE_SESSION.value, 0) > 0
        assert Predicate.RSI_BAND.value not in series.rejection_counts

    def test_the_filter_reduces_signals(self) -> None:
        bars = trending(600)
        moments = [at_hour(0) + timedelta(minutes=i) for i in range(600)]
        gated = evaluate_series_v2(bars, moments, WIDE)
        ungated = evaluate_series_v2(
            bars, moments,
            wide(session_start_utc=0, session_end_utc=0,
                 rollover_start_utc=0, rollover_end_utc=0),
        )
        assert len(gated.fired) < len(ungated.fired)


class TestCostFloor:
    """Spec §0 — the rule that makes "small profits repeatedly" survivable."""

    def test_a_target_below_the_cost_floor_is_refused(self) -> None:
        series = evaluate_series_v2(
            trending(200), moments_from(200), WIDE,
            spread_prices=[1_000.0] * 200,  # 2 x ATR cannot clear 4 x cost
        )
        assert series.fired == []
        assert series.rejection_counts.get(
            V2Predicate.TARGET_BELOW_COST_FLOOR.value, 0
        ) > 0

    def test_a_clearing_target_is_allowed(self) -> None:
        series = evaluate_series_v2(
            trending(200), moments_from(200), WIDE, spread_prices=[0.0] * 200
        )
        assert series.fired

    def test_zero_cost_disables_the_floor(self) -> None:
        """With no cost there is nothing to clear; the gate must not fire."""
        series = evaluate_series_v2(trending(200), moments_from(200), WIDE)
        assert (
            V2Predicate.TARGET_BELOW_COST_FLOOR.value
            not in series.rejection_counts
        )

    def test_the_floor_scales_with_the_multiple(self) -> None:
        bars, moments = trending(300), moments_from(300)
        spreads = [0.05] * 300

        def fired(multiple: float) -> int:
            return len(
                evaluate_series_v2(
                    bars, moments, wide(cost_floor_multiple=multiple),
                    spread_prices=spreads,
                ).fired
            )

        assert fired(0.0) >= fired(20.0) >= fired(10_000.0)
        assert fired(10_000.0) == 0

    def test_cost_estimate_is_recorded_on_the_signal(self) -> None:
        series = evaluate_series_v2(
            trending(200), moments_from(200), WIDE, spread_prices=[0.01] * 200
        )
        assert series.fired
        assert all(s.cost_estimate == pytest.approx(0.01) for s in series.fired)


class TestTargets:
    def test_reward_risk_matches_the_configured_multiples(self) -> None:
        series = evaluate_series_v2(trending(200), moments_from(200), WIDE)
        assert series.fired
        for signal in series.fired:
            assert signal.reward_risk == pytest.approx(2.0 / 1.5, rel=1e-9)

    def test_a_bigger_target_multiple_widens_reward_risk(self) -> None:
        series = evaluate_series_v2(
            trending(200), moments_from(200), wide(target_atr_multiple=4.0)
        )
        assert series.fired
        assert series.fired[0].reward_risk == pytest.approx(4.0 / 1.5, rel=1e-9)

    def test_buy_targets_sit_above_entry_and_stops_below(self) -> None:
        series = evaluate_series_v2(trending(200), moments_from(200), WIDE)
        assert series.fired
        for signal in series.fired:
            if signal.side is Side.BUY:
                assert signal.stop_loss < signal.entry_price < signal.take_profit
            else:
                assert signal.take_profit < signal.entry_price < signal.stop_loss

    def test_non_firing_signals_report_zero_reward_risk(self) -> None:
        series = evaluate_series_v2(
            trending(120), moments_from(120, start_hour=2), WIDE
        )
        assert all(s.reward_risk == 0.0 for s in series.signals if not s.fired)


class TestEntryModels:
    def test_breakout_fires_on_a_clean_trend(self) -> None:
        series = evaluate_series_v2(trending(200), moments_from(200), WIDE)
        assert series.fired
        assert all(s.side is Side.BUY for s in series.fired)

    def test_pullback_needs_a_retrace_to_the_average(self) -> None:
        """A trend whose dips stay clear of EMA21 offers nothing to enter on.

        The standard fixture's pullbacks are shallow — they do not come within
        0.1 % of EMA21 — so the default tolerance correctly declines every bar.
        """
        series = evaluate_series_v2(
            trending(300), moments_from(300),
            wide(entry_model=EntryModel.PULLBACK),
        )
        assert series.fired == []
        assert series.rejection_counts.get(V2Predicate.NO_PULLBACK.value, 0) > 0

    def test_a_looser_tolerance_admits_pullback_entries(self) -> None:
        """Proves the tolerance does what its name says, on the same bars."""
        bars, moments = trending(300), moments_from(300)
        tight = evaluate_series_v2(
            bars, moments,
            wide(entry_model=EntryModel.PULLBACK, pullback_tolerance=0.0001),
        )
        loose = evaluate_series_v2(
            bars, moments,
            wide(entry_model=EntryModel.PULLBACK, pullback_tolerance=0.02),
        )
        assert len(tight.fired) < len(loose.fired)

    def test_pullback_and_breakout_select_different_bars(self) -> None:
        """Otherwise the variant would be measuring nothing."""
        import random

        rng = random.Random(11)
        bars: list[Candlestick] = []
        price = 100.0
        for _ in range(600):
            price += rng.uniform(-0.08, 0.12)
            o = price
            c = price + rng.uniform(-0.05, 0.05)
            bars.append(
                Candlestick(open=o, high=max(o, c) + 0.02,
                            low=min(o, c) - 0.02, close=c)
            )
        moments = [at_hour(13) + timedelta(minutes=i) for i in range(600)]

        breakout = {s.index for s in evaluate_series_v2(bars, moments, WIDE).fired}
        pullback = {
            s.index
            for s in evaluate_series_v2(
                bars, moments, wide(entry_model=EntryModel.PULLBACK)
            ).fired
        }
        assert breakout != pullback

    def test_breakout_sr_behaves_like_breakout_at_signal_level(self) -> None:
        """S2's extra filter lives in the engine, not here."""
        bars, moments = trending(200), moments_from(200)
        plain = evaluate_series_v2(bars, moments, WIDE)
        with_sr = evaluate_series_v2(
            bars, moments, wide(entry_model=EntryModel.BREAKOUT_SR)
        )
        assert [s.index for s in plain.fired] == [s.index for s in with_sr.fired]


class TestDirection:
    def test_direction_comes_from_the_market_not_alternation(self) -> None:
        """Your clarification: never alternation, never "we were long last time"."""
        series = evaluate_series_v2(
            trending(200, start=300.0, sign=-1), moments_from(200), WIDE
        )
        assert series.fired
        assert all(s.side is Side.SELL for s in series.fired)

    def test_every_rejection_names_a_reason(self) -> None:
        """MO-5: no silent refusals."""
        series = evaluate_series_v2(
            trending(200), moments_from(200, start_hour=3), WIDE
        )
        assert all(s.rejected_by is not None for s in series.signals if not s.fired)


class TestVolatilityBand:
    def test_too_quiet_is_refused(self) -> None:
        """Too quiet and the spread dominates."""
        flat = [Candlestick(open=100.0, high=100.01, low=99.99, close=100.0)] * 200
        series = evaluate_series_v2(
            flat, moments_from(200),
            ScalperV2Params(atr_min_pct=1.0, atr_max_pct=100.0),
        )
        assert series.fired == []
        assert series.rejection_counts.get(Predicate.VOLATILITY.value, 0) > 0

    def test_too_wild_is_refused(self) -> None:
        """Too wild and the ATR-scaled stop buys sub-minimum size."""
        series = evaluate_series_v2(
            trending(200), moments_from(200),
            ScalperV2Params(atr_min_pct=0.0, atr_max_pct=0.01),
        )
        assert series.fired == []
        assert series.rejection_counts.get(Predicate.VOLATILITY.value, 0) > 0


class TestDegenerate:
    def test_empty_input(self) -> None:
        assert evaluate_series_v2([], [], WIDE).signals == []

    def test_shorter_than_warmup(self) -> None:
        series = evaluate_series_v2(trending(10), moments_from(10), WIDE)
        assert series.fired == []
        assert series.rejection_counts.get(Predicate.WARMUP.value, 0) == 10

    def test_flat_series_produces_no_signals(self) -> None:
        flat = [Candlestick(open=100.0, high=100.0, low=100.0, close=100.0)] * 200
        assert evaluate_series_v2(flat, moments_from(200), WIDE).fired == []

    def test_a_vertical_move_is_refused_by_the_rsi_ceiling(self) -> None:
        """Entering a long at RSI 100 buys the end of the move."""
        series = evaluate_series_v2(vertical(200), moments_from(200), WIDE)
        assert series.fired == []
        assert series.rejection_counts.get(Predicate.RSI_BAND.value, 0) > 0
