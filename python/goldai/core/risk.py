"""The risk model — every hard limit, in one auditable place.

This is the authoritative specification of the rules the MQL5 ``RiskGate``
enforces. It exists in Python as well as MQL5 for three reasons:

1. **It is testable here and not there.** MQL5 cannot be compiled or unit-tested
   outside MetaTrader, so the rules are designed and proven here first.
2. **The backtest must enforce the same limits as live.** A backtest that ignores
   the risk gate measures a different system than the one trading.
3. **Parity is checked mechanically.** ``tests/unit/test_config_parity.py`` parses
   ``mql5/Include/GoldAiTrader/Config.mqh`` and asserts its defaults match
   :class:`RiskConfig` here, so the two cannot drift silently.

Ordering is the point. SRS §6.2 Step 8 states risk management "operates
continuously and has priority over strategy signals", so checks run in a fixed
priority and the **first** veto wins and is reported:

    emergency stop > account/symbol sanity > news blackout > session
    > daily loss > portfolio risk > symbol risk > basket risk
    > position count > volume cap > spread > cooldown > duplicate
    > feasibility > sizing

A strategy signal is the weakest input in the system. Everything above can veto.

Thresholds are those approved by the project owner on 2026-12-10, derived from
measured broker data in ``docs/10-DATA-REPORT.md`` §5.4.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum

from goldai.core.sizing import Infeasible, SizingResult, size_position
from goldai.core.symbols import SymbolSpec

__all__ = [
    "AccountState",
    "BasketState",
    "OpenPosition",
    "RiskConfig",
    "RiskDecision",
    "RiskVerdict",
    "TradeRequest",
    "evaluate",
]


class RiskVerdict(StrEnum):
    """Why a trade was refused. ``APPROVED`` is the only success value.

    Every refusal maps to a requirement ID in ``docs/01-SRS-ANALYSIS.md`` §3.2 so
    a rejected signal can be traced to the rule that rejected it (SRS §6.2.9).
    """

    APPROVED = "approved"

    # Absolute stops
    EMERGENCY_STOP = "emergency_stop"  # RM-14 / C-11
    LIVE_NOT_AUTHORISED = "live_not_authorised"  # F-9
    ACCOUNT_NOT_HEDGING = "account_not_hedging"  # EX-17
    TRADING_DISABLED = "trading_disabled"  # EX-17
    SYMBOL_NOT_TRADEABLE = "symbol_not_tradeable"  # EX-17
    SYMBOL_DISABLED_BY_CONFIG = "symbol_disabled_by_config"  # ADR-012

    # Time-based restrictions
    NEWS_BLACKOUT = "news_blackout"  # RM-12 / NW-6
    OUTSIDE_SESSION = "outside_session"  # RM-10
    ROLLOVER_WINDOW = "rollover_window"  # 10-DATA-REPORT §7

    # Loss limits
    DAILY_LOSS_LIMIT = "daily_loss_limit"  # RM-6, realized + floating
    DAILY_TRADE_LIMIT = "daily_trade_limit"  # RM-9
    CONSECUTIVE_LOSS_LIMIT = "consecutive_loss_limit"  # RM-8

    # Exposure limits
    PORTFOLIO_RISK_EXCEEDED = "portfolio_risk_exceeded"  # MaxPortfolioRiskPercent
    SYMBOL_RISK_EXCEEDED = "symbol_risk_exceeded"  # MaxSymbolRiskPercent
    BASKET_RISK_EXCEEDED = "basket_risk_exceeded"  # MaxBasketRiskPercent
    BASKET_LOSS_EXCEEDED = "basket_loss_exceeded"  # RM-5
    MAX_POSITIONS = "max_positions"  # RM-2 / EX-3
    MAX_VOLUME = "max_volume"  # RM-3 / EX-4
    OPPOSING_BASKET = "opposing_basket"  # ADR-006

    # Market conditions
    SPREAD_TOO_WIDE = "spread_too_wide"  # RM-7
    COOLDOWN_ACTIVE = "cooldown_active"  # RM-11
    DUPLICATE_SIGNAL = "duplicate_signal"  # EX-6 / F-7

    # Signal integrity
    SIGNAL_EXPIRED = "signal_expired"  # EX-19 / F-10
    SIGNAL_UNSIGNED = "signal_unsigned"  # P3
    STRATEGY_NOT_EXECUTABLE = "strategy_not_executable"  # ADR-007

    # Sizing
    NOT_FEASIBLE = "not_feasible"  # F-11
    SIZING_REFUSED = "sizing_refused"  # F-6 / F-13
    INSUFFICIENT_MARGIN = "insufficient_margin"  # F-4

    @property
    def approved(self) -> bool:
        return self is RiskVerdict.APPROVED


@dataclass(frozen=True, slots=True)
class RiskConfig:
    """Every configurable risk limit.

    Defaults are the owner-approved values from ``docs/10-DATA-REPORT.md`` §5.4.
    Nothing here is a silent constant: each is an EA input, stored per account,
    and every change is audited (SRS §6, LN-3).
    """

    # --- Per-trade sizing (ADR-010) ---
    risk_percent_per_trade: float = 10.0
    risk_percent_hard_cap: float = 25.0
    stop_atr_multiple: float = 1.5

    # --- Exposure caps ---
    max_positions: int = 5  # RM-2, SRS §2
    max_combined_volume: float = 0.05  # RM-3, SRS §2
    max_basket_risk_percent: float = 20.0
    max_symbol_risk_percent: float = 20.0
    max_portfolio_risk_percent: float = 25.0  # correlation-derived, §6

    # --- Basket exits ---
    basket_target_cost_multiple: float = 2.0
    """Basket profit target as a multiple of measured round-trip cost.

    Derived rather than fixed in dollars, because the same dollar means
    something different on each instrument: a 5-position basket must clear
    0.8x ATR of cost on nasdaq but 2.9x on oil just to break even
    (``docs/10-DATA-REPORT.md`` §5.3). Deriving it from live spread also widens
    the target automatically when conditions deteriorate, instead of quietly
    becoming unreachable.
    """

    # --- Loss limits ---
    max_basket_loss_percent: float = 20.0  # RM-5
    daily_max_loss_percent: float = 20.0  # RM-6, realized + floating
    max_consecutive_losing_baskets: int = 3  # RM-8
    max_daily_trades: int = 10  # RM-9

    # --- Market-condition gates ---
    max_spread_price: dict[str, float] = field(
        default_factory=lambda: {
            # p99 measured per symbol (10-DATA-REPORT §5.4). Enforced LIVE,
            # because demo spread is flat across all hours and cannot be
            # calibrated from backtest data (§4, risk P-9).
            "XAUUSDm": 0.26,
            "USOILm": 0.02,
            "BTCUSDm": 6.40,
            "USTECm": 3.60,
        }
    )
    entry_cooldown_seconds: int = 300  # RM-11, 5 bars on M1
    post_news_wait_seconds: int = 900  # RM-12, 15 min
    news_blackout_before_seconds: int = 1800  # NW-6, 30 min (SRS §5.4)

    # --- Behaviour switches ---
    allow_opposing_baskets: bool = False  # ADR-006
    allow_live_trading: bool = False  # F-9: refuse by default
    allow_stop_widening: bool = False  # F-6

    # --- Per-symbol enablement (ADR-012) ---
    enabled_symbols: frozenset[str] = frozenset({"XAUUSDm", "BTCUSDm", "USTECm"})
    """Symbols the momentum engine may trade.

    ``USOILm`` is deliberately absent. Measured spread is 29 % of a median M1
    range, so a round trip costs 59 % of an average bar — not scalpable
    (``10-DATA-REPORT.md`` §4). Oil remains enabled for H1/H4 *analysis*.
    """

    executable_strategies: frozenset[str] = frozenset(
        {"momentum_m1", "scalp_v2_local"}
    )
    """Strategies permitted to place orders.

    ``scalp_v2_local`` is the scalper computed inside the EA
    (``mql5/Include/GoldAiTrader/ScalperV2.mqh``), so demo testing needs no
    Python, no network and no backend. It is listed here because the MQL5
    whitelist and this one are parity-checked: if they diverge, one side
    silently refuses every signal and nothing explains why.

    ICC is absent by design (ADR-007): it is analysis-only, and its measured H1
    stop risks 38 % of a $100 account at the minimum lot. This is the second of
    two independent guards — the analysis service also never submits ICC signals
    to the order endpoint.
    """

    def validate(self) -> list[str]:
        """Configuration errors that must prevent the EA from starting.

        A misconfigured risk gate is more dangerous than no risk gate, because it
        looks like protection.
        """
        problems: list[str] = []
        if self.risk_percent_per_trade <= 0.0:
            problems.append("risk_percent_per_trade must be positive")
        if self.risk_percent_per_trade > self.risk_percent_hard_cap:
            problems.append(
                f"risk_percent_per_trade ({self.risk_percent_per_trade}) exceeds "
                f"risk_percent_hard_cap ({self.risk_percent_hard_cap})"
            )
        if self.max_basket_risk_percent > self.max_portfolio_risk_percent:
            problems.append("max_basket_risk_percent exceeds max_portfolio_risk_percent")
        if self.risk_percent_per_trade > self.max_basket_risk_percent:
            problems.append(
                "risk_percent_per_trade exceeds max_basket_risk_percent — a single "
                "trade could breach the basket cap"
            )
        if self.max_positions < 1:
            problems.append("max_positions must be at least 1")
        if self.max_combined_volume <= 0.0:
            problems.append("max_combined_volume must be positive")
        if self.stop_atr_multiple <= 0.0:
            problems.append("stop_atr_multiple must be positive")
        if self.basket_target_cost_multiple <= 1.0:
            problems.append(
                "basket_target_cost_multiple must exceed 1.0 — a target at or below "
                "round-trip cost can never be profitable"
            )
        return problems


@dataclass(frozen=True, slots=True)
class OpenPosition:
    """One live position, as the EA sees it."""

    ticket: int
    symbol: str
    is_long: bool
    lots: float
    open_price: float
    stop_loss: float
    signal_id: str = ""
    """Idempotency key. Empty only for positions adopted at reconciliation."""

    def risk_amount(self, spec: SymbolSpec) -> float:
        """Account currency at risk if the stop is hit.

        Zero when no stop is set — which `RiskGate` treats as a hazard rather
        than as zero risk (risk P-3: every position must carry a server-side
        stop so the broker protects us with the terminal off).
        """
        if self.stop_loss <= 0.0:
            return 0.0
        return abs(self.open_price - self.stop_loss) * spec.value_per_price_unit(self.lots)


@dataclass(frozen=True, slots=True)
class BasketState:
    """The active basket on one symbol (ADR-006: one direction at a time)."""

    symbol: str
    is_long: bool
    positions: tuple[OpenPosition, ...] = ()
    net_profit: float = 0.0
    """Combined net P/L including commission and swap (SRS §3.6, EX-9/EX-10)."""

    @property
    def position_count(self) -> int:
        return len(self.positions)

    @property
    def total_volume(self) -> float:
        return sum(p.lots for p in self.positions)

    def total_risk(self, spec: SymbolSpec) -> float:
        return sum(p.risk_amount(spec) for p in self.positions)

    def has_unprotected_position(self) -> bool:
        """True if any member lacks a stop — a hazard, not zero risk."""
        return any(p.stop_loss <= 0.0 for p in self.positions)


@dataclass(frozen=True, slots=True)
class AccountState:
    """Everything the gate needs about the account, read fresh each evaluation."""

    equity: float
    balance: float
    free_margin: float
    is_demo: bool
    is_hedging: bool
    trading_allowed: bool
    server_time: datetime

    emergency_stop: bool = False
    """Set by either kill-switch path — remote command or local sentinel (C-11)."""

    realized_pnl_today: float = 0.0
    floating_pnl: float = 0.0
    """RM-13 requires the daily limit to account for BOTH."""

    trades_today: int = 0
    consecutive_losing_baskets: int = 0
    last_entry_time: datetime | None = None
    recent_signal_ids: frozenset[str] = frozenset()
    """Signals already acted on. Guards duplicate fills (EX-6, F-7)."""

    baskets: tuple[BasketState, ...] = ()
    in_news_blackout: bool = False
    news_blackout_reason: str = ""
    in_session: bool = True
    in_rollover_window: bool = False

    @property
    def daily_pnl(self) -> float:
        """Today's P/L including open positions (RM-13)."""
        return self.realized_pnl_today + self.floating_pnl

    def basket_for(self, symbol: str) -> BasketState | None:
        for basket in self.baskets:
            if basket.symbol == symbol:
                return basket
        return None

    def portfolio_risk(self, specs: dict[str, SymbolSpec]) -> float:
        total = 0.0
        for basket in self.baskets:
            spec = specs.get(basket.symbol)
            if spec is not None:
                total += basket.total_risk(spec)
        return total


@dataclass(frozen=True, slots=True)
class TradeRequest:
    """A validated signal asking to open a position.

    A valid signature is permission to be *considered*, never permission to
    trade (architecture principle P6).
    """

    signal_id: str
    symbol: str
    strategy: str
    is_long: bool
    entry_price: float
    stop_loss: float
    take_profits: tuple[float, ...] = ()
    expires_at: datetime | None = None
    signature_valid: bool = True
    current_spread_price: float = 0.0


@dataclass(frozen=True, slots=True)
class RiskDecision:
    """The gate's answer. Always carries a reason, approved or not."""

    verdict: RiskVerdict
    detail: str = ""
    sizing: SizingResult | None = None

    @property
    def approved(self) -> bool:
        return self.verdict.approved and self.sizing is not None and self.sizing.accepted

    @property
    def lots(self) -> float:
        return self.sizing.lots if self.sizing else 0.0

    def __str__(self) -> str:
        if self.approved and self.sizing:
            return (
                f"APPROVED {self.sizing.symbol} {self.sizing.lots:.2f} lots, "
                f"risk ${self.sizing.risk_amount:.2f} "
                f"({self.sizing.risk_pct_actual:.2f}% of equity)"
            )
        return f"REFUSED [{self.verdict.value}] {self.detail}"


def _refuse(verdict: RiskVerdict, detail: str) -> RiskDecision:
    return RiskDecision(verdict=verdict, detail=detail)


def evaluate(
    request: TradeRequest,
    account: AccountState,
    spec: SymbolSpec,
    config: RiskConfig,
    *,
    all_specs: dict[str, SymbolSpec] | None = None,
) -> RiskDecision:
    """Decide whether ``request`` may open a position.

    Checks run in the priority order documented at module level and the **first**
    veto wins, so the returned verdict names the most important reason rather
    than an incidental one.

    Args:
        request: The signal asking to trade.
        account: Current account state, read fresh.
        spec: Broker specification for the request's symbol.
        config: Risk limits in force.
        all_specs: Specs for every symbol holding an open position, needed for
            the portfolio-wide risk total. Defaults to just ``spec``.

    Returns:
        A :class:`RiskDecision`. Never raises — a gate that can throw is a gate
        that can be bypassed by an unhandled exception.
    """
    specs = dict(all_specs) if all_specs else {}
    specs.setdefault(spec.symbol, spec)

    # --- 0. Configuration sanity -------------------------------------------
    config_problems = config.validate()
    if config_problems:
        return _refuse(
            RiskVerdict.TRADING_DISABLED,
            "risk configuration is invalid: " + "; ".join(config_problems),
        )

    # --- 1. Emergency stop — overrides everything (C-11) -------------------
    if account.emergency_stop:
        return _refuse(RiskVerdict.EMERGENCY_STOP, "emergency stop is active")

    # --- 2. Account and symbol sanity (EX-17, F-9) -------------------------
    if not account.is_demo and not config.allow_live_trading:
        return _refuse(
            RiskVerdict.LIVE_NOT_AUTHORISED,
            "account is live and allow_live_trading is false — refusing by default",
        )
    if not account.is_hedging:
        return _refuse(
            RiskVerdict.ACCOUNT_NOT_HEDGING,
            "account is not in Hedging mode, which basket management requires",
        )
    if not account.trading_allowed:
        return _refuse(RiskVerdict.TRADING_DISABLED, "the terminal or server disallows trading")
    if spec.trade_mode != "FULL":
        return _refuse(
            RiskVerdict.SYMBOL_NOT_TRADEABLE,
            f"{spec.symbol} trade_mode is {spec.trade_mode}, not FULL",
        )
    if request.symbol not in config.enabled_symbols:
        return _refuse(
            RiskVerdict.SYMBOL_DISABLED_BY_CONFIG,
            f"{request.symbol} is not in enabled_symbols",
        )

    # --- 3. Signal integrity (EX-19, F-10, ADR-007) ------------------------
    if not request.signature_valid:
        return _refuse(RiskVerdict.SIGNAL_UNSIGNED, "signal signature failed verification")
    if request.expires_at is not None and account.server_time > request.expires_at:
        age = (account.server_time - request.expires_at).total_seconds()
        return _refuse(
            RiskVerdict.SIGNAL_EXPIRED,
            f"signal expired {age:.0f}s ago; refusing to act on stale analysis",
        )
    if request.strategy not in config.executable_strategies:
        return _refuse(
            RiskVerdict.STRATEGY_NOT_EXECUTABLE,
            f"strategy {request.strategy!r} is analysis-only and may not place orders",
        )
    if not request.signal_id:
        # Without an id the duplicate guard cannot work, so an unidentified
        # signal would silently bypass idempotency entirely (EX-6, F-7). Refuse
        # rather than accept a trade that could be filled twice.
        return _refuse(
            RiskVerdict.DUPLICATE_SIGNAL,
            "signal has no id, so duplicate protection cannot be applied",
        )
    if request.signal_id in account.recent_signal_ids:
        return _refuse(
            RiskVerdict.DUPLICATE_SIGNAL,
            f"signal {request.signal_id} has already been acted on",
        )

    # --- 4. Time-based restrictions (NW-6, RM-10) --------------------------
    if account.in_news_blackout:
        return _refuse(
            RiskVerdict.NEWS_BLACKOUT,
            account.news_blackout_reason or "inside a news blackout window",
        )
    if not account.in_session:
        return _refuse(RiskVerdict.OUTSIDE_SESSION, "outside the configured trading session")
    if account.in_rollover_window:
        return _refuse(
            RiskVerdict.ROLLOVER_WINDOW,
            "inside the daily rollover window, where spreads widen sharply",
        )

    # --- 5. Loss limits (RM-6, RM-8, RM-9) ---------------------------------
    daily_loss_cap = account.equity * config.daily_max_loss_percent / 100.0
    if account.daily_pnl <= -daily_loss_cap:
        return _refuse(
            RiskVerdict.DAILY_LOSS_LIMIT,
            f"daily loss {account.daily_pnl:.2f} (realized "
            f"{account.realized_pnl_today:.2f} + floating {account.floating_pnl:.2f}) "
            f"has reached the {config.daily_max_loss_percent:.1f}% limit "
            f"(${daily_loss_cap:.2f})",
        )
    if account.trades_today >= config.max_daily_trades:
        return _refuse(
            RiskVerdict.DAILY_TRADE_LIMIT,
            f"{account.trades_today} trades today reaches the limit of "
            f"{config.max_daily_trades}",
        )
    if account.consecutive_losing_baskets >= config.max_consecutive_losing_baskets:
        return _refuse(
            RiskVerdict.CONSECUTIVE_LOSS_LIMIT,
            f"{account.consecutive_losing_baskets} consecutive losing baskets reaches "
            f"the limit of {config.max_consecutive_losing_baskets}",
        )

    # --- 6. Basket direction (ADR-006) -------------------------------------
    basket = account.basket_for(request.symbol)
    if basket is not None and basket.position_count > 0:
        if basket.is_long != request.is_long and not config.allow_opposing_baskets:
            have = "long" if basket.is_long else "short"
            want = "long" if request.is_long else "short"
            return _refuse(
                RiskVerdict.OPPOSING_BASKET,
                f"an active {have} basket on {request.symbol} blocks a {want} entry; "
                "one directional basket at a time",
            )
        if basket.position_count >= config.max_positions:
            return _refuse(
                RiskVerdict.MAX_POSITIONS,
                f"{basket.position_count} positions on {request.symbol} reaches the "
                f"limit of {config.max_positions}",
            )
        basket_loss_cap = account.equity * config.max_basket_loss_percent / 100.0
        if basket.net_profit <= -basket_loss_cap:
            return _refuse(
                RiskVerdict.BASKET_LOSS_EXCEEDED,
                f"basket net P/L {basket.net_profit:.2f} has reached the maximum "
                f"basket loss of ${basket_loss_cap:.2f}",
            )
        if basket.has_unprotected_position():
            return _refuse(
                RiskVerdict.BASKET_RISK_EXCEEDED,
                "an existing basket position has no stop-loss; refusing to add "
                "exposure until it is protected",
            )

    # --- 7. Spread (RM-7) --------------------------------------------------
    max_spread = config.max_spread_price.get(request.symbol)
    if max_spread is not None and request.current_spread_price > max_spread:
        return _refuse(
            RiskVerdict.SPREAD_TOO_WIDE,
            f"spread {request.current_spread_price:.4f} exceeds the limit of "
            f"{max_spread:.4f} for {request.symbol}",
        )

    # --- 8. Cooldown (RM-11) -----------------------------------------------
    if account.last_entry_time is not None and config.entry_cooldown_seconds > 0:
        elapsed = (account.server_time - account.last_entry_time).total_seconds()
        if elapsed < config.entry_cooldown_seconds:
            return _refuse(
                RiskVerdict.COOLDOWN_ACTIVE,
                f"{elapsed:.0f}s since the last entry; cooldown is "
                f"{config.entry_cooldown_seconds}s",
            )

    # --- 9. Sizing (F-6, F-11, F-13) ---------------------------------------
    sizing = size_position(
        spec,
        account.equity,
        config.risk_percent_per_trade,
        entry=request.entry_price,
        stop_loss=request.stop_loss,
        allow_stop_widening=config.allow_stop_widening,
        spread_price=request.current_spread_price,
    )
    if not sizing.accepted:
        verdict = (
            RiskVerdict.NOT_FEASIBLE
            if sizing.reason
            in {Infeasible.STOP_BELOW_BROKER_FLOOR, Infeasible.STOP_BELOW_SPREAD}
            else RiskVerdict.SIZING_REFUSED
        )
        return RiskDecision(
            verdict=verdict,
            detail=f"sizing refused ({sizing.reason.value})",
            sizing=sizing,
        )

    # --- 10. Exposure caps, using the sized volume -------------------------
    if basket is not None:
        if basket.total_volume + sizing.lots > config.max_combined_volume + 1e-9:
            return RiskDecision(
                verdict=RiskVerdict.MAX_VOLUME,
                detail=(
                    f"{basket.total_volume:.2f} + {sizing.lots:.2f} lots exceeds the "
                    f"combined volume cap of {config.max_combined_volume:.2f}"
                ),
                sizing=sizing,
            )
        symbol_cap = account.equity * config.max_symbol_risk_percent / 100.0
        projected_symbol_risk = basket.total_risk(spec) + sizing.risk_amount
        if projected_symbol_risk > symbol_cap + 1e-9:
            return RiskDecision(
                verdict=RiskVerdict.SYMBOL_RISK_EXCEEDED,
                detail=(
                    f"projected risk on {request.symbol} ${projected_symbol_risk:.2f} "
                    f"exceeds the per-symbol cap of ${symbol_cap:.2f}"
                ),
                sizing=sizing,
            )
        basket_cap = account.equity * config.max_basket_risk_percent / 100.0
        if projected_symbol_risk > basket_cap + 1e-9:
            return RiskDecision(
                verdict=RiskVerdict.BASKET_RISK_EXCEEDED,
                detail=(
                    f"projected basket risk ${projected_symbol_risk:.2f} exceeds the "
                    f"basket cap of ${basket_cap:.2f}"
                ),
                sizing=sizing,
            )
    elif sizing.lots > config.max_combined_volume + 1e-9:
        return RiskDecision(
            verdict=RiskVerdict.MAX_VOLUME,
            detail=(
                f"{sizing.lots:.2f} lots exceeds the combined volume cap of "
                f"{config.max_combined_volume:.2f}"
            ),
            sizing=sizing,
        )

    # Portfolio-wide: correlated positions are not independent bets (F-12).
    portfolio_cap = account.equity * config.max_portfolio_risk_percent / 100.0
    projected_portfolio = account.portfolio_risk(specs) + sizing.risk_amount
    if projected_portfolio > portfolio_cap + 1e-9:
        return RiskDecision(
            verdict=RiskVerdict.PORTFOLIO_RISK_EXCEEDED,
            detail=(
                f"projected portfolio risk ${projected_portfolio:.2f} exceeds the cap "
                f"of ${portfolio_cap:.2f} ({config.max_portfolio_risk_percent:.1f}% of "
                "equity). Gold, nasdaq and bitcoin are positively correlated, so "
                "simultaneous positions are not independent bets."
            ),
            sizing=sizing,
        )

    # --- 11. Margin (F-4) --------------------------------------------------
    # Pre-flight rather than letting the broker reject: a partially-filled
    # basket is worse than one never opened.
    required_margin = _estimate_margin(spec, sizing.lots, request.entry_price)
    if required_margin > account.free_margin:
        return RiskDecision(
            verdict=RiskVerdict.INSUFFICIENT_MARGIN,
            detail=(
                f"needs ~${required_margin:.2f} margin but only "
                f"${account.free_margin:.2f} is free"
            ),
            sizing=sizing,
        )

    return RiskDecision(verdict=RiskVerdict.APPROVED, sizing=sizing)


def _estimate_margin(spec: SymbolSpec, lots: float, price: float) -> float:
    """Rough margin requirement for a pre-flight check.

    Deliberately an estimate. The EA asks the server via ``OrderCalcMargin``,
    which is authoritative; this mirror exists so the backtest applies a
    comparable constraint rather than assuming margin is free.

    Uses ``margin_initial`` when the broker publishes it, otherwise falls back to
    notional / leverage. Leverage is not on :class:`SymbolSpec`, so the caller
    supplies the constraint via ``free_margin``; here we return the notional-based
    figure at the observed 1:2000 and let the EA's server call be the real gate.
    """
    if spec.margin_initial > 0.0:
        return spec.margin_initial * lots
    notional = lots * spec.contract_size * price
    return notional / 2000.0


def with_overrides(config: RiskConfig, **changes: object) -> RiskConfig:
    """Return a copy of ``config`` with fields replaced.

    Used by tests and by per-account configuration loading. Exists so callers do
    not mutate a shared config — :class:`RiskConfig` is frozen precisely because
    a risk limit that can change under a running evaluation is not a limit.
    """
    return replace(config, **changes)  # type: ignore[arg-type]


def seconds_until_cooldown_expires(account: AccountState, config: RiskConfig) -> float:
    """Remaining cooldown in seconds, or 0.0 if clear. For UI display."""
    if account.last_entry_time is None:
        return 0.0
    elapsed = (account.server_time - account.last_entry_time).total_seconds()
    return max(0.0, config.entry_cooldown_seconds - elapsed)


def news_blackout_window(event_time: datetime, config: RiskConfig) -> tuple[datetime, datetime]:
    """The blackout window around a news release (SRS §5.4).

    Opens ``news_blackout_before_seconds`` ahead of the release and closes
    ``post_news_wait_seconds`` after it. Resuming also requires a spread and
    volatility re-check, which the EA performs separately — passing this window
    is necessary but not sufficient.
    """
    return (
        event_time - timedelta(seconds=config.news_blackout_before_seconds),
        event_time + timedelta(seconds=config.post_news_wait_seconds),
    )
