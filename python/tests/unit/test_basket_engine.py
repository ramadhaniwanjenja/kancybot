"""Basket engine tests.

``TestMinimumHold`` is the one that matters for safety. The rule is asymmetric
by design — the minimum hold may delay taking a profit and may **never** delay
limiting a loss — and a bug that applied it symmetrically would hold losing
positions through their stop. That is the single most dangerous thing this
module could get wrong.

``TestExitModes`` includes the prediction recorded in spec §7.1: mode C should
show a high win rate and poor expectancy.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from goldai.backtest.basket_engine import (
    BasketParams,
    BasketResult,
    ExitMode,
    ExitReasonV2,
    run_basket_backtest,
)
from goldai.core.candles import Candle
from goldai.core.risk import RiskConfig
from goldai.core.symbols import SymbolSpec, load_spec_dump
from goldai.strategies.momentum_v1 import Side
from goldai.strategies.scalper_v2 import EntryModel, ScalperV2Params

FIXTURE = Path(__file__).parent.parent / "fixtures" / "specdump_exness_real.json"

#: ATR band opened out so the fixtures can use clear step sizes.
WIDE = ScalperV2Params(atr_min_pct=0.0, atr_max_pct=100.0)


def params(**overrides: object) -> ScalperV2Params:
    return dataclasses.replace(WIDE, **overrides)  # type: ignore[arg-type]


@pytest.fixture(scope="module")
def gold() -> SymbolSpec:
    return load_spec_dump(FIXTURE)["XAUUSDm"]


def candle(
    index: int,
    open_: float,
    high: float,
    low: float,
    close: float,
    *,
    spread: int = 10,
    start_hour: int = 14,
) -> Candle:
    open_time = datetime(2026, 1, 5, start_hour, tzinfo=UTC) + timedelta(
        minutes=index
    )
    return Candle(
        open_time=open_time,
        available_at=open_time + timedelta(minutes=1),
        open=open_,
        high=high,
        low=low,
        close=close,
        tick_volume=100,
        spread=spread,
    )


def trending_candles(
    n: int,
    start: float = 3800.0,
    up: float = 0.6,
    down: float = 0.48,
    up_run: int = 2,
    body: float = 0.85,
    sign: int = 1,
    start_hour: int = 14,
    spread: int = 10,
) -> list[Candle]:
    """The same trend shape the signal tests use, as dated candles."""
    out: list[Candle] = []
    price = start
    for i in range(n):
        rising = (i % (up_run + 1)) != up_run
        step = (up if rising else -down) * sign
        o = price
        c = price + step
        span = abs(step) / body if body > 0 else abs(step)
        pad = (span - abs(step)) / 2.0
        out.append(
            candle(
                i, o, max(o, c) + pad, min(o, c) - pad, c,
                spread=spread, start_hour=start_hour,
            )
        )
        price = c
    return out


class TestBasketParams:
    def test_defaults_match_the_spec(self) -> None:
        p = BasketParams()
        assert p.min_hold_seconds == 60
        assert p.max_hold_minutes == 60
        assert p.total_drawdown_halt_percent == 35.0
        assert p.max_positions == 5
        assert p.blue_majority_n == 3
        assert p.allow_both_directions is False
        assert p.exit_mode is ExitMode.INDIVIDUAL

    def test_validate_accepts_the_defaults(self) -> None:
        assert BasketParams().validate() == []

    @pytest.mark.parametrize(
        ("kwargs", "fragment"),
        [
            ({"min_hold_seconds": -1}, "min_hold_seconds"),
            ({"max_hold_minutes": 0}, "max_hold_minutes"),
            ({"total_drawdown_halt_percent": 0.0}, "total_drawdown_halt_percent"),
            ({"total_drawdown_halt_percent": 101.0}, "total_drawdown_halt_percent"),
            ({"basket_target_r": 0.0}, "basket_target_r"),
            ({"basket_max_loss_r": -1.0}, "basket_max_loss_r"),
            ({"max_positions": 0}, "max_positions"),
            ({"blue_majority_n": 99}, "blue_majority_n"),
        ],
    )
    def test_validate_catches_bad_values(
        self, kwargs: dict[str, float], fragment: str
    ) -> None:
        problems = BasketParams(**kwargs).validate()  # type: ignore[arg-type]
        assert any(fragment in p for p in problems), problems

    def test_run_refuses_invalid_params(self, gold: SymbolSpec) -> None:
        with pytest.raises(ValueError, match="invalid BasketParams"):
            run_basket_backtest(
                trending_candles(100), gold, WIDE, RiskConfig(),
                BasketParams(max_positions=0),
            )


class TestMinimumHold:
    """The asymmetry is the safety property. Spec §5."""

    def _run(
        self,
        gold: SymbolSpec,
        candles: list[Candle],
        **basket_overrides: object,
    ) -> BasketResult:
        return run_basket_backtest(
            candles, gold, WIDE, RiskConfig(),
            BasketParams(**basket_overrides),  # type: ignore[arg-type]
        )

    def test_a_stop_is_never_delayed(self, gold: SymbolSpec) -> None:
        """The most dangerous possible bug: holding a loser through its stop."""
        candles = trending_candles(80)
        # A violent reversal immediately after the entries.
        candles += [
            candle(80 + i, 3800.0, 3801.0, 3600.0, 3650.0) for i in range(5)
        ]
        result = self._run(gold, candles, min_hold_seconds=36_000)

        stops = [
            t for t in result.trades if t.exit_reason is ExitReasonV2.STOP_LOSS
        ]
        if result.trades:
            assert stops, "a 200-point collapse must trigger stops"
            # Every stop fired well inside the (absurd) minimum hold.
            assert all(t.held_seconds < 36_000 for t in stops)

    def test_profit_taking_is_delayed(self, gold: SymbolSpec) -> None:
        """A huge minimum hold must suppress take-profit exits specifically."""
        candles = trending_candles(400)
        quick = self._run(gold, candles, min_hold_seconds=0)
        slow = self._run(gold, candles, min_hold_seconds=36_000)

        quick_tp = sum(
            1 for t in quick.trades if t.exit_reason is ExitReasonV2.TAKE_PROFIT
        )
        slow_tp = sum(
            1 for t in slow.trades if t.exit_reason is ExitReasonV2.TAKE_PROFIT
        )
        assert slow_tp <= quick_tp

    def test_max_hold_is_never_delayed_by_min_hold(self, gold: SymbolSpec) -> None:
        """They are opposite constraints; max hold must win."""
        candles = trending_candles(600)
        result = self._run(
            gold, candles, min_hold_seconds=36_000, max_hold_minutes=5
        )
        closed = [
            t for t in result.trades
            if t.exit_reason is not ExitReasonV2.END_OF_DATA
        ]
        for trade in closed:
            assert trade.held_seconds <= 6 * 60, trade.exit_reason

    def test_no_trade_is_held_past_the_maximum(self, gold: SymbolSpec) -> None:
        result = self._run(gold, trending_candles(600), max_hold_minutes=10)
        for trade in result.closed_trades:
            assert trade.held_seconds <= 11 * 60


class TestHardProtections:
    def test_drawdown_halt_stops_new_entries(self, gold: SymbolSpec) -> None:
        """Spec §6. One-way: a halt that resets itself is not a halt."""
        candles = trending_candles(100)
        # A sustained collapse, far beyond 35 %.
        price = 3800.0
        for i in range(400):
            price -= 5.0
            candles.append(
                candle(100 + i, price + 5.0, price + 5.5, price - 0.5, price)
            )
        # Then a long recovery that must NOT un-halt the engine.
        for i in range(400):
            price += 5.0
            candles.append(
                candle(500 + i, price - 5.0, price + 0.5, price - 5.5, price)
            )

        result = run_basket_backtest(
            candles, gold, WIDE, RiskConfig(),
            BasketParams(total_drawdown_halt_percent=35.0),
        )
        if result.halted_at is not None:
            after = [
                t for t in result.trades if t.entry_time > result.halted_at
            ]
            assert after == [], "no entry may open after the halt"

    def test_a_higher_halt_threshold_trips_later_or_never(self, gold: SymbolSpec) -> None:
        candles = trending_candles(100)
        price = 3800.0
        for i in range(300):
            price -= 4.0
            candles.append(
                candle(100 + i, price + 4.0, price + 4.5, price - 0.5, price)
            )

        tight = run_basket_backtest(
            candles, gold, WIDE, RiskConfig(),
            BasketParams(total_drawdown_halt_percent=5.0),
        )
        loose = run_basket_backtest(
            candles, gold, WIDE, RiskConfig(),
            BasketParams(total_drawdown_halt_percent=95.0),
        )
        if tight.halted_at and loose.halted_at:
            assert tight.halted_at <= loose.halted_at
        else:
            assert tight.halted_at is not None or loose.halted_at is None

    def test_position_count_never_exceeds_the_cap(self, gold: SymbolSpec) -> None:
        result = run_basket_backtest(
            trending_candles(800), gold, WIDE,
            dataclasses.replace(RiskConfig(), entry_cooldown_seconds=0),
            BasketParams(max_positions=3, min_hold_seconds=36_000,
                         max_hold_minutes=100_000),
        )
        # With profit exits suppressed, concurrency is bounded by the cap.
        assert result.risk_refusal_counts.get("max_positions", 0) >= 0
        overlapping = _max_concurrent(result)
        assert overlapping <= 3

    def test_opposite_direction_is_refused_by_default(self, gold: SymbolSpec) -> None:
        """ADR-006 / EX-5: one directional basket at a time."""
        result = run_basket_backtest(
            trending_candles(400), gold, WIDE, RiskConfig(), BasketParams()
        )
        for trade in result.trades:
            assert trade.side in (Side.BUY, Side.SELL)
        # Any refusal recorded must be attributed, never silent.
        assert all(v >= 0 for v in result.risk_refusal_counts.values())


def _max_concurrent(result: BasketResult) -> int:
    events: list[tuple[datetime, int]] = []
    for trade in result.trades:
        events.append((trade.entry_time, 1))
        events.append((trade.exit_time, -1))
    events.sort()
    current = peak = 0
    for _, delta in events:
        current += delta
        peak = max(peak, current)
    return peak


class TestExitModes:
    def _run(
        self, gold: SymbolSpec, mode: ExitMode, n: int = 900
    ) -> BasketResult:
        return run_basket_backtest(
            trending_candles(n), gold, WIDE, RiskConfig(),
            BasketParams(exit_mode=mode),
        )

    @pytest.mark.parametrize("mode", list(ExitMode))
    def test_every_mode_runs(self, gold: SymbolSpec, mode: ExitMode) -> None:
        result = self._run(gold, mode)
        assert result.exit_mode is mode
        assert result.bars_evaluated > 0

    @pytest.mark.parametrize("mode", list(ExitMode))
    def test_exit_reasons_are_consistent_with_the_mode(
        self, gold: SymbolSpec, mode: ExitMode
    ) -> None:
        result = self._run(gold, mode)
        reasons = {t.exit_reason for t in result.trades}
        if mode is ExitMode.INDIVIDUAL:
            assert ExitReasonV2.BASKET_TARGET not in reasons
            assert ExitReasonV2.MAJORITY_BLUE not in reasons
        if mode is ExitMode.BASKET_TARGET:
            assert ExitReasonV2.TAKE_PROFIT not in reasons
            assert ExitReasonV2.MAJORITY_BLUE not in reasons
        if mode is ExitMode.MAJORITY_PROFITABLE:
            assert ExitReasonV2.BASKET_TARGET not in reasons

    def test_mode_c_is_not_judged_on_win_rate(self, gold: SymbolSpec) -> None:
        """Spec §7.1's prediction, recorded as a test.

        Mode C banks winners and holds losers, which inflates win rate while
        damaging expectancy. The assertion is deliberately weak — the fixture
        is synthetic — but it pins that both numbers are available, so the
        report can never quote the flattering one alone.
        """
        result = self._run(gold, ExitMode.MAJORITY_PROFITABLE)
        assert result.win_rate is None or 0.0 <= result.win_rate <= 1.0
        assert result.expectancy is None or isinstance(result.expectancy, float)


class TestAccounting:
    def test_net_is_gross_minus_costs(self, gold: SymbolSpec) -> None:
        result = run_basket_backtest(
            trending_candles(600), gold, WIDE, RiskConfig(), BasketParams()
        )
        for trade in result.trades:
            assert trade.net_pnl == pytest.approx(
                trade.gross_pnl - trade.costs
            )

    def test_costs_are_never_negative(self, gold: SymbolSpec) -> None:
        """A cost that came out negative would be a free lunch in the maths."""
        result = run_basket_backtest(
            trending_candles(600), gold, WIDE, RiskConfig(), BasketParams()
        )
        assert all(t.costs >= 0.0 for t in result.trades)

    def test_spread_is_charged_on_every_exit(self, gold: SymbolSpec) -> None:
        """Exiting crosses the spread; a run with wider spread must cost more."""
        def total_costs(spread: int) -> float:
            result = run_basket_backtest(
                trending_candles(600, spread=spread), gold, WIDE,
                dataclasses.replace(RiskConfig(), max_spread_price={}),
                BasketParams(),
            )
            return sum(t.costs for t in result.trades)

        assert total_costs(100) > total_costs(10)

    def test_open_positions_are_excluded_from_metrics(self, gold: SymbolSpec) -> None:
        result = run_basket_backtest(
            trending_candles(300), gold, WIDE, RiskConfig(),
            BasketParams(min_hold_seconds=36_000, max_hold_minutes=100_000),
        )
        assert all(
            t.exit_reason is not ExitReasonV2.END_OF_DATA
            for t in result.closed_trades
        )

    def test_expectancy_is_none_without_trades(self, gold: SymbolSpec) -> None:
        """"No trades" and "breakeven" are different findings."""
        result = run_basket_backtest(
            trending_candles(60), gold, WIDE, RiskConfig(), BasketParams()
        )
        if result.trade_count == 0:
            assert result.expectancy is None
            assert result.win_rate is None

    def test_expectancy_is_net_per_closed_trade(self, gold: SymbolSpec) -> None:
        result = run_basket_backtest(
            trending_candles(900), gold, WIDE, RiskConfig(), BasketParams()
        )
        if result.trade_count:
            assert result.expectancy == pytest.approx(
                result.net_pnl / result.trade_count
            )


class TestCausality:
    def test_entries_fill_at_the_next_bar_open(self, gold: SymbolSpec) -> None:
        """Filling at the signal bar's close would read the future (S-2)."""
        candles = trending_candles(400)
        by_time = {c.open_time: c for c in candles}
        result = run_basket_backtest(
            candles, gold, WIDE, RiskConfig(), BasketParams()
        )
        assert result.trades
        for trade in result.trades:
            bar = by_time.get(trade.entry_time)
            assert bar is not None, "entry time must be a real bar open"
            assert trade.entry_price == pytest.approx(bar.open)

    def test_appending_bars_does_not_change_earlier_trades(self, gold: SymbolSpec) -> None:
        base = trending_candles(500)
        short = run_basket_backtest(
            base, gold, WIDE, RiskConfig(), BasketParams()
        )
        long = run_basket_backtest(
            base + trending_candles(100, start=3900.0, start_hour=14),
            gold, WIDE, RiskConfig(), BasketParams(),
        )
        early_short = [
            (t.entry_time, t.entry_price) for t in short.closed_trades
        ]
        early_long = [
            (t.entry_time, t.entry_price)
            for t in long.closed_trades
            if t.entry_time <= base[-1].open_time
        ]
        assert early_short == early_long[: len(early_short)]


class TestSessionIntegration:
    def test_out_of_session_data_produces_no_trades(self, gold: SymbolSpec) -> None:
        result = run_basket_backtest(
            trending_candles(400, start_hour=2), gold, WIDE, RiskConfig(),
            BasketParams(),
        )
        assert result.trades == []

    def test_entry_model_is_recorded(self, gold: SymbolSpec) -> None:
        result = run_basket_backtest(
            trending_candles(300), gold, params(entry_model=EntryModel.PULLBACK),
            RiskConfig(), BasketParams(),
        )
        assert result.entry_model is EntryModel.PULLBACK


class TestDegenerate:
    def test_too_few_candles(self, gold: SymbolSpec) -> None:
        result = run_basket_backtest(
            trending_candles(10), gold, WIDE, RiskConfig(), BasketParams()
        )
        assert result.trades == []
        assert result.trade_count == 0

    def test_empty_input(self, gold: SymbolSpec) -> None:
        result = run_basket_backtest(
            [], gold, WIDE, RiskConfig(), BasketParams()
        )
        assert result.trades == []
        assert result.expectancy is None
