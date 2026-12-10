"""Momentum v1 strategy tests — FROZEN BASELINE.

v1 loses money (``docs/11-BACKTEST-REPORT.md``). These tests are kept so the
baseline stays reproducible: they guarantee v1 still behaves exactly as it did
when those numbers were produced, which is what makes the v1-vs-v2 comparison
meaningful.

Two of these matter far more than the rest:

* ``test_vectorised_matches_bar_by_bar_replay`` — the implementation computes
  indicators over the whole series for speed. If any indicator were not causal,
  that would be look-ahead bias hiding behind vectorisation (risk S-2). This
  test replays bar by bar and demands identical output.
* ``TestMirrorSymmetry`` — a mirrored price series must produce mirrored
  signals. Any asymmetry means one direction is quietly riskier.
"""

from __future__ import annotations

import pytest

from goldai.core.indicators import Candlestick
from goldai.strategies.momentum_v1 import (
    STRATEGY_NAME,
    MomentumParams,
    Predicate,
    Side,
    evaluate_series,
)


def bar(o: float, h: float, lo: float, c: float) -> Candlestick:
    return Candlestick(open=o, high=h, low=lo, close=c)


def flat_bars(n: int, price: float = 100.0) -> list[Candlestick]:
    """A dead-flat series: no volatility, no alignment, no signals."""
    return [bar(price, price, price, price) for _ in range(n)]


def vertical_bars(
    n: int, start: float = 100.0, step: float = 0.5, body: float = 0.9
) -> list[Candlestick]:
    """A MONOTONIC rise — every bar up, never a pullback.

    Deliberately unrealistic. A monotonic series pins Wilder RSI at exactly
    100.0, which is *above* the buy band's ceiling, so this fixture exists to
    prove the RSI upper bound refuses to buy the top of a vertical move. It is
    NOT a fixture for testing that signals fire.
    """
    bars: list[Candlestick] = []
    price = start
    for _ in range(n):
        o = price
        c = price + step
        span = step / body if body > 0 else step
        pad = (span - step) / 2.0
        bars.append(bar(o, c + pad, o - pad, c))
        price = c
    return bars


def trending_bars(
    n: int,
    start: float = 100.0,
    up: float = 0.6,
    down: float = 0.48,
    up_run: int = 2,
    body: float = 0.85,
    sign: int = 1,
) -> list[Candlestick]:
    """A REALISTIC trend: two bars up, one pullback, repeating.

    The pullbacks matter. Without them RSI saturates at 100 and the strategy
    correctly declines every entry, which makes the fixture useless for testing
    that signals fire.

    These defaults were chosen by measuring: they settle RSI at roughly 69-74,
    inside the 55-78 buy band, and produce signals on both sides under
    mirroring. ``sign=-1`` gives the equivalent downtrend.
    """
    bars: list[Candlestick] = []
    price = start
    for i in range(n):
        rising = (i % (up_run + 1)) != up_run
        step = (up if rising else -down) * sign
        o = price
        c = price + step
        span = abs(step) / body if body > 0 else abs(step)
        pad = (span - abs(step)) / 2.0
        bars.append(bar(o, max(o, c) + pad, min(o, c) - pad, c))
        price = c
    return bars


def mirror(bars: list[Candlestick], pivot: float = 200.0) -> list[Candlestick]:
    """Reflect a series about ``pivot``: highs become lows and up becomes down."""
    return [
        Candlestick(
            open=pivot - b.open,
            high=pivot - b.low,
            low=pivot - b.high,
            close=pivot - b.close,
        )
        for b in bars
    ]


WIDE = MomentumParams(atr_min_pct=0.0, atr_max_pct=100.0)
"""Volatility gate fully open, so other predicates can be tested in isolation.

``atr_min_pct`` is 0.0 rather than a small positive number so that a dead-flat
series reaches the alignment check instead of being caught by the volatility
floor first."""


class TestParameterValidation:
    def test_defaults_are_valid(self) -> None:
        assert MomentumParams().validate() == []

    @pytest.mark.parametrize(
        ("overrides", "fragment"),
        [
            ({"ema_fast_period": 21, "ema_slow_period": 9}, "shorter"),
            ({"rsi_buy_min": 80.0, "rsi_buy_max": 70.0}, "rsi_buy_min"),
            ({"rsi_sell_min": 50.0, "rsi_sell_max": 40.0}, "rsi_sell_min"),
            ({"min_body_ratio": 1.5}, "within"),
            ({"atr_min_pct": 1.0, "atr_max_pct": 0.5}, "atr_min_pct"),
            ({"stop_atr_multiple": 0.0}, "positive"),
            ({"warmup_bars": 5}, "longest indicator period"),
        ],
    )
    def test_invalid_parameters_detected(
        self, overrides: dict[str, object], fragment: str
    ) -> None:
        problems = MomentumParams(**overrides).validate()  # type: ignore[arg-type]
        assert problems
        assert any(fragment in p for p in problems)

    def test_invalid_parameters_raise_rather_than_trade(self) -> None:
        with pytest.raises(ValueError, match="invalid momentum parameters"):
            evaluate_series(trending_bars(200), MomentumParams(stop_atr_multiple=-1.0))

    def test_strategy_name_matches_the_risk_allow_list(self) -> None:
        """The gate is an allow-list; a renamed strategy stops being executable."""
        from goldai.core.risk import RiskConfig

        assert STRATEGY_NAME in RiskConfig().executable_strategies


class TestWarmup:
    def test_no_signals_before_warmup(self) -> None:
        """Wilder smoothing carries its seed forward, so early values are biased."""
        series = evaluate_series(trending_bars(40), MomentumParams())
        assert series.signals == []

    def test_short_series_returns_empty(self) -> None:
        assert evaluate_series(trending_bars(5), MomentumParams()).signals == []

    def test_evaluation_starts_exactly_at_warmup(self) -> None:
        params = MomentumParams(warmup_bars=50)
        series = evaluate_series(trending_bars(60), params)
        assert len(series.signals) == 10
        assert series.signals[0].index == 50


class TestNoSignalOnFlatMarkets:
    def test_flat_series_produces_nothing(self) -> None:
        series = evaluate_series(flat_bars(200), MomentumParams())
        assert series.fired == []

    def test_flat_series_is_rejected_on_volatility(self) -> None:
        """A dead-flat market has no ATR, so the volatility floor catches it.

        This is the realistic failure mode on thin M1 bars, and the reason the
        ATR band is bounded below as well as above.
        """
        series = evaluate_series(flat_bars(200), MomentumParams())
        assert series.rejection_counts.get(Predicate.VOLATILITY, 0) > 0

    def test_flat_series_with_open_volatility_gate_rejects_on_alignment(self) -> None:
        series = evaluate_series(flat_bars(200), WIDE)
        assert series.fired == []
        assert series.rejection_counts.get(Predicate.EMA_ALIGNMENT, 0) > 0


class TestBuySignals:
    def test_clean_uptrend_fires_buys(self) -> None:
        series = evaluate_series(trending_bars(300), WIDE)
        assert series.fired
        assert all(s.side is Side.BUY for s in series.fired)

    def test_buy_stop_is_below_entry(self) -> None:
        series = evaluate_series(trending_bars(300), WIDE)
        for s in series.fired:
            assert s.stop_loss < s.entry_price
            assert s.stop_distance > 0.0

    def test_buy_stop_is_atr_scaled(self) -> None:
        params = MomentumParams(atr_min_pct=0.0, atr_max_pct=100.0, stop_atr_multiple=2.0)
        series = evaluate_series(trending_bars(300), params)
        for s in series.fired:
            assert s.atr is not None
            assert s.stop_distance == pytest.approx(s.atr * 2.0)

    def test_indicator_readings_are_recorded(self) -> None:
        """Needed for the signals table so a trade traces to its inputs (SRS §6)."""
        series = evaluate_series(trending_bars(300), WIDE)
        s = series.fired[0]
        assert s.ema_fast is not None
        assert s.ema_slow is not None
        assert s.rsi is not None
        assert s.atr is not None
        assert s.body is not None
        assert s.prior_high is not None

    def test_explanation_is_human_readable(self) -> None:
        series = evaluate_series(trending_bars(300), WIDE)
        text = series.fired[0].explanation()
        assert "BUY" in text and "RSI" in text


class TestSellSignals:
    def test_clean_downtrend_fires_sells(self) -> None:
        series = evaluate_series(trending_bars(300, sign=-1), WIDE)
        assert series.fired
        assert all(s.side is Side.SELL for s in series.fired)

    def test_sell_stop_is_above_entry(self) -> None:
        series = evaluate_series(trending_bars(300, sign=-1), WIDE)
        for s in series.fired:
            assert s.stop_loss > s.entry_price
            assert s.stop_distance > 0.0


class TestMirrorSymmetry:
    """A mirrored series must produce mirrored signals.

    Asymmetry would mean one direction is quietly riskier than the other, which
    no amount of backtesting would surface as a *bug* — it would just look like
    an edge in one direction.
    """

    def test_up_and_mirrored_down_produce_equal_counts(self) -> None:
        up = evaluate_series(trending_bars(300), WIDE)
        down = evaluate_series(mirror(trending_bars(300)), WIDE)
        assert len(up.fired) == len(down.fired)

    def test_mirrored_sides_are_opposite(self) -> None:
        up = evaluate_series(trending_bars(300), WIDE)
        down = evaluate_series(mirror(trending_bars(300)), WIDE)
        assert all(s.side is Side.BUY for s in up.fired)
        assert all(s.side is Side.SELL for s in down.fired)

    def test_mirrored_stop_distances_match(self) -> None:
        up = evaluate_series(trending_bars(300), WIDE)
        down = evaluate_series(mirror(trending_bars(300)), WIDE)
        for a, b in zip(up.fired, down.fired, strict=True):
            assert a.stop_distance == pytest.approx(b.stop_distance)

    def test_symmetric_rsi_bands_give_symmetric_rejections(self) -> None:
        """With deliberately mirrored RSI bands, rejection counts must match."""
        params = MomentumParams(
            atr_min_pct=0.0001,
            atr_max_pct=100.0,
            rsi_buy_min=55.0,
            rsi_buy_max=78.0,
            rsi_sell_min=22.0,
            rsi_sell_max=45.0,
        )
        up = evaluate_series(trending_bars(300), params)
        down = evaluate_series(mirror(trending_bars(300)), params)
        assert up.rejection_counts.get(Predicate.RSI_BAND, 0) == down.rejection_counts.get(
            Predicate.RSI_BAND, 0
        )


class TestPredicateIsolation:
    """Each predicate must be able to reject on its own."""

    def test_body_ratio_floor_rejects_indecisive_bars(self) -> None:
        """A bar whose body is small relative to its range is not momentum.

        The fixture keeps its body at 0.85 so the breakout still passes — a
        wider-wicked fixture pushes the Donchian high up and gets rejected on
        BREAKOUT first, which would test the wrong predicate. The floor is set
        just above 0.85 so CANDLE_BODY is the binding constraint.
        """
        params = MomentumParams(atr_min_pct=0.0, atr_max_pct=100.0, min_body_ratio=0.95)
        series = evaluate_series(trending_bars(300, body=0.85), params)
        assert series.fired == []
        assert series.rejection_counts.get(Predicate.CANDLE_BODY, 0) > 0

    def test_body_ratio_floor_admits_decisive_bars(self) -> None:
        """The same fixture passes when the floor sits below its body ratio."""
        params = MomentumParams(atr_min_pct=0.0, atr_max_pct=100.0, min_body_ratio=0.50)
        assert evaluate_series(trending_bars(300, body=0.85), params).fired

    def test_rsi_band_rejects_an_exhausted_market(self) -> None:
        """A monotonic rise pins RSI at 100, above the band's ceiling.

        This is the point of the upper bound: it refuses to buy the top of a
        vertical move, where the ATR-scaled stop is also furthest away.
        """
        params = MomentumParams(
            atr_min_pct=0.0, atr_max_pct=100.0, rsi_buy_min=55.0, rsi_buy_max=78.0
        )
        series = evaluate_series(vertical_bars(200), params)
        assert series.fired == []
        assert series.rejection_counts.get(Predicate.RSI_BAND, 0) > 0

    def test_volatility_ceiling_rejects_wild_markets(self) -> None:
        params = MomentumParams(atr_min_pct=0.0, atr_max_pct=0.001)
        series = evaluate_series(trending_bars(300), params)
        assert series.fired == []
        assert series.rejection_counts.get(Predicate.VOLATILITY, 0) > 0

    def test_breakout_requires_exceeding_the_prior_range(self) -> None:
        """A very long Donchian window makes a breakout nearly impossible."""
        params = MomentumParams(
            atr_min_pct=0.0, atr_max_pct=100.0, donchian_period=150, warmup_bars=180
        )
        oscillating: list[Candlestick] = []
        price = 100.0
        for i in range(400):
            step = 0.5 if i % 2 == 0 else -0.5
            o = price
            c = price + step
            oscillating.append(bar(o, max(o, c) + 0.05, min(o, c) - 0.05, c))
            price = c
        series = evaluate_series(oscillating, params)
        assert series.rejection_counts.get(Predicate.BREAKOUT, 0) > 0

    def test_first_failing_predicate_is_reported(self) -> None:
        """Rejections must be stable and comparable, so order is spec order."""
        series = evaluate_series(flat_bars(200), MomentumParams())
        reasons = {s.rejected_by for s in series.signals}
        assert reasons == {Predicate.VOLATILITY}

    def test_every_predicate_has_a_spec_reference(self) -> None:
        for predicate in Predicate:
            assert predicate.spec_reference


class TestCausality:
    """The property that makes the backtest mean anything (risk S-2)."""

    def test_vectorised_matches_bar_by_bar_replay(self) -> None:
        """Indicators are computed over the whole series for speed.

        That is only safe because every indicator is causal. This test replays
        the series one bar at a time — the way live trading sees it — and demands
        byte-identical decisions. If vectorisation ever introduced leakage, this
        fails.
        """
        bars = trending_bars(160)
        params = MomentumParams(atr_min_pct=0.0, atr_max_pct=100.0, warmup_bars=50)

        whole = evaluate_series(bars, params)

        replayed: list[tuple[int, Side, float]] = []
        for end in range(params.warmup_bars + 1, len(bars) + 1):
            partial = evaluate_series(bars[:end], params)
            if partial.signals:
                last = partial.signals[-1]
                replayed.append((last.index, last.side, round(last.stop_distance, 10)))

        from_whole = [
            (s.index, s.side, round(s.stop_distance, 10)) for s in whole.signals
        ]
        assert from_whole == replayed

    def test_appending_a_bar_never_changes_earlier_signals(self) -> None:
        bars = trending_bars(200)
        params = MomentumParams(atr_min_pct=0.0, atr_max_pct=100.0)
        before = evaluate_series(bars, params)
        after = evaluate_series([*bars, bar(500, 600, 400, 550)], params)
        for a, b in zip(before.signals, after.signals[: len(before.signals)], strict=True):
            assert a.index == b.index
            assert a.side == b.side
            assert a.stop_distance == pytest.approx(b.stop_distance)


class TestSeriesReporting:
    def test_signal_rate_is_a_fraction(self) -> None:
        series = evaluate_series(trending_bars(300), WIDE)
        assert 0.0 <= series.signal_rate <= 1.0

    def test_signal_rate_is_zero_with_no_signals(self) -> None:
        assert evaluate_series(flat_bars(200), MomentumParams()).signal_rate == 0.0

    def test_rejection_counts_sum_to_non_firing_bars(self) -> None:
        series = evaluate_series(trending_bars(400), MomentumParams())
        non_firing = len(series.signals) - len(series.fired)
        assert sum(series.rejection_counts.values()) == non_firing

    def test_rejection_summary_is_readable(self) -> None:
        series = evaluate_series(flat_bars(200), MomentumParams())
        assert "volatility" in series.rejection_summary()

    def test_empty_series_summary_does_not_crash(self) -> None:
        series = evaluate_series(trending_bars(5), MomentumParams())
        assert "no rejections" in series.rejection_summary()
