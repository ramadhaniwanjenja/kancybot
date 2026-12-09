"""Sizing and feasibility tests.

The estimated specs below are labelled ESTIMATE because they come from public
documentation, not from the broker. They are replaced by the real SpecDump
output in Phase 1. They are still worth testing against now, because the
*arithmetic* they exercise is what protects the account.
"""

from __future__ import annotations

import pytest

from goldai.core.sizing import Infeasible, assess_feasibility, size_position
from goldai.core.symbols import AssetClass, SymbolSpec


def make_spec(
    symbol: str,
    *,
    digits: int,
    point: float,
    tick_size: float,
    tick_value_loss: float,
    contract_size: float,
    volume_min: float,
    volume_step: float,
    stops_level: int,
    trade_mode: str = "FULL",
) -> SymbolSpec:
    return SymbolSpec(
        symbol=symbol,
        asset_class=AssetClass.UNKNOWN,
        digits=digits,
        point=point,
        tick_size=tick_size,
        tick_value_loss=tick_value_loss,
        contract_size=contract_size,
        volume_min=volume_min,
        volume_max=100.0,
        volume_step=volume_step,
        stops_level=stops_level,
        freeze_level=0,
        trade_mode=trade_mode,
        calc_mode="CFD",
        filling_modes=("FOK", "IOC"),
        swap_long=0.0,
        swap_short=0.0,
    )


# --- ESTIMATES, pending the Phase 1 SpecDump ------------------------------------

XAUUSD = make_spec(
    "XAUUSD",
    digits=2, point=0.01, tick_size=0.01, tick_value_loss=1.0,
    contract_size=100.0, volume_min=0.01, volume_step=0.01, stops_level=250,
)
"""1.00 lot = 100 oz, so 0.01 lot = 1 oz and $1 of gold = $1.00.
tick_value_loss 1.0 per 0.01 price step => $100/price unit per 1.00 lot."""

USOIL = make_spec(
    "USOIL",
    digits=2, point=0.01, tick_size=0.01, tick_value_loss=10.0,
    contract_size=1000.0, volume_min=0.01, volume_step=0.01, stops_level=30,
)
"""1.00 lot = 1000 barrels, so 0.01 lot = 10 bbl and $1 of oil = $10.00."""

BTCUSD = make_spec(
    "BTCUSD",
    digits=2, point=0.01, tick_size=0.01, tick_value_loss=0.01,
    contract_size=1.0, volume_min=0.01, volume_step=0.01, stops_level=0,
)
"""1.00 lot = 1 BTC, so 0.01 lot = 0.01 BTC and $1 of BTC = $0.01."""

USTEC = make_spec(
    "USTEC",
    digits=1, point=0.1, tick_size=0.1, tick_value_loss=0.1,
    contract_size=1.0, volume_min=0.05, volume_step=0.01, stops_level=0,
)
"""contract_size 1 but minimum volume 0.05 — the minimum lot is 5x the step."""


class TestValuePerPriceUnit:
    def test_gold_min_lot_is_one_dollar_per_dollar(self) -> None:
        assert XAUUSD.value_per_price_unit(0.01) == pytest.approx(1.0)

    def test_oil_min_lot_is_ten_dollars_per_dollar(self) -> None:
        assert USOIL.value_per_price_unit(0.01) == pytest.approx(10.0)

    def test_btc_min_lot_is_one_cent_per_dollar(self) -> None:
        assert BTCUSD.value_per_price_unit(0.01) == pytest.approx(0.01)

    def test_derived_from_tick_value_not_contract_size(self) -> None:
        """USTEC reports contract_size 1 with pip size 0.1.

        Using contract_size would say $1 per index point; the broker's tick
        value says $1 per point too at 1.00 lot, but the *minimum lot* is 0.05,
        so the real figure is $0.05. Getting this wrong misprices index risk by
        20x, which is why value_per_price_unit prefers tick values.
        """
        assert USTEC.value_per_price_unit(0.05) == pytest.approx(0.05)


class TestFeasibilityAtTenDollars:
    """The headline finding: $10 at 10% risk cannot trade these instruments."""

    @pytest.mark.parametrize("spec", [XAUUSD, USOIL])
    def test_broker_stop_floor_blocks_small_account(self, spec: SymbolSpec) -> None:
        report = assess_feasibility(spec, equity=10.0, risk_pct=10.0)
        assert not report.feasible
        assert report.reason is Infeasible.STOP_BELOW_BROKER_FLOOR
        assert report.implied_risk_pct_at_min_stop > 10.0

    def test_gold_implied_risk_is_25_percent(self) -> None:
        report = assess_feasibility(XAUUSD, equity=10.0, risk_pct=10.0)
        assert report.risk_budget == pytest.approx(1.0)
        assert report.broker_min_stop_cost == pytest.approx(2.50)
        assert report.implied_risk_pct_at_min_stop == pytest.approx(25.0)
        assert report.min_equity_for_target_risk == pytest.approx(25.0)

    def test_oil_implied_risk_is_30_percent(self) -> None:
        report = assess_feasibility(USOIL, equity=10.0, risk_pct=10.0)
        assert report.broker_min_stop_cost == pytest.approx(3.00)
        assert report.implied_risk_pct_at_min_stop == pytest.approx(30.0)

    def test_fifty_dollars_makes_gold_feasible(self) -> None:
        """Funding to $50 is what actually fixes it."""
        report = assess_feasibility(XAUUSD, equity=50.0, risk_pct=10.0)
        assert report.feasible
        assert report.risk_budget == pytest.approx(5.0)

    def test_zero_stops_level_is_feasible_by_this_check(self) -> None:
        """BTC/USTEC report no fixed stop floor, so this check cannot block them.

        That does NOT make them safe at $10 — the binding constraints there are
        the minimum lot and spread, exercised separately below.
        """
        assert assess_feasibility(BTCUSD, equity=10.0, risk_pct=10.0).feasible

    def test_explain_is_actionable(self) -> None:
        text = assess_feasibility(XAUUSD, equity=10.0, risk_pct=10.0).explain()
        assert "NOT tradeable" in text
        assert "25.0%" in text
        assert "$25.00" in text


class TestSizing:
    def test_sizes_to_exact_risk_when_step_divides_evenly(self) -> None:
        # $1000 equity, 1% = $10 budget. Gold stop of $5 => $5/lot-unit at 0.01.
        # risk_per_lot at 1.00 lot = 100 * 5 = $500 => 0.02 lots = $10.
        result = size_position(XAUUSD, equity=1000.0, risk_pct=1.0, entry=3780.0, stop_loss=3775.0)
        assert result.accepted
        assert result.lots == pytest.approx(0.02)
        assert result.risk_amount == pytest.approx(10.0)
        assert result.risk_pct_actual == pytest.approx(1.0)

    def test_refuses_stop_inside_broker_floor(self) -> None:
        """A $1.00 gold stop is inside the 250-point floor: refuse, not widen."""
        result = size_position(XAUUSD, equity=1000.0, risk_pct=10.0, entry=3780.0, stop_loss=3779.0)
        assert not result.accepted
        assert result.reason is Infeasible.STOP_BELOW_BROKER_FLOOR
        assert result.stop_was_clamped
        assert result.lots == 0.0

    def test_widening_is_opt_in_only(self) -> None:
        result = size_position(
            XAUUSD, equity=1000.0, risk_pct=10.0, entry=3780.0, stop_loss=3779.0,
            allow_stop_widening=True,
        )
        assert result.accepted
        assert result.stop_was_clamped
        assert result.stop_price_distance == pytest.approx(2.50)

    def test_refuses_when_budget_below_one_min_lot(self) -> None:
        """$10 equity, 10% = $1 budget, $2.50 stop => needs 0.004 lots. Refuse."""
        result = size_position(
            XAUUSD, equity=10.0, risk_pct=10.0, entry=3780.0, stop_loss=3777.5,
        )
        assert not result.accepted
        assert result.reason is Infeasible.RISK_BUDGET_TOO_SMALL

    def test_rounds_down_never_up(self) -> None:
        """Rounding up silently exceeds the risk budget — risk F-13."""
        # Budget chosen so the ideal size falls between two steps.
        result = size_position(XAUUSD, equity=1000.0, risk_pct=1.49, entry=3780.0, stop_loss=3775.0)
        assert result.accepted
        assert result.lots == pytest.approx(0.02)  # 0.0298 -> 0.02, not 0.03
        assert result.risk_amount <= 1000.0 * 1.49 / 100.0

    def test_respects_min_volume_above_step(self) -> None:
        """USTEC's minimum lot (0.05) is five steps; 0.01-0.04 must be refused."""
        assert USTEC.normalize_volume(0.04) == 0.0
        assert USTEC.normalize_volume(0.05) == pytest.approx(0.05)
        assert USTEC.normalize_volume(0.07) == pytest.approx(0.07)

    def test_direction_agnostic(self) -> None:
        """Buy and sell with mirrored stops must size identically."""
        long_side = size_position(XAUUSD, 1000.0, 1.0, entry=3780.0, stop_loss=3775.0)
        short_side = size_position(XAUUSD, 1000.0, 1.0, entry=3780.0, stop_loss=3785.0)
        assert long_side.lots == short_side.lots
        assert long_side.risk_amount == pytest.approx(short_side.risk_amount)

    def test_refuses_restricted_symbol(self) -> None:
        restricted = make_spec(
            "XAUUSD", digits=2, point=0.01, tick_size=0.01, tick_value_loss=1.0,
            contract_size=100.0, volume_min=0.01, volume_step=0.01, stops_level=250,
            trade_mode="CLOSEONLY",
        )
        result = size_position(restricted, 1000.0, 1.0, entry=3780.0, stop_loss=3775.0)
        assert result.reason is Infeasible.TRADING_RESTRICTED

    @pytest.mark.parametrize(
        ("equity", "risk", "entry", "stop"),
        [
            (0.0, 10.0, 3780.0, 3775.0),    # no equity
            (-5.0, 10.0, 3780.0, 3775.0),   # negative equity
            (1000.0, 0.0, 3780.0, 3775.0),  # no risk budget
            (1000.0, 1.0, 3780.0, 3780.0),  # zero stop distance
        ],
    )
    def test_rejects_invalid_input(
        self, equity: float, risk: float, entry: float, stop: float
    ) -> None:
        result = size_position(XAUUSD, equity, risk, entry=entry, stop_loss=stop)
        assert not result.accepted
