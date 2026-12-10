"""Backtest engine tests.

The engine's job is to be *pessimistic and honest*. Any bug here makes results
look better than reality, which is the one failure mode that does real damage —
an optimistic backtest gets traded.

So these tests pin the unfavourable assumptions specifically:

* entries fill at the NEXT bar's open, never the signal bar's close
* when a bar contains both stop and target, the STOP is assumed first
* costs are charged and itemised
* positions open at the end of data are excluded, not scored
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from itertools import pairwise

import pytest

from goldai.backtest.engine import (
    ExitReason,
    _nights_between,
    _notional_equivalent_volume_cap,
    run_backtest,
    split_in_out_of_sample,
)
from goldai.core.candles import Candle
from goldai.core.risk import RiskConfig
from goldai.core.symbols import AssetClass, SymbolSpec
from goldai.strategies.momentum_v1 import MomentumParams, Side

START = datetime(2026, 6, 1, 0, 0, tzinfo=UTC)


def gold_spec() -> SymbolSpec:
    """The real measured XAUUSDm specification."""
    return SymbolSpec(
        symbol="XAUUSDm",
        asset_class=AssetClass.METAL,
        digits=3,
        point=0.001,
        tick_size=0.001,
        tick_value_loss=0.1,
        contract_size=100.0,
        volume_min=0.01,
        volume_max=200.0,
        volume_step=0.01,
        stops_level=0,
        freeze_level=0,
        trade_mode="FULL",
        calc_mode="FOREX",
        filling_modes=("FOK", "IOC"),
        swap_long=-627.4,
        swap_short=0.0,
        spread_points_now=200.0,
    )


def candle(
    i: int,
    o: float,
    h: float,
    lo: float,
    c: float,
    *,
    spread: int = 200,
    minutes: int = 1,
) -> Candle:
    open_time = START + timedelta(minutes=i * minutes)
    return Candle(
        open_time=open_time,
        available_at=open_time + timedelta(minutes=minutes),
        open=o,
        high=h,
        low=lo,
        close=c,
        tick_volume=100,
        spread=spread,
    )


def trending_candles(n: int, start: float = 3800.0, scale: float = 1.5) -> list[Candle]:
    """An uptrend with pullbacks, scaled to REALISTIC gold M1 volatility.

    ``scale`` sets the up-step. It is 1.5 rather than a smaller value for a
    concrete reason: gold's measured M1 median true range is ~1.8, giving a
    1.5x-ATR stop of ~2.7 and a position of ~0.03 lots at 10 % risk — under the
    0.05-lot cap. A gentler fixture produces a tiny ATR, so sizing asks for
    ~0.09 lots, every signal is refused on ``max_volume``, and no trade ever
    opens. The fixture has to resemble the instrument or it tests nothing.
    """
    out: list[Candle] = []
    price = start
    for i in range(n):
        rising = (i % 3) != 2
        step = scale if rising else -scale * 0.8
        o = price
        c = price + step
        span = abs(step) / 0.85
        pad = (span - abs(step)) / 2.0
        out.append(candle(i, o, max(o, c) + pad, min(o, c) - pad, c))
        price = c
    return out


WIDE = MomentumParams(atr_min_pct=0.0, atr_max_pct=100.0)


class TestNoLookAhead:
    """The property that decides whether any of this means anything (risk S-2)."""

    def test_entry_fills_at_the_next_bar_open(self) -> None:
        """Never at the signal bar's close.

        The close is only knowable once the bar has closed, so filling there
        would be reading the future — and it is the single most common way a
        backtest flatters itself.
        """
        candles = trending_candles(400)
        result = run_backtest(candles, gold_spec(), WIDE, RiskConfig())
        assert result.trades

        by_time = {c.open_time: c for c in candles}
        for trade in result.trades:
            fill_bar = by_time[trade.entry_time]
            # The fill price is that bar's OPEN (plus slippage, which is 0 here).
            assert trade.entry_price == pytest.approx(fill_bar.open)

    def test_exit_never_precedes_entry(self) -> None:
        result = run_backtest(trending_candles(400), gold_spec(), WIDE, RiskConfig())
        for trade in result.trades:
            assert trade.exit_time >= trade.entry_time


class TestPessimisticIntrabarAssumption:
    def test_stop_wins_when_a_bar_contains_both(self) -> None:
        """Bar data cannot say which came first, so the STOP is assumed.

        Assuming the favourable one inflates every result, so the engine takes
        the unfavourable branch deliberately.
        """
        from goldai.backtest.engine import _OpenPosition, _resolve_exit

        position = _OpenPosition(
            side=Side.BUY,
            entry_index=0,
            entry_time=START,
            entry_price=3800.0,
            stop_price=3795.0,
            target_price=3805.0,
            lots=0.01,
            spread_cost_entry=0.2,
        )
        # This bar's range spans BOTH levels.
        both = candle(1, 3800.0, 3810.0, 3790.0, 3800.0)
        price, reason = _resolve_exit(position, both, 0.0, gold_spec())
        assert reason is ExitReason.STOP_LOSS
        assert price == pytest.approx(3795.0)

    def test_stop_wins_for_shorts_too(self) -> None:
        from goldai.backtest.engine import _OpenPosition, _resolve_exit

        position = _OpenPosition(
            side=Side.SELL,
            entry_index=0,
            entry_time=START,
            entry_price=3800.0,
            stop_price=3805.0,
            target_price=3795.0,
            lots=0.01,
            spread_cost_entry=0.2,
        )
        both = candle(1, 3800.0, 3810.0, 3790.0, 3800.0)
        _, reason = _resolve_exit(position, both, 0.0, gold_spec())
        assert reason is ExitReason.STOP_LOSS

    def test_no_exit_when_neither_level_is_touched(self) -> None:
        from goldai.backtest.engine import _OpenPosition, _resolve_exit

        position = _OpenPosition(
            side=Side.BUY,
            entry_index=0,
            entry_time=START,
            entry_price=3800.0,
            stop_price=3790.0,
            target_price=3810.0,
            lots=0.01,
            spread_cost_entry=0.2,
        )
        quiet = candle(1, 3800.0, 3802.0, 3798.0, 3801.0)
        _, reason = _resolve_exit(position, quiet, 0.0, gold_spec())
        assert reason is None


class TestCostAccounting:
    def test_every_trade_charges_spread(self) -> None:
        result = run_backtest(trending_candles(400), gold_spec(), WIDE, RiskConfig())
        assert result.trades
        for trade in result.trades:
            assert trade.spread_cost > 0.0

    def test_spread_cost_matches_the_recorded_spread(self) -> None:
        """Taken from the bar's own spread, not a fixed assumption."""
        spec = gold_spec()
        result = run_backtest(trending_candles(400), spec, WIDE, RiskConfig())
        trade = result.trades[0]
        # 200 points x 0.001 = $0.20 of price, times value-per-unit at the size.
        expected = 0.20 * spec.value_per_price_unit(trade.lots)
        assert trade.spread_cost == pytest.approx(expected)

    def test_net_is_always_worse_than_gross(self) -> None:
        """With zero commission and non-positive swap, cost can only reduce."""
        result = run_backtest(trending_candles(400), gold_spec(), WIDE, RiskConfig())
        for trade in result.trades:
            assert trade.net_pnl <= trade.gross_pnl + 1e-9

    def test_costs_are_itemised(self) -> None:
        """Spread, commission and swap are reported separately, not netted away."""
        result = run_backtest(trending_candles(400), gold_spec(), WIDE, RiskConfig())
        trade = result.trades[0]
        assert trade.spread_cost >= 0.0
        assert trade.commission == 0.0  # measured as 0, still shown
        assert trade.swap <= 0.0

    def test_cost_as_pct_of_gross_is_reported(self) -> None:
        """A strategy can be gross-positive and net-negative; this says so."""
        result = run_backtest(trending_candles(400), gold_spec(), WIDE, RiskConfig())
        assert isinstance(result.cost_as_pct_of_gross, float)


class TestSwapAndNights:
    @pytest.mark.parametrize(
        ("entry", "exit_time", "expected"),
        [
            (datetime(2026, 6, 1, 10, 0, tzinfo=UTC), datetime(2026, 6, 1, 11, 0, tzinfo=UTC), 0),
            (datetime(2026, 6, 1, 23, 0, tzinfo=UTC), datetime(2026, 6, 2, 1, 0, tzinfo=UTC), 1),
            (datetime(2026, 6, 1, 10, 0, tzinfo=UTC), datetime(2026, 6, 4, 10, 0, tzinfo=UTC), 3),
            (datetime(2026, 6, 2, 10, 0, tzinfo=UTC), datetime(2026, 6, 1, 10, 0, tzinfo=UTC), 0),
        ],
    )
    def test_nights_counted_by_midnight_crossings(
        self, entry: datetime, exit_time: datetime, expected: int
    ) -> None:
        assert _nights_between(entry, exit_time) == expected

    def test_intraday_trades_pay_no_carry(self) -> None:
        """Median hold is minutes, so most trades cross no midnight."""
        result = run_backtest(trending_candles(400), gold_spec(), WIDE, RiskConfig())
        intraday = [t for t in result.trades if t.nights_held == 0]
        assert intraday
        for trade in intraday:
            assert trade.swap == pytest.approx(0.0)


class TestVolumeCap:
    def test_gold_keeps_the_srs_value_exactly(self) -> None:
        """Nothing about the originally specified instrument changes."""
        cap = _notional_equivalent_volume_cap(gold_spec(), RiskConfig(), 3819.0)
        assert cap == pytest.approx(RiskConfig().max_combined_volume)

    def test_nasdaq_cap_is_scaled_up(self) -> None:
        """0.05 lots is $19,095 on gold but only ~$1,350 on nasdaq.

        Applying one lot figure to both made nasdaq untradeable in every run —
        the cap stopped meaning anything once there were four contract sizes.
        """
        ustec = SymbolSpec(
            symbol="USTECm",
            asset_class=AssetClass.INDEX,
            digits=2,
            point=0.01,
            tick_size=0.01,
            tick_value_loss=0.01,
            contract_size=1.0,
            volume_min=0.05,
            volume_max=500.0,
            volume_step=0.01,
            stops_level=0,
            freeze_level=0,
            trade_mode="FULL",
            calc_mode="CFDLEVERAGE",
            filling_modes=("FOK", "IOC"),
            swap_long=-591.6,
            swap_short=0.0,
        )
        cap = _notional_equivalent_volume_cap(ustec, RiskConfig(), 27005.0)
        assert cap > RiskConfig().max_combined_volume
        # The cap should carry the same notional as gold's does.
        assert cap * 1.0 * 27005.0 == pytest.approx(19095.0, rel=0.01)

    def test_degenerate_price_falls_back_to_the_configured_cap(self) -> None:
        cap = _notional_equivalent_volume_cap(gold_spec(), RiskConfig(), 0.0)
        assert cap == pytest.approx(RiskConfig().max_combined_volume)


class TestOpenPositionHandling:
    def test_position_open_at_end_is_excluded_from_metrics(self) -> None:
        """Scoring it on the final price would bias every metric."""
        result = run_backtest(trending_candles(400), gold_spec(), WIDE, RiskConfig())
        open_at_end = [t for t in result.trades if t.exit_reason is ExitReason.END_OF_DATA]
        for trade in open_at_end:
            assert trade not in result.closed_trades
        assert len(result.closed_trades) + len(open_at_end) == len(result.trades)

    def test_caveats_mention_open_positions(self) -> None:
        result = run_backtest(trending_candles(400), gold_spec(), WIDE, RiskConfig())
        if any(t.exit_reason is ExitReason.END_OF_DATA for t in result.trades):
            assert any("still open" in c for c in result.caveats())


class TestRiskIntegration:
    def test_risk_refusals_are_counted_with_reasons(self) -> None:
        """Needed to explain why most signals never become trades."""
        result = run_backtest(trending_candles(600), gold_spec(), WIDE, RiskConfig())
        assert result.signals_generated > 0
        if result.signals_refused_by_risk:
            assert result.risk_refusal_counts
            assert sum(result.risk_refusal_counts.values()) == result.signals_refused_by_risk

    def test_cooldown_is_enforced(self) -> None:
        """RM-11, mirroring the live gate: five correlated entries on one move
        is one trade at five times the size, not five trades."""
        config = RiskConfig(entry_cooldown_seconds=3600)
        result = run_backtest(trending_candles(600), gold_spec(), WIDE, config)
        assert result.risk_refusal_counts.get("cooldown_active", 0) > 0

    def test_wide_spread_refuses_entry(self) -> None:
        # Rewrite every bar with a spread far beyond the limit.
        candles = [
            Candle(
                open_time=c.open_time,
                available_at=c.available_at,
                open=c.open,
                high=c.high,
                low=c.low,
                close=c.close,
                tick_volume=c.tick_volume,
                spread=5000,
            )
            for c in trending_candles(400)
        ]
        result = run_backtest(candles, gold_spec(), WIDE, RiskConfig())
        assert result.closed_trades == []
        assert result.risk_refusal_counts.get("spread_too_wide", 0) > 0

    def test_only_one_position_at_a_time(self) -> None:
        result = run_backtest(trending_candles(600), gold_spec(), WIDE, RiskConfig())
        ordered = sorted(result.trades, key=lambda t: t.entry_time)
        for earlier, later in pairwise(ordered):
            assert later.entry_time >= earlier.exit_time


class TestSampleSplit:
    def test_split_is_chronological(self) -> None:
        """Never random. A random split lets the model see the future on either
        side of every held-out point — leakage dressed up as validation."""
        candles = trending_candles(100)
        ins, oos = split_in_out_of_sample(candles, 0.3)
        assert len(ins) == 70
        assert len(oos) == 30
        assert ins[-1].open_time < oos[0].open_time

    def test_split_covers_everything_without_overlap(self) -> None:
        candles = trending_candles(100)
        ins, oos = split_in_out_of_sample(candles, 0.25)
        assert len(ins) + len(oos) == len(candles)
        assert set(c.open_time for c in ins).isdisjoint(c.open_time for c in oos)

    @pytest.mark.parametrize("fraction", [0.0, 1.0, -0.1, 1.5])
    def test_invalid_fraction_rejected(self, fraction: float) -> None:
        with pytest.raises(ValueError, match="between 0 and 1"):
            split_in_out_of_sample(trending_candles(10), fraction)


class TestHonestReporting:
    def test_label_is_stated_not_inferred(self) -> None:
        result = run_backtest(
            trending_candles(400), gold_spec(), WIDE, RiskConfig(), label="out-of-sample"
        )
        assert result.label == "out-of-sample"

    def test_small_sample_is_flagged(self) -> None:
        result = run_backtest(trending_candles(120), gold_spec(), WIDE, RiskConfig())
        if len(result.closed_trades) < 30:
            assert not result.sample_is_adequate
            assert any("too few" in c or "NO TRADES" in c for c in result.caveats())

    def test_demo_spread_caveat_always_present(self) -> None:
        """Risk P-9 must travel with every number."""
        result = run_backtest(trending_candles(400), gold_spec(), WIDE, RiskConfig())
        assert any("DEMO" in c for c in result.caveats())

    def test_bitcoin_history_caveat(self) -> None:
        spec = gold_spec()
        btc = SymbolSpec(
            **{**{f.name: getattr(spec, f.name) for f in spec.__dataclass_fields__.values()},
               "symbol": "BTCUSDm"}
        )
        result = run_backtest(trending_candles(400), btc, WIDE, RiskConfig())
        assert any("Bitcoin" in c for c in result.caveats())

    def test_empty_data_returns_empty_result(self) -> None:
        result = run_backtest([], gold_spec(), WIDE, RiskConfig())
        assert result.trade_count == 0
        assert result.net_pnl == 0.0
        assert any("NO TRADES" in c for c in result.caveats())

    def test_profit_factor_handles_no_losses(self) -> None:
        result = run_backtest([], gold_spec(), WIDE, RiskConfig())
        assert result.profit_factor == 0.0
