"""Multi-position basket backtest for the scalping engine v2.

Implements the lifecycle in ``docs/specs/scalper-v2-spec.md`` §5-§7: up to five
simultaneous positions, a 60-second minimum hold, a maximum holding time, a
total-drawdown halt, and four exit modes measured against each other.

**Why a separate engine from** :mod:`goldai.backtest.engine`. That one holds one
position at a time, which makes exit modes B, C and D unrepresentable — they are
all statements about a *basket*. Extending it in place would also have changed
the frozen v1 baseline's behaviour, and a baseline that moves is not a baseline
(``11-BACKTEST-REPORT.md`` is pinned by an integration test).

**Everything is decided on NET.** Gross P/L minus spread, commission and swap.
Deciding on gross is how a strategy looks profitable right up until it is
traded, and the measured cost on this account is the binding constraint on the
whole module.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from goldai.analysis.sr_context import HigherTimeframeContext
from goldai.core.candles import Candle
from goldai.core.indicators import Candlestick
from goldai.core.risk import RiskConfig
from goldai.core.sizing import size_position
from goldai.core.symbols import SymbolSpec
from goldai.strategies.momentum_v1 import Side
from goldai.strategies.scalper_v2 import (
    EntryModel,
    ScalperV2Params,
    evaluate_series_v2,
)

__all__ = [
    "BasketResult",
    "ExitMode",
    "ExitReasonV2",
    "OpenPosition",
    "run_basket_backtest",
]


class ExitMode(StrEnum):
    """Spec §7's four approaches."""

    INDIVIDUAL = "A_individual"
    """Each position has its own target and closes independently."""

    BASKET_TARGET = "B_basket_target"
    """Nothing closes until combined net reaches the basket target."""

    MAJORITY_PROFITABLE = "C_majority_profitable"
    """Blue/red. Predicted to fail — see spec §7.1 and the class docstring."""

    HYBRID = "D_hybrid"
    """Individual stops plus a basket-level profit target."""


class ExitReasonV2(StrEnum):
    STOP_LOSS = "stop_loss"
    TAKE_PROFIT = "take_profit"
    BASKET_TARGET = "basket_target"
    BASKET_MAX_LOSS = "basket_max_loss"
    MAJORITY_BLUE = "majority_blue"
    MAX_HOLD = "max_hold"
    DAILY_LOSS_LIMIT = "daily_loss_limit"
    DRAWDOWN_HALT = "drawdown_halt"
    END_OF_DATA = "end_of_data"


#: Exits that the 60-second minimum hold may delay (spec §5).
#:
#: The complement is the important half: emergency stops, the stop-loss, the
#: daily loss limit, the drawdown halt, the basket max loss and the maximum hold
#: are NEVER delayed. The rule in one line — the minimum hold can delay taking a
#: profit; it can never delay limiting a loss.
PROFIT_EXITS: frozenset[ExitReasonV2] = frozenset(
    {
        ExitReasonV2.TAKE_PROFIT,
        ExitReasonV2.BASKET_TARGET,
        ExitReasonV2.MAJORITY_BLUE,
    }
)


@dataclass(frozen=True, slots=True)
class BasketParams:
    """Lifecycle parameters. Spec §10."""

    exit_mode: ExitMode = ExitMode.INDIVIDUAL
    min_hold_seconds: int = 60
    max_hold_minutes: int = 60
    total_drawdown_halt_percent: float = 35.0
    basket_target_r: float = 1.0
    """Basket profit target as a multiple of the summed risk of open positions.

    Expressed in R rather than dollars so it scales with position size and
    across instruments — a fixed dollar target means something different on a
    0.01-lot gold trade than on nasdaq.
    """

    basket_max_loss_r: float = 2.0
    blue_majority_n: int = 3
    max_positions: int = 5
    allow_both_directions: bool = False

    def validate(self) -> list[str]:
        problems: list[str] = []
        if self.min_hold_seconds < 0:
            problems.append("min_hold_seconds cannot be negative")
        if self.max_hold_minutes <= 0:
            problems.append("max_hold_minutes must be positive")
        if not 0.0 < self.total_drawdown_halt_percent <= 100.0:
            problems.append("total_drawdown_halt_percent must be in (0, 100]")
        if self.basket_target_r <= 0:
            problems.append("basket_target_r must be positive")
        if self.basket_max_loss_r <= 0:
            problems.append("basket_max_loss_r must be positive")
        if self.max_positions < 1:
            problems.append("max_positions must be at least 1")
        if not 1 <= self.blue_majority_n <= self.max_positions:
            problems.append("blue_majority_n must be between 1 and max_positions")
        return problems


@dataclass(slots=True)
class OpenPosition:
    side: Side
    lots: float
    entry_price: float
    entry_time: datetime
    stop_loss: float
    take_profit: float
    risk_amount: float
    value_per_price_unit: float

    def gross_at(self, price: float) -> float:
        direction = 1.0 if self.side is Side.BUY else -1.0
        return (price - self.entry_price) * direction * self.value_per_price_unit

    def held_seconds(self, now: datetime) -> float:
        return (now - self.entry_time).total_seconds()


@dataclass(frozen=True, slots=True)
class BasketTrade:
    side: Side
    lots: float
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float
    gross_pnl: float
    costs: float
    exit_reason: ExitReasonV2

    @property
    def net_pnl(self) -> float:
        return self.gross_pnl - self.costs

    @property
    def held_seconds(self) -> float:
        return (self.exit_time - self.entry_time).total_seconds()


@dataclass(slots=True)
class BasketResult:
    symbol: str
    label: str
    exit_mode: ExitMode
    entry_model: EntryModel
    starting_equity: float = 100.0
    ending_equity: float = 100.0
    peak_equity: float = 100.0
    max_drawdown: float = 0.0
    trades: list[BasketTrade] = field(default_factory=list)
    signals_generated: int = 0
    signals_refused_by_risk: int = 0
    signals_refused_by_context: int = 0
    rejection_counts: dict[str, int] = field(default_factory=dict)
    risk_refusal_counts: dict[str, int] = field(default_factory=dict)
    halted_at: datetime | None = None
    """When the total-drawdown halt tripped, if it did. One-way within a run."""

    bars_evaluated: int = 0

    @property
    def closed_trades(self) -> list[BasketTrade]:
        """Excludes positions still open at the end of the data.

        Counting an open position as a result would bias every metric by
        whatever the last bar happened to do.
        """
        return [t for t in self.trades if t.exit_reason is not ExitReasonV2.END_OF_DATA]

    @property
    def net_pnl(self) -> float:
        return sum(t.net_pnl for t in self.closed_trades)

    @property
    def trade_count(self) -> int:
        return len(self.closed_trades)

    @property
    def wins(self) -> int:
        return sum(1 for t in self.closed_trades if t.net_pnl > 0)

    @property
    def win_rate(self) -> float | None:
        return self.wins / self.trade_count if self.trade_count else None

    @property
    def expectancy(self) -> float | None:
        """Net P/L per closed trade — the headline metric (spec §9).

        ``None`` rather than 0.0 when there are no trades, because "no trades"
        and "breakeven" are different findings.
        """
        return self.net_pnl / self.trade_count if self.trade_count else None

    @property
    def max_drawdown_percent(self) -> float:
        return (
            self.max_drawdown / self.peak_equity * 100.0
            if self.peak_equity > 0
            else 0.0
        )

    @property
    def mean_hold_seconds(self) -> float | None:
        closed = self.closed_trades
        if not closed:
            return None
        return sum(t.held_seconds for t in closed) / len(closed)


def _count(counter: dict[str, int], key: str) -> None:
    counter[key] = counter.get(key, 0) + 1


def run_basket_backtest(
    candles: list[Candle],
    spec: SymbolSpec,
    params: ScalperV2Params,
    risk_config: RiskConfig,
    basket: BasketParams,
    *,
    label: str = "in-sample",
    starting_equity: float = 100.0,
    sr_context: HigherTimeframeContext | None = None,
) -> BasketResult:
    """Run scalper v2 over ``candles`` with the configured exit mode.

    Fills happen at the NEXT bar's open, never at the signal bar's close — the
    close is only knowable once the bar has closed (risk S-2). Where a bar
    touches both stop and target, the **stop is assumed first**, the same
    convention v1 used, so the comparison stays fair and ambiguity resolves
    against the strategy.
    """
    problems = basket.validate()
    if problems:
        raise ValueError("invalid BasketParams: " + "; ".join(problems))

    result = BasketResult(
        symbol=spec.symbol,
        label=label,
        exit_mode=basket.exit_mode,
        entry_model=params.entry_model,
        starting_equity=starting_equity,
        ending_equity=starting_equity,
        peak_equity=starting_equity,
    )
    if len(candles) <= params.warmup_bars + 2:
        return result

    bars = [
        Candlestick(open=c.open, high=c.high, low=c.low, close=c.close)
        for c in candles
    ]
    moments = [c.open_time for c in candles]
    spreads = [c.spread * spec.point for c in candles]

    series = evaluate_series_v2(
        bars, moments, params, spread_prices=spreads
    )
    result.bars_evaluated = len(series.signals)
    result.rejection_counts = dict(series.rejection_counts)
    by_index = {s.index: s for s in series.signals if s.fired}
    result.signals_generated = len(by_index)

    equity = starting_equity
    open_positions: list[OpenPosition] = []
    last_entry_time: datetime | None = None
    current_day = candles[params.warmup_bars].open_time.date()
    day_start_equity = equity
    halted = False

    for i in range(params.warmup_bars, len(candles) - 1):
        candle = candles[i]

        if candle.open_time.date() != current_day:
            current_day = candle.open_time.date()
            day_start_equity = equity

        # ---------------------------------------------------- manage the basket
        if open_positions:
            closed, equity = _manage(
                open_positions, candle, spec, basket, equity, day_start_equity,
                risk_config, result,
            )
            for trade in closed:
                result.trades.append(trade)
            result.peak_equity = max(result.peak_equity, equity)
            result.max_drawdown = max(
                result.max_drawdown, result.peak_equity - equity
            )

        # Total-drawdown halt (spec §6). One-way: a halt that resets itself is
        # not a halt. Checked after management so in-flight exits still settle.
        if not halted and result.peak_equity > 0:
            drawdown_pct = (
                (result.peak_equity - equity) / result.peak_equity * 100.0
            )
            if drawdown_pct >= basket.total_drawdown_halt_percent:
                halted = True
                result.halted_at = candle.open_time
        if halted:
            continue

        # ---------------------------------------------------------- new entry
        signal = by_index.get(i)
        if signal is None or signal.side is None:
            continue

        if len(open_positions) >= basket.max_positions:
            _count(result.risk_refusal_counts, "max_positions")
            result.signals_refused_by_risk += 1
            continue

        if (
            not basket.allow_both_directions
            and open_positions
            and open_positions[0].side is not signal.side
        ):
            # ADR-006 / EX-5: one directional basket at a time.
            _count(result.risk_refusal_counts, "opposite_direction")
            result.signals_refused_by_risk += 1
            continue

        if (
            last_entry_time is not None
            and (candle.open_time - last_entry_time).total_seconds()
            < risk_config.entry_cooldown_seconds
        ):
            _count(result.risk_refusal_counts, "cooldown_active")
            result.signals_refused_by_risk += 1
            continue

        spread_price = spreads[i]
        max_spread = risk_config.max_spread_price.get(spec.symbol)
        if max_spread is not None and spread_price > max_spread:
            _count(result.risk_refusal_counts, "spread_too_wide")
            result.signals_refused_by_risk += 1
            continue

        sizing = size_position(
            spec, equity, risk_config.risk_percent_per_trade,
            entry=signal.entry_price, stop_loss=signal.stop_loss,
            spread_price=spread_price,
        )
        if not sizing.accepted:
            _count(result.risk_refusal_counts, sizing.reason.value)
            result.signals_refused_by_risk += 1
            continue

        daily_floor = day_start_equity * (
            1.0 - risk_config.daily_max_loss_percent / 100.0
        )
        if equity <= daily_floor:
            _count(result.risk_refusal_counts, "daily_loss_limit")
            result.signals_refused_by_risk += 1
            continue

        # S/R confirmation (spec §3.2), applied LAST so it only ever removes
        # trades the risk gates already allowed.
        if sr_context is not None and params.entry_model is EntryModel.BREAKOUT_SR:
            sr_context.advance_to(candle.available_at)
            verdict = sr_context.confirms(signal.side.value, signal.entry_price)
            if verdict.blocked:
                result.signals_refused_by_context += 1
                continue

        next_candle = candles[i + 1]
        fill = next_candle.open
        stop_distance = sizing.stop_price_distance
        target_distance = abs(signal.take_profit - signal.entry_price)

        if signal.side is Side.BUY:
            stop = fill - stop_distance
            target = fill + target_distance
        else:
            stop = fill + stop_distance
            target = fill - target_distance

        open_positions.append(
            OpenPosition(
                side=signal.side,
                lots=sizing.lots,
                entry_price=fill,
                entry_time=next_candle.open_time,
                stop_loss=stop,
                take_profit=target,
                risk_amount=sizing.risk_amount,
                value_per_price_unit=spec.value_per_price_unit(sizing.lots),
            )
        )
        last_entry_time = candle.open_time

    # Anything still open at the end is recorded but excluded from metrics.
    final = candles[-1]
    for position in open_positions:
        result.trades.append(
            _close(position, final, final.close, ExitReasonV2.END_OF_DATA, spec)
        )

    result.ending_equity = equity
    return result


def _costs(position: OpenPosition, exit_time: datetime, spec: SymbolSpec) -> float:
    """Overnight carry and commission, as a positive cost.

    Commission measures as 0 on this account but is kept as an explicit term so
    it is visible rather than assumed away — same treatment as
    ``backtest/engine.py``.
    """
    nights = _nights_between(position.entry_time, exit_time)
    if not nights:
        return 0.0
    # swap_cost_per_night is signed (negative = a cost); flip it so callers
    # can subtract a single positive "costs" figure.
    per_night = spec.swap_cost_per_night(
        position.lots, is_long=position.side is Side.BUY
    )
    return -per_night * nights


def _close(
    position: OpenPosition,
    candle: Candle,
    price: float,
    reason: ExitReasonV2,
    spec: SymbolSpec,
) -> BasketTrade:
    exit_time = candle.open_time
    gross = position.gross_at(price)
    # The exit crosses the spread: a long exits at bid, a short at ask.
    spread_cost = candle.spread * spec.point * position.value_per_price_unit
    return BasketTrade(
        side=position.side,
        lots=position.lots,
        entry_time=position.entry_time,
        exit_time=exit_time,
        entry_price=position.entry_price,
        exit_price=price,
        gross_pnl=gross,
        costs=_costs(position, exit_time, spec) + spread_cost,
        exit_reason=reason,
    )


def _nights_between(entry: datetime, exit_time: datetime) -> int:
    return max(0, (exit_time.date() - entry.date()).days)


def _manage(
    positions: list[OpenPosition],
    candle: Candle,
    spec: SymbolSpec,
    basket: BasketParams,
    equity: float,
    day_start_equity: float,
    risk_config: RiskConfig,
    result: BasketResult,
) -> tuple[list[BasketTrade], float]:
    """Apply one bar to the basket. Returns ``(closed trades, new equity)``.

    Order is the whole safety argument: loss-limiting exits are evaluated
    before profit-taking ones, and only profit-taking ones consult the minimum
    hold (spec §5).
    """
    closed: list[BasketTrade] = []
    now = candle.open_time

    # ---- 1. Never-delayed, per-position: stop-loss and maximum hold ---------
    survivors: list[OpenPosition] = []
    for position in positions:
        hit_stop = (
            candle.low <= position.stop_loss
            if position.side is Side.BUY
            else candle.high >= position.stop_loss
        )
        if hit_stop:
            closed.append(
                _close(position, candle, position.stop_loss,
                       ExitReasonV2.STOP_LOSS, spec)
            )
            continue

        held_minutes = position.held_seconds(now) / 60.0
        if held_minutes >= basket.max_hold_minutes:
            closed.append(
                _close(position, candle, candle.close,
                       ExitReasonV2.MAX_HOLD, spec)
            )
            continue

        survivors.append(position)

    positions[:] = survivors
    equity += sum(t.net_pnl for t in closed)

    if not positions:
        return closed, equity

    # ---- 2. Never-delayed, basket-level: max loss and daily limit ----------
    net_now = [_net_if_closed(p, candle, spec) for p in positions]
    total_risk = sum(p.risk_amount for p in positions)
    combined = sum(net_now)

    daily_floor = day_start_equity * (
        1.0 - risk_config.daily_max_loss_percent / 100.0
    )
    breach_daily = equity + combined <= daily_floor
    breach_basket = (
        total_risk > 0 and combined <= -basket.basket_max_loss_r * total_risk
    )

    if breach_daily or breach_basket:
        reason = (
            ExitReasonV2.DAILY_LOSS_LIMIT if breach_daily
            else ExitReasonV2.BASKET_MAX_LOSS
        )
        for position in positions:
            closed.append(_close(position, candle, candle.close, reason, spec))
            equity += closed[-1].net_pnl
        positions.clear()
        return closed, equity

    # ---- 3. Profit-taking — ONLY after the minimum hold (spec §5) ----------
    eligible = [
        p for p in positions
        if p.held_seconds(now) >= basket.min_hold_seconds
    ]
    if not eligible:
        return closed, equity

    mode = basket.exit_mode

    if mode in (ExitMode.INDIVIDUAL, ExitMode.HYBRID):
        survivors = []
        for position in positions:
            reached = (
                candle.high >= position.take_profit
                if position.side is Side.BUY
                else candle.low <= position.take_profit
            )
            if reached and position in eligible:
                trade = _close(
                    position, candle, position.take_profit,
                    ExitReasonV2.TAKE_PROFIT, spec,
                )
                closed.append(trade)
                equity += trade.net_pnl
            else:
                survivors.append(position)
        positions[:] = survivors

    if mode in (ExitMode.BASKET_TARGET, ExitMode.HYBRID) and positions:
        combined = sum(_net_if_closed(p, candle, spec) for p in positions)
        total_risk = sum(p.risk_amount for p in positions)
        if total_risk > 0 and combined >= basket.basket_target_r * total_risk:
            for position in positions:
                trade = _close(
                    position, candle, candle.close,
                    ExitReasonV2.BASKET_TARGET, spec,
                )
                closed.append(trade)
                equity += trade.net_pnl
            positions.clear()

    elif mode is ExitMode.MAJORITY_PROFITABLE and positions:
        equity = _majority_profitable(
            positions, candle, spec, basket, eligible, closed, equity
        )

    return closed, equity


def _net_if_closed(
    position: OpenPosition, candle: Candle, spec: SymbolSpec
) -> float:
    """Net P/L if this position closed at the current bar's close.

    Net, not gross — spec §5's "every decision on NET". A position showing a
    gross profit smaller than its exit cost is red, and mode C must see it that
    way or it will bank losses as wins.
    """
    gross = position.gross_at(candle.close)
    spread_cost = candle.spread * spec.point * position.value_per_price_unit
    return gross - _costs(position, candle.open_time, spec) - spread_cost


def _majority_profitable(
    positions: list[OpenPosition],
    candle: Candle,
    spec: SymbolSpec,
    basket: BasketParams,
    eligible: list[OpenPosition],
    closed: list[BasketTrade],
    equity: float,
) -> float:
    """Mode C — blue/red (spec §7).

    When at least ``blue_majority_n`` positions are net-positive, compare
    closing only the blue subset against closing everything, and take whichever
    yields the better net result.

    **This mode is predicted to fail** (spec §7.1). Systematically banking
    winners while holding losers produces a high win rate and negative
    expectancy — it is the one approach most likely to hit an 80 % win rate and
    still lose money. The prediction is recorded here and in the spec so the
    measurement can refute it rather than be explained after the fact; the
    maximum holding time is what stops it holding losers indefinitely.
    """
    nets = {id(p): _net_if_closed(p, candle, spec) for p in positions}
    blue = [p for p in positions if nets[id(p)] > 0 and p in eligible]

    if len(blue) < basket.blue_majority_n:
        return equity

    blue_total = sum(nets[id(p)] for p in blue)
    all_total = sum(nets[id(p)] for p in positions)

    # Close everything only if doing so beats banking just the blue subset.
    close_all = all_total >= blue_total
    to_close = list(positions) if close_all else blue

    for position in to_close:
        trade = _close(
            position, candle, candle.close, ExitReasonV2.MAJORITY_BLUE, spec
        )
        closed.append(trade)
        equity += trade.net_pnl

    remaining = [p for p in positions if p not in to_close]
    positions[:] = remaining
    return equity
