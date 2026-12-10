"""Support & Resistance engine tests.

Three groups carry the weight:

- ``TestCausality`` — a zone's score at bar *i* must not change when later bars
  arrive (spec §7.3, risk S-2). This is the test that makes the Phase 4 report
  mean anything.
- ``TestAtrParity`` — the engine's incremental Wilder ATR must equal
  ``indicators.atr`` exactly, or every ATR-scaled threshold in the module
  quietly differs from the one the specs describe.
- ``TestScore`` — each component is checked in isolation, which is only
  possible because SR-13 forced them to be stored individually.
"""

from __future__ import annotations

import math

import pytest

from goldai.analysis.sr_scoring import ScoringModel
from goldai.analysis.support_resistance import (
    TIMEFRAME_WEIGHTS,
    ScoreBreakdown,
    SRParams,
    StrengthBand,
    SupportResistanceEngine,
    Zone,
    ZoneKind,
    ZoneState,
    annotate_confluence,
    build_zones,
    confirms_signal,
    nearest_zones,
)
from goldai.core.indicators import Candlestick, atr


def bar(high: float, low: float, close: float | None = None,
        open_: float | None = None) -> Candlestick:
    mid = (high + low) / 2.0
    return Candlestick(
        open=open_ if open_ is not None else mid,
        high=high,
        low=low,
        close=close if close is not None else mid,
    )


def flat(n: int, price: float = 100.0, width: float = 1.0) -> list[Candlestick]:
    """``n`` identical bars — enough to seed ATR without creating pivots."""
    return [bar(price + width, price - width, price) for _ in range(n)]


def noisy(n: int, seed: int = 7, base: float = 100.0,
          swing: float = 5.0) -> list[Candlestick]:
    """Pseudo-random bars; deterministic so failures reproduce."""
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


def touch_cycle(
    level: float, depth: float, cycles: int, span: int = 11
) -> list[Candlestick]:
    """Bars that repeatedly dip to ``level`` and bounce ``depth`` away.

    Produces a genuine support zone with several touches and real reactions —
    the shape the score is supposed to reward.

    ``span`` must be **odd** so each dip has a single lowest bar. An even span
    puts the trough on two equal bars, which is a plateau — and the engine
    correctly refuses to call a plateau a pivot, so the fixture would silently
    produce no zone at all.
    """
    if span % 2 == 0:
        raise ValueError("span must be odd so each dip has a unique low")
    bars: list[Candlestick] = []
    for _ in range(cycles):
        for step in range(span):
            # A V: down to the level, then back up by `depth`.
            frac = abs((step / (span - 1)) * 2.0 - 1.0)  # 1 -> 0 -> 1
            price = level + frac * depth
            bars.append(bar(price + 0.4, price - 0.4, close=price))
    return bars


def fixed_volatility_bounce(
    away_low: float, cycles: int = 3, hold: int = 30
) -> list[Candlestick]:
    """A support at 100 that price leaves to ``away_low``, at constant ATR.

    Every case moves in 1.0-sized steps and oscillates 1.0 apart while away, so
    true range — and therefore ATR — is near-identical across cases. Only the
    *distance* from the zone changes.

    This is the only way to test C2 honestly. C2 is ATR-normalised, so a
    self-similar fixture (bigger swings, proportionally bigger ATR) cannot
    discriminate at all — correctly, since a bounce is only "big" relative to
    local volatility.
    """
    thin = 0.02

    def tick(price: float) -> Candlestick:
        return Candlestick(open=price, high=price + thin, low=price - thin,
                           close=price)

    bars: list[Candlestick] = []
    for _ in range(12):  # seed ATR
        bars += [tick(105.0), tick(106.0)]
    for _ in range(cycles):
        bars += [tick(q) for q in (104.0, 103.0, 102.0, 101.0, 100.0)]
        for _ in range(hold):
            bars += [tick(away_low), tick(away_low + 1.0)]
        bars += [tick(103.0), tick(104.0)]
    return bars


def _support_quality(away_low: float, params: SRParams) -> float:
    zones = [
        z
        for z in build_zones(
            fixed_volatility_bounce(away_low), "M15", params, published_only=False
        )
        if z.kind is ZoneKind.SUPPORT
    ]
    assert zones, f"expected a support zone for away_low={away_low}"
    return max(z.score.reaction_quality for z in zones)


def make_zone(
    kind: ZoneKind = ZoneKind.SUPPORT,
    lower: float = 99.0,
    upper: float = 101.0,
    *,
    timeframe: str = "M15",
    score: float = 0.5,
    state: ZoneState = ZoneState.INTACT,
    atr_value: float = 1.0,
    broken_at_index: int | None = None,
    zone_id: int = 1,
) -> Zone:
    """A Zone built directly, for testing the pure functions over zones.

    ``nearest_zones`` / ``confirms_signal`` / ``annotate_confluence`` take zones
    as data, so they are tested against zones stated outright rather than coaxed
    out of a bar fixture — the assertion then says exactly what it depends on.
    """
    return Zone(
        zone_id=zone_id,
        kind=kind,
        lower=lower,
        upper=upper,
        timeframe=timeframe,
        formed_at_index=0,
        origin_pivot_indices=(0,),
        touches=(),
        state=state,
        score=_fake_score(score),
        as_of_index=100,
        atr_at_snapshot=atr_value,
        broken_at_index=broken_at_index,
    )


def _fake_score(total: float) -> ScoreBreakdown:
    params = SRParams()
    if total >= params.strong_threshold:
        band = StrengthBand.STRONG
    elif total >= params.moderate_threshold:
        band = StrengthBand.MODERATE
    else:
        band = StrengthBand.WEAK
    return ScoreBreakdown(
        touch_count=total, reaction_quality=total, timeframe=total,
        recency=total, maturity=total, total=total, band=band,
    )


class TestParams:
    def test_defaults_match_the_spec_table(self) -> None:
        """Spec §8. Pinned so a silent default change cannot invalidate the report."""
        p = SRParams()
        assert p.pivot_strength == 3
        assert p.cluster_atr_multiple == 0.50
        assert p.edge_atr_multiple == 0.15
        assert p.atr_period == 14
        assert p.touch_saturation == 5
        assert p.reaction_atr_mult == 1.00
        assert p.recency_halflife_bars == 200.0
        assert p.maturity_saturation_bars == 500.0
        assert p.break_atr_multiple == 0.50
        assert p.approach_atr == 0.50
        assert p.min_touches == 2
        assert p.min_publish_score == 0.30
        assert p.confirm_atr_distance == 1.50

    def test_weights_match_the_spec(self) -> None:
        p = SRParams()
        assert (p.w_touch_count, p.w_reaction_quality, p.w_timeframe,
                p.w_recency, p.w_maturity) == (0.25, 0.30, 0.20, 0.15, 0.10)
        assert p.weight_sum == pytest.approx(1.0)

    def test_timeframe_weights_match_the_spec(self) -> None:
        assert TIMEFRAME_WEIGHTS == {
            "H4": 1.00, "H1": 0.80, "M15": 0.60, "M5": 0.40, "M1": 0.25
        }

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"pivot_strength": 0}, "pivot_strength"),
            ({"atr_period": 0}, "atr_period"),
            ({"touch_saturation": 0}, "touch_saturation"),
            ({"recency_halflife_bars": 0.0}, "recency_halflife"),
            ({"maturity_saturation_bars": -1.0}, "maturity_saturation"),
            ({"reaction_window_bars": 0}, "reaction_window"),
            ({"moderate_threshold": 0.9}, "thresholds"),
        ],
    )
    def test_rejects_invalid_params(self, kwargs: dict[str, float], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            SRParams(**kwargs)  # type: ignore[arg-type]

    def test_rejects_zero_weights(self) -> None:
        with pytest.raises(ValueError, match="weights must sum"):
            SRParams(
                w_touch_count=0.0, w_reaction_quality=0.0, w_timeframe=0.0,
                w_recency=0.0, w_maturity=0.0,
            )

    def test_rejects_unknown_timeframe(self) -> None:
        with pytest.raises(ValueError, match="unknown timeframe"):
            SupportResistanceEngine("M3")


class TestAtrParity:
    """The incremental ATR must equal the vectorised one, exactly.

    Every threshold in this module is a multiple of ATR. If the streaming value
    drifts from ``indicators.atr``, the engine is silently using different
    tolerances than the spec documents.
    """

    @pytest.mark.parametrize("period", [2, 5, 14, 30])
    def test_matches_indicators_atr(self, period: int) -> None:
        bars = noisy(300, seed=3)
        expected = atr(bars, period)

        engine = SupportResistanceEngine("M5", SRParams(atr_period=period))
        for i, candle in enumerate(bars):
            engine.update(candle)
            if expected[i] is None:
                assert engine.atr is None
            else:
                assert engine.atr == pytest.approx(expected[i], rel=1e-12)

    def test_no_zones_before_atr_exists(self) -> None:
        """Every threshold is ATR-scaled, so there is nothing to compute yet."""
        engine = SupportResistanceEngine("M5")
        engine.extend(noisy(10, seed=5))
        assert engine.atr is None
        assert engine.zones() == []


class TestZoneFormation:
    def test_a_support_zone_forms_from_pivot_lows(self) -> None:
        bars = [*flat(30), *touch_cycle(100.0, 6.0, cycles=3), *flat(30)]
        zones = build_zones(bars, "M15", published_only=False)
        assert any(z.kind is ZoneKind.SUPPORT for z in zones)

    def test_a_resistance_zone_forms_from_pivot_highs(self) -> None:
        bars = [*flat(30, price=100.0)]
        # Spike up repeatedly to the same level.
        for _ in range(3):
            bars += [bar(101, 99, 100)] * 5
            bars += [bar(118, 112, 115)]
            bars += [bar(101, 99, 100)] * 5
        zones = build_zones(bars, "M15", published_only=False)
        assert any(z.kind is ZoneKind.RESISTANCE for z in zones)

    def test_zone_has_width_from_edge_padding(self) -> None:
        """A zero-width zone would almost never register a touch (§3.2)."""
        bars = [*flat(30), *touch_cycle(100.0, 6.0, cycles=3), *flat(20)]
        zones = build_zones(bars, "M15", published_only=False)
        assert zones
        assert all(z.width > 0.0 for z in zones)

    def test_padding_scales_with_atr_not_price(self) -> None:
        """ADR-012: thresholds in ATR, never price.

        The same structure at 100 and at 50,000 must produce proportionally
        sized zones, or bitcoin zones would be hairlines and oil zones oceans.
        """
        small = [*flat(30, price=100.0, width=1.0),
                 *touch_cycle(100.0, 6.0, 3), *flat(20, price=100.0)]
        scale = 500.0
        large = [
            bar(b.high * scale, b.low * scale, b.close * scale, b.open * scale)
            for b in small
        ]

        zs = build_zones(small, "M15", published_only=False)
        zl = build_zones(large, "M15", published_only=False)
        assert zs and zl
        assert zl[0].width == pytest.approx(zs[0].width * scale, rel=1e-6)

    def test_nearby_pivots_cluster_into_one_zone(self) -> None:
        """§3: two pivots a few cents apart on gold are the same level."""
        bars = [*flat(40), *touch_cycle(100.0, 6.0, cycles=4), *flat(20)]
        zones = build_zones(bars, "M15", published_only=False)
        supports = [z for z in zones if z.kind is ZoneKind.SUPPORT]
        assert supports
        # Repeated dips to one level must not create one zone per dip.
        assert len(supports) < 4

    def test_distant_pivots_stay_separate(self) -> None:
        bars = [*flat(30, price=100.0)]
        bars += touch_cycle(100.0, 6.0, cycles=2)
        bars += flat(20, price=200.0)
        bars += touch_cycle(200.0, 6.0, cycles=2)
        bars += flat(20, price=200.0)
        zones = build_zones(bars, "M15", published_only=False)
        supports = sorted(
            (z for z in zones if z.kind is ZoneKind.SUPPORT), key=lambda z: z.mid
        )
        assert len(supports) >= 2
        assert supports[0].mid < 150 < supports[-1].mid

    def test_formed_at_index_is_the_confirmation_index(self) -> None:
        """Not the pivot's own index — a pivot is not knowable when it happens."""
        bars = [*flat(30), *touch_cycle(100.0, 6.0, cycles=3), *flat(20)]
        zones = build_zones(bars, "M15", published_only=False)
        assert zones
        for zone in zones:
            first_pivot = min(zone.origin_pivot_indices)
            assert zone.formed_at_index == first_pivot + SRParams().pivot_strength


class TestTouches:
    def test_consecutive_bars_inside_count_as_one_touch(self) -> None:
        """§5.1. Otherwise a slow drift scores as a wall."""
        engine = SupportResistanceEngine("M15")
        engine.extend(flat(30, price=100.0))
        engine.extend(touch_cycle(100.0, 6.0, cycles=2))

        before = [z.touch_count for z in engine.zones(published_only=False)]
        # Twenty bars parked inside the zone.
        engine.extend([bar(100.6, 99.4, 100.0)] * 20)
        after = [z.touch_count for z in engine.zones(published_only=False)]

        assert before, "expected at least one zone"
        # Each zone gains at most ONE touch from the whole stay.
        assert all(a - b <= 1 for a, b in zip(before, after, strict=False))

    def test_reaction_quality_is_measured_after_the_touch(self) -> None:
        bars = [*flat(30), *touch_cycle(100.0, 8.0, cycles=3), *flat(40)]
        zones = build_zones(bars, "M15", published_only=False)
        supports = [z for z in zones if z.kind is ZoneKind.SUPPORT]
        assert supports
        finalised = [t for z in supports for t in z.touches if t.is_finalised]
        assert finalised, "touches should finalise once the window elapses"
        assert all(t.move_away is not None and t.move_away >= 0.0 for t in finalised)

    def test_stronger_bounce_scores_higher_quality(self) -> None:
        """C2 is what separates a wall from a line on a chart (§4.1).

        ``reaction_atr_mult`` is raised here on purpose. At the default of 1.0
        the component saturates (see the next test), so a comparison at the
        default would compare 1.0 against 1.0 and prove nothing.
        """
        params = SRParams(reaction_atr_mult=4.0)
        qualities = [_support_quality(away, params) for away in (100.2, 101.0, 103.0)]
        assert qualities == sorted(qualities)
        assert qualities[0] < qualities[-1]

    def test_c2_saturates_at_one_atr_with_the_default(self) -> None:
        """A real property of the default, not an incidental detail.

        ``reaction_atr_mult = 1.0`` caps C2 at a one-ATR move away — and on real
        data almost every reaction clears one ATR. So the highest-weighted
        component (0.30) may barely vary, contributing a near-constant to every
        score. Pinned here because §7.3's per-component correlation check is
        what decides whether this makes C2 useless, and that finding must not be
        confused with a bug.
        """
        default = SRParams()
        assert _support_quality(100.2, default) == pytest.approx(1.0)
        assert _support_quality(108.0, default) == pytest.approx(1.0)

    def test_open_touch_is_not_finalised(self) -> None:
        engine = SupportResistanceEngine("M15")
        engine.extend(flat(30, price=100.0))
        engine.extend(touch_cycle(100.0, 6.0, cycles=2))
        engine.extend([bar(100.6, 99.4, 100.0)] * 3)  # still inside

        for zone in engine.zones(published_only=False):
            for touch in zone.touches:
                if touch.is_open:
                    assert touch.quality is None


class TestLifecycle:
    def test_intact_by_default(self) -> None:
        bars = [*flat(30), *touch_cycle(100.0, 6.0, cycles=3), *flat(20)]
        zones = build_zones(bars, "M15", published_only=False)
        assert zones
        assert all(z.state is ZoneState.INTACT for z in zones)

    def test_close_well_beyond_a_support_breaks_it(self) -> None:
        engine = SupportResistanceEngine("M15")
        engine.extend(flat(40, price=100.0))
        engine.extend(touch_cycle(100.0, 6.0, cycles=3))
        engine.extend([bar(101, 99, 100)] * 10)
        assert any(
            z.kind is ZoneKind.SUPPORT
            for z in engine.zones(published_only=False)
        )

        engine.extend([bar(99, 60, 65)] * 5)  # decisive close far below
        supports = [
            z for z in engine.zones(published_only=False)
            if z.kind is ZoneKind.SUPPORT
        ]
        assert supports
        assert all(z.state is not ZoneState.INTACT for z in supports)

    def test_a_wick_through_does_not_break_a_zone(self) -> None:
        """§5.2 / ICC MS-10: a wick is price attempting and failing."""
        engine = SupportResistanceEngine("M15")
        engine.extend(flat(40, price=100.0))
        engine.extend(touch_cycle(100.0, 6.0, cycles=3))
        engine.extend([bar(101, 99, 100)] * 10)

        # Deep wick down, close back at 100.
        engine.extend([bar(101.0, 70.0, 100.0)] * 2)
        supports = [
            z for z in engine.zones(published_only=False)
            if z.kind is ZoneKind.SUPPORT
        ]
        assert supports
        assert any(z.state is ZoneState.INTACT for z in supports)

    def test_broken_zone_retested_becomes_role_reversed(self) -> None:
        engine = SupportResistanceEngine("M15")
        engine.extend(flat(40, price=100.0))
        engine.extend(touch_cycle(100.0, 6.0, cycles=3))
        engine.extend([bar(101, 99, 100)] * 5)
        engine.extend([bar(99, 60, 65)] * 5)  # break down
        engine.extend([bar(100.5, 99.5, 100.0)] * 5)  # return into the zone

        supports = [
            z for z in engine.zones(published_only=False)
            if z.kind is ZoneKind.SUPPORT
        ]
        assert any(z.state is ZoneState.ROLE_REVERSED for z in supports)

    def test_role_reversal_flips_the_effective_kind(self) -> None:
        """SR-7: broken support acts as resistance."""
        zone = make_zone(ZoneKind.SUPPORT, state=ZoneState.ROLE_REVERSED)
        assert zone.effective_kind is ZoneKind.RESISTANCE

    def test_broken_at_index_is_recorded(self) -> None:
        engine = SupportResistanceEngine("M15")
        engine.extend(flat(40, price=100.0))
        engine.extend(touch_cycle(100.0, 6.0, cycles=3))
        engine.extend([bar(99, 60, 65)] * 3)
        broken = [
            z for z in engine.zones(published_only=False)
            if z.state is not ZoneState.INTACT
        ]
        assert broken
        assert all(z.broken_at_index is not None for z in broken)


class TestScore:
    """Each component checked alone — possible only because SR-13 stores them."""

    def test_every_component_is_within_zero_and_one(self) -> None:
        for seed in range(6):
            zones = build_zones(noisy(600, seed=seed), "M5", published_only=False)
            for z in zones:
                s = z.score
                for name, value in s.as_dict().items():
                    if name in {"band", "model"}:
                        continue
                    assert isinstance(value, float)
                    assert 0.0 <= value <= 1.0, f"{name}={value}"

    def test_c1_saturates_at_the_touch_limit(self) -> None:
        zones = build_zones(
            [*flat(40), *touch_cycle(100.0, 6.0, cycles=12), *flat(40)],
            "M15", published_only=False,
        )
        assert zones
        assert max(z.score.touch_count for z in zones) == pytest.approx(1.0)

    def test_c3_is_exactly_the_timeframe_weight(self) -> None:
        for timeframe, weight in TIMEFRAME_WEIGHTS.items():
            zones = build_zones(noisy(400, seed=2), timeframe, published_only=False)
            assert zones
            assert all(z.score.timeframe == weight for z in zones)

    def test_c4_recency_decays_as_price_leaves(self) -> None:
        engine = SupportResistanceEngine("M15")
        engine.extend(flat(40, price=100.0))
        engine.extend(touch_cycle(100.0, 6.0, cycles=3))
        fresh = max(z.score.recency for z in engine.zones(published_only=False))

        engine.extend(flat(300, price=300.0, width=1.0))
        stale = max(z.score.recency for z in engine.zones(published_only=False))
        assert stale < fresh

    def test_c5_maturity_grows_with_survival(self) -> None:
        engine = SupportResistanceEngine("M15")
        engine.extend(flat(40, price=100.0))
        engine.extend(touch_cycle(100.0, 6.0, cycles=3))
        young = max(z.score.maturity for z in engine.zones(published_only=False))

        engine.extend(flat(300, price=100.0))
        old = max(z.score.maturity for z in engine.zones(published_only=False))
        assert old > young

    def test_c4_and_c5_pull_against_each_other(self) -> None:
        """§4.1 states this is deliberate; the test pins that it is real."""
        engine = SupportResistanceEngine("M15")
        engine.extend(flat(40, price=100.0))
        engine.extend(touch_cycle(100.0, 6.0, cycles=3))
        engine.extend(flat(400, price=400.0))

        zones = engine.zones(published_only=False)
        assert zones
        zone = max(zones, key=lambda z: z.score.maturity)
        assert zone.score.maturity > 0.5
        assert zone.score.recency < 0.5

    def test_total_is_the_documented_weighted_mean(self) -> None:
        """§4.3 formula, recomputed independently from the stored components.

        Pins the FROZEN V1 model explicitly. V1 is falsified and no longer the
        default, but ``13-SR-REPORT.md`` must stay reproducible, so its formula
        is still held to the spec.
        """
        params = SRParams(scoring=ScoringModel.COMPOSITE_V1)
        for z in build_zones(
            noisy(500, seed=8), "H1", params, published_only=False
        ):
            s = z.score
            expected = (
                params.w_touch_count * s.touch_count
                + params.w_reaction_quality * s.reaction_quality
                + params.w_timeframe * s.timeframe
                + params.w_recency * s.recency
                + params.w_maturity * s.maturity
            ) / params.weight_sum
            assert s.total == pytest.approx(expected)

    def test_weights_can_be_changed_without_rescaling(self) -> None:
        """§4.3: normalising by the weight sum keeps the score in 0-1."""
        params = SRParams(
            scoring=ScoringModel.COMPOSITE_V1,
            w_touch_count=5.0, w_reaction_quality=3.0, w_timeframe=2.0,
            w_recency=1.0, w_maturity=9.0,
        )
        for z in build_zones(noisy(400, seed=4), "M5", params, published_only=False):
            assert 0.0 <= z.score.total <= 1.0

    @pytest.mark.parametrize(
        ("total", "band"),
        [
            (0.95, StrengthBand.STRONG),
            (0.70, StrengthBand.STRONG),
            (0.69, StrengthBand.MODERATE),
            (0.45, StrengthBand.MODERATE),
            (0.44, StrengthBand.WEAK),
            (0.00, StrengthBand.WEAK),
        ],
    )
    def test_band_boundaries_match_the_spec(self, total: float, band: StrengthBand) -> None:
        """§4.4 thresholds, checked exactly at the boundaries."""
        params = SRParams()
        if total >= params.strong_threshold:
            expected = StrengthBand.STRONG
        elif total >= params.moderate_threshold:
            expected = StrengthBand.MODERATE
        else:
            expected = StrengthBand.WEAK
        assert expected is band


class TestPublishing:
    def test_v1_suppresses_single_touch_zones(self) -> None:
        """§4.5 / SR-10 as originally written: one touch is a turning point."""
        params = SRParams(scoring=ScoringModel.COMPOSITE_V1)
        zones = build_zones(noisy(800, seed=6), "M5", params)
        assert all(z.touch_count >= params.min_touches for z in zones)

    def test_v2_PUBLISHES_single_touch_zones(self) -> None:
        """The inversion, and the bug it caused.

        V2 rates 1-touch zones strongest, so V1's ``min_touches = 2`` hid
        exactly the zones the engine now exists to surface. That made the §6.3
        confirmation filter veto *nothing at all* — a silent no-op that looked
        like "the filter does not help" rather than a wiring fault.
        """
        zones = build_zones(noisy(800, seed=6), "M5")
        assert any(z.touch_count == 1 for z in zones)

    def test_v2_suppresses_the_coin_flip_zones(self) -> None:
        """SR-10's intent, applied to what the data says is insignificant."""
        params = SRParams()
        zones = build_zones(noisy(800, seed=6), "M5")
        assert all(z.score.total >= params.v2_min_publish_score for z in zones)
        # The 5+-touch bin sits at 0.500 and must not be published.
        assert all(z.touch_count < 5 for z in zones)

    def test_low_scoring_zones_are_suppressed(self) -> None:
        params = SRParams(scoring=ScoringModel.COMPOSITE_V1)
        zones = build_zones(noisy(800, seed=6), "M5", params)
        assert all(z.score.total >= params.min_publish_score for z in zones)

    def test_publishing_is_a_subset_of_everything(self) -> None:
        bars = noisy(800, seed=6)
        published = build_zones(bars, "M5")
        everything = build_zones(bars, "M5", published_only=False)
        assert len(published) <= len(everything)

    def test_zones_are_returned_strongest_first(self) -> None:
        zones = build_zones(noisy(900, seed=1), "M15", published_only=False)
        totals = [z.score.total for z in zones]
        assert totals == sorted(totals, reverse=True)


class TestCausality:
    """A zone's score at bar *i* must not change when later bars arrive.

    Spec §7.3 and risk S-2. Without this, the Phase 4 hit-rate measurement would
    be scoring zones using the very reactions it claims to predict.
    """

    @pytest.mark.parametrize("cut", [120, 300, 450, 700])
    def test_snapshot_does_not_change_when_more_bars_arrive(self, cut: int) -> None:
        bars = noisy(800, seed=21)

        truncated = SupportResistanceEngine("M5")
        truncated.extend(bars[:cut])
        expected = truncated.zones(published_only=False)

        full = SupportResistanceEngine("M5")
        for i, candle in enumerate(bars):
            full.update(candle)
            if i == cut - 1:
                actual = full.zones(published_only=False)
                break

        assert len(actual) == len(expected)
        for a, b in zip(actual, expected, strict=True):
            assert a == b, "zone snapshot changed once later bars existed"

    def test_replay_is_identical_at_every_bar(self) -> None:
        """The strong form: no bar index leaks, not just a few sampled ones."""
        bars = noisy(220, seed=22)

        running = SupportResistanceEngine("M15")
        for i, candle in enumerate(bars):
            running.update(candle)
            if i < 60:
                continue
            fresh = SupportResistanceEngine("M15")
            fresh.extend(bars[: i + 1])
            assert running.zones(published_only=False) == fresh.zones(
                published_only=False
            ), f"divergence at bar {i}"

    def test_no_zone_is_reported_before_its_formation_index(self) -> None:
        bars = noisy(400, seed=23)
        engine = SupportResistanceEngine("M5")
        for i, candle in enumerate(bars):
            engine.update(candle)
            for zone in engine.zones(published_only=False):
                assert zone.formed_at_index <= i
                assert zone.as_of_index == i

    def test_a_pivot_is_not_used_before_its_confirmation(self) -> None:
        """Pivot at ``p`` is knowable at ``p + strength``, never earlier."""
        bars = noisy(400, seed=24)
        strength = SRParams().pivot_strength
        engine = SupportResistanceEngine("M5")
        for i, candle in enumerate(bars):
            engine.update(candle)
            for zone in engine.zones(published_only=False):
                for pivot_index in zone.origin_pivot_indices:
                    assert pivot_index + strength <= i

    def test_touches_never_reference_future_bars(self) -> None:
        bars = noisy(400, seed=25)
        engine = SupportResistanceEngine("M5")
        for i, candle in enumerate(bars):
            engine.update(candle)
            for zone in engine.zones(published_only=False):
                for touch in zone.touches:
                    assert touch.start_index <= i
                    assert touch.end_index is None or touch.end_index <= i


class TestNearestZones:
    def test_finds_support_below_and_resistance_above(self) -> None:
        bars = [*flat(40, price=100.0)]
        bars += touch_cycle(100.0, 10.0, cycles=3)   # support near 100
        bars += flat(20, price=110.0)
        for _ in range(3):                            # resistance near 125
            bars += [bar(111, 109, 110)] * 5
            bars += [bar(126, 120, 123)]
            bars += [bar(111, 109, 110)] * 5
        bars += flat(30, price=110.0)

        zones = build_zones(bars, "M15", published_only=False)
        support, resistance = nearest_zones(zones, 110.0)
        assert support is not None and support.mid < 110.0
        assert resistance is not None and resistance.mid > 110.0

    def test_returns_none_when_nothing_is_on_that_side(self) -> None:
        bars = [*flat(40), *touch_cycle(100.0, 6.0, cycles=3), *flat(20)]
        zones = build_zones(bars, "M15", published_only=False)
        support, _ = nearest_zones(zones, 0.0)
        assert support is None

    def test_picks_the_closest_not_the_strongest(self) -> None:
        far = make_zone(ZoneKind.SUPPORT, 49.0, 50.0, score=0.95)
        near = make_zone(ZoneKind.SUPPORT, 94.0, 95.0, score=0.31)
        support, _ = nearest_zones([far, near], 100.0)
        assert support is near

    def test_broken_zones_are_skipped(self) -> None:
        """A broken, not-yet-retested zone has no established role."""
        broken = make_zone(
            ZoneKind.SUPPORT, 94.0, 95.0, score=0.9,
            state=ZoneState.BROKEN, broken_at_index=50,
        )
        support, _ = nearest_zones([broken], 100.0)
        assert support is None

    def test_reversed_resistance_is_offered_as_support(self) -> None:
        """The point of tracking SR-7 at all."""
        reversed_zone = make_zone(
            ZoneKind.RESISTANCE, 94.0, 95.0, score=0.9,
            state=ZoneState.ROLE_REVERSED, broken_at_index=50,
        )
        support, resistance = nearest_zones([reversed_zone], 100.0)
        assert support is reversed_zone
        assert resistance is None

    def test_distance_is_expressed_in_atr(self) -> None:
        zone = make_zone(ZoneKind.SUPPORT, 90.0, 95.0, atr_value=2.5)
        assert zone.distance_in_atr(100.0) == pytest.approx(2.0)  # 5 / 2.5
        assert zone.distance_in_atr(92.0) == 0.0  # inside
        assert zone.distance_in_atr(85.0) == pytest.approx(2.0)

    def test_distance_is_infinite_without_atr(self) -> None:
        """Better than a plausible-looking wrong number."""
        zone = make_zone(ZoneKind.SUPPORT, 90.0, 95.0, atr_value=0.0)
        assert zone.distance_in_atr(100.0) == math.inf



class TestConfirmation:
    """§6.3 — "do not buy into a wall"."""

    def _zone(self, kind: ZoneKind, lower: float, upper: float,
              total: float, atr_value: float = 1.0) -> Zone:
        return make_zone(kind, lower, upper, score=total, atr_value=atr_value)

    def test_buy_blocked_by_near_strong_resistance(self) -> None:
        zone = self._zone(ZoneKind.RESISTANCE, 101.0, 102.0, 0.85)
        ok, reason = confirms_signal([zone], "BUY", 100.5)
        assert not ok
        assert "strong resistance" in reason

    def test_buy_allowed_when_resistance_is_far(self) -> None:
        zone = self._zone(ZoneKind.RESISTANCE, 120.0, 121.0, 0.85)
        ok, _ = confirms_signal([zone], "BUY", 100.0)
        assert ok

    def test_buy_allowed_when_the_wall_is_only_moderate(self) -> None:
        """The filter blocks STRONG zones only — everything would block nothing."""
        zone = self._zone(ZoneKind.RESISTANCE, 101.0, 102.0, 0.50)
        ok, _ = confirms_signal([zone], "BUY", 100.5)
        assert ok

    def test_sell_blocked_by_near_strong_support(self) -> None:
        zone = self._zone(ZoneKind.SUPPORT, 98.0, 99.0, 0.85)
        ok, reason = confirms_signal([zone], "SELL", 99.5)
        assert not ok
        assert "strong support" in reason

    def test_resistance_below_a_buy_does_not_block_it(self) -> None:
        """Only zones in the trade's PATH matter."""
        zone = self._zone(ZoneKind.RESISTANCE, 90.0, 91.0, 0.95)
        ok, _ = confirms_signal([zone], "BUY", 100.0)
        assert ok

    def test_support_above_a_sell_does_not_block_it(self) -> None:
        zone = self._zone(ZoneKind.SUPPORT, 110.0, 111.0, 0.95)
        ok, _ = confirms_signal([zone], "SELL", 100.0)
        assert ok

    def test_broken_zone_does_not_block(self) -> None:
        broken = make_zone(
            ZoneKind.RESISTANCE, 101.0, 102.0, score=0.95,
            state=ZoneState.BROKEN, broken_at_index=60,
        )
        ok, _ = confirms_signal([broken], "BUY", 100.5)
        assert ok

    def test_threshold_is_measured_in_atr(self) -> None:
        """The same gap blocks or allows depending on volatility."""
        tight = self._zone(ZoneKind.RESISTANCE, 102.0, 103.0, 0.9, atr_value=0.5)
        wide = self._zone(ZoneKind.RESISTANCE, 102.0, 103.0, 0.9, atr_value=10.0)
        assert confirms_signal([tight], "BUY", 100.0)[0] is True   # 4.0 ATR away
        assert confirms_signal([wide], "BUY", 100.0)[0] is False   # 0.2 ATR away

    def test_empty_zone_list_confirms(self) -> None:
        ok, reason = confirms_signal([], "BUY", 100.0)
        assert ok
        assert "no strong opposing zone" in reason

    @pytest.mark.parametrize("direction", ["buy", "BUY", " sell ", "Sell"])
    def test_direction_is_case_and_space_tolerant(self, direction: str) -> None:
        confirms_signal([], direction, 100.0)

    def test_rejects_unknown_direction(self) -> None:
        with pytest.raises(ValueError, match="BUY or SELL"):
            confirms_signal([], "LONG", 100.0)

    def test_reason_is_given_on_both_paths(self) -> None:
        """A journal entry should say why a signal was dropped, not just that."""
        blocked = self._zone(ZoneKind.RESISTANCE, 101.0, 102.0, 0.85)
        assert confirms_signal([blocked], "BUY", 100.5)[1]
        assert confirms_signal([], "BUY", 100.5)[1]


class TestConfluence:
    def test_overlapping_zones_across_timeframes_are_counted(self) -> None:
        shared = {"lower": 99.0, "upper": 101.0}
        zones = {
            "M5": [self._z("M5", **shared)],
            "H1": [self._z("H1", **shared)],
            "H4": [self._z("H4", **shared)],
        }
        annotated = annotate_confluence(zones)
        assert all(z.confluence_count == 3 for z in annotated)

    def test_non_overlapping_zones_have_no_confluence(self) -> None:
        zones = {
            "M5": [self._z("M5", 99.0, 101.0)],
            "H1": [self._z("H1", 200.0, 202.0)],
        }
        annotated = annotate_confluence(zones)
        assert all(z.confluence_count == 1 for z in annotated)

    def test_confluence_is_not_folded_into_the_score(self) -> None:
        """§6.2: folding it in would double-count C3 and hide the reasoning."""
        shared = {"lower": 99.0, "upper": 101.0}
        zones = {"M5": [self._z("M5", **shared)], "H4": [self._z("H4", **shared)]}
        annotated = annotate_confluence(zones)
        assert all(z.score.total == 0.5 for z in annotated)

    def test_same_timeframe_does_not_count_as_confluence(self) -> None:
        zones = {"M5": [self._z("M5", 99.0, 101.0), self._z("M5", 99.5, 100.5)]}
        annotated = annotate_confluence(zones)
        assert all(z.confluence_count == 1 for z in annotated)

    @staticmethod
    def _z(timeframe: str, lower: float, upper: float) -> Zone:
        return make_zone(ZoneKind.SUPPORT, lower, upper, timeframe=timeframe)


class TestPruning:
    def test_pruned_zones_are_counted_not_hidden(self) -> None:
        """A report must never imply full coverage when zones were dropped."""
        params = SRParams(max_zones=5, prune_broken_after_bars=50)
        engine = SupportResistanceEngine("M1", params)
        engine.extend(noisy(2000, seed=31, swing=8.0))
        assert len(engine.zones(published_only=False)) <= 5
        assert engine.pruned_count > 0

    def test_intact_zones_survive_the_age_cutoff(self) -> None:
        """Only BROKEN zones age out; an untested level is still a level."""
        params = SRParams(max_zones=1000, prune_broken_after_bars=10)
        engine = SupportResistanceEngine("M15", params)
        engine.extend(flat(40, price=100.0))
        engine.extend(touch_cycle(100.0, 6.0, cycles=3))
        engine.extend(flat(500, price=100.0))

        zones = engine.zones(published_only=False)
        assert any(z.state is ZoneState.INTACT for z in zones)


class TestDegenerateInput:
    def test_empty_input(self) -> None:
        assert build_zones([], "M5") == []

    def test_single_bar(self) -> None:
        assert build_zones([bar(101, 99, 100)], "M5") == []

    def test_perfectly_flat_series_produces_no_zones(self) -> None:
        """Strict inequality: no bar is a strict extreme, so there is no pivot."""
        assert build_zones(flat(500), "M5", published_only=False) == []

    def test_monotonic_series_produces_no_pivots(self) -> None:
        bars = [bar(100 + i + 1, 100 + i, 100 + i + 0.5) for i in range(300)]
        assert build_zones(bars, "M5", published_only=False) == []

    def test_score_is_finite_on_noisy_data(self) -> None:
        for seed in range(8):
            for z in build_zones(noisy(500, seed=seed), "M5", published_only=False):
                assert math.isfinite(z.score.total)

    def test_as_dict_round_trips_every_component(self) -> None:
        """SR-13: the breakdown must be reportable, not just inspectable."""
        zones = build_zones(noisy(500, seed=9), "H1", published_only=False)
        assert zones
        keys = set(zones[0].score.as_dict())
        assert keys == {
            "model",
            "c1_touch_count", "c2_reaction_quality", "c3_timeframe",
            "c4_recency", "c5_maturity", "total", "band",
        }


class TestZoneIdentity:
    def test_zone_id_is_stable_across_snapshots(self) -> None:
        """Needed to follow one zone through time.

        Object identity cannot do it: every snapshot is a fresh frozen instance,
        so without a stable id the validation harness could not tell "this zone
        again" from "a new zone".
        """
        engine = SupportResistanceEngine("M15")
        engine.extend(flat(40, price=100.0))
        engine.extend(touch_cycle(100.0, 6.0, cycles=3))
        first = {z.zone_id for z in engine.zones(published_only=False)}
        assert first

        engine.extend(flat(50, price=100.0))
        later = {z.zone_id for z in engine.zones(published_only=False)}
        assert first <= later

    def test_zone_ids_are_unique(self) -> None:
        zones = build_zones(noisy(800, seed=41), "M5", published_only=False)
        ids = [z.zone_id for z in zones]
        assert len(ids) == len(set(ids))


class TestFormationVisitCounting:
    """One continuous visit must count as ONE touch, including the formation one.

    The pivot window predates the zone, so those bars never pass through the
    live touch loop. Counting the pivot bar by hand instead splits a single
    continuous visit into two touches — which would let a never-retested level
    satisfy SR-10's ``min_touches = 2`` and get published as a real zone.
    """

    def test_a_single_visit_counts_once(self) -> None:
        # One isolated V down to 90, then price leaves and never returns.
        bars = [*flat(40, price=100.0)]
        bars += [bar(p + 0.3, p - 0.3, p) for p in
                 (98, 96, 94, 92, 90, 92, 94, 96, 98)]
        bars += flat(60, price=100.0)

        zones = build_zones(bars, "M15", published_only=False)
        supports = [z for z in zones if z.kind is ZoneKind.SUPPORT]
        assert supports, "the V should produce a support zone"
        assert min(z.touch_count for z in supports) == 1

    def test_a_single_visit_is_not_published_under_v1(self) -> None:
        """SR-10 as originally written. V2 deliberately reverses this."""
        bars = [*flat(40, price=100.0)]
        bars += [bar(p + 0.3, p - 0.3, p) for p in
                 (98, 96, 94, 92, 90, 92, 94, 96, 98)]
        bars += flat(60, price=100.0)

        published = build_zones(
            bars, "M15", SRParams(scoring=ScoringModel.COMPOSITE_V1)
        )
        assert all(z.touch_count >= 2 for z in published)

    def test_lingering_in_the_zone_at_formation_still_counts_once(self) -> None:
        """The case the hand-counted version got wrong."""
        bars = [*flat(40, price=100.0)]
        # Dip to 90, then sit right at the zone for many bars before leaving.
        bars += [bar(p + 0.3, p - 0.3, p) for p in (96, 93, 90)]
        bars += [bar(90.5, 89.8, 90.2)] * 15
        bars += [bar(p + 0.3, p - 0.3, p) for p in (93, 96, 99)]
        bars += flat(60, price=100.0)

        zones = build_zones(bars, "M15", published_only=False)
        supports = [z for z in zones if z.kind is ZoneKind.SUPPORT]
        assert supports
        assert min(z.touch_count for z in supports) == 1

    def test_two_separate_visits_count_twice(self) -> None:
        bars = [*flat(40, price=100.0)]
        for _ in range(2):
            bars += [bar(p + 0.3, p - 0.3, p) for p in
                     (98, 96, 94, 92, 90, 92, 94, 96, 98)]
            bars += flat(30, price=100.0)

        zones = build_zones(bars, "M15", published_only=False)
        supports = [z for z in zones if z.kind is ZoneKind.SUPPORT]
        assert supports
        assert max(z.touch_count for z in supports) >= 2


class TestZonesNear:
    def test_returns_only_zones_within_range(self) -> None:
        engine = SupportResistanceEngine("M15")
        engine.extend(flat(40, price=100.0))
        engine.extend(touch_cycle(100.0, 6.0, cycles=3))
        engine.extend(flat(40, price=100.0))

        near = engine.zones_near(100.0, 2.0, published_only=False)
        assert near
        assert all(z.distance_in_atr(100.0) <= 2.0 + 1e-9 for z in near)

    def test_agrees_with_the_full_listing(self) -> None:
        """The fast path must not change WHICH zones qualify, only the cost."""
        engine = SupportResistanceEngine("M5")
        engine.extend(noisy(900, seed=42))

        price = 100.0
        reach = 50.0  # far enough to admit everything
        near = {z.zone_id for z in engine.zones_near(price, reach)}
        allz = {z.zone_id for z in engine.zones()}
        assert near == allz

    def test_empty_before_atr_exists(self) -> None:
        engine = SupportResistanceEngine("M5")
        engine.extend(noisy(8, seed=43))
        assert engine.zones_near(100.0, 2.0) == []

    def test_applies_the_publish_filter(self) -> None:
        engine = SupportResistanceEngine("M5")
        engine.extend(noisy(900, seed=44))
        published = engine.zones_near(100.0, 50.0, published_only=True)
        everything = engine.zones_near(100.0, 50.0, published_only=False)
        assert len(published) <= len(everything)
        assert all(z.touch_count >= SRParams().min_touches for z in published)
