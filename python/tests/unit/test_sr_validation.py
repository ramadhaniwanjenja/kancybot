"""Validation-harness tests.

The harness is what decides whether the S/R score gets used, so a bug here
would produce a confident wrong answer rather than an obvious failure. Two
classes matter most:

- ``TestCausalSeparation`` — the score recorded at an approach must be the score
  the engine knew at that bar, with nothing from the resolution window folded
  in. If this leaks, the measurement validates itself.
- ``TestOutcomeClassification`` — REACTED and BROKE must mean exactly what §7.1
  says, including which one wins when a single bar does both.
"""

from __future__ import annotations

from itertools import pairwise

import pytest

from goldai.analysis.sr_validation import (
    SCORE_BUCKETS,
    Approach,
    Outcome,
    bucket_by_score,
    collect_approaches,
    component_correlations,
    resolve,
    validate,
    wilson_interval,
)
from goldai.analysis.support_resistance import (
    ScoreBreakdown,
    SRParams,
    StrengthBand,
    SupportResistanceEngine,
    ZoneKind,
)
from goldai.core.indicators import Candlestick


def bar(high: float, low: float, close: float | None = None) -> Candlestick:
    mid = (high + low) / 2.0
    return Candlestick(open=mid, high=high, low=low,
                       close=close if close is not None else mid)


def noisy(n: int, seed: int = 7, base: float = 100.0,
          swing: float = 5.0) -> list[Candlestick]:
    import random

    rng = random.Random(seed)
    bars: list[Candlestick] = []
    price = base
    for _ in range(n):
        price += rng.uniform(-swing / 4, swing / 4)
        high = price + rng.uniform(0.2, swing / 2)
        low = price - rng.uniform(0.2, swing / 2)
        bars.append(bar(high, low, close=rng.uniform(low, high)))
    return bars


def score(total: float) -> ScoreBreakdown:
    return ScoreBreakdown(
        touch_count=total, reaction_quality=total, timeframe=total,
        recency=total, maturity=total, total=total,
        band=StrengthBand.STRONG if total >= 0.7 else StrengthBand.WEAK,
    )


def approach(
    total: float = 0.5,
    *,
    kind: ZoneKind = ZoneKind.SUPPORT,
    bar_index: int = 10,
    lower: float = 99.0,
    upper: float = 101.0,
    atr_value: float = 1.0,
    outcome: Outcome = Outcome.UNRESOLVED,
) -> Approach:
    return Approach(
        symbol="TEST", timeframe="M15", zone_id=1, kind=kind,
        bar_index=bar_index, score=score(total), lower=lower, upper=upper,
        atr_at_approach=atr_value, outcome=outcome,
    )


class TestWilsonInterval:
    def test_contains_the_point_estimate(self) -> None:
        low, high = wilson_interval(7, 10)
        assert low <= 0.7 <= high

    def test_stays_inside_zero_and_one_at_the_extremes(self) -> None:
        """Why Wilson and not the normal approximation.

        At 0/5 and 5/5 the normal approximation returns bounds outside [0, 1],
        which cannot be reported as a probability.
        """
        for successes, total in [(0, 5), (5, 5), (1, 1), (0, 1)]:
            low, high = wilson_interval(successes, total)
            assert 0.0 <= low <= high <= 1.0

    def test_narrows_as_the_sample_grows(self) -> None:
        small = wilson_interval(7, 10)
        large = wilson_interval(700, 1000)
        assert (large[1] - large[0]) < (small[1] - small[0])

    def test_zero_total_is_maximally_uncertain(self) -> None:
        """Not 0.0 — no data means no information, not "never"."""
        assert wilson_interval(0, 0) == (0.0, 1.0)


class TestOutcomeClassification:
    def test_support_reacts_when_price_moves_up_and_away(self) -> None:
        bars = [bar(101, 99, 100)] * 11
        bars += [bar(103, 101, 102.5)]  # high 103 > upper 101 + 1.0 ATR
        result = resolve(approach(kind=ZoneKind.SUPPORT), bars)
        assert result.outcome is Outcome.REACTED
        assert result.bars_to_outcome == 1

    def test_support_breaks_when_price_closes_below(self) -> None:
        bars = [bar(101, 99, 100)] * 11
        bars += [bar(100, 97, 98.0)]  # close 98 < lower 99 - 0.5 ATR
        result = resolve(approach(kind=ZoneKind.SUPPORT), bars)
        assert result.outcome is Outcome.BROKE

    def test_resistance_reacts_when_price_moves_down_and_away(self) -> None:
        bars = [bar(101, 99, 100)] * 11
        bars += [bar(99, 97, 97.5)]  # low 97 < lower 99 - 1.0 ATR
        result = resolve(approach(kind=ZoneKind.RESISTANCE), bars)
        assert result.outcome is Outcome.REACTED

    def test_resistance_breaks_when_price_closes_above(self) -> None:
        bars = [bar(101, 99, 100)] * 11
        bars += [bar(104, 101, 103.0)]  # close 103 > upper 101 + 0.5 ATR
        result = resolve(approach(kind=ZoneKind.RESISTANCE), bars)
        assert result.outcome is Outcome.BROKE

    def test_a_break_wins_over_a_reaction_in_the_same_bar(self) -> None:
        """Resolve ambiguity against the strategy, never for it.

        Same convention as the backtest engine's intrabar assumption. The
        alternative — counting this as a reaction — would inflate every hit
        rate using exactly the bars where the zone failed.
        """
        bars = [bar(101, 99, 100)] * 11
        # Wicks up past the reaction threshold AND closes through the floor.
        bars += [bar(103, 96, 98.0)]
        result = resolve(approach(kind=ZoneKind.SUPPORT), bars)
        assert result.outcome is Outcome.BROKE

    def test_unresolved_when_nothing_happens_in_the_horizon(self) -> None:
        bars = [bar(101, 99, 100)] * 200
        result = resolve(approach(), bars, horizon=50)
        assert result.outcome is Outcome.UNRESOLVED
        assert result.bars_to_outcome is None

    def test_horizon_is_respected(self) -> None:
        bars = [bar(101, 99, 100)] * 40
        bars += [bar(103, 101, 102.5)]  # a reaction, but too late
        assert resolve(approach(), bars, horizon=5).outcome is Outcome.UNRESOLVED
        assert resolve(approach(), bars, horizon=60).outcome is Outcome.REACTED

    def test_the_approach_bar_itself_is_not_examined(self) -> None:
        """The outcome is what happens AFTER the approach, not during it."""
        bars = [bar(101, 99, 100)] * 10
        bars.append(bar(110, 99, 109))  # bar 10: the approach bar
        bars += [bar(101, 99, 100)] * 20
        result = resolve(approach(bar_index=10), bars)
        assert result.outcome is Outcome.UNRESOLVED

    def test_thresholds_scale_with_the_recorded_atr(self) -> None:
        """A 2-point move is a reaction in a quiet market and noise in a wild one."""
        bars = [bar(101, 99, 100)] * 11
        bars += [bar(102.5, 101, 102.0)]
        assert resolve(approach(atr_value=1.0), bars).outcome is Outcome.REACTED
        assert resolve(approach(atr_value=10.0), bars).outcome is Outcome.UNRESOLVED

    def test_score_is_copied_through_untouched(self) -> None:
        original = approach(0.63)
        bars = [bar(101, 99, 100)] * 11 + [bar(103, 101, 102.5)]
        assert resolve(original, bars).score == original.score


class TestBucketing:
    def test_buckets_match_the_spec(self) -> None:
        assert [(low, high) for low, high in SCORE_BUCKETS][:3] == [
            (0.0, 0.3), (0.3, 0.5), (0.5, 0.7)
        ]
        assert SCORE_BUCKETS[-1][0] == 0.7

    def test_a_perfect_score_lands_in_the_top_bucket(self) -> None:
        """The reason the top bound is 1.01 and not 1.0."""
        buckets = bucket_by_score([approach(1.0, outcome=Outcome.REACTED)])
        assert buckets[-1].reacted == 1

    def test_each_approach_lands_in_exactly_one_bucket(self) -> None:
        approaches = [approach(t / 100.0) for t in range(0, 101)]
        buckets = bucket_by_score(approaches)
        assert sum(b.unresolved for b in buckets) == len(approaches)

    def test_hit_rate_counts_only_resolved_approaches(self) -> None:
        buckets = bucket_by_score([
            approach(0.8, outcome=Outcome.REACTED),
            approach(0.8, outcome=Outcome.BROKE),
            approach(0.8, outcome=Outcome.UNRESOLVED),
        ])
        top = buckets[-1]
        assert top.resolved == 2
        assert top.hit_rate == pytest.approx(0.5)
        assert top.unresolved == 1

    def test_empty_bucket_has_no_hit_rate(self) -> None:
        """None, not 0.0 — "no data" and "never reacts" are different claims."""
        buckets = bucket_by_score([])
        assert all(b.hit_rate is None for b in buckets)
        assert all(b.interval is None for b in buckets)

    def test_boundaries_are_lower_inclusive(self) -> None:
        buckets = bucket_by_score([approach(0.3, outcome=Outcome.REACTED)])
        assert buckets[0].resolved == 0
        assert buckets[1].reacted == 1


class TestComponentCorrelations:
    def test_reports_all_five_components(self) -> None:
        correlations = component_correlations(
            [approach(0.5, outcome=Outcome.REACTED)] * 30
        )
        assert [c.name for c in correlations] == [
            "C1 touch count", "C2 reaction quality", "C3 timeframe",
            "C4 recency", "C5 maturity",
        ]

    def test_small_samples_are_marked_untrustworthy(self) -> None:
        """A coefficient from 3 points is not a measurement."""
        correlations = component_correlations([
            approach(0.1, outcome=Outcome.BROKE),
            approach(0.9, outcome=Outcome.REACTED),
            approach(0.5, outcome=Outcome.REACTED),
        ])
        assert all(not c.trustworthy for c in correlations)

    def test_a_perfectly_predictive_component_correlates_at_one(self) -> None:
        approaches = [
            approach(0.9, outcome=Outcome.REACTED) for _ in range(15)
        ] + [
            approach(0.1, outcome=Outcome.BROKE) for _ in range(15)
        ]
        correlations = component_correlations(approaches)
        assert all(c.trustworthy for c in correlations)
        assert all(c.coefficient == pytest.approx(1.0) for c in correlations)

    def test_a_constant_component_correlates_at_zero(self) -> None:
        """C3 is constant within one timeframe, so it must report 0, not NaN.

        A NaN here would propagate into the report as a blank rather than as the
        finding that the component carries no within-timeframe information.
        """
        import random

        rng = random.Random(3)
        approaches = [
            approach(
                0.5,
                outcome=Outcome.REACTED if rng.random() < 0.5 else Outcome.BROKE,
            )
            for _ in range(40)
        ]
        correlations = component_correlations(approaches)
        assert all(c.coefficient == 0.0 for c in correlations)

    def test_unresolved_approaches_are_excluded(self) -> None:
        resolved = [approach(0.9, outcome=Outcome.REACTED) for _ in range(25)]
        padding = [approach(0.1, outcome=Outcome.UNRESOLVED) for _ in range(99)]
        assert component_correlations(resolved + padding)[0].samples == 25


class TestCausalSeparation:
    """The score at an approach must be the score the engine knew at that bar.

    If this leaks, the harness scores zones using the reactions it then claims
    to have predicted — and reports a strong result for a worthless score.
    """

    def test_recorded_score_equals_the_live_engine_score(self) -> None:
        bars = noisy(1200, seed=51)
        params = SRParams()
        approaches, _, _ = collect_approaches(
            bars, "TEST", "M5", params, horizon=120
        )
        assert approaches, "fixture should produce approaches"

        # Replay independently and check a sample of recorded scores against
        # what an engine that has seen only bars[:i+1] reports.
        for candidate in approaches[:: max(1, len(approaches) // 12)]:
            replay = SupportResistanceEngine("M5", params)
            replay.extend(bars[: candidate.bar_index + 1])
            live = {
                z.zone_id: z.score
                for z in replay.zones(published_only=False)
            }
            assert candidate.zone_id in live
            assert live[candidate.zone_id] == candidate.score

    def test_outcomes_never_change_the_recorded_score(self) -> None:
        bars = noisy(900, seed=52)
        raw, _, _ = collect_approaches(bars, "TEST", "M5", horizon=100)
        resolved = [resolve(a, bars, horizon=100) for a in raw]
        assert [a.score for a in resolved] == [a.score for a in raw]

    def test_truncating_the_future_does_not_change_the_approaches(self) -> None:
        """Pass 1 must be unaffected by data it is not supposed to see."""
        bars = noisy(1000, seed=53)
        cut = 600

        full, _, _ = collect_approaches(bars, "TEST", "M5", horizon=80)
        short, _, _ = collect_approaches(bars[:cut], "TEST", "M5", horizon=80)

        early = [a for a in full if a.bar_index < cut]
        assert len(short) == len(early)
        for a, b in zip(short, early, strict=True):
            assert a == b

    def test_an_approach_is_logged_only_once_per_horizon(self) -> None:
        """A long stay inside a zone must not count as dozens of approaches.

        Without the cooldown, a handful of visits would look like a large
        sample and the confidence intervals would be fiction.
        """
        bars = noisy(1500, seed=54)
        horizon = 150
        approaches, _, _ = collect_approaches(
            bars, "TEST", "M5", horizon=horizon
        )

        by_zone: dict[int, list[int]] = {}
        for a in approaches:
            by_zone.setdefault(a.zone_id, []).append(a.bar_index)
        for indices in by_zone.values():
            gaps = [b - a for a, b in pairwise(indices)]
            assert all(gap >= horizon for gap in gaps)

    def test_broken_zones_are_not_approached(self) -> None:
        """A broken, un-reversed zone has no role to react from."""
        bars = noisy(1200, seed=55)
        approaches, _, _ = collect_approaches(bars, "TEST", "M5")
        assert all(
            a.kind in {ZoneKind.SUPPORT, ZoneKind.RESISTANCE}
            for a in approaches
        )


class TestValidate:
    def test_reports_counts_alongside_rates(self) -> None:
        """§7.4: a hit rate from 5 approaches is not a measurement."""
        result = validate(noisy(1500, seed=61), "TEST", "M5")
        assert result.bars == 1500
        assert result.zones_formed > 0
        assert len(result.approaches) == result.resolved + result.unresolved

    def test_hit_rate_is_a_proportion_or_none(self) -> None:
        result = validate(noisy(1500, seed=62), "M5", "M5")
        assert result.hit_rate is None or 0.0 <= result.hit_rate <= 1.0

    def test_monotonic_needs_at_least_two_populated_buckets(self) -> None:
        result = validate(noisy(60, seed=63), "TEST", "M5")
        populated = [b for b in result.buckets if b.hit_rate is not None]
        if len(populated) < 2:
            assert result.monotonic is False
            assert result.spread is None

    def test_spread_matches_the_populated_buckets(self) -> None:
        result = validate(noisy(2000, seed=64), "TEST", "M5")
        rates = [b.hit_rate for b in result.buckets if b.hit_rate is not None]
        if len(rates) >= 2:
            assert result.spread == pytest.approx(rates[-1] - rates[0])

    def test_runs_on_every_timeframe(self) -> None:
        for timeframe in ("M1", "M5", "M15", "H1", "H4"):
            result = validate(noisy(800, seed=65), "TEST", timeframe)
            assert result.timeframe == timeframe

    def test_empty_input_is_not_an_error(self) -> None:
        result = validate([], "TEST", "M5")
        assert result.approaches == ()
        assert result.hit_rate is None
        assert result.monotonic is False
