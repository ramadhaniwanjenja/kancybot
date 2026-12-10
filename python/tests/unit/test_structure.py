"""Market structure tests.

``TestCausality`` is the one that matters. This module is consumed by both the
S/R engine and the ICC analyzer, so a leak here would invalidate both at once —
and silently, because a look-ahead pivot makes levels look prescient rather than
broken.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from goldai.core.indicators import Candlestick
from goldai.core.structure import (
    Pivot,
    PivotKind,
    StructureLabel,
    Trend,
    alternating_ok,
    consecutive_labels,
    count_consecutive,
    find_pivots,
    is_structure_broken,
    label_structure,
    pivots_visible_at,
    swing_range,
    trend_at,
)


def bar(h: float, lo: float, o: float | None = None, c: float | None = None) -> Candlestick:
    """A bar defined by its extremes; open/close default to the midpoint."""
    mid = (h + lo) / 2.0
    return Candlestick(open=o if o is not None else mid, high=h, low=lo,
                       close=c if c is not None else mid)


def from_highs(highs: Sequence[float], width: float = 1.0) -> list[Candlestick]:
    """Bars whose highs follow ``highs``, with lows a fixed width below."""
    return [bar(h, h - width) for h in highs]


def zigzag(path: Sequence[float], half_width: float = 0.1) -> list[Candlestick]:
    """Narrow bars tracking ``path``, so turning points become pivots.

    With bars this thin, a local max in ``path`` is a pivot high and a local min
    is a pivot low — which lets a trend fixture state its intended swing
    sequence directly instead of hoping both sides happen to pivot.
    """
    return [bar(p + half_width, p - half_width) for p in path]


class TestFindPivots:
    def test_single_peak_is_a_pivot_high(self) -> None:
        # index:        0   1   2   3   4
        bars = from_highs([10, 11, 15, 11, 10])
        pivots = [p for p in find_pivots(bars, strength=2) if p.kind is PivotKind.HIGH]
        assert len(pivots) == 1
        assert pivots[0].index == 2
        assert pivots[0].price == pytest.approx(15.0)

    def test_single_trough_is_a_pivot_low(self) -> None:
        bars = [bar(20, lo) for lo in [10, 9, 5, 9, 10]]
        pivots = [p for p in find_pivots(bars, strength=2) if p.kind is PivotKind.LOW]
        assert len(pivots) == 1
        assert pivots[0].index == 2
        assert pivots[0].price == pytest.approx(5.0)

    def test_plateau_produces_no_pivot(self) -> None:
        """Strict inequality: a flat top is not a swing high.

        Allowing equality would emit a cluster of adjacent pivots at one price.
        """
        bars = from_highs([10, 15, 15, 15, 10])
        highs = [p for p in find_pivots(bars, strength=1) if p.kind is PivotKind.HIGH]
        assert highs == []

    def test_edges_are_never_pivots(self) -> None:
        """Bars within `strength` of either end lack neighbours on one side."""
        bars = from_highs([99, 10, 11, 10, 99])
        pivots = find_pivots(bars, strength=2)
        assert all(2 <= p.index <= len(bars) - 3 for p in pivots)

    def test_higher_strength_finds_fewer_pivots(self) -> None:
        import random

        rng = random.Random(4)
        bars = [bar(100 + rng.uniform(0, 5), 95 + rng.uniform(0, 5)) for _ in range(200)]
        loose = len(find_pivots(bars, strength=2))
        strict = len(find_pivots(bars, strength=8))
        assert strict < loose

    def test_pivots_are_index_ordered(self) -> None:
        import random

        rng = random.Random(9)
        bars = [bar(100 + rng.uniform(0, 8), 90 + rng.uniform(0, 8)) for _ in range(300)]
        pivots = find_pivots(bars, strength=3)
        assert [p.index for p in pivots] == sorted(p.index for p in pivots)

    def test_rejects_invalid_strength(self) -> None:
        with pytest.raises(ValueError, match="at least 1"):
            find_pivots(from_highs([1, 2, 3]), strength=0)

    def test_empty_and_short_input(self) -> None:
        assert find_pivots([], strength=3) == []
        assert find_pivots(from_highs([1, 2, 3]), strength=3) == []


class TestCausality:
    """A pivot is NOT knowable at its own index (risk S-2)."""

    def test_confirmation_lag_equals_strength(self) -> None:
        bars = from_highs([10, 11, 15, 11, 10])
        for pivot in find_pivots(bars, strength=2):
            assert pivot.confirmation_lag == 2
            assert pivot.confirmed_at_index == pivot.index + 2

    @pytest.mark.parametrize("strength", [1, 2, 3, 5, 8])
    def test_lag_tracks_strength(self, strength: int) -> None:
        import random

        rng = random.Random(11)
        bars = [bar(100 + rng.uniform(0, 6), 92 + rng.uniform(0, 6)) for _ in range(200)]
        for pivot in find_pivots(bars, strength=strength):
            assert pivot.confirmation_lag == strength

    def test_pivot_is_invisible_at_its_own_index(self) -> None:
        """The exact mistake this module exists to prevent."""
        bars = from_highs([10, 11, 15, 11, 10])
        pivots = find_pivots(bars, strength=2)
        peak = next(p for p in pivots if p.kind is PivotKind.HIGH)

        assert peak not in pivots_visible_at(pivots, peak.index)
        assert peak not in pivots_visible_at(pivots, peak.index + 1)
        assert peak in pivots_visible_at(pivots, peak.index + 2)

    def test_visible_set_grows_monotonically(self) -> None:
        import random

        rng = random.Random(13)
        bars = [bar(100 + rng.uniform(0, 7), 91 + rng.uniform(0, 7)) for _ in range(250)]
        pivots = find_pivots(bars, strength=3)
        counts = [len(pivots_visible_at(pivots, i)) for i in range(len(bars))]
        assert counts == sorted(counts)

    def test_appending_bars_never_changes_earlier_pivots(self) -> None:
        import random

        rng = random.Random(17)
        bars = [bar(100 + rng.uniform(0, 7), 91 + rng.uniform(0, 7)) for _ in range(200)]
        before = find_pivots(bars, strength=3)
        after = find_pivots([*bars, bar(500, 400), bar(600, 500)], strength=3)

        # Every pivot found on the shorter series must still be present and
        # identical on the longer one.
        for pivot in before:
            assert pivot in after

    def test_trend_uses_only_confirmed_pivots(self) -> None:
        bars = from_highs([10, 12, 20, 12, 11, 13, 25, 13, 12])
        pivots = find_pivots(bars, strength=2)
        # Before anything is confirmed, the trend cannot be known.
        assert trend_at(pivots, 0) is Trend.UNKNOWN
        assert trend_at(pivots, 1) is Trend.UNKNOWN


class TestStructureLabels:
    def test_first_pivot_of_each_kind_is_labelled_first(self) -> None:
        bars = from_highs([10, 11, 15, 11, 10, 11, 16, 11, 10])
        pivots = find_pivots(bars, strength=2)
        highs = [p for p in pivots if p.kind is PivotKind.HIGH]
        assert highs[0].label is StructureLabel.FIRST

    def test_rising_peaks_are_higher_highs(self) -> None:
        bars = from_highs([10, 11, 15, 11, 10, 11, 20, 11, 10])
        highs = [p for p in find_pivots(bars, strength=2) if p.kind is PivotKind.HIGH]
        assert len(highs) == 2
        assert highs[1].label is StructureLabel.HIGHER_HIGH

    def test_falling_peaks_are_lower_highs(self) -> None:
        bars = from_highs([10, 11, 20, 11, 10, 11, 15, 11, 10])
        highs = [p for p in find_pivots(bars, strength=2) if p.kind is PivotKind.HIGH]
        assert highs[1].label is StructureLabel.LOWER_HIGH

    def test_equal_peaks_are_equal(self) -> None:
        bars = from_highs([10, 11, 15, 11, 10, 11, 15, 11, 10])
        highs = [p for p in find_pivots(bars, strength=2) if p.kind is PivotKind.HIGH]
        assert highs[1].label is StructureLabel.EQUAL

    def test_labels_compare_within_kind_only(self) -> None:
        """A high is compared to the previous HIGH, never to a low."""
        bars = [bar(h, lo) for h, lo in
                [(10, 5), (11, 4), (20, 6), (11, 3), (10, 2), (11, 4), (15, 7), (11, 5), (10, 3)]]
        pivots = find_pivots(bars, strength=2)
        highs = [p for p in pivots if p.kind is PivotKind.HIGH]
        lows = [p for p in pivots if p.kind is PivotKind.LOW]
        for p in highs[1:]:
            assert p.label in {
                StructureLabel.HIGHER_HIGH, StructureLabel.LOWER_HIGH, StructureLabel.EQUAL
            }
        for p in lows[1:]:
            assert p.label in {
                StructureLabel.HIGHER_LOW, StructureLabel.LOWER_LOW, StructureLabel.EQUAL
            }

    def test_label_counts(self) -> None:
        bars = from_highs([10, 11, 15, 11, 10, 11, 20, 11, 10])
        counts = label_structure(find_pivots(bars, strength=2))
        assert sum(counts.values()) == len(find_pivots(bars, strength=2))


class TestTrend:
    def test_needs_two_pivots_of_each_kind(self) -> None:
        bars = from_highs([10, 11, 15, 11, 10])
        assert trend_at(find_pivots(bars, strength=2), len(bars)) is Trend.UNKNOWN

    def test_uptrend_requires_both_rising(self) -> None:
        """ICC spec MS-2: higher highs AND higher lows."""
        # Swings: low 100 -> high 110 -> low 104 -> high 116.
        path = [102, 101, 100, 101, 103, 107, 110, 108, 106, 104, 106, 110, 114, 116, 114, 112]
        pivots = find_pivots(zigzag(path), strength=2)

        assert [p.kind for p in pivots] == [
            PivotKind.LOW, PivotKind.HIGH, PivotKind.LOW, PivotKind.HIGH
        ]
        assert [p.price for p in pivots] == pytest.approx(
            [99.9, 110.1, 103.9, 116.1]
        )
        assert trend_at(pivots, len(path)) is Trend.UP

    def test_downtrend_from_falling_structure(self) -> None:
        # Swings: high 100 -> low 90 -> high 96 -> low 84.
        path = [98, 99, 100, 99, 97, 93, 90, 92, 94, 96, 94, 90, 86, 84, 86, 88]
        pivots = find_pivots(zigzag(path), strength=2)

        assert [p.kind for p in pivots] == [
            PivotKind.HIGH, PivotKind.LOW, PivotKind.HIGH, PivotKind.LOW
        ]
        assert trend_at(pivots, len(path)) is Trend.DOWN

    def test_higher_highs_alone_are_not_an_uptrend(self) -> None:
        """The distinction a single rising extreme cannot make."""
        pivots = [
            Pivot(0, 0, PivotKind.HIGH, 100.0),
            Pivot(1, 1, PivotKind.LOW, 95.0),
            Pivot(2, 2, PivotKind.HIGH, 110.0),  # higher high...
            Pivot(3, 3, PivotKind.LOW, 93.0),  # ...but a lower low
        ]
        assert trend_at(pivots, 10) is not Trend.UP

    def test_mixed_structure_is_ranging(self) -> None:
        """Highs rising while lows fall is a widening range, not a trend."""
        pivots = [
            Pivot(0, 0, PivotKind.HIGH, 100.0),
            Pivot(1, 1, PivotKind.LOW, 90.0),
            Pivot(2, 2, PivotKind.HIGH, 110.0),  # higher high
            Pivot(3, 3, PivotKind.LOW, 80.0),  # lower low
        ]
        assert trend_at(pivots, 10) is Trend.RANGING


class TestSwingRange:
    def test_returns_latest_confirmed_low_and_high(self) -> None:
        pivots = [
            Pivot(0, 2, PivotKind.LOW, 90.0),
            Pivot(5, 7, PivotKind.HIGH, 110.0),
        ]
        assert swing_range(pivots, 10) == (90.0, 110.0)

    def test_none_without_both_kinds(self) -> None:
        assert swing_range([Pivot(0, 2, PivotKind.HIGH, 110.0)], 10) is None
        assert swing_range([], 10) is None

    def test_respects_confirmation(self) -> None:
        """The no-trade zone cannot use a pivot the market has not confirmed."""
        pivots = [
            Pivot(0, 2, PivotKind.LOW, 90.0),
            Pivot(5, 9, PivotKind.HIGH, 110.0),
        ]
        assert swing_range(pivots, 5) is None  # high not yet confirmed
        assert swing_range(pivots, 9) == (90.0, 110.0)


class TestStructureBreak:
    def test_close_above_the_swing_high_breaks_structure(self) -> None:
        pivots = [Pivot(0, 1, PivotKind.LOW, 90.0), Pivot(2, 3, PivotKind.HIGH, 110.0)]
        bars = [bar(100, 95) for _ in range(5)]
        bars.append(bar(120, 110, o=111, c=115))  # closes above 110
        assert is_structure_broken(bars, pivots, len(bars) - 1)

    def test_a_wick_alone_does_not_break(self) -> None:
        """ICC spec MS-10: a wick is price attempting and failing."""
        pivots = [Pivot(0, 1, PivotKind.LOW, 90.0), Pivot(2, 3, PivotKind.HIGH, 110.0)]
        bars = [bar(100, 95) for _ in range(5)]
        bars.append(bar(120, 100, o=101, c=105))  # high 120 but closes at 105
        assert not is_structure_broken(bars, pivots, len(bars) - 1, use_close=True)
        assert is_structure_broken(bars, pivots, len(bars) - 1, use_close=False)

    def test_no_break_inside_the_range(self) -> None:
        pivots = [Pivot(0, 1, PivotKind.LOW, 90.0), Pivot(2, 3, PivotKind.HIGH, 110.0)]
        bars = [bar(105, 95, o=100, c=102) for _ in range(6)]
        assert not is_structure_broken(bars, pivots, len(bars) - 1)

    def test_degenerate_indices_are_safe(self) -> None:
        pivots = [Pivot(0, 1, PivotKind.LOW, 90.0), Pivot(2, 3, PivotKind.HIGH, 110.0)]
        bars = [bar(100, 95)]
        assert not is_structure_broken(bars, pivots, 0)
        assert not is_structure_broken(bars, pivots, 99)


class TestDiagnostics:
    def test_consecutive_labels_filters_by_kind(self) -> None:
        pivots = [
            Pivot(0, 1, PivotKind.HIGH, 100.0, StructureLabel.FIRST),
            Pivot(1, 2, PivotKind.LOW, 90.0, StructureLabel.FIRST),
            Pivot(2, 3, PivotKind.HIGH, 95.0, StructureLabel.LOWER_HIGH),
            Pivot(3, 4, PivotKind.LOW, 85.0, StructureLabel.LOWER_LOW),
        ]
        assert consecutive_labels(pivots, PivotKind.HIGH) == [
            StructureLabel.FIRST, StructureLabel.LOWER_HIGH
        ]

    def test_count_consecutive_counts_the_trailing_run(self) -> None:
        labels = [
            StructureLabel.HIGHER_HIGH,
            StructureLabel.LOWER_HIGH,
            StructureLabel.LOWER_HIGH,
            StructureLabel.LOWER_HIGH,
        ]
        assert count_consecutive(labels, StructureLabel.LOWER_HIGH) == 3
        assert count_consecutive(labels, StructureLabel.HIGHER_HIGH) == 0

    def test_alternating_detects_well_formed_structure(self) -> None:
        good = [
            Pivot(0, 1, PivotKind.HIGH, 100.0),
            Pivot(1, 2, PivotKind.LOW, 90.0),
            Pivot(2, 3, PivotKind.HIGH, 105.0),
        ]
        assert alternating_ok(good)

    def test_alternating_flags_two_highs_in_a_row(self) -> None:
        """Usually means the pivot strength is too low for the data's noise.

        A useful diagnostic when calibrating ICC gap G-1.
        """
        bad = [
            Pivot(0, 1, PivotKind.HIGH, 100.0),
            Pivot(1, 2, PivotKind.HIGH, 105.0),
        ]
        assert not alternating_ok(bad)
