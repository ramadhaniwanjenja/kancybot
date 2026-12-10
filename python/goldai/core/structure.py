"""Market structure: swing pivots and trend labels.

Shared by the Support & Resistance engine (Phase 4) and the ICC analyzer
(Phase 5), which is why it lives in ``core`` rather than inside either. Getting
swing detection wrong corrupts both modules, so it is defined once and tested
once. Specified in ``docs/specs/support-resistance-spec.md`` §2.

**The confirmation lag is the whole point of this module.**

A fractal pivot of strength *N* needs *N* bars on each side. So a pivot sitting
at bar *i* is **not knowable until bar i+N**. Code that treats a pivot as
available at its own index is reading the future, and would quietly invalidate
every backtest that consumes S/R or ICC levels (risk S-2).

Every pivot therefore carries ``confirmed_at_index``, and
:func:`pivots_visible_at` is the only accessor any decision path should use.
This also closes ICC knowledge gap **G-1** honestly: rather than guessing the
pivot strength SCI uses, the strength is a parameter and the lag it implies is
modelled explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise

from goldai.core.indicators import Candlestick

__all__ = [
    "Pivot",
    "PivotKind",
    "StructureLabel",
    "Trend",
    "find_pivots",
    "label_structure",
    "pivots_visible_at",
    "trend_at",
]


class PivotKind(StrEnum):
    HIGH = "high"
    LOW = "low"


class StructureLabel(StrEnum):
    """Relationship of a pivot to the previous pivot of the same kind.

    These are ``ICC spec`` MS-2's higher highs / lower lows made computable, and
    the ICC analyzer consumes them directly.
    """

    HIGHER_HIGH = "higher_high"
    LOWER_HIGH = "lower_high"
    HIGHER_LOW = "higher_low"
    LOWER_LOW = "lower_low"
    EQUAL = "equal"
    FIRST = "first"
    """No previous pivot of this kind to compare against."""


class Trend(StrEnum):
    UP = "up"
    DOWN = "down"
    RANGING = "ranging"
    UNKNOWN = "unknown"
    """Not enough confirmed pivots to say."""


@dataclass(frozen=True, slots=True)
class Pivot:
    """A confirmed swing high or low."""

    index: int
    """Bar index where the pivot PRICE occurred."""

    confirmed_at_index: int
    """Bar index at which the pivot became KNOWABLE: ``index + strength``.

    Any decision made at bar *t* may only use pivots where
    ``confirmed_at_index <= t``. This is the leakage guard; prefer
    :func:`pivots_visible_at` over filtering by hand.
    """

    kind: PivotKind
    price: float
    label: StructureLabel = StructureLabel.FIRST

    @property
    def confirmation_lag(self) -> int:
        return self.confirmed_at_index - self.index


def find_pivots(
    bars: list[Candlestick], strength: int = 3
) -> list[Pivot]:
    """Find fractal pivots of the given strength.

    A pivot high at *i* requires ``high[i]`` to be **strictly** greater than the
    high of all ``strength`` bars either side. Strict inequality means a plateau
    produces no pivot — a flat top is not a swing high, and treating it as one
    would generate a cluster of adjacent "pivots" at the same price.

    Returns pivots in index order, each labelled against the previous pivot of
    the same kind, and each carrying its confirmation index.
    """
    if strength < 1:
        raise ValueError("strength must be at least 1")

    found: list[Pivot] = []
    # Bars within `strength` of either end cannot be evaluated: they lack
    # neighbours on one side. Reporting them would require guessing.
    for i in range(strength, len(bars) - strength):
        window = range(i - strength, i + strength + 1)

        if all(bars[i].high > bars[j].high for j in window if j != i):
            found.append(
                Pivot(
                    index=i,
                    confirmed_at_index=i + strength,
                    kind=PivotKind.HIGH,
                    price=bars[i].high,
                )
            )
        if all(bars[i].low < bars[j].low for j in window if j != i):
            found.append(
                Pivot(
                    index=i,
                    confirmed_at_index=i + strength,
                    kind=PivotKind.LOW,
                    price=bars[i].low,
                )
            )

    found.sort(key=lambda p: (p.index, p.kind.value))
    return _apply_labels(found)


def _apply_labels(pivots: list[Pivot]) -> list[Pivot]:
    """Label each pivot against the previous pivot of the SAME kind."""
    last_high: float | None = None
    last_low: float | None = None
    labelled: list[Pivot] = []

    for pivot in pivots:
        if pivot.kind is PivotKind.HIGH:
            label = _compare(pivot.price, last_high, PivotKind.HIGH)
            last_high = pivot.price
        else:
            label = _compare(pivot.price, last_low, PivotKind.LOW)
            last_low = pivot.price
        labelled.append(
            Pivot(
                index=pivot.index,
                confirmed_at_index=pivot.confirmed_at_index,
                kind=pivot.kind,
                price=pivot.price,
                label=label,
            )
        )
    return labelled


def _compare(price: float, previous: float | None, kind: PivotKind) -> StructureLabel:
    if previous is None:
        return StructureLabel.FIRST
    if price == previous:
        return StructureLabel.EQUAL
    if kind is PivotKind.HIGH:
        return StructureLabel.HIGHER_HIGH if price > previous else StructureLabel.LOWER_HIGH
    return StructureLabel.HIGHER_LOW if price > previous else StructureLabel.LOWER_LOW


def pivots_visible_at(pivots: list[Pivot], bar_index: int) -> list[Pivot]:
    """Pivots knowable at ``bar_index`` — the leakage-safe accessor.

    Use this anywhere a decision is simulated. Filtering on ``index`` instead of
    ``confirmed_at_index`` is the exact mistake this module exists to prevent:
    it would make every pivot available ``strength`` bars before the market
    could have known about it.
    """
    return [p for p in pivots if p.confirmed_at_index <= bar_index]


@dataclass(frozen=True, slots=True)
class _StructureView:
    """The most recent confirmed pivots of each kind, newest first."""

    highs: tuple[Pivot, ...]
    lows: tuple[Pivot, ...]


def _recent(pivots: list[Pivot], bar_index: int) -> _StructureView:
    visible = pivots_visible_at(pivots, bar_index)
    highs = tuple(reversed([p for p in visible if p.kind is PivotKind.HIGH]))
    lows = tuple(reversed([p for p in visible if p.kind is PivotKind.LOW]))
    return _StructureView(highs=highs, lows=lows)


def trend_at(pivots: list[Pivot], bar_index: int) -> Trend:
    """Trend as of ``bar_index``, using only pivots confirmed by then.

    ``ICC spec`` MS-2: an uptrend is successive higher highs **and** higher lows;
    a downtrend is lower highs **and** lower lows. Requiring both is what
    distinguishes a trend from a one-sided drift, and it is why a single higher
    high does not make an uptrend.
    """
    view = _recent(pivots, bar_index)
    if len(view.highs) < 2 or len(view.lows) < 2:
        return Trend.UNKNOWN

    highs_rising = view.highs[0].price > view.highs[1].price
    lows_rising = view.lows[0].price > view.lows[1].price

    if highs_rising and lows_rising:
        return Trend.UP
    if not highs_rising and not lows_rising:
        return Trend.DOWN
    return Trend.RANGING


def label_structure(pivots: list[Pivot]) -> dict[StructureLabel, int]:
    """Count each structure label. Diagnostic, for reports."""
    counts: dict[StructureLabel, int] = {}
    for pivot in pivots:
        counts[pivot.label] = counts.get(pivot.label, 0) + 1
    return counts


def swing_range(pivots: list[Pivot], bar_index: int) -> tuple[float, float] | None:
    """The most recent confirmed swing high and low, as ``(low, high)``.

    This is the band ICC calls a **no-trade zone** when no indication has broken
    either side (``ICC spec`` NTZ-1). Returned here because both modules need it
    and the definition must not diverge between them.
    """
    view = _recent(pivots, bar_index)
    if not view.highs or not view.lows:
        return None
    return (view.lows[0].price, view.highs[0].price)


def is_structure_broken(
    bars: list[Candlestick],
    pivots: list[Pivot],
    bar_index: int,
    *,
    use_close: bool = True,
) -> bool:
    """Whether bar ``bar_index`` closed beyond the most recent confirmed swing.

    ``use_close`` defaults to True, following ``ICC spec`` MS-10: SCI marks
    levels on body closes because "a wick is price attempted to but failed to do
    so". Exposed as a parameter because MS-11 records him relaxing this
    elsewhere, so it is configurable rather than asserted.
    """
    if bar_index <= 0 or bar_index >= len(bars):
        return False
    band = swing_range(pivots, bar_index - 1)
    if band is None:
        return False

    low, high = band
    bar = bars[bar_index]
    upper = bar.close if use_close else bar.high
    lower = bar.close if use_close else bar.low
    return upper > high or lower < low


def consecutive_labels(pivots: list[Pivot], kind: PivotKind) -> list[StructureLabel]:
    """Label sequence for one pivot kind, oldest first.

    Lets the ICC analyzer ask questions like "are the last three highs all lower
    highs?" without re-deriving the comparison.
    """
    return [p.label for p in pivots if p.kind is kind]


def count_consecutive(labels: list[StructureLabel], target: StructureLabel) -> int:
    """Length of the current run of ``target`` at the END of ``labels``."""
    run = 0
    for label in reversed(labels):
        if label is not target:
            break
        run += 1
    return run


def alternating_ok(pivots: list[Pivot]) -> bool:
    """Whether highs and lows alternate, as well-formed structure should.

    ``ICC spec`` MS-4: every high is followed by a low and vice versa. Two
    consecutive highs with no low between them usually means the pivot strength
    is too low for the data's noise level — useful as a diagnostic when
    calibrating (gap G-1).
    """
    kinds = [p.kind for p in pivots]
    return all(a is not b for a, b in pairwise(kinds))
