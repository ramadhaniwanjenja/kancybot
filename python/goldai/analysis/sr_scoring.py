"""Zone strength scorers.

Two models live here, and keeping both is deliberate:

- :data:`COMPOSITE_V1` — the five-component weighted sum from
  ``docs/specs/support-resistance-spec.md`` §4. **Frozen.** It was measured and
  falsified (`docs/13-SR-REPORT.md`), and it is kept so that report stays
  reproducible. Same discipline as ``strategies/momentum_v1.py``: a baseline
  that moves is not a baseline.
- :data:`FRESHNESS_V2` — the replacement, approved as option A of
  ``13-SR-REPORT.md`` §5.3.

**What makes V2 different in kind, not just in parameters.**

V1 invented five components and five weights, then asked whether the result
predicted anything. V2 has no invented numbers at all: the score **is** a
measured hold rate. A zone scoring 0.69 means "approaches to zones like this one
held 69 % of the time in the calibration sample". That makes it

- directly interpretable — it is a probability, not an index;
- directly falsifiable — compare predicted against actual out-of-sample, which
  is what a calibration check does;
- free of arbitrary weights, which is what SR-13 asked for in the first place.

**Why V2 uses exactly one feature.** Not for simplicity — because everything
else measured as inert or redundant (`docs/14-SR-FRESHNESS-REPORT.md` §2):

| Candidate | Why it is not in the score |
|---|---|
| Zone age / maturity | Flat within every touch bucket; it was a proxy for touch count |
| Timeframe | Ordering vanishes and mildly reverses once touch count is
  controlled for — the pooled effect was composition, not timeframe |
| Reaction quality | Saturates at one ATR, and its apparent signal was age leaking in |
| Recency | No monotonic pattern |
| Zone kind | 69.6 % vs 68.5 % fresh, 49.5 % vs 50.3 % stale — no asymmetry |

Adding any of them would be decoration, which SR-13 forbids.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from enum import StrEnum

__all__ = [
    "COMPOSITE_V1_WEIGHTS",
    "FRESHNESS_V2",
    "FreshnessCalibration",
    "ScoringModel",
    "TouchBin",
]


class ScoringModel(StrEnum):
    """Which scorer a :class:`~goldai.analysis.support_resistance.SRParams` selects."""

    COMPOSITE_V1 = "composite_v1"
    """Spec §4's weighted sum. Frozen; falsified. Kept for reproducibility."""

    FRESHNESS_V2 = "freshness_v2"
    """Calibrated hold probability from touch count. The default."""


#: §4.3 weights, recorded here so the frozen V1 cannot drift if SRParams changes.
COMPOSITE_V1_WEIGHTS: dict[str, float] = {
    "touch_count": 0.25,
    "reaction_quality": 0.30,
    "timeframe": 0.20,
    "recency": 0.15,
    "maturity": 0.10,
}


@dataclass(frozen=True, slots=True)
class TouchBin:
    """One calibration cell: "zones with this many touches held this often"."""

    min_touches: int
    """Lower bound, inclusive. Bins are contiguous and open-ended at the top."""

    hold_rate: float
    """Measured fraction of approaches that reacted rather than broke."""

    samples: int
    """Resolved approaches behind ``hold_rate``. Published so a thin cell is visible."""

    label: str

    def __post_init__(self) -> None:
        if self.min_touches < 1:
            raise ValueError("min_touches must be at least 1")
        if not 0.0 <= self.hold_rate <= 1.0:
            raise ValueError(f"hold_rate must be a probability, got {self.hold_rate}")
        if self.samples < 0:
            raise ValueError("samples cannot be negative")


@dataclass(frozen=True, slots=True)
class FreshnessCalibration:
    """A measured mapping from touch count to hold probability.

    Carries its own provenance. A calibration without provenance is just more
    magic numbers, and the whole point of V2 is that there are none.
    """

    bins: tuple[TouchBin, ...]
    source: str
    """Where these numbers came from — dataset, period, split."""

    total_samples: int

    def __post_init__(self) -> None:
        if not self.bins:
            raise ValueError("a calibration needs at least one bin")
        lowers = [b.min_touches for b in self.bins]
        if lowers != sorted(lowers) or len(set(lowers)) != len(lowers):
            raise ValueError("bins must be sorted by min_touches and distinct")
        if lowers[0] != 1:
            raise ValueError("the first bin must start at 1 touch")

    def hold_rate(self, touches: int) -> float:
        """Estimated probability this zone holds, given its touch count.

        A zone with zero recorded touches cannot happen in practice (the
        formation visit is always counted), but is treated as the freshest bin
        rather than raising — a scorer should not be able to crash the engine.
        """
        chosen = self.bins[0]
        for candidate in self.bins:
            if touches >= candidate.min_touches:
                chosen = candidate
            else:
                break
        return chosen.hold_rate

    def bin_for(self, touches: int) -> TouchBin:
        chosen = self.bins[0]
        for candidate in self.bins:
            if touches >= candidate.min_touches:
                chosen = candidate
            else:
                break
        return chosen

    def describe(self) -> str:
        parts = [
            f"{b.label}: {b.hold_rate * 100:.1f}% (n={b.samples:,})"
            for b in self.bins
        ]
        return " | ".join(parts)


#: The default V2 calibration.
#:
#: Measured **in-sample only** (the first 70 % of each series by bar index) so
#: that the remaining 30 % is a genuine out-of-sample test. The out-of-sample
#: result is reported in ``docs/14-SR-FRESHNESS-REPORT.md`` §3; these numbers
#: were fixed before that check was run.
#:
#: Three bins, not five. Touch counts 2, 3 and 4 measured at 56.5 / 55.3 /
#: 57.4 % with heavily overlapping intervals — splitting them would be fitting
#: noise, and the non-monotonic 3-versus-4 ordering would make the score
#: non-monotonic for no reason.
FRESHNESS_V2 = FreshnessCalibration(
    bins=(
        TouchBin(min_touches=1, hold_rate=0.692, samples=7_495, label="1 touch"),
        TouchBin(min_touches=2, hold_rate=0.556, samples=11_595, label="2-4 touches"),
        TouchBin(min_touches=5, hold_rate=0.500, samples=46_753, label="5+ touches"),
    ),
    source=(
        "Exness-MT5Trial10 export, 4 symbols x M5/M15/H1/H4, "
        "in-sample = first 70% of each series by bar index"
    ),
    total_samples=65_843,
)


def score_freshness(touches: int, calibration: FreshnessCalibration) -> float:
    """V2: the score **is** the calibrated hold probability."""
    return calibration.hold_rate(touches)


def score_composite_v1(
    *,
    touch_count: float,
    reaction_quality: float,
    timeframe: float,
    recency: float,
    maturity: float,
    weights: dict[str, float] | None = None,
) -> float:
    """V1: spec §4.3's weighted mean. **Frozen — do not tune.**

    Falsified in ``docs/13-SR-REPORT.md``. Retained only so that report can be
    regenerated; changing it would silently invalidate a published measurement.
    """
    w = weights or COMPOSITE_V1_WEIGHTS
    total_weight = sum(w.values())
    if total_weight <= 0:
        raise ValueError("composite weights must sum to a positive number")
    return (
        w["touch_count"] * touch_count
        + w["reaction_quality"] * reaction_quality
        + w["timeframe"] * timeframe
        + w["recency"] * recency
        + w["maturity"] * maturity
    ) / total_weight


def calibrate(
    observations: list[tuple[int, bool]],
    boundaries: tuple[int, ...] = (1, 2, 5),
    *,
    source: str,
) -> FreshnessCalibration:
    """Build a calibration from ``(touches, reacted)`` pairs.

    ``boundaries`` are the inclusive lower bounds of each bin. The defaults
    reproduce :data:`FRESHNESS_V2`'s shape; pass others to test a different
    binning, but report the sample count per bin either way — a bin with 30
    observations is a guess wearing a decimal point.
    """
    if not boundaries or boundaries[0] != 1:
        raise ValueError("the first boundary must be 1 touch")
    if list(boundaries) != sorted(set(boundaries)):
        raise ValueError("boundaries must be sorted and distinct")

    tallies: dict[int, list[int]] = {b: [0, 0] for b in boundaries}
    for touches, reacted in observations:
        chosen = boundaries[0]
        for candidate in boundaries:
            if touches >= candidate:
                chosen = candidate
            else:
                break
        tallies[chosen][0 if reacted else 1] += 1

    bins: list[TouchBin] = []
    for index, lower in enumerate(boundaries):
        held, failed = tallies[lower]
        total = held + failed
        upper = boundaries[index + 1] - 1 if index + 1 < len(boundaries) else None
        if upper is None:
            label = f"{lower}+ touches"
        elif upper == lower:
            label = f"{lower} touch" if lower == 1 else f"{lower} touches"
        else:
            label = f"{lower}-{upper} touches"
        bins.append(
            TouchBin(
                min_touches=lower,
                # An empty bin gets 0.5 — "no information", not "never holds".
                hold_rate=held / total if total else 0.5,
                samples=total,
                label=label,
            )
        )

    return FreshnessCalibration(
        bins=tuple(bins), source=source, total_samples=len(observations)
    )


def calibration_error(
    predicted: list[float], actual: list[bool]
) -> tuple[float, float]:
    """``(mean absolute calibration error, Brier score)``.

    Calibration error asks the question that matters for V2: when the score says
    0.69, does 69 % actually happen? A score can rank correctly and still be
    badly calibrated, and since V2's score is stated as a probability, being
    wrong about the level is a real defect rather than a presentation detail.

    Brier is included because a perfectly calibrated but uninformative score —
    always predicting the base rate — has zero calibration error. Brier
    penalises that.
    """
    if len(predicted) != len(actual):
        raise ValueError("predicted and actual must be the same length")
    if not predicted:
        return (0.0, 0.0)

    by_prediction: dict[float, list[bool]] = {}
    for p, a in zip(predicted, actual, strict=True):
        by_prediction.setdefault(round(p, 6), []).append(a)

    weighted = 0.0
    for p, outcomes in by_prediction.items():
        observed = statistics.fmean(1.0 if o else 0.0 for o in outcomes)
        weighted += abs(p - observed) * len(outcomes)
    mean_error = weighted / len(predicted)

    brier = statistics.fmean(
        (p - (1.0 if a else 0.0)) ** 2
        for p, a in zip(predicted, actual, strict=True)
    )
    return (mean_error, brier)


def discrimination(
    predicted: list[float], actual: list[bool]
) -> float:
    """Area under the ROC curve, by pairwise comparison.

    0.5 is a coin flip. Reported alongside calibration because the two can
    disagree: V1 was both badly calibrated *and* actively misleading (AUC below
    0.5), and distinguishing "wrong level" from "wrong ordering" is what told us
    re-weighting could not help.

    Computed exactly over all pairs rather than by trapezoid, so there is no
    binning choice to argue about. O(n log n) via rank sums.
    """
    if len(predicted) != len(actual):
        raise ValueError("predicted and actual must be the same length")

    positives = sum(1 for a in actual if a)
    negatives = len(actual) - positives
    if positives == 0 or negatives == 0:
        return 0.5  # undefined; 0.5 is the honest non-answer

    order = sorted(range(len(predicted)), key=lambda i: predicted[i])
    ranks = [0.0] * len(predicted)
    position = 0
    while position < len(order):
        end = position
        while (
            end + 1 < len(order)
            and predicted[order[end + 1]] == predicted[order[position]]
        ):
            end += 1
        average = (position + end) / 2.0 + 1.0  # ranks are 1-based; ties share
        for index in range(position, end + 1):
            ranks[order[index]] = average
        position = end + 1

    positive_rank_sum = sum(
        ranks[i] for i in range(len(actual)) if actual[i]
    )
    return (
        positive_rank_sum - positives * (positives + 1) / 2.0
    ) / (positives * negatives)


def wilson_half_width(successes: int, total: int) -> float:
    """Half-width of the 95 % Wilson interval — how precise a cell actually is."""
    if total <= 0:
        return 0.5
    z = 1.96
    phat = successes / total
    denominator = 1.0 + z * z / total
    margin = z * math.sqrt(phat * (1 - phat) / total + z * z / (4 * total * total))
    return margin / denominator
