"""Position sizing and risk feasibility.

This module answers two questions, and it is deliberately the only place in the
codebase that answers either:

1. **Feasibility** — at a given equity and risk %, can a trade be placed on this
   symbol *at all*? With a fixed broker minimum lot and a broker-imposed minimum
   stop distance, small accounts hit a hard floor that no setting can move.
2. **Sizing** — given a stop distance, how many lots express exactly the
   intended risk and no more?

Why this matters more than it looks (risks F-11, F-12, F-13 in
``docs/05-RISKS-AND-TESTING.md``): at $10 equity and 10 % risk the budget is
$1.00 per trade. On XAUUSD the broker's own minimum stop costs $2.50. So the
tightest stop the broker will *accept* already risks 25 % — two and a half times
the configured figure. Lowering the risk % makes this worse, not better.

The system's job is to **refuse and explain**, never to silently widen the stop
or oversize the lot. Both of those would trade a different strategy than the one
that was tested.

This logic is mirrored in ``mql5/Include/GoldAiTrader/RiskGate.mqh``; a parity
test asserts the two agree on shared fixtures, because a backtest that sizes
differently from the live EA is measuring a different system.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from goldai.core.symbols import SymbolSpec

__all__ = [
    "FeasibilityReport",
    "Infeasible",
    "SizingResult",
    "assess_feasibility",
    "minimum_equity_for_risk",
    "size_position",
]


class Infeasible(StrEnum):
    """Why a trade cannot be placed. Every refusal cites one of these."""

    OK = "ok"
    STOP_BELOW_BROKER_FLOOR = "stop_below_broker_floor"
    STOP_BELOW_SPREAD = "stop_below_spread"
    RISK_BUDGET_TOO_SMALL = "risk_budget_too_small"
    BELOW_MIN_LOT = "below_min_lot"
    TRADING_RESTRICTED = "trading_restricted"
    INVALID_INPUT = "invalid_input"


@dataclass(frozen=True, slots=True)
class FeasibilityReport:
    """Can this symbol be traded at this equity and risk %?"""

    symbol: str
    equity: float
    risk_pct: float

    risk_budget: float
    """Account currency available to lose on one trade."""

    value_per_price_unit_at_min_lot: float
    """P/L for a 1.0 price move at the broker's minimum lot."""

    broker_min_stop_price: float
    broker_min_stop_cost: float
    """What the tightest *legally placeable* stop costs at minimum lot."""

    spread_price: float
    """Current spread in price units, from the spec snapshot (0.0 if unknown)."""

    effective_min_stop_price: float
    """The tightest *practical* stop: ``max(broker floor, spread x multiple)``.

    The broker floor alone understates the constraint. BTCUSD and USTEC often
    report ``stops_level == 0``, which makes them look tradeable at any size —
    but BTC's spread can be $40, so a stop tighter than that is stopped out by
    the spread itself the moment it is placed. This field is what feasibility
    actually tests against.
    """

    effective_min_stop_cost: float

    max_affordable_stop_price: float
    """Largest stop the budget can pay for at minimum lot."""

    implied_risk_pct_at_min_stop: float
    """The risk % actually taken if forced to trade at the effective minimum stop.

    This is the number that matters. If it exceeds ``risk_pct``, the configured
    risk setting is unachievable and the account is really trading at *this*
    level instead.
    """

    min_equity_for_target_risk: float
    """Equity needed before ``risk_pct`` becomes achievable."""

    reason: Infeasible

    @property
    def feasible(self) -> bool:
        return self.reason is Infeasible.OK

    def explain(self) -> str:
        """One-line, user-facing explanation. Shown in the UI and the logs."""
        if self.feasible:
            return (
                f"{self.symbol}: feasible — ${self.risk_budget:.2f} budget buys a stop of "
                f"{self.max_affordable_stop_price:.4f} in price terms at "
                f"{self.value_per_price_unit_at_min_lot:.4f}/unit."
            )
        if self.reason is Infeasible.TRADING_RESTRICTED:
            return f"{self.symbol}: broker restricts trading on this symbol."
        if self.reason is Infeasible.INVALID_INPUT:
            return f"{self.symbol}: invalid equity or risk percentage."
        bound = (
            "spread" if self.reason is Infeasible.STOP_BELOW_SPREAD else "broker minimum stop"
        )
        return (
            f"{self.symbol}: NOT tradeable at ${self.equity:.2f} with {self.risk_pct:.1f}% risk. "
            f"The tightest usable stop is set by the {bound} "
            f"({self.effective_min_stop_price:.4f} in price), costing "
            f"${self.effective_min_stop_cost:.2f} = "
            f"{self.implied_risk_pct_at_min_stop:.1f}% of equity — budget is only "
            f"${self.risk_budget:.2f}. Minimum equity for {self.risk_pct:.1f}% risk: "
            f"${self.min_equity_for_target_risk:.2f}."
        )


@dataclass(frozen=True, slots=True)
class SizingResult:
    """The outcome of sizing one trade."""

    symbol: str
    lots: float
    """Tradeable volume, already snapped DOWN to ``volume_step``. 0.0 = refuse."""

    stop_price_distance: float
    """Stop distance actually used, after clamping to the broker floor."""

    risk_amount: float
    """Account currency genuinely at risk at ``lots``. Never exceeds the budget."""

    risk_pct_actual: float
    requested_stop_distance: float
    stop_was_clamped: bool
    """True if the requested stop was inside the broker floor.

    When this is True the trade is **refused**, not silently widened — widening
    changes the strategy's risk/reward without saying so.
    """

    reason: Infeasible

    @property
    def accepted(self) -> bool:
        return self.reason is Infeasible.OK and self.lots > 0.0


def assess_feasibility(
    spec: SymbolSpec,
    equity: float,
    risk_pct: float,
    *,
    spread_multiple: float = 2.0,
) -> FeasibilityReport:
    """Report whether ``spec`` can be traded at ``equity`` and ``risk_pct``.

    Pure function of the broker's own numbers. Call it at startup for every
    configured symbol, and surface the result before any strategy runs —
    otherwise the first sign of trouble is a stream of rejected orders.

    Args:
        spec: Broker specification, from a SpecDump.
        equity: Account equity.
        risk_pct: Intended risk per trade, as a percentage of equity.
        spread_multiple: How many spreads a stop must clear to be usable. A stop
            inside the spread is hit by the spread itself at the moment of entry.
            2.0 is deliberately conservative; it is a parameter so the choice can
            be measured against real fills in Phase 1 rather than asserted.
    """
    value_per_unit = spec.value_per_price_unit(spec.volume_min)
    min_stop_price = spec.min_stop_price
    min_stop_cost = min_stop_price * value_per_unit

    spread_price = spec.spread_points_now * spec.point if spec.spread_points_now else 0.0
    spread_floor = spread_price * spread_multiple
    effective_stop = max(min_stop_price, spread_floor)
    effective_cost = effective_stop * value_per_unit

    if equity <= 0.0 or risk_pct <= 0.0 or value_per_unit <= 0.0:
        return FeasibilityReport(
            symbol=spec.symbol,
            equity=equity,
            risk_pct=risk_pct,
            risk_budget=0.0,
            value_per_price_unit_at_min_lot=value_per_unit,
            broker_min_stop_price=min_stop_price,
            broker_min_stop_cost=min_stop_cost,
            spread_price=0.0,
            effective_min_stop_price=min_stop_price,
            effective_min_stop_cost=min_stop_cost,
            max_affordable_stop_price=0.0,
            implied_risk_pct_at_min_stop=math.inf,
            min_equity_for_target_risk=math.inf,
            reason=Infeasible.INVALID_INPUT,
        )

    budget = equity * risk_pct / 100.0
    affordable = budget / value_per_unit
    implied_pct = 100.0 * effective_cost / equity
    min_equity = effective_cost * 100.0 / risk_pct

    if spec.trade_mode != "FULL":
        reason = Infeasible.TRADING_RESTRICTED
    elif effective_cost > budget + 1e-12:
        # The tightest usable stop already exceeds the budget. Nothing can be
        # done at this equity except accept more risk or deposit more. Attribute
        # the refusal to whichever constraint actually binds, so the user knows
        # whether to blame the broker's floor or the spread.
        reason = (
            Infeasible.STOP_BELOW_BROKER_FLOOR
            if min_stop_price >= spread_floor
            else Infeasible.STOP_BELOW_SPREAD
        )
    else:
        reason = Infeasible.OK

    return FeasibilityReport(
        symbol=spec.symbol,
        equity=equity,
        risk_pct=risk_pct,
        risk_budget=budget,
        value_per_price_unit_at_min_lot=value_per_unit,
        broker_min_stop_price=min_stop_price,
        broker_min_stop_cost=min_stop_cost,
        spread_price=spread_price,
        effective_min_stop_price=effective_stop,
        effective_min_stop_cost=effective_cost,
        max_affordable_stop_price=affordable,
        implied_risk_pct_at_min_stop=implied_pct,
        min_equity_for_target_risk=min_equity,
        reason=reason,
    )


def size_position(
    spec: SymbolSpec,
    equity: float,
    risk_pct: float,
    entry: float,
    stop_loss: float,
    *,
    allow_stop_widening: bool = False,
    spread_price: float = 0.0,
    spread_multiple: float = 2.0,
) -> SizingResult:
    """Size one trade to risk exactly ``risk_pct`` of ``equity``, or refuse.

    Args:
        spec: Broker specification, from a SpecDump.
        equity: Current account equity (not balance — SRS §3.7 counts floating P/L).
        risk_pct: Risk budget as a percentage of equity.
        entry: Intended entry price.
        stop_loss: Intended stop price. Direction is inferred from the sign.
        allow_stop_widening: If the requested stop is inside the usable floor,
            widen it to the floor instead of refusing. **Defaults to False and
            should stay False** — widening silently changes the strategy's
            risk/reward profile. Exposed only so the behaviour can be measured
            in backtests rather than argued about.
        spread_price: Current spread in price units. Required for correctness on
            this broker: ``stops_level`` is **0** on all four symbols, so the
            broker imposes no minimum stop at all and the spread is the only
            real floor. Without it a $0.10 gold stop would be accepted and then
            stopped out instantly by the $0.24 spread.
        spread_multiple: How many spreads a stop must clear. Matches
            :func:`assess_feasibility` so the two cannot disagree.

    Returns:
        A :class:`SizingResult`. ``lots == 0.0`` always means refuse, and
        ``reason`` says why.
    """
    requested = abs(entry - stop_loss)

    if equity <= 0.0 or risk_pct <= 0.0 or requested <= 0.0:
        return _refuse(spec, requested, Infeasible.INVALID_INPUT)

    if spec.trade_mode != "FULL":
        return _refuse(spec, requested, Infeasible.TRADING_RESTRICTED)

    budget = equity * risk_pct / 100.0
    # The usable floor is whichever binds: the broker's declared minimum, or the
    # spread. On this account stops_level is 0, so the spread is the only floor
    # there is — see docs/09-BROKER-SPEC-REPORT.md §2.1.
    floor = max(spec.min_stop_price, spread_price * spread_multiple)

    stop = requested
    clamped = False
    if floor > 0.0 and requested < floor - 1e-12:
        clamped = True
        if not allow_stop_widening:
            # Refuse. The strategy asked for a stop the broker will not accept,
            # and both alternatives (widen the stop, or shrink it and get
            # rejected) are worse than declining the trade. Risk F-6.
            return _refuse(spec, requested, Infeasible.STOP_BELOW_BROKER_FLOOR, clamped=True)
        stop = floor

    # Risk per lot for this stop distance, then solve for lots.
    risk_per_lot = spec.value_per_price_unit(1.0) * stop
    if risk_per_lot <= 0.0:
        return _refuse(
            spec, requested, Infeasible.INVALID_INPUT, stop=stop, clamped=clamped
        )

    raw_lots = budget / risk_per_lot
    lots = spec.normalize_volume(raw_lots)

    if lots <= 0.0:
        # Even one minimum lot risks more than the budget allows.
        return _refuse(
            spec, requested, Infeasible.RISK_BUDGET_TOO_SMALL, stop=stop, clamped=clamped
        )

    risk_amount = spec.value_per_price_unit(lots) * stop

    # Invariant: rounding DOWN must never exceed the budget. If it somehow does,
    # the spec is inconsistent and we refuse rather than trade unknown risk.
    if risk_amount > budget + 1e-9:
        return _refuse(
            spec, requested, Infeasible.RISK_BUDGET_TOO_SMALL, stop=stop, clamped=clamped
        )

    return SizingResult(
        symbol=spec.symbol,
        lots=lots,
        stop_price_distance=stop,
        risk_amount=risk_amount,
        risk_pct_actual=100.0 * risk_amount / equity,
        requested_stop_distance=requested,
        stop_was_clamped=clamped,
        reason=Infeasible.OK,
    )


def minimum_equity_for_risk(spec: SymbolSpec, risk_pct: float, stop_price_distance: float) -> float:
    """Equity needed to take ``stop_price_distance`` at ``risk_pct``, at minimum lot.

    Used for the advisory message in the UI: "minimum workable deposit for this
    symbol at your configured risk is $X".
    """
    if risk_pct <= 0.0:
        return math.inf
    stop = max(stop_price_distance, spec.min_stop_price)
    cost = spec.value_per_price_unit(spec.volume_min) * stop
    return cost * 100.0 / risk_pct


def _refuse(
    spec: SymbolSpec,
    requested: float,
    reason: Infeasible,
    *,
    stop: float | None = None,
    clamped: bool = False,
) -> SizingResult:
    return SizingResult(
        symbol=spec.symbol,
        lots=0.0,
        stop_price_distance=requested if stop is None else stop,
        risk_amount=0.0,
        risk_pct_actual=0.0,
        requested_stop_distance=requested,
        stop_was_clamped=clamped,
        reason=reason,
    )
