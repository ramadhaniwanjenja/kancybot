"""Tests against the REAL Exness demo specifications.

Fixture: ``tests/fixtures/specdump_exness_real.json`` — an actual SpecDump run
on the project owner's Exness-MT5Trial demo account (2026-12-09, terminal build
6380), with the account login redacted.

These tests pin the broker's real figures. If Exness changes a contract
specification, a test here fails and we find out deliberately rather than
discovering it through rejected orders.

They also encode three facts that contradicted my earlier estimates, so the
corrections cannot quietly regress:

1. ``stops_level == 0`` on all four symbols — this account has **no** fixed
   broker minimum stop distance. The $2.50 gold floor used in early planning
   was a web-sourced estimate and does not apply here.
2. Gold and oil quote to **3 digits**, not 2.
3. ``swap_mode`` is POINTS and gold's long swap is large enough to matter
   against a $10 risk budget.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from goldai.core.sizing import assess_feasibility, size_position
from goldai.core.symbols import AssetClass, SpecDump, load_spec_dump, normalize_gmt_offset

FIXTURE = Path(__file__).parent.parent / "fixtures" / "specdump_exness_real.json"


@pytest.fixture(scope="module")
def dump() -> SpecDump:
    return load_spec_dump(FIXTURE)


class TestAccount:
    def test_is_demo_and_hedging(self, dump: SpecDump) -> None:
        """SRS §2 requires Hedging; development requires demo (EX-17, F-9)."""
        assert dump.is_demo
        assert dump.is_hedging
        assert dump.warnings() == []

    def test_leverage_and_currency(self, dump: SpecDump) -> None:
        assert dump.account_leverage == 2000
        assert dump.account_currency == "USD"

    def test_server_is_gmt_plus_zero(self, dump: SpecDump) -> None:
        """The raw dump recorded -1 second; the real offset is GMT+0.

        Unrounded, every converted timestamp would sit one second early and
        misalign against session and news boundaries (risk P-5).
        """
        assert dump.server_gmt_offset_sec == 0


class TestGmtOffsetNormalisation:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (-1, 0),  # the real-world case from this dump
            (0, 0),
            (1, 0),
            (7199, 7200),  # GMT+2 minus a second
            (7200, 7200),
            (7201, 7200),
            (10800, 10800),  # GMT+3
            (-18001, -18000),  # GMT-5
            (12600, 12600),  # GMT+3:30 — a real half-hour zone
            (-14400, -14400),  # GMT-4
        ],
    )
    def test_rounds_to_nearest_quarter_hour(self, raw: int, expected: int) -> None:
        assert normalize_gmt_offset(raw) == expected


class TestSymbolResolution:
    def test_all_four_patterns_resolved(self, dump: SpecDump) -> None:
        assert set(dump.specs) == {"XAUUSDm", "USOILm", "BTCUSDm", "USTECm"}
        assert dump.unresolved == ()

    def test_resolver_avoided_the_247_gold_variant(self, dump: SpecDump) -> None:
        """The broker also offers XAUUSD247m; the standard contract is correct."""
        assert "XAUUSDm" in dump.specs
        assert "XAUUSD247m" not in dump.specs

    def test_resolver_avoided_the_100x_nasdaq_contract(self, dump: SpecDump) -> None:
        """USTEC_x100m carries 100x the exposure per lot — picking it would be a
        100x risk error. The shortest-name rule selected USTECm correctly."""
        assert "USTECm" in dump.specs
        assert "USTEC_x100m" not in dump.specs

    def test_resolver_avoided_the_usdt_pair(self, dump: SpecDump) -> None:
        """BTCUSDTm is Bitcoin vs Tether, a different instrument."""
        assert "BTCUSDm" in dump.specs
        assert "BTCUSDTm" not in dump.specs

    def test_asset_classes(self, dump: SpecDump) -> None:
        assert dump["XAUUSDm"].asset_class == AssetClass.METAL
        assert dump["USOILm"].asset_class == AssetClass.ENERGY
        assert dump["BTCUSDm"].asset_class == AssetClass.CRYPTO
        assert dump["USTECm"].asset_class == AssetClass.INDEX


class TestRealContractSpecs:
    @pytest.mark.parametrize(
        ("symbol", "digits", "contract", "vol_min", "vol_step"),
        [
            ("XAUUSDm", 3, 100.0, 0.01, 0.01),
            ("USOILm", 3, 1000.0, 0.01, 0.01),
            ("BTCUSDm", 2, 1.0, 0.01, 0.01),
            ("USTECm", 2, 1.0, 0.05, 0.01),
        ],
    )
    def test_contract_specifications(
        self, dump: SpecDump, symbol: str, digits: int,
        contract: float, vol_min: float, vol_step: float,
    ) -> None:
        spec = dump[symbol]
        assert spec.digits == digits
        assert spec.contract_size == pytest.approx(contract)
        assert spec.volume_min == pytest.approx(vol_min)
        assert spec.volume_step == pytest.approx(vol_step)

    def test_gold_quotes_to_three_digits(self, dump: SpecDump) -> None:
        """Gold is 3 digits here, so one POINT is $0.001 of price, not $0.01.

        Early planning assumed 2 digits. Any threshold expressed in points
        rather than price would have been off by 10x.
        """
        gold = dump["XAUUSDm"]
        assert gold.digits == 3
        assert gold.point == pytest.approx(0.001)

    def test_nasdaq_min_lot_is_five_steps(self, dump: SpecDump) -> None:
        """USTECm's minimum is 0.05 while its step is 0.01, so 0.01-0.04 are
        untradeable sizes that a naive step-rounder would happily produce."""
        ustec = dump["USTECm"]
        assert ustec.volume_min == pytest.approx(0.05)
        assert ustec.normalize_volume(0.04) == 0.0
        assert ustec.normalize_volume(0.05) == pytest.approx(0.05)

    @pytest.mark.parametrize(
        ("symbol", "expected_value_per_price_unit"),
        [
            ("XAUUSDm", 1.00),  # 1 oz   -> $1.00 per $1 of gold
            ("USOILm", 10.00),  # 10 bbl -> $10.00 per $1 of oil
            ("BTCUSDm", 0.01),  # 0.01 BTC -> $0.01 per $1 of BTC
            ("USTECm", 0.05),  # 0.05 idx -> $0.05 per index point
        ],
    )
    def test_value_per_price_unit_at_min_lot(
        self, dump: SpecDump, symbol: str, expected_value_per_price_unit: float
    ) -> None:
        """The figure every risk calculation depends on, across four asset classes."""
        spec = dump[symbol]
        assert spec.value_per_price_unit(spec.volume_min) == pytest.approx(
            expected_value_per_price_unit
        )

    def test_all_symbols_fully_tradeable(self, dump: SpecDump) -> None:
        for spec in dump.specs.values():
            assert spec.trade_mode == "FULL"
            assert "IOC" in spec.filling_modes or "FOK" in spec.filling_modes


class TestNoBrokerStopFloor:
    """The correction that matters most.

    Early planning assumed a 250-point (estimated $2.50) minimum stop on gold
    and concluded a $10 account could not trade it. This account reports
    ``stops_level = 0`` on every symbol, so no such floor exists and that
    conclusion did not hold for the stated reason.
    """

    @pytest.mark.parametrize("symbol", ["XAUUSDm", "USOILm", "BTCUSDm", "USTECm"])
    def test_stops_level_is_zero(self, dump: SpecDump, symbol: str) -> None:
        assert dump[symbol].stops_level == 0
        assert dump[symbol].min_stop_price == pytest.approx(0.0)

    @pytest.mark.parametrize("symbol", ["XAUUSDm", "USOILm", "BTCUSDm", "USTECm"])
    def test_spread_is_now_the_binding_constraint(self, dump: SpecDump, symbol: str) -> None:
        """With no broker floor, the spread-derived floor is what feasibility uses."""
        report = assess_feasibility(dump[symbol], equity=100.0, risk_pct=10.0)
        assert report.broker_min_stop_price == pytest.approx(0.0)
        assert report.spread_price > 0.0
        assert report.effective_min_stop_price == pytest.approx(2.0 * report.spread_price)

    @pytest.mark.parametrize("symbol", ["XAUUSDm", "USOILm", "BTCUSDm", "USTECm"])
    def test_feasible_at_one_hundred_dollars(self, dump: SpecDump, symbol: str) -> None:
        assert assess_feasibility(dump[symbol], equity=100.0, risk_pct=10.0).feasible

    @pytest.mark.parametrize("symbol", ["XAUUSDm", "USOILm", "BTCUSDm", "USTECm"])
    def test_also_clears_the_spread_floor_at_ten_dollars(
        self, dump: SpecDump, symbol: str
    ) -> None:
        """Honest record: $10 would have passed this check too.

        It does not follow that $10 is a sensible account size — realistic
        volatility-based stops and a five-position basket are separate tests —
        but the broker-floor argument against it was not correct here.
        """
        assert assess_feasibility(dump[symbol], equity=10.0, risk_pct=10.0).feasible


class TestRealSpreads:
    @pytest.mark.parametrize(
        ("symbol", "spread_price", "cost_at_min_lot"),
        [
            ("XAUUSDm", 0.200, 0.200),  # 200 pts x 0.001
            ("USOILm", 0.014, 0.140),  # 14 pts x 0.001, but 10 bbl
            ("BTCUSDm", 6.400, 0.064),  # 640 pts x 0.01
            ("USTECm", 0.900, 0.045),  # 90 pts x 0.01, at 0.05 lot
        ],
    )
    def test_spread_cost_per_minimum_lot(
        self, dump: SpecDump, symbol: str, spread_price: float, cost_at_min_lot: float
    ) -> None:
        """Entry cost per position, which the backtest cost model must charge.

        Note the inversion against intuition: bitcoin's spread looks enormous in
        price terms ($6.40) but costs the least per minimum lot ($0.064),
        because 0.01 lot is only 0.01 BTC. Reasoning about spread without the
        contract size gets this backwards.
        """
        spec = dump[symbol]
        assert spec.spread_points_now is not None
        measured_price = spec.spread_points_now * spec.point
        assert measured_price == pytest.approx(spread_price, rel=1e-3)
        assert measured_price * spec.value_per_price_unit(spec.volume_min) == pytest.approx(
            cost_at_min_lot, rel=1e-3
        )

    def test_full_five_position_gold_basket_entry_cost(self, dump: SpecDump) -> None:
        """SRS §2 allows 5 positions / 0.05 lots. What does entry alone cost?"""
        gold = dump["XAUUSDm"]
        assert gold.spread_points_now is not None
        per_position = gold.spread_points_now * gold.point * gold.value_per_price_unit(0.01)
        basket = 5 * per_position
        assert basket == pytest.approx(1.00, rel=1e-3)
        # 1% of a $100 account spent on spread before the basket earns anything.
        assert basket / 100.0 == pytest.approx(0.01, rel=1e-3)


class TestRealSizing:
    def test_gold_sizing_at_one_dollar_stop(self, dump: SpecDump) -> None:
        """$100 equity, 10% = $10 budget, $1.00 gold stop -> 0.10 lots."""
        result = size_position(
            dump["XAUUSDm"], equity=100.0, risk_pct=10.0, entry=3819.5, stop_loss=3818.5
        )
        assert result.accepted
        assert result.lots == pytest.approx(0.10)
        assert result.risk_amount == pytest.approx(10.0)

    def test_oil_sizing_respects_the_larger_contract(self, dump: SpecDump) -> None:
        """Oil's 1,000-barrel contract makes the same budget buy 1/10th the size."""
        result = size_position(
            dump["USOILm"], equity=100.0, risk_pct=10.0, entry=81.6, stop_loss=80.6
        )
        assert result.accepted
        assert result.lots == pytest.approx(0.01)
        assert result.risk_amount == pytest.approx(10.0)

    def test_btc_sizing_at_a_realistic_stop(self, dump: SpecDump) -> None:
        """A $500 bitcoin stop is realistic; at $10 budget that is 0.02 lots."""
        result = size_position(
            dump["BTCUSDm"], equity=100.0, risk_pct=10.0, entry=50283.0, stop_loss=49783.0
        )
        assert result.accepted
        assert result.lots == pytest.approx(0.02)
        assert result.risk_amount == pytest.approx(10.0)

    def test_nasdaq_sizing_rounds_down_to_the_min_lot(self, dump: SpecDump) -> None:
        """A 200-point nasdaq stop needs 1.0 lots for $10 of risk, but check the
        arithmetic holds and never exceeds budget."""
        result = size_position(
            dump["USTECm"], equity=100.0, risk_pct=10.0, entry=27005.0, stop_loss=26805.0
        )
        assert result.accepted
        assert result.risk_amount <= 10.0 + 1e-9
        assert result.lots >= dump["USTECm"].volume_min


class TestRealSwapCosts:
    """Carry cost, measured from the real account.

    This is the finding that most changes the picture for any strategy holding
    positions overnight. All four symbols use ``swap_mode = POINTS``.
    """

    @pytest.mark.parametrize(
        ("symbol", "long_per_night", "short_per_night"),
        [
            ("XAUUSDm", -0.6274, 0.0),
            ("USOILm", 0.0, -0.4340),
            ("BTCUSDm", -0.1177, 0.0),
            ("USTECm", -0.2958, 0.0),
        ],
    )
    def test_swap_per_night_at_min_lot(
        self, dump: SpecDump, symbol: str, long_per_night: float, short_per_night: float
    ) -> None:
        spec = dump[symbol]
        assert spec.swap_mode == "POINTS"
        got_long = spec.swap_cost_per_night(spec.volume_min, is_long=True)
        got_short = spec.swap_cost_per_night(spec.volume_min, is_long=False)
        assert got_long == pytest.approx(long_per_night, abs=1e-4)
        assert got_short == pytest.approx(short_per_night, abs=1e-4)

    def test_gold_long_carry_is_material_against_the_risk_budget(
        self, dump: SpecDump
    ) -> None:
        """Gold long costs 6.3% of a $10 risk budget per night, 19% over three.

        A strategy holding gold long for several days — which ICC does by
        design — surrenders a fifth of its risk allowance to carry before the
        market moves at all.
        """
        gold = dump["XAUUSDm"]
        budget = 100.0 * 0.10
        one_night = abs(gold.swap_cost_per_night(gold.volume_min, is_long=True))
        assert one_night / budget == pytest.approx(0.0627, abs=1e-3)
        three_nights = abs(
            gold.swap_cost_over_nights(gold.volume_min, is_long=True, nights=3)
        )
        assert three_nights / budget == pytest.approx(0.188, abs=1e-2)

    def test_oil_charges_shorts_rather_than_longs(self, dump: SpecDump) -> None:
        """Direction matters: on oil the carry falls on the SELL side."""
        oil = dump["USOILm"]
        assert oil.swap_cost_per_night(oil.volume_min, is_long=True) == pytest.approx(0.0)
        assert oil.swap_cost_per_night(oil.volume_min, is_long=False) < 0.0

    def test_swap_scales_linearly_with_volume(self, dump: SpecDump) -> None:
        gold = dump["XAUUSDm"]
        single = gold.swap_cost_per_night(0.01, is_long=True)
        quintuple = gold.swap_cost_per_night(0.05, is_long=True)
        assert quintuple == pytest.approx(5.0 * single)

    def test_triple_swap_weekday_is_recorded(self, dump: SpecDump) -> None:
        """Gold rolls triple on Wednesday (3); the others on Friday (5)."""
        assert dump["XAUUSDm"].swap_rollover_3days == 3
        assert dump["USOILm"].swap_rollover_3days == 5
        assert dump["BTCUSDm"].swap_rollover_3days == 5
        assert dump["USTECm"].swap_rollover_3days == 5

    def test_unimplemented_swap_mode_is_flagged_not_silently_zero(
        self, dump: SpecDump
    ) -> None:
        """An unhandled swap mode must warn, not quietly report no holding cost."""
        from dataclasses import replace

        odd = replace(dump["XAUUSDm"], swap_mode="INTEREST_CURRENT")
        assert odd.swap_cost_per_night(0.01, is_long=True) == 0.0
        probe = SpecDump(
            generated_at_gmt=None,
            server_gmt_offset_sec=0,
            account_currency="USD",
            account_leverage=2000,
            is_demo=True,
            is_hedging=True,
            specs={"XAUUSDm": odd},
            unresolved=(),
        )
        assert any("swap_mode is INTEREST_CURRENT" in w for w in probe.warnings())
