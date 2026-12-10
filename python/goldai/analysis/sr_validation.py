"""Does the zone score actually predict reactions?

Implements ``docs/specs/support-resistance-spec.md`` §7 — the test that decides
whether the S/R engine is used for signal confirmation or reported as
decoration. The spec commits to the answer in advance:

    "If the hit rate is flat across buckets, **the score does not predict
    anything** and will be reported as such."

**How the causality separation works.** Two passes, and the split is the whole
point:

1. :func:`collect_approaches` streams bars through the engine and records, at
   each approach, the zone's score **as of that bar**. Nothing from the future
   is available — the engine has not seen it.
2. :func:`resolve` then reads bars *after* the approach to classify what
   happened. That is legitimate, and the distinction matters: those bars are the
   **outcome being predicted**, never an input to the prediction.

Collapsing the two passes into one — scoring zones over the whole series and
then asking whether the score predicted the reactions it was computed from —
is the mistake that makes a scoring system look prescient. ``test_sr_validation
.py`` asserts the separation holds.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise

from goldai.analysis.support_resistance import (
    ScoreBreakdown,
    SRParams,
    SupportResistanceEngine,
    ZoneKind,
    ZoneState,
)
from goldai.core.indicators import Candlestick
from goldai.core.stats import MIN_CORRELATION_SAMPLES, pearson

__all__ = [
    "SCORE_BUCKETS",
    "Approach",
    "BucketResult",
    "ComponentCorrelation",
    "Outcome",
    "ValidationResult",
    "bucket_by_score",
    "collect_approaches",
    "component_correlations",
    "validate",
    "wilson_interval",
]

#: §7.2 score buckets. Hit rate must RISE across these if the score works.
SCORE_BUCKETS: tuple[tuple[float, float], ...] = (
    (0.0, 0.3),
    (0.3, 0.5),
    (0.5, 0.7),
    (0.7, 1.01),  # upper bound above 1.0 so a perfect score lands in a bucket
)

DEFAULT_HORIZON_BARS = 120
"""Bars allowed for an approach to resolve.

Long enough that most approaches resolve, short enough that "it eventually
broke, six weeks later" is not counted as a break of this approach. The
unresolved rate is reported so the choice can be judged rather than trusted.
"""


class Outcome(StrEnum):
    REACTED = "reacted"
    """Price turned away by more than ``reaction_atr_mult`` ATR."""

    BROKE = "broke"
    """Price closed beyond the zone by more than ``break_atr_multiple`` ATR."""

    UNRESOLVED = "unresolved"
    """Neither happened within the horizon. Excluded from hit rates, reported
    separately — folding these in either direction would bias the result."""


@dataclass(frozen=True, slots=True)
class Approach:
    """One approach to one zone, with the score known at that moment."""

    symbol: str
    timeframe: str
    zone_id: int
    kind: ZoneKind
    bar_index: int
    score: ScoreBreakdown
    """As of ``bar_index``. Never recomputed later — that is the guarantee."""

    lower: float
    upper: float
    atr_at_approach: float
    touches: int = 0
    """Raw touch count at approach time.

    Recorded directly rather than reverse-engineered from ``score.touch_count``,
    which saturates at ``touch_saturation`` and so cannot distinguish 5 touches
    from 50. The freshness scorer is calibrated on this.
    """

    age_bars: int = 0
    """Bars since the zone became knowable, at approach time."""

    outcome: Outcome = Outcome.UNRESOLVED
    bars_to_outcome: int | None = None

    @property
    def resolved(self) -> bool:
        return self.outcome is not Outcome.UNRESOLVED

    @property
    def reacted(self) -> bool:
        return self.outcome is Outcome.REACTED


@dataclass(frozen=True, slots=True)
class BucketResult:
    """Hit rate for one score bucket, with its uncertainty."""

    low: float
    high: float
    reacted: int
    broke: int
    unresolved: int

    @property
    def resolved(self) -> int:
        return self.reacted + self.broke

    @property
    def hit_rate(self) -> float | None:
        """``None`` rather than 0.0 when nothing resolved.

        A bucket with no data has no hit rate; reporting 0.0 would read as
        "never reacts", which is a different claim entirely.
        """
        return self.reacted / self.resolved if self.resolved else None

    @property
    def interval(self) -> tuple[float, float] | None:
        if not self.resolved:
            return None
        return wilson_interval(self.reacted, self.resolved)

    @property
    def label(self) -> str:
        return f"{self.low:.1f}-{min(self.high, 1.0):.1f}"


@dataclass(frozen=True, slots=True)
class ComponentCorrelation:
    """How well one score component tracks the outcome (§7.3).

    A component with no correlation carries no signal and should be dropped,
    not kept for tidiness.
    """

    name: str
    coefficient: float
    samples: int

    @property
    def trustworthy(self) -> bool:
        return self.samples >= MIN_CORRELATION_SAMPLES


@dataclass(frozen=True, slots=True)
class ValidationResult:
    symbol: str
    timeframe: str
    bars: int
    zones_formed: int
    zones_pruned: int
    approaches: tuple[Approach, ...]
    buckets: tuple[BucketResult, ...]
    components: tuple[ComponentCorrelation, ...]
    overall_correlation: ComponentCorrelation
    include_unpublished: bool = False
    """Whether §4.5-suppressed zones were measured too. Recorded because it
    changes which question the numbers answer — see :func:`collect_approaches`."""

    @property
    def score_range(self) -> tuple[float, float] | None:
        """Lowest and highest score seen.

        Reported because an empty bottom bucket is otherwise indistinguishable
        from "no low-scoring zone was ever approached", and the two have
        opposite implications for the §7.2 test.
        """
        if not self.approaches:
            return None
        totals = [a.score.total for a in self.approaches]
        return (min(totals), max(totals))

    @property
    def resolved(self) -> int:
        return sum(1 for a in self.approaches if a.resolved)

    @property
    def unresolved(self) -> int:
        return len(self.approaches) - self.resolved

    @property
    def reacted(self) -> int:
        return sum(1 for a in self.approaches if a.reacted)

    @property
    def hit_rate(self) -> float | None:
        return self.reacted / self.resolved if self.resolved else None

    @property
    def monotonic(self) -> bool:
        """Whether hit rate rises across every populated bucket (§7.2).

        This is the falsifiable claim, stated as a single boolean so the report
        cannot hedge about it.
        """
        rates = [b.hit_rate for b in self.buckets if b.hit_rate is not None]
        return len(rates) >= 2 and all(a <= b for a, b in pairwise(rates))

    @property
    def spread(self) -> float | None:
        """Hit rate of the top populated bucket minus the bottom one.

        The practical question behind §7.2: not just "does it rise" but "does it
        rise enough to matter". A monotonic rise of one percentage point is not
        a usable filter.
        """
        rates = [b.hit_rate for b in self.buckets if b.hit_rate is not None]
        return rates[-1] - rates[0] if len(rates) >= 2 else None


def wilson_interval(
    successes: int, total: int, z: float = 1.96
) -> tuple[float, float]:
    """95 % Wilson score interval for a proportion.

    Wilson rather than the normal approximation because these buckets can hold
    few approaches and have rates near 0 or 1, exactly where the normal
    approximation produces intervals that run outside [0, 1].
    """
    if total <= 0:
        return (0.0, 1.0)

    phat = successes / total
    denominator = 1.0 + z * z / total
    centre = phat + z * z / (2 * total)
    margin = z * math.sqrt(phat * (1 - phat) / total + z * z / (4 * total * total))
    return (
        max(0.0, (centre - margin) / denominator),
        min(1.0, (centre + margin) / denominator),
    )


def collect_approaches(
    bars: Sequence[Candlestick],
    symbol: str,
    timeframe: str,
    params: SRParams | None = None,
    *,
    horizon: int = DEFAULT_HORIZON_BARS,
    include_unpublished: bool = False,
) -> tuple[list[Approach], int, int]:
    """Pass 1 — record approaches causally.

    Returns ``(approaches, zones_formed, zones_pruned)``. Outcomes are left
    ``UNRESOLVED`` here; :func:`resolve` fills them in. Keeping the passes
    separate is deliberate, not a structural accident — see the module
    docstring.

    ``include_unpublished`` exists because of a conflict between §4.5 and §7.2
    that only showed up once this ran. The publish filter suppresses any zone
    scoring below ``min_publish_score`` (0.30) — which is **exactly** §7.2's
    bottom bucket, so against published zones that bucket is always empty and
    the test can only discriminate inside the band that already passed a score
    filter. Setting this true widens the measurement to the full 0-1 range.

    Production still uses the published set. These are two different questions:
    "does the score rank zones" (this flag true) versus "do the zones we would
    actually act on behave differently by score" (this flag false). The report
    gives both, because answering only the second would hide that the filter is
    doing the work the score claims to do.
    """
    settings = params or SRParams()
    engine = SupportResistanceEngine(timeframe, settings)

    found: list[Approach] = []
    # One approach per zone per horizon. Without this, a single visit lasting
    # 40 bars would log 40 approaches that all resolve identically, inflating
    # the sample and making a handful of visits look like a measurement.
    cooldown: dict[int, int] = {}
    seen_zone_ids: set[int] = set()

    for index, candle in enumerate(bars):
        engine.update(candle)
        atr_now = engine.atr
        if atr_now is None or atr_now <= 0:
            continue

        for zone in engine.zones_near(
            candle.close,
            settings.approach_atr,
            published_only=not include_unpublished,
        ):
            seen_zone_ids.add(zone.zone_id)
            if zone.state is ZoneState.BROKEN:
                continue  # no established role to react from
            if cooldown.get(zone.zone_id, -1) > index:
                continue
            cooldown[zone.zone_id] = index + horizon

            found.append(
                Approach(
                    symbol=symbol,
                    timeframe=timeframe,
                    zone_id=zone.zone_id,
                    kind=zone.effective_kind,
                    bar_index=index,
                    score=zone.score,
                    lower=zone.lower,
                    upper=zone.upper,
                    atr_at_approach=atr_now,
                    touches=zone.touch_count,
                    age_bars=index - zone.formed_at_index,
                )
            )

    return found, len(seen_zone_ids), engine.pruned_count


def resolve(
    approach: Approach,
    bars: Sequence[Candlestick],
    params: SRParams | None = None,
    *,
    horizon: int = DEFAULT_HORIZON_BARS,
) -> Approach:
    """Pass 2 — classify what happened AFTER the approach (§7.1 step 2).

    Reading future bars is correct here: they are the outcome, not an input to
    the score. The score was frozen in pass 1 and is copied through untouched.

    When a single bar both closes through the zone and wicks away from it, the
    **break wins**. Same convention as the backtest engine's intrabar
    assumption: resolve ambiguity against the strategy, never for it.
    """
    settings = params or SRParams()
    react_distance = settings.reaction_atr_mult * approach.atr_at_approach
    break_distance = settings.break_atr_multiple * approach.atr_at_approach
    is_support = approach.kind is ZoneKind.SUPPORT

    stop = min(approach.bar_index + 1 + horizon, len(bars))
    for j in range(approach.bar_index + 1, stop):
        candle = bars[j]
        elapsed = j - approach.bar_index

        if is_support:
            broke = candle.close < approach.lower - break_distance
            reacted = candle.high > approach.upper + react_distance
        else:
            broke = candle.close > approach.upper + break_distance
            reacted = candle.low < approach.lower - react_distance

        if broke:
            return _with_outcome(approach, Outcome.BROKE, elapsed)
        if reacted:
            return _with_outcome(approach, Outcome.REACTED, elapsed)

    return approach


def _with_outcome(
    approach: Approach, outcome: Outcome, elapsed: int
) -> Approach:
    return Approach(
        symbol=approach.symbol,
        timeframe=approach.timeframe,
        zone_id=approach.zone_id,
        kind=approach.kind,
        bar_index=approach.bar_index,
        score=approach.score,
        lower=approach.lower,
        upper=approach.upper,
        atr_at_approach=approach.atr_at_approach,
        touches=approach.touches,
        age_bars=approach.age_bars,
        outcome=outcome,
        bars_to_outcome=elapsed,
    )


def bucket_by_score(
    approaches: Sequence[Approach],
    buckets: tuple[tuple[float, float], ...] = SCORE_BUCKETS,
) -> tuple[BucketResult, ...]:
    """Group approaches into score buckets.

    ``buckets`` is a parameter because §7.2's fixed 0.0/0.3/0.5/0.7 edges were
    written for V1's unitless index. The freshness scorer emits probabilities in
    a narrow band around the base rate (0.50-0.69), all of which land inside a
    single §7.2 bucket — which would report "one bucket, no spread" and look
    like no result at all. Model-appropriate edges are supplied by the caller;
    see ``cli/sr_report.py``.
    """
    out: list[BucketResult] = []
    for low, high in buckets:
        inside = [a for a in approaches if low <= a.score.total < high]
        out.append(
            BucketResult(
                low=low,
                high=high,
                reacted=sum(1 for a in inside if a.outcome is Outcome.REACTED),
                broke=sum(1 for a in inside if a.outcome is Outcome.BROKE),
                unresolved=sum(
                    1 for a in inside if a.outcome is Outcome.UNRESOLVED
                ),
            )
        )
    return tuple(out)


_COMPONENTS: tuple[tuple[str, str], ...] = (
    ("C1 touch count", "touch_count"),
    ("C2 reaction quality", "reaction_quality"),
    ("C3 timeframe", "timeframe"),
    ("C4 recency", "recency"),
    ("C5 maturity", "maturity"),
)


def component_correlations(
    approaches: Sequence[Approach],
) -> tuple[ComponentCorrelation, ...]:
    """Point-biserial correlation of each component with reacting (§7.3).

    Answers "which of C1-C5 actually carries the signal?" — the question that
    makes the weights in §4.3 defensible or not. A component whose coefficient
    is ~0 is contributing noise in proportion to its weight.
    """
    resolved = [a for a in approaches if a.resolved]
    outcomes = [1.0 if a.reacted else 0.0 for a in resolved]

    out: list[ComponentCorrelation] = []
    for label, attribute in _COMPONENTS:
        values = [float(getattr(a.score, attribute)) for a in resolved]
        coefficient, samples = pearson(values, outcomes)
        out.append(
            ComponentCorrelation(
                name=label, coefficient=coefficient, samples=samples
            )
        )
    return tuple(out)


def validate(
    bars: Sequence[Candlestick],
    symbol: str,
    timeframe: str,
    params: SRParams | None = None,
    *,
    horizon: int = DEFAULT_HORIZON_BARS,
    include_unpublished: bool = False,
    buckets: tuple[tuple[float, float], ...] | None = None,
) -> ValidationResult:
    """Run the full §7 validation for one symbol and timeframe."""
    settings = params or SRParams()
    raw, zones_formed, zones_pruned = collect_approaches(
        bars,
        symbol,
        timeframe,
        settings,
        horizon=horizon,
        include_unpublished=include_unpublished,
    )
    resolved = tuple(
        resolve(a, bars, settings, horizon=horizon) for a in raw
    )

    totals = [a.score.total for a in resolved if a.resolved]
    outcomes = [1.0 if a.reacted else 0.0 for a in resolved if a.resolved]
    coefficient, samples = pearson(totals, outcomes)

    return ValidationResult(
        symbol=symbol,
        timeframe=timeframe,
        bars=len(bars),
        zones_formed=zones_formed,
        zones_pruned=zones_pruned,
        approaches=resolved,
        buckets=bucket_by_score(resolved, buckets or SCORE_BUCKETS),
        components=component_correlations(resolved),
        overall_correlation=ComponentCorrelation(
            name="total score", coefficient=coefficient, samples=samples
        ),
        include_unpublished=include_unpublished,
    )
