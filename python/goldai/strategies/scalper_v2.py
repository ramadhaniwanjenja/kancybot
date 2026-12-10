"""Scalping engine v2 — session-gated, cost-anchored entries.

Implements ``docs/specs/scalper-v2-spec.md`` §2-§4. Signal generation only; the
lifecycle (minimum hold, maximum hold, exit modes, drawdown halt) lives in
:mod:`goldai.backtest.basket_engine`, because those are position-management
concerns and mixing them in here is what made v1 hard to reason about.

**v1 is not modified.** ``strategies/momentum_v1.py`` stays frozen so
``docs/11-BACKTEST-REPORT.md`` remains reproducible and every v2 number has a
fixed thing to be measured against. v2 reuses v1's indicator predicates
deliberately: if the entry rules are held constant, the matrix in spec §9
measures what the *lifecycle* changes contribute, separately from what new
entry logic would.

Three things differ from v1, and each is a separate testable variant:

1. **A session gate** (spec §2.1). Median M1 true range swings by hour while
   spread does not, so trading 13:00-17:00 UTC improves the cost ratio by
   27-37 % with no change to strategy logic. Measured, not assumed.
2. **Cost-anchored targets** (spec §0). v1 took a fixed 1.5 x stop and never
   asked what that cost. Cost is a fixed toll per trade, so a small target is
   the expensive choice: at 0.25 x true range, gold needs a 97.7 % win rate.
   v2 requires the target to clear a multiple of the round-trip cost.
3. **Pullback entry** as an option (spec §3.1). v1 bought Donchian breakouts —
   the worst price in a move, and where an ATR stop sits furthest away.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from goldai.core.indicators import (
    Candlestick,
    atr,
    body_ratio,
    donchian_high,
    donchian_low,
    ema,
    rsi,
)
from goldai.strategies.momentum_v1 import Predicate, Side

__all__ = [
    "EntryModel",
    "ScalperV2Params",
    "ScalperV2Series",
    "ScalperV2Signal",
    "V2Predicate",
    "evaluate_series_v2",
    "in_session",
]


class EntryModel(StrEnum):
    """Spec §3's three candidate signal models."""

    BREAKOUT = "breakout"
    """S0 — v1's rules unchanged. The control."""

    PULLBACK = "pullback"
    """S1 — same trend test, but entry waits for a retrace toward EMA21."""

    BREAKOUT_SR = "breakout_sr"
    """S2 — S0 plus the Phase 4 S/R freshness filter.

    The filter itself is applied by the backtest engine, which owns the
    higher-timeframe context. This value marks that it should be.
    """


class V2Predicate(StrEnum):
    """Rejection reasons unique to v2. v1's are reused via :class:`Predicate`."""

    OUTSIDE_SESSION = "outside_session"
    ROLLOVER_WINDOW = "rollover_window"
    TARGET_BELOW_COST_FLOOR = "target_below_cost_floor"
    NO_PULLBACK = "no_pullback"


@dataclass(frozen=True, slots=True)
class ScalperV2Params:
    """Spec §10. None of these is a finding."""

    # --- inherited from v1, deliberately unchanged so the matrix isolates
    # --- lifecycle effects rather than confounding them with new entry rules
    ema_fast_period: int = 9
    ema_slow_period: int = 21
    rsi_period: int = 14
    atr_period: int = 14
    donchian_period: int = 20
    rsi_buy_min: float = 55.0
    rsi_buy_max: float = 78.0
    rsi_sell_min: float = 22.0
    rsi_sell_max: float = 45.0
    min_body_ratio: float = 0.50
    atr_min_pct: float = 0.02
    atr_max_pct: float = 0.30
    stop_atr_multiple: float = 1.5
    warmup_bars: int = 50

    # --- new in v2
    entry_model: EntryModel = EntryModel.BREAKOUT

    session_start_utc: int = 13
    session_end_utc: int = 17
    """Spec §2.1. Half-open ``[start, end)`` in UTC. Set both to 0 to disable."""

    rollover_start_utc: int = 20
    rollover_end_utc: int = 23
    """Excluded even when inside the session window — around the daily rollover
    true range collapses while spread does not."""

    target_atr_multiple: float = 2.0
    """Spec §0: 2.0 x true range puts cost at ~11 % of target and breakeven at
    ~41 %, versus 97.7 % at 0.25 x. The single most important number here."""

    cost_floor_multiple: float = 4.0
    """Target must clear this multiple of the round-trip cost, or no trade.

    This is the rule that makes "small profits repeatedly" survivable. Without
    it the engine happily takes a target the spread eats.
    """

    pullback_tolerance: float = 0.001

    def validate(self) -> list[str]:
        """Return human-readable problems. Empty means usable."""
        problems: list[str] = []
        if self.ema_fast_period >= self.ema_slow_period:
            problems.append("ema_fast_period must be shorter than ema_slow_period")
        if not 0.0 <= self.rsi_buy_min < self.rsi_buy_max <= 100.0:
            problems.append("rsi buy band must satisfy 0 <= min < max <= 100")
        if not 0.0 <= self.rsi_sell_min < self.rsi_sell_max <= 100.0:
            problems.append("rsi sell band must satisfy 0 <= min < max <= 100")
        if not 0.0 <= self.min_body_ratio <= 1.0:
            problems.append("min_body_ratio must be between 0 and 1")
        if self.atr_min_pct >= self.atr_max_pct:
            problems.append("atr_min_pct must be below atr_max_pct")
        if self.stop_atr_multiple <= 0:
            problems.append("stop_atr_multiple must be positive")
        if self.target_atr_multiple <= 0:
            problems.append("target_atr_multiple must be positive")
        if self.cost_floor_multiple < 0:
            problems.append("cost_floor_multiple cannot be negative")
        if not 0 <= self.session_start_utc <= 23:
            problems.append("session_start_utc must be an hour 0-23")
        if not 0 <= self.session_end_utc <= 24:
            problems.append("session_end_utc must be an hour 0-24")
        if self.warmup_bars < max(
            self.ema_slow_period, self.rsi_period, self.atr_period,
            self.donchian_period,
        ):
            problems.append("warmup_bars must cover the longest indicator period")
        return problems

    @property
    def session_enabled(self) -> bool:
        return self.session_start_utc != self.session_end_utc


def in_session(moment: datetime, params: ScalperV2Params) -> bool:
    """Whether ``moment`` is inside the tradeable window (spec §2).

    Half-open ``[start, end)``, UTC, and the rollover window is excluded even
    if it falls inside the session. Wrapping windows (start > end) are
    supported so an overnight session can be configured.
    """
    hour = moment.hour

    if params.rollover_start_utc <= hour < params.rollover_end_utc:
        return False

    if not params.session_enabled:
        return True

    start, end = params.session_start_utc, params.session_end_utc
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end  # wraps midnight


@dataclass(frozen=True, slots=True)
class ScalperV2Signal:
    """One bar's verdict, carrying why (MO-5)."""

    index: int
    moment: datetime
    fired: bool
    side: Side | None = None
    rejected_by: str | None = None
    entry_price: float = 0.0
    stop_loss: float = 0.0
    take_profit: float = 0.0
    atr_value: float = 0.0
    cost_estimate: float = 0.0

    @property
    def reward_risk(self) -> float:
        """Target distance over stop distance. 0.0 if the signal did not fire."""
        if not self.fired:
            return 0.0
        stop_distance = abs(self.entry_price - self.stop_loss)
        if stop_distance <= 0:
            return 0.0
        return abs(self.take_profit - self.entry_price) / stop_distance


@dataclass(slots=True)
class ScalperV2Series:
    signals: list[ScalperV2Signal]
    rejection_counts: dict[str, int]

    @property
    def fired(self) -> list[ScalperV2Signal]:
        return [s for s in self.signals if s.fired]


def evaluate_series_v2(
    bars: list[Candlestick],
    moments: list[datetime],
    params: ScalperV2Params,
    *,
    spread_prices: list[float] | None = None,
    commission_per_lot_round_trip: float = 0.0,
) -> ScalperV2Series:
    """Evaluate every bar, returning a verdict for each.

    ``moments`` are bar OPEN times in UTC, used only for the session gate.
    ``spread_prices`` is the per-bar spread in price units; supplying it makes
    the cost floor use the real recorded spread rather than an assumption,
    which matters because spread is the binding constraint on this strategy.
    """
    if len(bars) != len(moments):
        raise ValueError(
            f"bars and moments must align: {len(bars)} vs {len(moments)}"
        )
    problems = params.validate()
    if problems:
        raise ValueError("invalid ScalperV2Params: " + "; ".join(problems))

    closes = [b.close for b in bars]
    ema_fast = ema(closes, params.ema_fast_period)
    ema_slow = ema(closes, params.ema_slow_period)
    rsi_values = rsi(closes, params.rsi_period)
    atr_values = atr(bars, params.atr_period)
    highs = donchian_high(bars, params.donchian_period)
    lows = donchian_low(bars, params.donchian_period)

    signals: list[ScalperV2Signal] = []
    counts: dict[str, int] = {}

    for i in range(len(bars)):
        spread = (
            spread_prices[i]
            if spread_prices is not None and i < len(spread_prices)
            else 0.0
        )
        signal = _evaluate_bar_v2(
            index=i,
            moment=moments[i],
            bars=bars,
            ema_fast=ema_fast,
            ema_slow=ema_slow,
            rsi_values=rsi_values,
            atr_values=atr_values,
            highs=highs,
            lows=lows,
            params=params,
            spread_price=spread,
            commission=commission_per_lot_round_trip,
        )
        signals.append(signal)
        if not signal.fired and signal.rejected_by is not None:
            counts[signal.rejected_by] = counts.get(signal.rejected_by, 0) + 1

    return ScalperV2Series(signals=signals, rejection_counts=counts)


def _evaluate_bar_v2(
    *,
    index: int,
    moment: datetime,
    bars: list[Candlestick],
    ema_fast: list[float | None],
    ema_slow: list[float | None],
    rsi_values: list[float | None],
    atr_values: list[float | None],
    highs: list[float | None],
    lows: list[float | None],
    params: ScalperV2Params,
    spread_price: float,
    commission: float,
) -> ScalperV2Signal:
    """One bar. Gates are ordered cheapest-first and the FIRST veto wins.

    Ordering matters for the report, not just for speed: a signal rejected for
    being outside the session must not also be counted as an RSI rejection, or
    the rejection histogram stops being readable.
    """
    def reject(reason: str) -> ScalperV2Signal:
        return ScalperV2Signal(
            index=index, moment=moment, fired=False, rejected_by=reason
        )

    if index < params.warmup_bars:
        return reject(Predicate.WARMUP.value)

    # Session first — it is a pure clock check and rejects most bars.
    if params.rollover_start_utc <= moment.hour < params.rollover_end_utc:
        return reject(V2Predicate.ROLLOVER_WINDOW.value)
    if not in_session(moment, params):
        return reject(V2Predicate.OUTSIDE_SESSION.value)

    fast, slow = ema_fast[index], ema_slow[index]
    strength, atr_value = rsi_values[index], atr_values[index]
    if fast is None or slow is None or strength is None or atr_value is None:
        return reject(Predicate.WARMUP.value)
    if atr_value <= 0:
        return reject(Predicate.VOLATILITY.value)

    bar = bars[index]
    atr_pct = atr_value / bar.close * 100.0 if bar.close > 0 else 0.0
    if atr_pct < params.atr_min_pct:
        return reject(Predicate.VOLATILITY.value)
    if atr_pct > params.atr_max_pct:
        return reject(Predicate.VOLATILITY.value)

    if body_ratio(bar) < params.min_body_ratio:
        return reject(Predicate.CANDLE_BODY.value)

    # Direction comes from market conditions only — never alternation.
    if fast > slow:
        side = Side.BUY
        if not params.rsi_buy_min <= strength <= params.rsi_buy_max:
            return reject(Predicate.RSI_BAND.value)
    elif fast < slow:
        side = Side.SELL
        if not params.rsi_sell_min <= strength <= params.rsi_sell_max:
            return reject(Predicate.RSI_BAND.value)
    else:
        return reject(Predicate.EMA_ALIGNMENT.value)

    if not _entry_trigger(index, bars, ema_slow, highs, lows, side, params):
        return reject(
            V2Predicate.NO_PULLBACK.value
            if params.entry_model is EntryModel.PULLBACK
            else Predicate.BREAKOUT.value
        )

    entry = bar.close
    stop_distance = params.stop_atr_multiple * atr_value
    target_distance = params.target_atr_multiple * atr_value

    # Spec §0: the target must clear a multiple of the round-trip cost, or the
    # trade is paying a toll it cannot earn back.
    round_trip_cost = spread_price + commission
    cost_floor = params.cost_floor_multiple * round_trip_cost
    if round_trip_cost > 0 and target_distance < cost_floor:
        return reject(V2Predicate.TARGET_BELOW_COST_FLOOR.value)

    if side is Side.BUY:
        stop_loss = entry - stop_distance
        take_profit = entry + target_distance
    else:
        stop_loss = entry + stop_distance
        take_profit = entry - target_distance

    return ScalperV2Signal(
        index=index,
        moment=moment,
        fired=True,
        side=side,
        entry_price=entry,
        stop_loss=stop_loss,
        take_profit=take_profit,
        atr_value=atr_value,
        cost_estimate=round_trip_cost,
    )


def _entry_trigger(
    index: int,
    bars: list[Candlestick],
    ema_slow: list[float | None],
    highs: list[float | None],
    lows: list[float | None],
    side: Side,
    params: ScalperV2Params,
) -> bool:
    """Whether the entry condition for the configured model is met."""
    bar = bars[index]

    if params.entry_model is EntryModel.PULLBACK:
        slow = ema_slow[index]
        if slow is None or slow <= 0:
            return False
        tolerance = params.pullback_tolerance
        if side is Side.BUY:
            # Price dipped to the moving average and closed back above it.
            return bar.low <= slow * (1.0 + tolerance) and bar.close > slow
        return bar.high >= slow * (1.0 - tolerance) and bar.close < slow

    # BREAKOUT and BREAKOUT_SR share v1's trigger; S2's extra filter is applied
    # by the backtest engine, which owns the higher-timeframe context.
    reference = highs[index] if side is Side.BUY else lows[index]
    if reference is None:
        return False
    return bar.close > reference if side is Side.BUY else bar.close < reference
