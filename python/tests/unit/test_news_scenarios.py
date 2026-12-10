"""Scenario generation tests.

``TestNoUnjustifiedProbabilities`` is the point of this file. NW-5 and conflict
C-10 forbid emitting a probability without calibration, and the enforcement has
to be structural — a caller must not be able to produce a percentage from no
data, even by accident.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from goldai.analysis.news_scenarios import (
    CalibrationStatus,
    Direction,
    Scenario,
    SignConfidence,
    SurpriseCalibration,
    build_scenarios,
    calibrate_from_history,
)
from goldai.core.calendar import (
    CalendarEvent,
    EconomicCalendar,
    EventKind,
)

BASE = datetime(2026, 1, 13, 13, 30, tzinfo=UTC)


def event(
    kind: EventKind = EventKind.CPI,
    *,
    at: datetime = BASE,
    forecast: float | None = 2.9,
    previous: float | None = 3.0,
    actual: float | None = None,
    revision: int = 0,
) -> CalendarEvent:
    return CalendarEvent(
        kind=kind,
        name=f"US {kind.value.upper()}",
        event_time=at,
        available_at=at,
        revision=revision,
        previous=previous,
        forecast=forecast,
        actual=actual,
    )


class TestNoUnjustifiedProbabilities:
    """The central requirement: no number without measurement."""

    def test_probabilities_are_absent_without_calibration(self) -> None:
        result = build_scenarios(event())
        assert result.calibration_status is CalibrationStatus.UNCALIBRATED
        assert not result.has_probabilities
        assert all(s.probability is None for s in result.scenarios)

    def test_a_warning_is_supplied_for_the_ui(self) -> None:
        """Returned as a value so a UI cannot omit it and imply a forecast."""
        result = build_scenarios(event())
        warning = result.display_warning
        assert warning is not None
        assert "not a forecast" in warning

    def test_a_small_sample_still_yields_no_probability(self) -> None:
        small = SurpriseCalibration(
            kind=EventKind.CPI, samples=12, above_forecast_rate=0.58,
            gold_fell_given_above=0.61, source="test",
        )
        result = build_scenarios(event(), calibration=small)
        assert result.calibration_status is CalibrationStatus.INSUFFICIENT_DATA
        assert not result.has_probabilities
        assert result.sample_size == 12
        assert "too few" in (result.display_warning or "")

    def test_a_sufficient_sample_does_yield_probabilities(self) -> None:
        good = SurpriseCalibration(
            kind=EventKind.CPI, samples=48, above_forecast_rate=0.55,
            gold_fell_given_above=0.63, source="test",
        )
        result = build_scenarios(event(), calibration=good)
        assert result.calibration_status is CalibrationStatus.CALIBRATED
        assert result.has_probabilities
        assert result.display_warning is None
        above = result.scenarios[0]
        below = result.scenarios[1]
        assert above.probability == pytest.approx(0.55)
        assert below.probability == pytest.approx(0.45)

    def test_the_threshold_is_configurable_but_enforced(self) -> None:
        cal = SurpriseCalibration(
            kind=EventKind.CPI, samples=20, above_forecast_rate=0.5,
            gold_fell_given_above=0.5, source="test",
        )
        strict = build_scenarios(event(), calibration=cal,
                                 min_calibration_samples=30)
        loose = build_scenarios(event(), calibration=cal,
                                min_calibration_samples=10)
        assert not strict.has_probabilities
        assert loose.has_probabilities

    def test_a_calibration_for_the_wrong_event_is_refused(self) -> None:
        """Pairing a CPI calibration with an NFP event would be silent nonsense."""
        cal = SurpriseCalibration(
            kind=EventKind.CPI, samples=50, above_forecast_rate=0.5,
            gold_fell_given_above=0.5, source="test",
        )
        with pytest.raises(ValueError, match="calibration is for"):
            build_scenarios(event(EventKind.NFP), calibration=cal)

    def test_a_scenario_rejects_an_impossible_probability(self) -> None:
        with pytest.raises(ValueError, match="probability"):
            Scenario(
                condition="x", direction=Direction.BULLISH,
                sign_confidence=SignConfidence.HIGH, explanation="y",
                probability=1.4,
            )

    def test_surprise_calibration_rejects_impossible_rates(self) -> None:
        with pytest.raises(ValueError, match="above_forecast_rate"):
            SurpriseCalibration(
                kind=EventKind.CPI, samples=50, above_forecast_rate=1.5,
                gold_fell_given_above=0.5, source="test",
            )


class TestDirections:
    """§4.2 — a documented relationship, with confidence in the SIGN only."""

    @pytest.mark.parametrize(
        ("kind", "confidence"),
        [
            (EventKind.CPI, SignConfidence.HIGH),
            (EventKind.PPI, SignConfidence.MODERATE),
            (EventKind.NFP, SignConfidence.MODERATE),
            (EventKind.FOMC_STATEMENT, SignConfidence.HIGH),
            (EventKind.FOMC_PRESS_CONFERENCE, SignConfidence.MODERATE),
        ],
    )
    def test_sign_confidence_matches_the_spec(
        self, kind: EventKind, confidence: SignConfidence
    ) -> None:
        result = build_scenarios(event(kind))
        assert result.scenarios[0].sign_confidence is confidence

    def test_hot_print_is_bearish_for_gold(self) -> None:
        """The sign is about GOLD, not the dollar — it is easy to invert."""
        result = build_scenarios(event(EventKind.CPI))
        assert result.scenarios[0].direction is Direction.BEARISH
        assert result.scenarios[1].direction is Direction.BULLISH
        assert result.scenarios[2].direction is Direction.NEUTRAL

    def test_fomc_uses_hawkish_wording(self) -> None:
        """"Above forecast" is meaningless for a policy statement."""
        result = build_scenarios(event(EventKind.FOMC_STATEMENT))
        assert "hawkish" in result.scenarios[0].condition
        assert "dovish" in result.scenarios[1].condition

    def test_non_fomc_uses_forecast_wording(self) -> None:
        result = build_scenarios(event(EventKind.CPI))
        assert "above forecast" in result.scenarios[0].condition

    def test_every_scenario_explains_itself(self) -> None:
        """NW-4 requires an explanation, not just a label."""
        for kind in (
            EventKind.CPI, EventKind.PPI, EventKind.NFP,
            EventKind.FOMC_STATEMENT, EventKind.FOMC_PRESS_CONFERENCE,
        ):
            for scenario in build_scenarios(event(kind)).scenarios:
                assert len(scenario.explanation) > 40

    def test_the_neutral_branch_mentions_spread(self) -> None:
        """Even an in-line print widens spread, which is the real exposure."""
        result = build_scenarios(event())
        assert "spread" in result.scenarios[2].explanation.lower()

    def test_three_scenarios_always(self) -> None:
        """NW-4: bullish, bearish and neutral."""
        for kind in (EventKind.CPI, EventKind.NFP, EventKind.FOMC_STATEMENT):
            assert len(build_scenarios(event(kind)).scenarios) == 3

    def test_unmonitored_events_are_refused(self) -> None:
        """NW-1 covers exactly four releases."""
        other = CalendarEvent(
            kind=EventKind.OTHER, name="Retail Sales",
            event_time=BASE, available_at=BASE,
        )
        with pytest.raises(ValueError, match="not a monitored event"):
            build_scenarios(other)


class TestDataQuality:
    """NW-4's data-quality indicator — facts, not a grade."""

    def test_a_missing_forecast_is_flagged(self) -> None:
        result = build_scenarios(event(forecast=None))
        assert not result.data_quality.has_forecast
        assert not result.data_quality.complete
        assert any("no forecast" in n for n in result.data_quality.notes)

    def test_a_missing_previous_is_flagged(self) -> None:
        result = build_scenarios(event(previous=None))
        assert any("previous" in n for n in result.data_quality.notes)

    def test_a_complete_fresh_record_has_no_notes(self) -> None:
        result = build_scenarios(event(), calendar_age_hours=2.0)
        assert result.data_quality.complete
        assert result.data_quality.notes == ()

    def test_a_stale_calendar_is_flagged(self) -> None:
        result = build_scenarios(event(), calendar_age_hours=100.0)
        assert any("old" in n for n in result.data_quality.notes)

    def test_a_revision_is_flagged(self) -> None:
        """A revised print is not the number the market reacted to."""
        result = build_scenarios(event(revision=2))
        assert any("revision" in n for n in result.data_quality.notes)


class TestCalibrateFromHistory:
    def _calendar(
        self, n: int, *, with_actuals: bool = True
    ) -> EconomicCalendar:
        events = []
        for i in range(n):
            at = BASE + timedelta(days=30 * i)
            events.append(
                CalendarEvent(
                    kind=EventKind.CPI, name="US CPI YoY",
                    event_time=at, available_at=at,
                    previous=3.0, forecast=2.9,
                    actual=(3.1 if i % 2 == 0 else 2.7) if with_actuals else None,
                )
            )
        return EconomicCalendar(
            events=tuple(events),
            exported_at=BASE + timedelta(days=30 * n),
        )

    def test_too_little_history_returns_none(self) -> None:
        """None rather than a caveated calibration — a caveat can be dropped."""
        book = self._calendar(10)
        outcomes = {e.event_time: True for e in book.events}
        assert calibrate_from_history(book, EventKind.CPI, outcomes) is None

    def test_missing_gold_outcomes_returns_none(self) -> None:
        """The marginal is not what NW-5 asks for; the conditional is."""
        book = self._calendar(60)
        assert calibrate_from_history(book, EventKind.CPI, None) is None
        assert calibrate_from_history(book, EventKind.CPI, {}) is None

    def test_unreleased_events_are_excluded(self) -> None:
        book = self._calendar(60, with_actuals=False)
        outcomes = {e.event_time: True for e in book.events}
        assert calibrate_from_history(book, EventKind.CPI, outcomes) is None

    def test_a_sufficient_history_calibrates(self) -> None:
        book = self._calendar(60)
        outcomes = {e.event_time: True for e in book.events}
        cal = calibrate_from_history(book, EventKind.CPI, outcomes)
        assert cal is not None
        assert cal.samples == 60
        # Alternating actuals: half beat the forecast.
        assert cal.above_forecast_rate == pytest.approx(0.5)
        assert cal.gold_fell_given_above == pytest.approx(1.0)
        assert "matched releases" in cal.source

    def test_the_conditional_is_measured_not_assumed(self) -> None:
        book = self._calendar(60)
        # Gold fell after only a third of the beats.
        above = [e for e in book.events if (e.surprise or 0) > 0]
        outcomes = {
            e.event_time: (i % 3 == 0) for i, e in enumerate(above)
        }
        outcomes.update(
            {e.event_time: False for e in book.events if (e.surprise or 0) <= 0}
        )
        cal = calibrate_from_history(book, EventKind.CPI, outcomes)
        assert cal is not None
        assert 0.0 < cal.gold_fell_given_above < 0.5

    def test_a_different_kind_yields_nothing(self) -> None:
        book = self._calendar(60)
        outcomes = {e.event_time: True for e in book.events}
        assert calibrate_from_history(book, EventKind.NFP, outcomes) is None

    def test_an_end_to_end_calibrated_scenario(self) -> None:
        """The whole path, so the honest branch is not the only one tested."""
        book = self._calendar(60)
        outcomes = {e.event_time: True for e in book.events}
        cal = calibrate_from_history(book, EventKind.CPI, outcomes)
        assert cal is not None

        upcoming = CalendarEvent(
            kind=EventKind.CPI, name="US CPI YoY",
            event_time=BASE + timedelta(days=2000),
            available_at=BASE + timedelta(days=2000),
            previous=3.0, forecast=2.8,
        )
        result = build_scenarios(upcoming, calibration=cal)
        assert result.calibration_status is CalibrationStatus.CALIBRATED
        assert result.has_probabilities
        assert result.display_warning is None
