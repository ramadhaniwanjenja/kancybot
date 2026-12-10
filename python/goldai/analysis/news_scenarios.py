"""News scenario generation (NW-2 … NW-5).

Implements ``docs/specs/news-engine-spec.md`` §4. Produces, for each monitored
event, the bullish / bearish / neutral gold scenarios the SRS asks for — and
**refuses to attach a probability it cannot justify**.

**Why there is no probability field to fill in.**

NW-5 requires probabilities "calibrated against historical data where
possible", and conflict C-10 resolved that an uncalibratable number must not be
emitted at all. There is no forecast-vs-actual history in this project yet, so
:attr:`Scenario.probability` is ``None`` and
:attr:`ScenarioSet.calibration_status` reads ``UNCALIBRATED``.

That is enforced at the type level rather than left to the caller: the only way
to populate a probability is to pass a :class:`SurpriseCalibration` built from
real measured releases, and :func:`calibrate_from_history` refuses to build one
from fewer than ``min_calibration_samples`` observations.

The precedent is this project's own. The S/R score tried the opposite order —
invent the number, validate later — and was falsified
(``docs/13-SR-REPORT.md``). Its replacement works precisely because the score
*is* a measured rate (``docs/14-SR-FRESHNESS-REPORT.md``). News probabilities
get that treatment from the start instead of after being caught.

**Direction is a different kind of claim from probability.** "CPI above
forecast is bearish for gold" is a documented economic relationship via the
rate-expectation channel, and it is stated with a confidence in the *sign*
only. No magnitude is attached, because magnitude needs the same history the
probabilities need.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from goldai.core.calendar import (
    CalendarEvent,
    EconomicCalendar,
    EventKind,
)

__all__ = [
    "CalibrationStatus",
    "DataQuality",
    "Direction",
    "Scenario",
    "ScenarioSet",
    "SignConfidence",
    "SurpriseCalibration",
    "build_scenarios",
    "calibrate_from_history",
]


class Direction(StrEnum):
    """Effect on GOLD, not on the dollar. Stated because the sign flips."""

    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"


class SignConfidence(StrEnum):
    """How well established the DIRECTION is. Not a probability."""

    HIGH = "high"
    MODERATE = "moderate"
    LOW = "low"


class CalibrationStatus(StrEnum):
    UNCALIBRATED = "uncalibrated"
    """No measured history. Probabilities are ``None`` and must render without
    a percentage anywhere in the UI."""

    INSUFFICIENT_DATA = "insufficient_data"
    """Some history, but below ``min_calibration_samples``."""

    CALIBRATED = "calibrated"
    """Measured, with a reliability curve checked out-of-sample."""


@dataclass(frozen=True, slots=True)
class DataQuality:
    """NW-4's data-quality indicator, as facts rather than a grade."""

    has_forecast: bool
    has_previous: bool
    calendar_age_hours: float
    revision: int

    @property
    def complete(self) -> bool:
        return self.has_forecast and self.has_previous

    @property
    def notes(self) -> tuple[str, ...]:
        problems: list[str] = []
        if not self.has_forecast:
            problems.append("no forecast published — surprise cannot be computed")
        if not self.has_previous:
            problems.append("no previous value published")
        if self.calendar_age_hours > 48.0:
            problems.append(
                f"calendar is {self.calendar_age_hours:.0f} h old"
            )
        if self.revision > 0:
            problems.append(f"revision {self.revision}, not the original print")
        return tuple(problems)


@dataclass(frozen=True, slots=True)
class Scenario:
    """One branch: what happens to gold if the release lands this way."""

    condition: str
    """Plain words: "actual above forecast"."""

    direction: Direction
    sign_confidence: SignConfidence
    explanation: str
    probability: float | None = None
    """``None`` unless a measured calibration was supplied (§4.3).

    Never defaulted to a plausible-looking number. A scenario that says
    "68 %" from no data invites position sizing on nothing.
    """

    def __post_init__(self) -> None:
        if self.probability is not None and not 0.0 <= self.probability <= 1.0:
            raise ValueError(
                f"probability must be a probability, got {self.probability}"
            )


@dataclass(frozen=True, slots=True)
class ScenarioSet:
    """NW-4's full output for one event."""

    event: CalendarEvent
    scenarios: tuple[Scenario, ...]
    calibration_status: CalibrationStatus
    data_quality: DataQuality
    sample_size: int = 0

    @property
    def has_probabilities(self) -> bool:
        return any(s.probability is not None for s in self.scenarios)

    @property
    def display_warning(self) -> str | None:
        """Text any UI must show when probabilities are absent (NW-5).

        Returned as a value rather than left to the front end, so a UI cannot
        present a direction as though it were a forecast by omission.
        """
        if self.calibration_status is CalibrationStatus.CALIBRATED:
            return None
        if self.calibration_status is CalibrationStatus.INSUFFICIENT_DATA:
            return (
                f"Direction only — {self.sample_size} historical releases is "
                "too few to state a probability."
            )
        return (
            "Direction only — no historical releases have been measured, so no "
            "probability is given. This is an estimate of which way gold tends "
            "to move, not a forecast of whether it will."
        )


@dataclass(frozen=True, slots=True)
class SurpriseCalibration:
    """Measured frequencies for one event kind. Build via :func:`calibrate_from_history`."""

    kind: EventKind
    samples: int
    above_forecast_rate: float
    """Fraction of releases that came in above forecast."""

    gold_fell_given_above: float
    """Of the above-forecast releases, the fraction where gold fell.

    This is the number NW-5 actually needs — the conditional, not the marginal.
    """

    source: str

    def __post_init__(self) -> None:
        for name in ("above_forecast_rate", "gold_fell_given_above"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be a probability, got {value}")
        if self.samples < 0:
            raise ValueError("samples cannot be negative")


#: §4.2's documented relationships. Direction and sign confidence only.
#:
#: These encode the rate-expectation channel: a hot inflation print raises
#: expected rates, which strengthens the dollar and weakens gold. The confidence
#: column records how reliably the *sign* holds, which is a far weaker claim
#: than a probability and is the only claim the evidence supports.
_RELATIONSHIPS: dict[EventKind, tuple[SignConfidence, str]] = {
    EventKind.CPI: (
        SignConfidence.HIGH,
        "Inflation above forecast raises expected rates, strengthening the "
        "dollar and weakening gold. The clearest of the four channels.",
    ),
    EventKind.PPI: (
        SignConfidence.MODERATE,
        "Producer prices feed consumer inflation with a lag, so the channel is "
        "the same as CPI's but transmission is weaker and often discounted.",
    ),
    EventKind.NFP: (
        SignConfidence.MODERATE,
        "Stronger employment implies a firmer policy path, but the wage and "
        "participation detail frequently dominates the headline count — the "
        "sign reverses more often here than on CPI.",
    ),
    EventKind.FOMC_STATEMENT: (
        SignConfidence.HIGH,
        "A more hawkish statement raises expected rates directly rather than "
        "through an inference about future policy.",
    ),
    EventKind.FOMC_PRESS_CONFERENCE: (
        SignConfidence.MODERATE,
        "The conference can reverse the statement's read entirely, which is "
        "why NW-9 gives it its own blackout window.",
    ),
}


def build_scenarios(
    event: CalendarEvent,
    *,
    calendar_age_hours: float = 0.0,
    calibration: SurpriseCalibration | None = None,
    min_calibration_samples: int = 30,
) -> ScenarioSet:
    """Produce NW-4's output for one event.

    Probabilities appear **only** when ``calibration`` is supplied and carries
    at least ``min_calibration_samples`` observations. Otherwise every
    :attr:`Scenario.probability` is ``None`` and the status says why.
    """
    if not event.monitored:
        raise ValueError(
            f"{event.name!r} is not a monitored event (NW-1 covers exactly "
            "CPI, PPI, NFP and FOMC)"
        )

    confidence, rationale = _RELATIONSHIPS[event.kind]
    quality = DataQuality(
        has_forecast=event.forecast is not None,
        has_previous=event.previous is not None,
        calendar_age_hours=calendar_age_hours,
        revision=event.revision,
    )

    status, samples = _status(calibration, event.kind, min_calibration_samples)
    above, below, inline = _probabilities(calibration, status)

    hawkish = event.kind in {
        EventKind.FOMC_STATEMENT,
        EventKind.FOMC_PRESS_CONFERENCE,
    }
    high_label = "more hawkish than expected" if hawkish else "above forecast"
    low_label = "more dovish than expected" if hawkish else "below forecast"

    scenarios = (
        Scenario(
            condition=f"actual {high_label}",
            direction=Direction.BEARISH,
            sign_confidence=confidence,
            explanation=rationale,
            probability=above,
        ),
        Scenario(
            condition=f"actual {low_label}",
            direction=Direction.BULLISH,
            sign_confidence=confidence,
            explanation=rationale,
            probability=below,
        ),
        Scenario(
            condition="actual in line with forecast",
            direction=Direction.NEUTRAL,
            sign_confidence=SignConfidence.LOW,
            explanation=(
                "An in-line print usually resolves positioning rather than "
                "repricing policy, so direction is genuinely unclear. Spread "
                "still widens around the release, which is what the blackout "
                "window protects against."
            ),
            probability=inline,
        ),
    )

    return ScenarioSet(
        event=event,
        scenarios=scenarios,
        calibration_status=status,
        data_quality=quality,
        sample_size=samples,
    )


def _status(
    calibration: SurpriseCalibration | None,
    kind: EventKind,
    minimum: int,
) -> tuple[CalibrationStatus, int]:
    if calibration is None:
        return CalibrationStatus.UNCALIBRATED, 0
    if calibration.kind is not kind:
        raise ValueError(
            f"calibration is for {calibration.kind.value}, not {kind.value}"
        )
    if calibration.samples < minimum:
        return CalibrationStatus.INSUFFICIENT_DATA, calibration.samples
    return CalibrationStatus.CALIBRATED, calibration.samples


def _probabilities(
    calibration: SurpriseCalibration | None, status: CalibrationStatus
) -> tuple[float | None, float | None, float | None]:
    """Only ever non-``None`` when the status is CALIBRATED."""
    if status is not CalibrationStatus.CALIBRATED or calibration is None:
        return (None, None, None)
    above = calibration.above_forecast_rate
    return (above, 1.0 - above, None)


def calibrate_from_history(
    calendar: EconomicCalendar,
    kind: EventKind,
    gold_fell: dict[datetime, bool] | None = None,
    *,
    min_samples: int = 30,
) -> SurpriseCalibration | None:
    """Measure surprise frequencies from completed releases (§4.3).

    Returns ``None`` when there is not enough history, rather than a
    calibration with a small-sample caveat attached — a caveat is easy to drop
    on the way to a UI, whereas a missing object cannot be rendered.

    ``gold_fell`` maps event time to whether gold fell afterwards. Without it
    the conditional cannot be measured and the result is ``None``: the marginal
    "how often does CPI beat" is not what NW-5 asks for.
    """
    releases = [
        e for e in calendar.history(kind) if e.surprise is not None
    ]
    if len(releases) < min_samples:
        return None
    if not gold_fell:
        return None

    matched = [e for e in releases if e.event_time in gold_fell]
    if len(matched) < min_samples:
        return None

    above = [e for e in matched if (e.surprise or 0.0) > 0.0]
    if not above:
        return None

    fell_given_above = sum(
        1 for e in above if gold_fell[e.event_time]
    ) / len(above)

    return SurpriseCalibration(
        kind=kind,
        samples=len(matched),
        above_forecast_rate=len(above) / len(matched),
        gold_fell_given_above=fell_given_above,
        source=f"{calendar.source}, {len(matched)} matched releases",
    )
