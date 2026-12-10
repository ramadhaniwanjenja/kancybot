"""Zone scorer tests.

The V2 score is a **probability**, not an index, so the tests hold it to that:
a calibration must be interpretable, must not be silently reorderable, and must
report its own sample sizes. ``TestShippedCalibration`` pins the measured
numbers so a future edit cannot quietly re-fit them and invalidate
``docs/14-SR-FRESHNESS-REPORT.md``.
"""

from __future__ import annotations

import pytest

from goldai.analysis.sr_scoring import (
    COMPOSITE_V1_WEIGHTS,
    FRESHNESS_V2,
    FreshnessCalibration,
    ScoringModel,
    TouchBin,
    calibrate,
    calibration_error,
    discrimination,
    score_composite_v1,
    score_freshness,
    wilson_half_width,
)


def bins(*pairs: tuple[int, float]) -> tuple[TouchBin, ...]:
    return tuple(
        TouchBin(min_touches=t, hold_rate=r, samples=100, label=f"{t}+")
        for t, r in pairs
    )


def calibration(*pairs: tuple[int, float]) -> FreshnessCalibration:
    return FreshnessCalibration(
        bins=bins(*pairs), source="test", total_samples=100 * len(pairs)
    )


class TestTouchBin:
    def test_rejects_a_non_probability_hold_rate(self) -> None:
        """The score IS a probability — a rate above 1 is meaningless."""
        with pytest.raises(ValueError, match="probability"):
            TouchBin(min_touches=1, hold_rate=1.4, samples=10, label="x")

    def test_rejects_zero_touches(self) -> None:
        with pytest.raises(ValueError, match="at least 1"):
            TouchBin(min_touches=0, hold_rate=0.5, samples=10, label="x")

    def test_rejects_negative_samples(self) -> None:
        with pytest.raises(ValueError, match="negative"):
            TouchBin(min_touches=1, hold_rate=0.5, samples=-1, label="x")


class TestFreshnessCalibration:
    def test_maps_touch_count_to_the_right_bin(self) -> None:
        cal = calibration((1, 0.70), (2, 0.56), (5, 0.50))
        assert cal.hold_rate(1) == pytest.approx(0.70)
        assert cal.hold_rate(2) == pytest.approx(0.56)
        assert cal.hold_rate(4) == pytest.approx(0.56)
        assert cal.hold_rate(5) == pytest.approx(0.50)
        assert cal.hold_rate(500) == pytest.approx(0.50)

    def test_zero_touches_does_not_crash(self) -> None:
        """Cannot happen in practice, but a scorer must not break the engine."""
        assert calibration((1, 0.70), (5, 0.50)).hold_rate(0) == pytest.approx(0.70)

    def test_requires_sorted_distinct_bins(self) -> None:
        with pytest.raises(ValueError, match="sorted"):
            FreshnessCalibration(
                bins=bins((1, 0.7), (5, 0.5), (2, 0.6)),
                source="test", total_samples=1,
            )

    def test_requires_a_bin_starting_at_one(self) -> None:
        """Otherwise the freshest zones would fall through to nothing."""
        with pytest.raises(ValueError, match="must start at 1"):
            FreshnessCalibration(
                bins=bins((2, 0.6), (5, 0.5)), source="test", total_samples=1
            )

    def test_requires_at_least_one_bin(self) -> None:
        with pytest.raises(ValueError, match="at least one bin"):
            FreshnessCalibration(bins=(), source="test", total_samples=0)

    def test_describe_includes_sample_counts(self) -> None:
        """A rate without its sample size invites over-reading it."""
        text = FRESHNESS_V2.describe()
        assert "n=" in text
        assert "%" in text

    def test_bin_for_returns_the_cell_not_just_the_rate(self) -> None:
        cal = calibration((1, 0.70), (5, 0.50))
        assert cal.bin_for(3).min_touches == 1
        assert cal.bin_for(9).min_touches == 5


class TestShippedCalibration:
    """Pins the measured numbers behind docs/14-SR-FRESHNESS-REPORT.md.

    If this fails, the calibration was re-fitted. That is allowed — but the
    report has to be regenerated with it, not left claiming the old figures.
    """

    def test_values_match_the_published_report(self) -> None:
        assert [b.hold_rate for b in FRESHNESS_V2.bins] == [0.692, 0.556, 0.500]
        assert [b.min_touches for b in FRESHNESS_V2.bins] == [1, 2, 5]
        assert [b.samples for b in FRESHNESS_V2.bins] == [7_495, 11_595, 46_753]
        assert FRESHNESS_V2.total_samples == 65_843

    def test_hold_rate_falls_with_touch_count(self) -> None:
        """The whole finding, as a single assertion."""
        rates = [b.hold_rate for b in FRESHNESS_V2.bins]
        assert rates == sorted(rates, reverse=True)
        assert rates[0] - rates[-1] > 0.15

    def test_records_its_provenance(self) -> None:
        """A calibration without provenance is just more magic numbers."""
        assert "in-sample" in FRESHNESS_V2.source
        assert FRESHNESS_V2.total_samples > 10_000

    def test_every_bin_has_a_usable_sample(self) -> None:
        assert all(b.samples > 1_000 for b in FRESHNESS_V2.bins)


class TestCalibrate:
    def test_recovers_the_rates_it_was_given(self) -> None:
        observations = (
            [(1, True)] * 70 + [(1, False)] * 30
            + [(7, True)] * 40 + [(7, False)] * 60
        )
        fitted = calibrate(observations, (1, 5), source="test")
        assert fitted.hold_rate(1) == pytest.approx(0.70)
        assert fitted.hold_rate(7) == pytest.approx(0.40)

    def test_counts_samples_per_bin(self) -> None:
        fitted = calibrate([(1, True)] * 12 + [(9, False)] * 5, (1, 5),
                           source="test")
        assert [b.samples for b in fitted.bins] == [12, 5]
        assert fitted.total_samples == 17

    def test_an_empty_bin_scores_one_half(self) -> None:
        """No information, not "never holds" — 0.0 would be a strong claim."""
        fitted = calibrate([(1, True)] * 10, (1, 5), source="test")
        assert fitted.hold_rate(9) == pytest.approx(0.5)
        assert fitted.bin_for(9).samples == 0

    def test_labels_read_naturally(self) -> None:
        fitted = calibrate([(1, True)] * 5, (1, 2, 5), source="test")
        assert [b.label for b in fitted.bins] == [
            "1 touch", "2-4 touches", "5+ touches"
        ]

    def test_requires_the_first_boundary_to_be_one(self) -> None:
        with pytest.raises(ValueError, match="must be 1 touch"):
            calibrate([(1, True)], (2, 5), source="test")

    def test_requires_sorted_distinct_boundaries(self) -> None:
        with pytest.raises(ValueError, match="sorted and distinct"):
            calibrate([(1, True)], (1, 5, 2), source="test")

    def test_handles_no_observations(self) -> None:
        fitted = calibrate([], (1,), source="test")
        assert fitted.hold_rate(1) == pytest.approx(0.5)


class TestCalibrationError:
    def test_perfect_calibration_scores_zero(self) -> None:
        predicted = [0.5] * 100
        actual = [True] * 50 + [False] * 50
        error, _ = calibration_error(predicted, actual)
        assert error == pytest.approx(0.0, abs=1e-9)

    def test_systematic_overconfidence_is_measured(self) -> None:
        predicted = [0.9] * 100
        actual = [True] * 50 + [False] * 50
        error, _ = calibration_error(predicted, actual)
        assert error == pytest.approx(0.4)

    def test_brier_penalises_an_uninformative_forecast(self) -> None:
        """Why Brier is reported next to calibration error.

        Always predicting the base rate is perfectly calibrated and useless.
        Calibration error alone would call it flawless.
        """
        actual = [True] * 50 + [False] * 50
        flat_error, flat_brier = calibration_error([0.5] * 100, actual)
        sharp_error, sharp_brier = calibration_error(
            [1.0] * 50 + [0.0] * 50, actual
        )
        assert flat_error == pytest.approx(sharp_error, abs=1e-9)
        assert sharp_brier < flat_brier

    def test_rejects_mismatched_lengths(self) -> None:
        with pytest.raises(ValueError, match="same length"):
            calibration_error([0.5], [True, False])

    def test_empty_input(self) -> None:
        assert calibration_error([], []) == (0.0, 0.0)


class TestDiscrimination:
    def test_perfect_ranking_scores_one(self) -> None:
        predicted = [0.9] * 50 + [0.1] * 50
        actual = [True] * 50 + [False] * 50
        assert discrimination(predicted, actual) == pytest.approx(1.0)

    def test_backwards_ranking_scores_below_one_half(self) -> None:
        """What V1 did, and the reason re-weighting could not fix it."""
        predicted = [0.1] * 50 + [0.9] * 50
        actual = [True] * 50 + [False] * 50
        assert discrimination(predicted, actual) == pytest.approx(0.0)

    def test_constant_prediction_scores_one_half(self) -> None:
        predicted = [0.5] * 100
        actual = [True] * 50 + [False] * 50
        assert discrimination(predicted, actual) == pytest.approx(0.5)

    def test_ties_are_handled_by_average_rank(self) -> None:
        """Essential here: V2 emits only three distinct values, so almost
        every pair is a tie. Naive AUC would be wrong by a lot."""
        predicted = [0.7, 0.7, 0.5, 0.5]
        actual = [True, False, True, False]
        assert discrimination(predicted, actual) == pytest.approx(0.5)

    def test_single_class_is_undefined_and_returns_one_half(self) -> None:
        assert discrimination([0.1, 0.9], [True, True]) == pytest.approx(0.5)
        assert discrimination([0.1, 0.9], [False, False]) == pytest.approx(0.5)

    def test_rejects_mismatched_lengths(self) -> None:
        with pytest.raises(ValueError, match="same length"):
            discrimination([0.5], [True, False])

    def test_the_shipped_calibration_ranks_the_right_way(self) -> None:
        """Sanity check on the real bins using synthetic outcomes."""
        predicted: list[float] = []
        actual: list[bool] = []
        for touches, count in ((1, 1000), (3, 1000), (9, 1000)):
            rate = FRESHNESS_V2.hold_rate(touches)
            held = int(rate * count)
            predicted += [rate] * count
            actual += [True] * held + [False] * (count - held)
        assert discrimination(predicted, actual) > 0.5


class TestCompositeV1Frozen:
    def test_weights_match_the_spec(self) -> None:
        assert COMPOSITE_V1_WEIGHTS == {
            "touch_count": 0.25, "reaction_quality": 0.30, "timeframe": 0.20,
            "recency": 0.15, "maturity": 0.10,
        }

    def test_is_a_weighted_mean(self) -> None:
        assert score_composite_v1(
            touch_count=1.0, reaction_quality=1.0, timeframe=1.0,
            recency=1.0, maturity=1.0,
        ) == pytest.approx(1.0)
        assert score_composite_v1(
            touch_count=0.0, reaction_quality=0.0, timeframe=0.0,
            recency=0.0, maturity=0.0,
        ) == pytest.approx(0.0)

    def test_matches_a_hand_computation(self) -> None:
        got = score_composite_v1(
            touch_count=1.0, reaction_quality=0.0, timeframe=0.5,
            recency=0.0, maturity=0.0,
        )
        assert got == pytest.approx(0.25 * 1.0 + 0.20 * 0.5)

    def test_rejects_zero_weights(self) -> None:
        with pytest.raises(ValueError, match="positive"):
            score_composite_v1(
                touch_count=1.0, reaction_quality=1.0, timeframe=1.0,
                recency=1.0, maturity=1.0,
                weights=dict.fromkeys(COMPOSITE_V1_WEIGHTS, 0.0),
            )


class TestScoreFreshness:
    def test_returns_the_calibrated_rate(self) -> None:
        cal = calibration((1, 0.70), (5, 0.50))
        assert score_freshness(1, cal) == pytest.approx(0.70)
        assert score_freshness(5, cal) == pytest.approx(0.50)

    def test_output_is_always_a_probability(self) -> None:
        for touches in range(0, 50):
            assert 0.0 <= score_freshness(touches, FRESHNESS_V2) <= 1.0


class TestWilsonHalfWidth:
    def test_narrows_with_sample_size(self) -> None:
        assert wilson_half_width(50, 100) > wilson_half_width(500, 1000)

    def test_no_data_is_maximally_wide(self) -> None:
        assert wilson_half_width(0, 0) == pytest.approx(0.5)


class TestScoringModel:
    def test_freshness_is_the_default_in_params(self) -> None:
        """The owner's decision on 13-SR-REPORT.md §5.3 (option A)."""
        from goldai.analysis.support_resistance import SRParams

        assert SRParams().scoring is ScoringModel.FRESHNESS_V2
        assert SRParams().calibration is FRESHNESS_V2
