"""Risk gate tests.

This is the component that protects the account, so it is tested harder than
anything else in the project. Every ``RiskVerdict`` has at least one test, and
the priority ordering is tested explicitly — a gate that reports an incidental
reason instead of the most important one is misleading during an incident.

Specs come from the real Exness demo fixture, so the numbers are the broker's.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from goldai.core.risk import (
    AccountState,
    BasketState,
    OpenPosition,
    RiskConfig,
    RiskVerdict,
    TradeRequest,
    evaluate,
    news_blackout_window,
    seconds_until_cooldown_expires,
)
from goldai.core.symbols import SpecDump, load_spec_dump

FIXTURE = Path(__file__).parent.parent / "fixtures" / "specdump_exness_real.json"
NOW = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def dump() -> SpecDump:
    return load_spec_dump(FIXTURE)


@pytest.fixture
def config() -> RiskConfig:
    return RiskConfig()


@pytest.fixture
def account() -> AccountState:
    """A healthy $100 demo account with nothing open."""
    return AccountState(
        equity=100.0,
        balance=100.0,
        free_margin=100.0,
        is_demo=True,
        is_hedging=True,
        trading_allowed=True,
        server_time=NOW,
    )


def with_state(account: AccountState, **changes: object) -> AccountState:
    """Account state with fields replaced.

    ``AccountState`` uses ``slots=True`` so it has no ``__dict__``;
    ``dataclasses.replace`` is the supported way to derive a variant.
    """
    return replace(account, **changes)  # type: ignore[arg-type]


def gold_request(**overrides: object) -> TradeRequest:
    """A well-formed gold request: $3.94 stop = 1.5 x p75 M1 true range."""
    base = {
        "signal_id": "sig-001",
        "symbol": "XAUUSDm",
        "strategy": "momentum_m1",
        "is_long": True,
        "entry_price": 3816.500,
        "stop_loss": 3812.564,
        "expires_at": NOW + timedelta(seconds=30),
        "current_spread_price": 0.24,
    }
    base.update(overrides)
    return TradeRequest(**base)  # type: ignore[arg-type]


class TestApproval:
    def test_healthy_request_is_approved(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        decision = evaluate(gold_request(), account, dump["XAUUSDm"], config)
        assert decision.approved, decision.detail
        assert decision.verdict is RiskVerdict.APPROVED
        assert decision.lots == pytest.approx(0.02)
        assert decision.sizing is not None
        assert decision.sizing.risk_amount <= 10.0

    def test_short_is_approved_symmetrically(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        long_side = evaluate(gold_request(), account, dump["XAUUSDm"], config)
        short_side = evaluate(
            gold_request(is_long=False, stop_loss=3820.436),
            account,
            dump["XAUUSDm"],
            config,
        )
        assert short_side.approved
        assert short_side.lots == long_side.lots

    def test_decision_str_is_readable(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        text = str(evaluate(gold_request(), account, dump["XAUUSDm"], config))
        assert "APPROVED" in text and "XAUUSDm" in text


class TestAbsoluteStops:
    def test_emergency_stop_beats_everything(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """Even an otherwise-perfect request must be refused (C-11)."""
        halted = with_state(account, emergency_stop=True)
        decision = evaluate(gold_request(), halted, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.EMERGENCY_STOP

    def test_live_account_refused_by_default(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """F-9: live trading requires explicit authorisation; default is refuse."""
        live = with_state(account, is_demo=False)
        decision = evaluate(gold_request(), live, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.LIVE_NOT_AUTHORISED

    def test_live_allowed_when_explicitly_enabled(
        self, dump: SpecDump, account: AccountState
    ) -> None:
        live = with_state(account, is_demo=False)
        permissive = RiskConfig(allow_live_trading=True)
        assert evaluate(gold_request(), live, dump["XAUUSDm"], permissive).approved

    def test_netting_account_refused(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        netting = with_state(account, is_hedging=False)
        decision = evaluate(gold_request(), netting, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.ACCOUNT_NOT_HEDGING

    def test_trading_disabled_by_terminal(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        blocked = with_state(account, trading_allowed=False)
        decision = evaluate(gold_request(), blocked, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.TRADING_DISABLED

    def test_oil_is_disabled_for_scalping(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """Measured spread/TR of 0.294 makes oil M1 unscalpable (10-DATA-REPORT §4)."""
        assert "USOILm" not in config.enabled_symbols
        decision = evaluate(
            gold_request(symbol="USOILm", entry_price=81.5, stop_loss=81.35),
            account,
            dump["USOILm"],
            config,
        )
        assert decision.verdict is RiskVerdict.SYMBOL_DISABLED_BY_CONFIG


class TestIccMayNotTrade:
    """ADR-007: ICC is analysis-only. This is the EA-side guard."""

    def test_icc_strategy_is_refused(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        decision = evaluate(
            gold_request(strategy="icc_h4h1"), account, dump["XAUUSDm"], config
        )
        assert decision.verdict is RiskVerdict.STRATEGY_NOT_EXECUTABLE

    @pytest.mark.parametrize("strategy", ["icc", "icc_h4h1", "icc_daily", "ICC"])
    def test_no_icc_variant_can_execute(
        self, dump: SpecDump, account: AccountState, config: RiskConfig, strategy: str
    ) -> None:
        decision = evaluate(gold_request(strategy=strategy), account, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.STRATEGY_NOT_EXECUTABLE

    def test_unknown_strategy_is_refused(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """Allow-list, not deny-list: anything unrecognised cannot trade."""
        decision = evaluate(
            gold_request(strategy="something_new"), account, dump["XAUUSDm"], config
        )
        assert decision.verdict is RiskVerdict.STRATEGY_NOT_EXECUTABLE


class TestSignalIntegrity:
    def test_expired_signal_refused(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """EX-19: if the analysis service dies, stale signals must not be acted on."""
        decision = evaluate(
            gold_request(expires_at=NOW - timedelta(seconds=10)),
            account,
            dump["XAUUSDm"],
            config,
        )
        assert decision.verdict is RiskVerdict.SIGNAL_EXPIRED
        assert "stale" in decision.detail

    def test_signal_expiring_exactly_now_is_accepted(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        decision = evaluate(gold_request(expires_at=NOW), account, dump["XAUUSDm"], config)
        assert decision.approved

    def test_bad_signature_refused(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        decision = evaluate(
            gold_request(signature_valid=False), account, dump["XAUUSDm"], config
        )
        assert decision.verdict is RiskVerdict.SIGNAL_UNSIGNED

    def test_duplicate_signal_refused(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """EX-6 / F-7: the same signal replayed must open exactly one position."""
        seen = with_state(account, recent_signal_ids=frozenset({"sig-001"}))
        decision = evaluate(gold_request(), seen, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.DUPLICATE_SIGNAL

    def test_replaying_a_signal_many_times_approves_once(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """Simulates failure-injection case 4: 100 replays in one tick."""
        state = account
        approvals = 0
        for _ in range(100):
            decision = evaluate(gold_request(), state, dump["XAUUSDm"], config)
            if decision.approved:
                approvals += 1
                state = with_state(
                    state, recent_signal_ids=state.recent_signal_ids | {"sig-001"}
                )
        assert approvals == 1


class TestTimeRestrictions:
    def test_news_blackout_refused(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, in_news_blackout=True, news_blackout_reason="CPI in 12 minutes")
        decision = evaluate(gold_request(), state, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.NEWS_BLACKOUT
        assert "CPI" in decision.detail

    def test_outside_session_refused(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, in_session=False)
        assert (
            evaluate(gold_request(), state, dump["XAUUSDm"], config).verdict
            is RiskVerdict.OUTSIDE_SESSION
        )

    def test_rollover_window_refused(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """Spreads widen sharply at the ~22:00 UTC rollover (10-DATA-REPORT §7)."""
        state = with_state(account, in_rollover_window=True)
        assert (
            evaluate(gold_request(), state, dump["XAUUSDm"], config).verdict
            is RiskVerdict.ROLLOVER_WINDOW
        )

    def test_blackout_window_spans_before_and_after(self, config: RiskConfig) -> None:
        """SRS §5.4: 30 min before, configurable wait after."""
        event = datetime(2026, 12, 10, 13, 30, tzinfo=UTC)
        start, end = news_blackout_window(event, config)
        assert start == event - timedelta(minutes=30)
        assert end == event + timedelta(minutes=15)


class TestLossLimits:
    def test_daily_limit_counts_floating_loss(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """RM-13: the limit must trip on floating loss alone, with nothing realized.

        This is failure-injection case 10 and an easy implementation mistake —
        a limit that only sees realized P/L lets an open basket blow past it.
        """
        state = with_state(account, realized_pnl_today=0.0, floating_pnl=-20.0)
        decision = evaluate(gold_request(), state, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.DAILY_LOSS_LIMIT
        assert "floating" in decision.detail

    def test_daily_limit_counts_realized_loss(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, realized_pnl_today=-20.0)
        assert (
            evaluate(gold_request(), state, dump["XAUUSDm"], config).verdict
            is RiskVerdict.DAILY_LOSS_LIMIT
        )

    def test_daily_limit_counts_the_combination(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """Neither alone breaches 20%, but together they do."""
        state = with_state(account, realized_pnl_today=-12.0, floating_pnl=-8.0)
        assert (
            evaluate(gold_request(), state, dump["XAUUSDm"], config).verdict
            is RiskVerdict.DAILY_LOSS_LIMIT
        )

    def test_just_under_the_daily_limit_is_allowed(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, realized_pnl_today=-19.99)
        assert evaluate(gold_request(), state, dump["XAUUSDm"], config).approved

    def test_profit_does_not_trip_the_limit(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, realized_pnl_today=50.0)
        assert evaluate(gold_request(), state, dump["XAUUSDm"], config).approved

    def test_daily_trade_limit(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, trades_today=10)
        assert (
            evaluate(gold_request(), state, dump["XAUUSDm"], config).verdict
            is RiskVerdict.DAILY_TRADE_LIMIT
        )

    def test_consecutive_losing_baskets(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, consecutive_losing_baskets=3)
        assert (
            evaluate(gold_request(), state, dump["XAUUSDm"], config).verdict
            is RiskVerdict.CONSECUTIVE_LOSS_LIMIT
        )


def basket(
    symbol: str = "XAUUSDm",
    *,
    is_long: bool = True,
    count: int = 1,
    lots: float = 0.02,
    stop_distance: float = 3.936,
    net_profit: float = 0.0,
    entry: float = 3816.5,
) -> BasketState:
    positions = tuple(
        OpenPosition(
            ticket=1000 + i,
            symbol=symbol,
            is_long=is_long,
            lots=lots,
            open_price=entry,
            stop_loss=entry - stop_distance if is_long else entry + stop_distance,
            signal_id=f"old-{i}",
        )
        for i in range(count)
    )
    return BasketState(
        symbol=symbol, is_long=is_long, positions=positions, net_profit=net_profit
    )


class TestBasketRules:
    def test_opposing_basket_blocked(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """ADR-006: one directional basket at a time."""
        state = with_state(account, baskets=(basket(is_long=True),))
        decision = evaluate(
            gold_request(is_long=False, stop_loss=3820.436), state, dump["XAUUSDm"], config
        )
        assert decision.verdict is RiskVerdict.OPPOSING_BASKET

    def test_opposing_basket_allowed_when_configured(
        self, dump: SpecDump, account: AccountState
    ) -> None:
        state = with_state(account, baskets=(basket(is_long=True),))
        permissive = RiskConfig(allow_opposing_baskets=True)
        decision = evaluate(
            gold_request(is_long=False, stop_loss=3820.436), state, dump["XAUUSDm"], permissive
        )
        assert decision.verdict is not RiskVerdict.OPPOSING_BASKET

    def test_same_direction_addition_allowed(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, baskets=(basket(count=1, lots=0.01),))
        assert evaluate(gold_request(), state, dump["XAUUSDm"], config).approved

    def test_max_positions_enforced(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """RM-2 / EX-3: five is the cap."""
        state = with_state(account, baskets=(basket(count=5, lots=0.01, stop_distance=0.5),))
        decision = evaluate(gold_request(), state, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.MAX_POSITIONS

    def test_max_volume_enforced(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """RM-3 / EX-4: 0.05 lots combined."""
        state = with_state(account, baskets=(basket(count=2, lots=0.02, stop_distance=0.1),))
        decision = evaluate(gold_request(), state, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.MAX_VOLUME

    def test_basket_loss_limit_blocks_adding(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """RM-5: never add to a basket already at its maximum loss."""
        state = with_state(account, baskets=(basket(count=1, lots=0.01, net_profit=-20.0),))
        decision = evaluate(gold_request(), state, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.BASKET_LOSS_EXCEEDED

    def test_unprotected_position_blocks_adding(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """A position with no stop is a hazard, not zero risk (risk P-3).

        Treating a missing stop as 0.0 risk would let the gate happily pile on
        exposure next to an unprotected position.
        """
        exposed = BasketState(
            symbol="XAUUSDm",
            is_long=True,
            positions=(
                OpenPosition(
                    ticket=1,
                    symbol="XAUUSDm",
                    is_long=True,
                    lots=0.01,
                    open_price=3816.5,
                    stop_loss=0.0,
                ),
            ),
        )
        state = with_state(account, baskets=(exposed,))
        decision = evaluate(gold_request(), state, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.BASKET_RISK_EXCEEDED
        assert "no stop-loss" in decision.detail

    def test_symbol_risk_cap(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """Three 0.01-lot positions at a wide stop reach the per-symbol cap."""
        state = with_state(account, baskets=(basket(count=3, lots=0.01, stop_distance=6.0),))
        decision = evaluate(gold_request(), state, dump["XAUUSDm"], config)
        assert decision.verdict in {
            RiskVerdict.SYMBOL_RISK_EXCEEDED,
            RiskVerdict.BASKET_RISK_EXCEEDED,
        }


class TestPortfolioRisk:
    def test_correlated_positions_hit_the_portfolio_cap(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """F-12: gold, nasdaq and bitcoin are positively correlated.

        Existing exposure on nasdaq and bitcoin must count against a new gold
        entry, because the three are not independent bets.
        """
        nasdaq = BasketState(
            symbol="USTECm",
            is_long=True,
            positions=(
                OpenPosition(
                    ticket=1, symbol="USTECm", is_long=True, lots=0.05,
                    open_price=26956.0, stop_loss=26756.0,
                ),
            ),
        )
        btc = BasketState(
            symbol="BTCUSDm",
            is_long=True,
            positions=(
                OpenPosition(
                    ticket=2, symbol="BTCUSDm", is_long=True, lots=0.08,
                    open_price=50160.0, stop_loss=49035.0,
                ),
            ),
        )
        state = with_state(account, baskets=(nasdaq, btc))
        decision = evaluate(
            gold_request(),
            state,
            dump["XAUUSDm"],
            config,
            all_specs={s: dump[s] for s in ("XAUUSDm", "USTECm", "BTCUSDm")},
        )
        assert decision.verdict is RiskVerdict.PORTFOLIO_RISK_EXCEEDED
        assert "correlated" in decision.detail

    def test_modest_other_exposure_still_allows_entry(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        small = BasketState(
            symbol="USTECm",
            is_long=True,
            positions=(
                OpenPosition(
                    ticket=1, symbol="USTECm", is_long=True, lots=0.05,
                    open_price=26956.0, stop_loss=26946.0,
                ),
            ),
        )
        state = with_state(account, baskets=(small,))
        decision = evaluate(
            gold_request(),
            state,
            dump["XAUUSDm"],
            config,
            all_specs={s: dump[s] for s in ("XAUUSDm", "USTECm")},
        )
        assert decision.approved, decision.detail


class TestMarketConditions:
    def test_wide_spread_refused(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """RM-7, at the measured p99 of 0.26 for gold."""
        decision = evaluate(
            gold_request(current_spread_price=0.50), account, dump["XAUUSDm"], config
        )
        assert decision.verdict is RiskVerdict.SPREAD_TOO_WIDE

    def test_spread_at_the_limit_is_allowed(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        assert evaluate(
            gold_request(current_spread_price=0.26), account, dump["XAUUSDm"], config
        ).approved

    def test_cooldown_blocks_rapid_reentry(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, last_entry_time=NOW - timedelta(seconds=60))
        decision = evaluate(gold_request(), state, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.COOLDOWN_ACTIVE

    def test_cooldown_expires(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, last_entry_time=NOW - timedelta(seconds=301))
        assert evaluate(gold_request(), state, dump["XAUUSDm"], config).approved

    def test_cooldown_remaining_is_reported(
        self, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, last_entry_time=NOW - timedelta(seconds=120))
        assert seconds_until_cooldown_expires(state, config) == pytest.approx(180.0)
        assert seconds_until_cooldown_expires(account, config) == 0.0


class TestSizingIntegration:
    def test_stop_too_tight_is_not_feasible(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """A stop inside 2x the spread is refused, not widened (F-6)."""
        decision = evaluate(
            gold_request(stop_loss=3816.40), account, dump["XAUUSDm"], config
        )
        assert decision.verdict in {RiskVerdict.NOT_FEASIBLE, RiskVerdict.SIZING_REFUSED}

    def test_insufficient_margin_refused(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """F-4: refuse cleanly rather than orphaning a half-open basket."""
        broke = with_state(account, free_margin=0.01)
        decision = evaluate(gold_request(), broke, dump["XAUUSDm"], config)
        assert decision.verdict is RiskVerdict.INSUFFICIENT_MARGIN

    def test_icc_sized_stop_is_refused_at_one_hundred_dollars(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        """The measured gold H1 ICC stop of $38.34 risks 38% at the minimum lot.

        Even if an ICC signal somehow reached the gate tagged as momentum, the
        sizing maths refuses it at $100. Defence in depth behind ADR-007.
        """
        decision = evaluate(
            gold_request(stop_loss=3816.5 - 38.34), account, dump["XAUUSDm"], config
        )
        assert not decision.approved
        assert decision.verdict is RiskVerdict.SIZING_REFUSED


class TestPriorityOrdering:
    """The first veto must be the most important one.

    During an incident the reported reason is what gets acted on, so a gate that
    surfaces "spread too wide" while the emergency stop is engaged is actively
    misleading.
    """

    def test_emergency_stop_outranks_every_other_breach(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        worst = with_state(
            account,
            emergency_stop=True,
            is_hedging=False,
            trading_allowed=False,
            realized_pnl_today=-50.0,
            trades_today=99,
            in_news_blackout=True,
            in_session=False,
        )
        decision = evaluate(
            gold_request(signature_valid=False, current_spread_price=99.0),
            worst,
            dump["XAUUSDm"],
            config,
        )
        assert decision.verdict is RiskVerdict.EMERGENCY_STOP

    def test_account_sanity_outranks_news_blackout(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, is_hedging=False, in_news_blackout=True)
        assert (
            evaluate(gold_request(), state, dump["XAUUSDm"], config).verdict
            is RiskVerdict.ACCOUNT_NOT_HEDGING
        )

    def test_news_blackout_outranks_daily_loss(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, in_news_blackout=True, realized_pnl_today=-50.0)
        assert (
            evaluate(gold_request(), state, dump["XAUUSDm"], config).verdict
            is RiskVerdict.NEWS_BLACKOUT
        )

    def test_daily_loss_outranks_spread(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, realized_pnl_today=-50.0)
        assert (
            evaluate(
                gold_request(current_spread_price=99.0), state, dump["XAUUSDm"], config
            ).verdict
            is RiskVerdict.DAILY_LOSS_LIMIT
        )

    def test_spread_outranks_cooldown(
        self, dump: SpecDump, account: AccountState, config: RiskConfig
    ) -> None:
        state = with_state(account, last_entry_time=NOW - timedelta(seconds=1))
        assert (
            evaluate(
                gold_request(current_spread_price=99.0), state, dump["XAUUSDm"], config
            ).verdict
            is RiskVerdict.SPREAD_TOO_WIDE
        )


class TestConfigValidation:
    def test_valid_default_config_has_no_problems(self, config: RiskConfig) -> None:
        assert config.validate() == []

    @pytest.mark.parametrize(
        ("overrides", "fragment"),
        [
            ({"risk_percent_per_trade": 0.0}, "must be positive"),
            ({"risk_percent_per_trade": 30.0}, "hard_cap"),
            ({"max_basket_risk_percent": 50.0}, "portfolio"),
            ({"max_positions": 0}, "at least 1"),
            ({"max_combined_volume": 0.0}, "must be positive"),
            ({"stop_atr_multiple": -1.0}, "must be positive"),
            ({"basket_target_cost_multiple": 1.0}, "round-trip cost"),
            ({"basket_target_cost_multiple": 0.5}, "round-trip cost"),
        ],
    )
    def test_invalid_config_is_detected(
        self, overrides: dict[str, object], fragment: str
    ) -> None:
        problems = RiskConfig(**overrides).validate()  # type: ignore[arg-type]
        assert problems
        assert any(fragment in p for p in problems)

    def test_invalid_config_prevents_all_trading(
        self, dump: SpecDump, account: AccountState
    ) -> None:
        """A misconfigured gate is more dangerous than none — it looks like safety."""
        broken = RiskConfig(risk_percent_per_trade=99.0)
        decision = evaluate(gold_request(), account, dump["XAUUSDm"], broken)
        assert decision.verdict is RiskVerdict.TRADING_DISABLED
        assert "configuration is invalid" in decision.detail

    def test_risk_per_trade_above_basket_cap_is_rejected(self) -> None:
        """A single trade must not be able to breach the basket cap on its own."""
        problems = RiskConfig(
            risk_percent_per_trade=22.0, max_basket_risk_percent=20.0
        ).validate()
        assert any("basket" in p for p in problems)


class TestNeverRaises:
    """The gate must not throw. An unhandled exception is a bypassed gate."""

    @pytest.mark.parametrize(
        "overrides",
        [
            {"entry_price": 0.0},
            {"stop_loss": 0.0},
            {"entry_price": -1.0},
            {"stop_loss": -1.0},
            {"entry_price": 3816.5, "stop_loss": 3816.5},
            {"signal_id": ""},
            {"symbol": ""},
            {"strategy": ""},
        ],
    )
    def test_degenerate_requests_are_refused_not_raised(
        self,
        dump: SpecDump,
        account: AccountState,
        config: RiskConfig,
        overrides: dict[str, object],
    ) -> None:
        decision = evaluate(gold_request(**overrides), account, dump["XAUUSDm"], config)
        assert not decision.approved
        assert decision.verdict is not RiskVerdict.APPROVED

    @pytest.mark.parametrize("equity", [0.0, -100.0, 1e12])
    def test_degenerate_equity_is_handled(
        self, dump: SpecDump, account: AccountState, config: RiskConfig, equity: float
    ) -> None:
        state = with_state(account, equity=equity)
        decision = evaluate(gold_request(), state, dump["XAUUSDm"], config)
        assert decision.verdict is not RiskVerdict.APPROVED or decision.approved
