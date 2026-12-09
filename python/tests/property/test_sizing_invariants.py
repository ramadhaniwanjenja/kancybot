"""Property tests for position sizing.

These pin the invariants that actually protect the account. Unit tests check
examples; these check that no input at all can break the rules.

Each test maps to a named risk in ``docs/05-RISKS-AND-TESTING.md``.
"""

from __future__ import annotations

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from goldai.core.sizing import Infeasible, assess_feasibility, size_position
from goldai.core.symbols import AssetClass, SymbolSpec

# Specs spanning the four asset classes the user trades: a metal with a wide
# stop floor, an energy contract 10x larger, crypto with a tiny unit, and an
# index whose minimum lot is a multiple of its step.
_SPEC_PARAMS = st.sampled_from(
    [
        # (point, tick_size, tick_value_loss, contract, vol_min, vol_step, stops_level)
        (0.01, 0.01, 1.00, 100.0, 0.01, 0.01, 250),   # gold-like
        (0.01, 0.01, 10.00, 1000.0, 0.01, 0.01, 30),  # oil-like
        (0.01, 0.01, 0.01, 1.0, 0.01, 0.01, 0),       # btc-like
        (0.10, 0.10, 0.10, 1.0, 0.05, 0.01, 0),       # index-like
        (0.01, 0.01, 1.00, 100.0, 0.10, 0.10, 100),   # coarse step
    ]
)


def _spec(params: tuple[float, float, float, float, float, float, int]) -> SymbolSpec:
    point, tick_size, tick_value, contract, vol_min, vol_step, stops = params
    return SymbolSpec(
        symbol="TEST",
        asset_class=AssetClass.UNKNOWN,
        digits=2,
        point=point,
        tick_size=tick_size,
        tick_value_loss=tick_value,
        contract_size=contract,
        volume_min=vol_min,
        volume_max=100.0,
        volume_step=vol_step,
        stops_level=stops,
        freeze_level=0,
        trade_mode="FULL",
        calc_mode="CFD",
        filling_modes=("FOK",),
        swap_long=0.0,
        swap_short=0.0,
    )


_equity = st.floats(min_value=1.0, max_value=1_000_000.0, allow_nan=False, allow_infinity=False)
_risk = st.floats(min_value=0.01, max_value=25.0, allow_nan=False, allow_infinity=False)
_stop = st.floats(min_value=0.0001, max_value=5000.0, allow_nan=False, allow_infinity=False)


@settings(max_examples=400, deadline=None)
@given(params=_SPEC_PARAMS, equity=_equity, risk=_risk, stop=_stop)
def test_accepted_trade_never_exceeds_risk_budget(
    params: tuple[float, float, float, float, float, float, int],
    equity: float,
    risk: float,
    stop: float,
) -> None:
    """INVARIANT 1 (risk F-13): an accepted trade never risks more than budget.

    This is the single most important property in the codebase. If it can be
    violated by any input, the risk setting is decorative.
    """
    spec = _spec(params)
    result = size_position(spec, equity, risk, entry=1000.0, stop_loss=1000.0 - stop)
    if not result.accepted:
        return
    budget = equity * risk / 100.0
    assert result.risk_amount <= budget + 1e-6
    assert result.risk_pct_actual <= risk + 1e-6


@settings(max_examples=400, deadline=None)
@given(params=_SPEC_PARAMS, equity=_equity, risk=_risk, stop=_stop)
def test_accepted_volume_is_always_tradeable(
    params: tuple[float, float, float, float, float, float, int],
    equity: float,
    risk: float,
    stop: float,
) -> None:
    """INVARIANT 2: accepted volume respects min/max and lands on a step.

    A volume that fails this gets rejected by the broker, which at best wastes a
    signal and at worst leaves a basket half-open (risk F-4).
    """
    spec = _spec(params)
    result = size_position(spec, equity, risk, entry=1000.0, stop_loss=1000.0 - stop)
    if not result.accepted:
        return
    assert result.lots >= spec.volume_min
    assert result.lots <= spec.volume_max
    steps = result.lots / spec.volume_step
    assert abs(steps - round(steps)) < 1e-6


@settings(max_examples=300, deadline=None)
@given(
    params=_SPEC_PARAMS,
    equity=_equity,
    risk=_risk,
    # A FRACTION of the broker floor, so every generated case is genuinely
    # sub-floor. Filtering a wide stop range with assume() would discard almost
    # everything and trip Hypothesis' filter_too_much health check.
    floor_fraction=st.floats(min_value=0.001, max_value=0.999, allow_nan=False),
)
def test_stop_inside_broker_floor_is_never_silently_accepted(
    params: tuple[float, float, float, float, float, float, int],
    equity: float,
    risk: float,
    floor_fraction: float,
) -> None:
    """INVARIANT 3 (risk F-6): a sub-floor stop is refused, not widened.

    Silently widening would trade a different risk/reward than the one tested,
    and silently narrowing gets the order rejected with no stop attached.
    """
    spec = _spec(params)
    assume(spec.min_stop_price > 0.0)
    stop = spec.min_stop_price * floor_fraction
    assume(stop > 0.0)
    result = size_position(spec, equity, risk, entry=1000.0, stop_loss=1000.0 - stop)
    assert not result.accepted
    assert result.reason is Infeasible.STOP_BELOW_BROKER_FLOOR
    assert result.stop_was_clamped


@settings(max_examples=300, deadline=None)
@given(params=_SPEC_PARAMS, equity=_equity, risk=_risk, stop=_stop)
def test_lowering_risk_never_increases_size(
    params: tuple[float, float, float, float, float, float, int],
    equity: float,
    risk: float,
    stop: float,
) -> None:
    """INVARIANT 4 (risk monotonicity): tightening risk cannot grow the position.

    Guards against an inverted comparison or a rounding bug making a *more*
    conservative setting trade *more* size.
    """
    spec = _spec(params)
    loose = size_position(spec, equity, risk, entry=1000.0, stop_loss=1000.0 - stop)
    tight = size_position(spec, equity, risk / 2.0, entry=1000.0, stop_loss=1000.0 - stop)
    if loose.accepted and tight.accepted:
        assert tight.lots <= loose.lots + 1e-9


@settings(max_examples=300, deadline=None)
@given(params=_SPEC_PARAMS, equity=_equity, risk=_risk, stop=_stop)
def test_direction_is_symmetric(
    params: tuple[float, float, float, float, float, float, int],
    equity: float,
    risk: float,
    stop: float,
) -> None:
    """INVARIANT 5: long and short with mirrored stops size identically.

    Any asymmetry means one direction is quietly riskier than the other.
    """
    spec = _spec(params)
    long_side = size_position(spec, equity, risk, entry=1000.0, stop_loss=1000.0 - stop)
    short_side = size_position(spec, equity, risk, entry=1000.0, stop_loss=1000.0 + stop)
    assert long_side.reason is short_side.reason
    assert long_side.lots == short_side.lots


@settings(max_examples=300, deadline=None)
@given(params=_SPEC_PARAMS, equity=_equity, risk=_risk)
def test_feasibility_agrees_with_sizing_at_the_floor(
    params: tuple[float, float, float, float, float, float, int],
    equity: float,
    risk: float,
) -> None:
    """INVARIANT 6: the two public entry points cannot disagree.

    ``assess_feasibility`` is shown in the UI; ``size_position`` gates real
    orders. If feasibility says "no" while sizing accepts a trade at the
    broker's minimum stop, the UI is lying to the user.
    """
    spec = _spec(params)
    report = assess_feasibility(spec, equity, risk)
    if report.reason is not Infeasible.STOP_BELOW_BROKER_FLOOR:
        return
    # Feasibility rejected at the floor, so sizing must reject there too.
    floor = spec.min_stop_price
    result = size_position(spec, equity, risk, entry=1000.0, stop_loss=1000.0 - floor)
    assert not result.accepted


@settings(max_examples=200, deadline=None)
@given(params=_SPEC_PARAMS, risk=_risk)
def test_min_equity_for_risk_is_sufficient(
    params: tuple[float, float, float, float, float, float, int], risk: float
) -> None:
    """INVARIANT 7: the advised minimum deposit actually works.

    The UI tells the user "deposit $X to trade at this risk". If depositing
    exactly $X still fails, that advice is worse than none.
    """
    spec = _spec(params)
    report = assess_feasibility(spec, equity=10.0, risk_pct=risk)
    if report.reason is not Infeasible.STOP_BELOW_BROKER_FLOOR:
        return
    advised = report.min_equity_for_target_risk
    assume(advised < 1e9)
    # Allow a cent of headroom for float representation at the boundary.
    assert assess_feasibility(spec, equity=advised + 0.01, risk_pct=risk).feasible
