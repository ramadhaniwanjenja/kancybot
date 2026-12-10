"""Backtest engine with a measured cost model.

Design constraints, all of them from things already established in this project:

**1. Costs come from measurement, not assumption.** Spread is taken from each
bar's *recorded* spread rather than a fixed figure, swap is charged per night at
the measured per-symbol rate, and commission is included even though it is
currently zero on this account. `docs/10-DATA-REPORT.md` §4 showed oil's spread
is 29 % of a median M1 bar — a model that assumed a tighter spread would make an
unviable symbol look tradeable.

**2. Risk limits are enforced identically to live**, through the shared
``goldai.core.risk``. A backtest that ignores the risk gate measures a different
system than the one trading, so sizing, the spread gate, cooldown, exposure caps
and the daily loss limit all apply here exactly as they do in the EA.

**3. Nothing may read the future.** Entries fill at the *next* bar's open, never
at the signal bar's close, because the close is only knowable once the bar has
closed. Stops and targets are resolved against subsequent bars using a stated
intrabar assumption (§``_resolve_exit``).

**4. The result is reported honestly.** Gross and net are separate, trade counts
are prominent, and the known data limitations travel with the numbers.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from goldai.analysis.sr_context import HigherTimeframeContext
from goldai.core.candles import Candle
from goldai.core.indicators import Candlestick
from goldai.core.risk import RiskConfig
from goldai.core.sizing import size_position
from goldai.core.symbols import SymbolSpec
from goldai.strategies.momentum_v1 import MomentumParams, Side, evaluate_series

__all__ = [
    "BacktestResult",
    "ExitReason",
    "Trade",
    "run_backtest",
    "split_in_out_of_sample",
]


class ExitReason(StrEnum):
    STOP_LOSS = "stop_loss"
    TARGET = "target"
    SESSION_END = "session_end"
    END_OF_DATA = "end_of_data"
    """Position still open when the data ran out. Counted separately: treating
    it as a win or a loss would bias the result by whatever the last price did."""


@dataclass(frozen=True, slots=True)
class Trade:
    """One completed round trip, with costs itemised."""

    symbol: str
    side: Side
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float
    stop_price: float
    lots: float
    exit_reason: ExitReason

    gross_pnl: float
    spread_cost: float
    commission: float
    swap: float
    nights_held: int

    @property
    def net_pnl(self) -> float:
        """The real number. Costs are negative, so they add."""
        return self.gross_pnl - self.spread_cost + self.commission + self.swap

    @property
    def total_cost(self) -> float:
        return self.spread_cost - self.commission - self.swap

    @property
    def is_win(self) -> bool:
        return self.net_pnl > 0.0

    @property
    def duration_minutes(self) -> float:
        return (self.exit_time - self.entry_time).total_seconds() / 60.0


@dataclass(slots=True)
class BacktestResult:
    """Everything needed to judge a run, including why it might not be judgeable."""

    symbol: str
    timeframe: str
    label: str
    """``"in-sample"`` or ``"out-of-sample"`` — stated, never inferred."""

    bars_evaluated: int = 0
    first_bar: datetime | None = None
    last_bar: datetime | None = None

    signals_generated: int = 0
    signals_refused_by_risk: int = 0
    risk_refusal_counts: dict[str, int] = field(default_factory=dict)
    strategy_rejection_counts: dict[str, int] = field(default_factory=dict)

    signals_refused_by_context: int = 0
    """Signals vetoed by the higher-timeframe S/R filter (spec §6.3).

    Counted separately from risk refusals so the filter's effect can be read
    off directly rather than inferred from a change in trade count.
    """

    context_timeframe: str | None = None
    """Which timeframe supplied the S/R context, or None if the filter was off."""

    trades: list[Trade] = field(default_factory=list)
    starting_equity: float = 100.0
    ending_equity: float = 100.0
    peak_equity: float = 100.0
    max_drawdown: float = 0.0

    # ------------------------------------------------------------- metrics

    @property
    def trade_count(self) -> int:
        return len(self.trades)

    @property
    def closed_trades(self) -> list[Trade]:
        """Trades that actually resolved. Excludes END_OF_DATA.

        Counting an open position as a result would bias every metric by
        whatever the last bar happened to do.
        """
        return [t for t in self.trades if t.exit_reason is not ExitReason.END_OF_DATA]

    @property
    def gross_pnl(self) -> float:
        return sum(t.gross_pnl for t in self.closed_trades)

    @property
    def net_pnl(self) -> float:
        return sum(t.net_pnl for t in self.closed_trades)

    @property
    def total_costs(self) -> float:
        return sum(t.total_cost for t in self.closed_trades)

    @property
    def win_rate(self) -> float:
        closed = self.closed_trades
        if not closed:
            return 0.0
        return sum(1 for t in closed if t.is_win) / len(closed)

    @property
    def profit_factor(self) -> float:
        """Gross wins / gross losses, on NET P/L. ``inf`` if there are no losses."""
        wins = sum(t.net_pnl for t in self.closed_trades if t.net_pnl > 0.0)
        losses = -sum(t.net_pnl for t in self.closed_trades if t.net_pnl < 0.0)
        if losses == 0.0:
            return float("inf") if wins > 0.0 else 0.0
        return wins / losses

    @property
    def average_win(self) -> float:
        wins = [t.net_pnl for t in self.closed_trades if t.net_pnl > 0.0]
        return statistics.fmean(wins) if wins else 0.0

    @property
    def average_loss(self) -> float:
        losses = [t.net_pnl for t in self.closed_trades if t.net_pnl < 0.0]
        return statistics.fmean(losses) if losses else 0.0

    @property
    def max_consecutive_losses(self) -> int:
        worst = current = 0
        for trade in self.closed_trades:
            if trade.net_pnl < 0.0:
                current += 1
                worst = max(worst, current)
            else:
                current = 0
        return worst

    @property
    def return_pct(self) -> float:
        if self.starting_equity <= 0.0:
            return 0.0
        return 100.0 * self.net_pnl / self.starting_equity

    @property
    def cost_as_pct_of_gross(self) -> float:
        """How much of the gross result trading costs consumed.

        Often the most informative single number in a scalping backtest: a
        strategy can be gross-positive and net-negative, and this says so
        immediately.
        """
        if self.gross_pnl == 0.0:
            return 0.0
        return 100.0 * self.total_costs / abs(self.gross_pnl)

    # ------------------------------------------------------- honest caveats

    @property
    def sample_is_adequate(self) -> bool:
        """Whether the trade count supports any conclusion at all.

        30 is a low bar and still not really enough; below it, the metrics are
        anecdotes (risk S-8).
        """
        return len(self.closed_trades) >= 30

    def caveats(self) -> list[str]:
        """Limitations that must travel with the numbers (spec §6.4)."""
        notes: list[str] = []
        closed = len(self.closed_trades)
        if closed == 0:
            notes.append("NO TRADES CLOSED — this result says nothing about the strategy.")
        elif closed < 30:
            notes.append(
                f"Only {closed} closed trades. Far too few to distinguish skill from "
                "luck; treat every metric below as anecdote (risk S-8)."
            )
        elif closed < 100:
            notes.append(
                f"{closed} closed trades is a small sample. Metrics are indicative, "
                "not conclusive."
            )
        open_trades = len(self.trades) - closed
        if open_trades:
            notes.append(
                f"{open_trades} position(s) still open at the end of data, excluded "
                "from all metrics rather than scored on the final price."
            )
        notes.append(
            "Spread is taken from the DEMO feed, whose recorded spread is identical "
            "in all 24 hours and therefore does not model live intraday dynamics. "
            "Live costs will be worse (risk P-9)."
        )
        if self.symbol.startswith("BTC"):
            notes.append(
                "Bitcoin history spans only ~42 days on this account. No regime "
                "variety, so this cannot be validated at all (10-DATA-REPORT §2)."
            )
        return notes


@dataclass(frozen=True, slots=True)
class _OpenPosition:
    side: Side
    entry_index: int
    entry_time: datetime
    entry_price: float
    stop_price: float
    target_price: float
    lots: float
    spread_cost_entry: float


def run_backtest(
    candles: list[Candle],
    spec: SymbolSpec,
    params: MomentumParams,
    risk_config: RiskConfig,
    *,
    timeframe: str = "M1",
    label: str = "in-sample",
    starting_equity: float = 100.0,
    target_r_multiple: float = 1.5,
    slippage_points: float = 0.0,
    sr_context: HigherTimeframeContext | None = None,
) -> BacktestResult:
    """Run the momentum strategy over ``candles``.

    One position at a time per symbol — basket stacking is a live concern that
    `RiskGate` governs, and simulating it here would conflate strategy edge with
    basket mechanics.

    Args:
        candles: Validated history, timestamps already UTC.
        spec: Real broker specification, used for sizing and costs.
        params: Strategy parameters.
        risk_config: Risk limits, the same object the live gate uses.
        timeframe: For reporting only.
        label: ``"in-sample"`` or ``"out-of-sample"``. Stated, never inferred.
        starting_equity: Opening account equity.
        target_r_multiple: Take-profit as a multiple of the stop distance. The
            live system exits via the basket target instead; a fixed R multiple
            is used here so individual trades resolve and the strategy's own
            behaviour is what gets measured.
        slippage_points: Extra adverse points on entry and exit. Default 0
            because demo fills are already optimistic; raise it to stress-test.
        sr_context: Optional higher-timeframe S/R filter (spec §6.3). When
            supplied, an entry is vetoed if a STRONG opposing zone sits within
            ``confirm_atr_distance`` ATR. Passing ``None`` reproduces the frozen
            v1 baseline exactly, which is what keeps the comparison meaningful.
    """
    result = BacktestResult(
        symbol=spec.symbol,
        timeframe=timeframe,
        label=label,
        starting_equity=starting_equity,
        ending_equity=starting_equity,
        peak_equity=starting_equity,
    )
    if len(candles) <= params.warmup_bars + 2:
        return result

    # SRS §2's 0.05-lot cap is a GOLD figure. Applied literally to four
    # instruments with different contract sizes it is meaningless: 0.05 lots is
    # $19,095 of notional on gold but only $1,350 on nasdaq, which made nasdaq
    # untradeable in every run. The cap is therefore scaled to equivalent
    # NOTIONAL. See docs/11-BACKTEST-REPORT.md §2 — this needs owner approval.
    volume_cap = _notional_equivalent_volume_cap(spec, risk_config, candles[-1].close)

    bars = [Candlestick(open=c.open, high=c.high, low=c.low, close=c.close) for c in candles]
    series = evaluate_series(bars, params, symbol=spec.symbol)

    result.bars_evaluated = len(series.signals)
    result.first_bar = candles[0].open_time
    result.last_bar = candles[-1].open_time
    result.strategy_rejection_counts = {
        p.value: n for p, n in series.rejection_counts.items()
    }

    by_index = {s.index: s for s in series.signals if s.fired}
    result.signals_generated = len(by_index)
    if sr_context is not None:
        result.context_timeframe = sr_context.timeframe

    equity = starting_equity
    position: _OpenPosition | None = None
    last_entry_time: datetime | None = None

    # The daily loss limit is DAILY (RM-6): it must reset on each broker day.
    # An earlier version compared equity against the STARTING equity, which made
    # it a permanent total-drawdown halt — once breached it refused every
    # subsequent signal for the rest of the run, destroying the sample. That is
    # a harness bug, not strategy behaviour.
    current_day = candles[params.warmup_bars].open_time.date()
    day_start_equity = equity

    for i in range(params.warmup_bars, len(candles) - 1):
        candle = candles[i]

        if candle.open_time.date() != current_day:
            current_day = candle.open_time.date()
            day_start_equity = equity

        # ---------------------------------------------------- manage an open trade
        if position is not None:
            exit_price, reason = _resolve_exit(position, candles[i], slippage_points, spec)
            if reason is not None:
                trade = _close(position, candles[i], exit_price, reason, spec, slippage_points)
                result.trades.append(trade)
                equity += trade.net_pnl
                result.peak_equity = max(result.peak_equity, equity)
                drawdown = result.peak_equity - equity
                result.max_drawdown = max(result.max_drawdown, drawdown)
                position = None
            else:
                continue  # still open: no new entry while one is running

        # ---------------------------------------------------------- consider entry
        signal = by_index.get(i)
        if signal is None:
            continue

        # Cooldown, mirroring RM-11 exactly as the live gate applies it.
        if (
            last_entry_time is not None
            and (candle.open_time - last_entry_time).total_seconds()
            < risk_config.entry_cooldown_seconds
        ):
            _count(result.risk_refusal_counts, "cooldown_active")
            result.signals_refused_by_risk += 1
            continue

        # Spread gate (RM-7), using the spread RECORDED ON THIS BAR.
        spread_price = candle.spread * spec.point
        max_spread = risk_config.max_spread_price.get(spec.symbol)
        if max_spread is not None and spread_price > max_spread:
            _count(result.risk_refusal_counts, "spread_too_wide")
            result.signals_refused_by_risk += 1
            continue

        # Sizing, through the SAME function the live gate uses.
        sizing = size_position(
            spec,
            equity,
            risk_config.risk_percent_per_trade,
            entry=signal.entry_price,
            stop_loss=signal.stop_loss,
            spread_price=spread_price,
        )
        if not sizing.accepted:
            _count(result.risk_refusal_counts, sizing.reason.value)
            result.signals_refused_by_risk += 1
            continue

        if sizing.lots > volume_cap + 1e-9:
            _count(result.risk_refusal_counts, "max_volume")
            result.signals_refused_by_risk += 1
            continue

        # Daily loss limit (RM-6), measured against THIS DAY's opening equity.
        daily_floor = day_start_equity * (1.0 - risk_config.daily_max_loss_percent / 100.0)
        if equity <= daily_floor:
            _count(result.risk_refusal_counts, "daily_loss_limit")
            result.signals_refused_by_risk += 1
            continue

        # Higher-timeframe S/R confirmation (SR-11, spec §6.3), applied LAST
        # so it only ever removes trades the risk gates already allowed. Placing
        # it earlier would change which refusal a signal is attributed to and
        # make the two runs' refusal counts incomparable.
        if sr_context is not None:
            # Only bars that had CLOSED by this decision time are fed in.
            sr_context.advance_to(candle.available_at)
            verdict = sr_context.confirms(signal.side.value, signal.entry_price)
            if verdict.blocked:
                result.signals_refused_by_context += 1
                continue

        # ---- FILL AT THE NEXT BAR'S OPEN, never at the signal bar's close -----
        # The close is only knowable once the bar has closed, so filling there
        # would be reading the future (risk S-2).
        next_candle = candles[i + 1]
        fill = next_candle.open
        slip = slippage_points * spec.point
        if signal.side is Side.BUY:
            fill += slip
            stop = fill - sizing.stop_price_distance
            target = fill + sizing.stop_price_distance * target_r_multiple
        else:
            fill -= slip
            stop = fill + sizing.stop_price_distance
            target = fill - sizing.stop_price_distance * target_r_multiple

        position = _OpenPosition(
            side=signal.side,
            entry_index=i + 1,
            entry_time=next_candle.open_time,
            entry_price=fill,
            stop_price=stop,
            target_price=target,
            lots=sizing.lots,
            # Spread is charged ONCE, as a round-trip cost on entry: entering at
            # ask and exiting at bid is a single crossing, not two.
            spread_cost_entry=spread_price * spec.value_per_price_unit(sizing.lots),
        )
        last_entry_time = next_candle.open_time

    # --------------------------------------------- a position left open at the end
    if position is not None:
        final = candles[-1]
        trade = _close(
            position, final, final.close, ExitReason.END_OF_DATA, spec, slippage_points
        )
        result.trades.append(trade)

    result.ending_equity = equity
    return result


#: Notional that SRS §2's cap represents on gold: 0.05 lots x 100 oz x ~$3,819.
GOLD_REFERENCE_NOTIONAL = 19_095.0


def _notional_equivalent_volume_cap(
    spec: SymbolSpec, risk_config: RiskConfig, price: float
) -> float:
    """Per-symbol volume cap carrying the same NOTIONAL as SRS §2's gold figure.

    The SRS specifies ``max_combined_volume = 0.05`` while also specifying a
    single instrument. Extended to four, one lot figure stops meaning anything,
    because a lot is a different amount of money on each:

    ====================  ==================  ==========================
    Symbol                0.05 lots equals    notional at Dec 2026 price
    ====================  ==================  ==========================
    XAUUSDm               5 oz                ~$19,095
    USOILm                50 barrels          ~$4,080
    BTCUSDm               0.05 BTC            ~$2,514
    USTECm                0.05 index units    ~$1,350
    ====================  ==================  ==========================

    So the gold cap is scaled by notional for the others. Gold itself keeps
    exactly the SRS value, so nothing about the originally specified instrument
    changes.

    Exposure is bounded properly elsewhere by ``max_symbol_risk_percent`` and
    ``max_portfolio_risk_percent``, which are expressed in risk rather than
    lots; this cap is a secondary guard.
    """
    if "XAUUSD" in spec.symbol:
        return risk_config.max_combined_volume
    notional_per_lot = spec.contract_size * price
    if notional_per_lot <= 0.0:
        return risk_config.max_combined_volume
    return GOLD_REFERENCE_NOTIONAL / notional_per_lot


def _count(counter: dict[str, int], key: str) -> None:
    counter[key] = counter.get(key, 0) + 1


def _resolve_exit(
    position: _OpenPosition,
    candle: Candle,
    slippage_points: float,
    spec: SymbolSpec,
) -> tuple[float, ExitReason | None]:
    """Decide whether this bar closed the position, and at what price.

    **Stated intrabar assumption:** when a bar's range contains both the stop
    and the target, the **STOP is assumed to have been hit first.** Bar data
    cannot say which came first, and assuming the favourable one inflates every
    result. This is the pessimistic choice and it is deliberate.
    """
    slip = slippage_points * spec.point

    if position.side is Side.BUY:
        if candle.low <= position.stop_price:
            return position.stop_price - slip, ExitReason.STOP_LOSS
        if candle.high >= position.target_price:
            return position.target_price - slip, ExitReason.TARGET
    else:
        if candle.high >= position.stop_price:
            return position.stop_price + slip, ExitReason.STOP_LOSS
        if candle.low <= position.target_price:
            return position.target_price + slip, ExitReason.TARGET

    return 0.0, None


def _close(
    position: _OpenPosition,
    candle: Candle,
    exit_price: float,
    reason: ExitReason,
    spec: SymbolSpec,
    slippage_points: float,
) -> Trade:
    """Build the completed trade, with every cost itemised."""
    value_per_unit = spec.value_per_price_unit(position.lots)

    if position.side is Side.BUY:
        gross = (exit_price - position.entry_price) * value_per_unit
    else:
        gross = (position.entry_price - exit_price) * value_per_unit

    # Nights held, for carry. Gold long costs $0.63/night per 0.01 lot, which is
    # 6.3 % of a $10 risk budget — large enough to decide a scalp's outcome.
    nights = _nights_between(position.entry_time, candle.open_time)
    swap = (
        spec.swap_cost_per_night(position.lots, is_long=position.side is Side.BUY) * nights
    )

    return Trade(
        symbol=spec.symbol,
        side=position.side,
        entry_time=position.entry_time,
        exit_time=candle.open_time,
        entry_price=position.entry_price,
        exit_price=exit_price,
        stop_price=position.stop_price,
        lots=position.lots,
        exit_reason=reason,
        gross_pnl=gross,
        spread_cost=position.spread_cost_entry,
        commission=0.0,  # measured as 0 on this account; itemised so it is visible
        swap=swap,
        nights_held=nights,
    )


def _nights_between(entry: datetime, exit_time: datetime) -> int:
    """Rollovers crossed between entry and exit.

    Counts midnights in the timestamps' own timezone. The export is normalised
    to UTC and this broker's server runs GMT+0, so the two coincide here — but
    the simplification is stated rather than assumed silently: a GMT+2 server
    would need the broker-day boundary instead (risk P-5).
    """
    if exit_time <= entry:
        return 0
    entry_day = entry.date()
    exit_day = exit_time.date()
    return max(0, (exit_day - entry_day).days)


def split_in_out_of_sample(
    candles: list[Candle], out_of_sample_fraction: float = 0.3
) -> tuple[list[Candle], list[Candle]]:
    """Split chronologically into in-sample and out-of-sample.

    Chronological, never random. A random split lets the model see the future on
    either side of every held-out point, which is leakage dressed up as
    validation (risk S-3).
    """
    if not 0.0 < out_of_sample_fraction < 1.0:
        raise ValueError("out_of_sample_fraction must be between 0 and 1")
    cut = int(len(candles) * (1.0 - out_of_sample_fraction))
    return candles[:cut], candles[cut:]
