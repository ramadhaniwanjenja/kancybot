"""Support & Resistance engine.

Implements ``docs/specs/support-resistance-spec.md`` (requirements SR-1 … SR-14).
Produces zones with a **transparent** strength score; places no trades.

Two design choices carry the module:

**1. It is a streaming engine, not a function over a whole series.** Zones are
built by feeding bars in order through :meth:`SupportResistanceEngine.update`.
That makes causality structural rather than something a test has to police: the
engine physically cannot see bar ``i+1`` when scoring at bar ``i``. The
alternative — compute everything over the full array and filter by index
afterwards — is where look-ahead leaks hide (risk S-2), because a single
forgotten filter silently makes zones prescient.

**2. Score components are stored individually, never just the total.** SR-13
requires that any zone's score can be taken apart and explained. A bare number
would also make §7.3's per-component correlation check impossible, so the
breakdown is part of the output type rather than debug output.

The score is a **hypothesis under test**. ``docs/13-SR-REPORT.md`` reports
whether it predicts anything; if it does not, this engine must not be used for
signal confirmation.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from enum import StrEnum

from goldai.analysis.sr_scoring import (
    FRESHNESS_V2,
    FreshnessCalibration,
    ScoringModel,
    score_composite_v1,
    score_freshness,
)
from goldai.core.indicators import Candlestick
from goldai.core.structure import PivotKind

__all__ = [
    "SRParams",
    "StrengthBand",
    "SupportResistanceEngine",
    "Touch",
    "Zone",
    "ZoneKind",
    "ZoneState",
    "annotate_confluence",
    "build_zones",
    "confirms_signal",
    "nearest_zones",
]

#: §4.2 timeframe weights (C3). A **starting hypothesis**, tested in §7.3 —
#: these numbers encode "higher timeframes have authority" (ICC spec MS-7),
#: which is a belief about the market, not a measurement of this data.
TIMEFRAME_WEIGHTS: dict[str, float] = {
    "H4": 1.00,
    "H1": 0.80,
    "M15": 0.60,
    "M5": 0.40,
    "M1": 0.25,
}


#: How often the bookkeeping prune runs. Pruning every bar meant walking every
#: zone on every one of 600k bars, which dominated runtime without changing any
#: result — the bound it enforces is a memory cap, not analysis.
_PRUNE_EVERY_BARS = 256


class ZoneKind(StrEnum):
    SUPPORT = "support"
    RESISTANCE = "resistance"


class ZoneState(StrEnum):
    """§5.2 lifecycle."""

    INTACT = "intact"
    BROKEN = "broken"
    ROLE_REVERSED = "role_reversed"


class StrengthBand(StrEnum):
    """§4.4 bands."""

    STRONG = "strong"
    MODERATE = "moderate"
    WEAK = "weak"


@dataclass(frozen=True, slots=True)
class SRParams:
    """§8 parameters. Every default is a starting point, not a finding."""

    pivot_strength: int = 3
    atr_period: int = 14
    cluster_atr_multiple: float = 0.50
    edge_atr_multiple: float = 0.15
    touch_saturation: int = 5
    reaction_atr_mult: float = 1.00
    recency_halflife_bars: float = 200.0
    maturity_saturation_bars: float = 500.0
    break_atr_multiple: float = 0.50
    approach_atr: float = 0.50
    min_touches: int = 2
    min_publish_score: float = 0.30
    """V1 publish filter (§4.5). "One touch is not a level, it is a turning
    point" — a reasonable prior that the data then contradicted."""

    v2_min_touches: int = 1
    v2_min_publish_score: float = 0.53
    """V2 publish filter, and the direct consequence of inverting SR-2.

    Under V1, ``min_touches = 2`` suppressed single-touch zones. Under V2 those
    are the **strongest** zones (68-69 % hold), so the old rule hid exactly what
    the engine is now for — and silently: the §6.3 filter vetoed nothing at all
    until this was fixed, because every STRONG zone was unpublished.

    ``v2_min_publish_score`` sits just above the 5+-touch bin (0.500), so the
    zones suppressed are the ones measured at a coin flip. That is SR-10's
    intent — "do not present insignificant levels as major market zones" —
    applied to what the data actually says is insignificant.
    """

    confirm_atr_distance: float = 1.50

    reaction_window_bars: int = 20
    """Bars after a touch ends over which the move-away is measured.

    Not in the spec's §8 table — it surfaced during implementation. C2 asks "how
    far did price move away after touching", and that question needs a horizon.
    Without one, a touch's quality would never be final. 20 bars is provisional
    like everything else here; §7 is what decides whether any of it is kept.
    """

    scoring: ScoringModel = ScoringModel.FRESHNESS_V2
    """Which scorer produces ``ScoreBreakdown.total``.

    Defaults to V2 per the owner's decision on ``13-SR-REPORT.md`` §5.3
    (option A). Pass ``COMPOSITE_V1`` to reproduce that report; it is frozen and
    falsified, and is not a supported production setting.
    """

    calibration: FreshnessCalibration = FRESHNESS_V2
    """The measured touch-count-to-hold-rate mapping used by V2."""

    strong_threshold: float = 0.70
    moderate_threshold: float = 0.45
    """V1 band cut-offs on an index with no units. Kept for the frozen model."""

    v2_strong_threshold: float = 0.65
    v2_moderate_threshold: float = 0.53
    """V2 band cut-offs, in **hold-probability** units.

    These are not invented: they sit between the measured bins, so STRONG means
    "the 1-touch population", MODERATE the 2-4 population and WEAK the 5+
    population. A band now states a claim that can be checked — "STRONG zones
    hold about 69 % of the time" — rather than naming a position on an index.
    """

    w_touch_count: float = 0.25
    w_reaction_quality: float = 0.30
    w_timeframe: float = 0.20
    w_recency: float = 0.15
    w_maturity: float = 0.10

    max_zones: int = 200
    prune_broken_after_bars: int = 2000
    """Bookkeeping bounds, not analysis.

    Over a 600k-bar M1 series every pivot would otherwise persist forever, and
    cost grows with bars * zones. Pruning only ever drops BROKEN zones that have
    been untouched for this long, and the engine counts what it dropped
    (:attr:`SupportResistanceEngine.pruned_count`) so a report can never imply
    full coverage when zones were discarded.
    """

    def __post_init__(self) -> None:
        if self.pivot_strength < 1:
            raise ValueError("pivot_strength must be at least 1")
        if self.atr_period < 1:
            raise ValueError("atr_period must be at least 1")
        if self.touch_saturation < 1:
            raise ValueError("touch_saturation must be at least 1")
        if self.recency_halflife_bars <= 0:
            raise ValueError("recency_halflife_bars must be positive")
        if self.maturity_saturation_bars <= 0:
            raise ValueError("maturity_saturation_bars must be positive")
        if self.reaction_window_bars < 1:
            raise ValueError("reaction_window_bars must be at least 1")
        if self.weight_sum <= 0:
            raise ValueError("score weights must sum to a positive number")
        if not 0.0 <= self.moderate_threshold <= self.strong_threshold <= 1.0:
            raise ValueError("thresholds must satisfy 0 <= moderate <= strong <= 1")
        if not 0.0 <= self.v2_strong_threshold <= 1.0:
            raise ValueError("v2_strong_threshold must be a probability")
        if not 0.0 <= self.v2_moderate_threshold <= self.v2_strong_threshold:
            raise ValueError("v2 thresholds must satisfy 0 <= moderate <= strong")
        if self.v2_min_touches < 1:
            raise ValueError("v2_min_touches must be at least 1")
        if not 0.0 <= self.v2_min_publish_score <= 1.0:
            raise ValueError("v2_min_publish_score must be a probability")

    @property
    def weight_sum(self) -> float:
        return (
            self.w_touch_count
            + self.w_reaction_quality
            + self.w_timeframe
            + self.w_recency
            + self.w_maturity
        )


@dataclass(frozen=True, slots=True)
class Touch:
    """One visit to a zone (§5.1).

    Consecutive bars inside the zone are a single ``Touch`` spanning
    ``start_index..end_index``, never one per bar — otherwise a slow drift
    through a zone would register twenty touches and score as a wall.
    """

    start_index: int
    end_index: int | None = None
    """Last bar inside the zone; ``None`` while price is still in it."""

    move_away: float | None = None
    """Peak excursion away from the zone afterwards, in price units.

    ``None`` until the reaction window has elapsed.
    """

    quality: float | None = None
    """``move_away`` normalised to 0-1 against ``reaction_atr_mult * ATR``."""

    atr_at_touch: float = 0.0

    @property
    def is_open(self) -> bool:
        return self.end_index is None

    @property
    def is_finalised(self) -> bool:
        return self.quality is not None

    @property
    def rejected(self) -> bool:
        """A full-strength reaction — §5.3's "rejection"."""
        return self.quality is not None and self.quality >= 1.0


@dataclass(frozen=True, slots=True)
class ScoreBreakdown:
    """§4 score with every component preserved (SR-13).

    The components are the point. A total alone could not be explained to a
    user, and could not be checked for which part actually carries signal.
    """

    touch_count: float
    """C1 — how often price reached the zone."""

    reaction_quality: float
    """C2 — how hard price left. Weighted highest (0.30)."""

    timeframe: float
    """C3 — structural importance of the timeframe."""

    recency: float
    """C4 — liveness. Pulls against C5 by design."""

    maturity: float
    """C5 — how long the zone has survived."""

    total: float
    band: StrengthBand
    model: ScoringModel = ScoringModel.FRESHNESS_V2
    """Which scorer produced ``total``.

    Stored because the components below are score *inputs* under V1 and
    *diagnostics* under V2 — a reader of a saved breakdown cannot otherwise tell
    which, and would mis-read the numbers.
    """

    def as_dict(self) -> dict[str, float | str]:
        return {
            "model": self.model.value,
            "c1_touch_count": self.touch_count,
            "c2_reaction_quality": self.reaction_quality,
            "c3_timeframe": self.timeframe,
            "c4_recency": self.recency,
            "c5_maturity": self.maturity,
            "total": self.total,
            "band": self.band.value,
        }


@dataclass(frozen=True, slots=True)
class Zone:
    """An immutable snapshot of a zone as known at ``as_of_index`` (SR-12).

    Snapshots are frozen so a caller cannot hold one and have it mutate as more
    bars arrive — which would make any recorded measurement untrustworthy.
    """

    zone_id: int
    """Stable identity across snapshots of the same zone.

    Needed to follow one zone through time — object identity cannot, because
    every snapshot is a new frozen instance.
    """

    kind: ZoneKind
    lower: float
    upper: float
    timeframe: str
    formed_at_index: int
    """When the zone became KNOWABLE — the first pivot's confirmation index."""

    origin_pivot_indices: tuple[int, ...]
    touches: tuple[Touch, ...]
    state: ZoneState
    score: ScoreBreakdown
    as_of_index: int
    atr_at_snapshot: float
    confluence_count: int = 1
    broken_at_index: int | None = None

    @property
    def mid(self) -> float:
        return (self.lower + self.upper) / 2.0

    @property
    def width(self) -> float:
        return self.upper - self.lower

    @property
    def touch_count(self) -> int:
        return len(self.touches)

    @property
    def last_touch_index(self) -> int | None:
        if not self.touches:
            return None
        last = self.touches[-1]
        return last.end_index if last.end_index is not None else last.start_index

    @property
    def effective_kind(self) -> ZoneKind:
        """Role after reversal — broken resistance acts as support (SR-7)."""
        if self.state is not ZoneState.ROLE_REVERSED:
            return self.kind
        return (
            ZoneKind.SUPPORT if self.kind is ZoneKind.RESISTANCE else ZoneKind.RESISTANCE
        )

    def contains(self, price: float) -> bool:
        return self.lower <= price <= self.upper

    def distance_in_atr(self, price: float) -> float:
        """Distance from ``price`` to the nearest edge, in ATR units.

        ATR units rather than price, so a distance is comparable across
        instruments priced from 81 to 50,283 (ADR-012).
        """
        if self.atr_at_snapshot <= 0:
            return math.inf
        if self.contains(price):
            return 0.0
        gap = self.lower - price if price < self.lower else price - self.upper
        return gap / self.atr_at_snapshot


@dataclass(slots=True)
class _LiveTouch:
    start_index: int
    atr_at_touch: float
    end_index: int | None = None
    move_away: float | None = None
    quality: float | None = None

    def freeze(self) -> Touch:
        return Touch(
            start_index=self.start_index,
            end_index=self.end_index,
            move_away=self.move_away,
            quality=self.quality,
            atr_at_touch=self.atr_at_touch,
        )


@dataclass(slots=True)
class _LiveZone:
    """Mutable working state. Only ever exposed as a frozen :class:`Zone`."""

    zone_id: int
    kind: ZoneKind
    pivot_prices: list[float]
    pivot_indices: list[int]
    formed_at_index: int
    lower: float
    upper: float
    touches: list[_LiveTouch] = field(default_factory=list)
    state: ZoneState = ZoneState.INTACT
    broken_at_index: int | None = None
    open_touch: _LiveTouch | None = None
    last_active: int = 0
    """Most recent bar at which anything happened. Maintained incrementally
    because recomputing it from the touch list on every bar dominated runtime
    on a 600k-bar series."""

    @property
    def anchor_low(self) -> float:
        return min(self.pivot_prices)

    @property
    def anchor_high(self) -> float:
        return max(self.pivot_prices)


class SupportResistanceEngine:
    """Builds and scores zones from bars fed in order.

    Feeding bars one at a time is what guarantees the engine never reads the
    future. :meth:`zones` reports what is knowable **now**, and the same bar
    sequence always yields the same snapshot regardless of what comes later —
    asserted in ``test_support_resistance.py::TestCausality``.
    """

    def __init__(self, timeframe: str, params: SRParams | None = None) -> None:
        self.timeframe = timeframe
        self.params = params or SRParams()
        if timeframe not in TIMEFRAME_WEIGHTS:
            raise ValueError(
                f"unknown timeframe {timeframe!r}; "
                f"expected one of {sorted(TIMEFRAME_WEIGHTS)}"
            )

        self._bars: list[Candlestick] = []
        self._zones: list[_LiveZone] = []
        self._pending: list[tuple[_LiveZone, _LiveTouch]] = []
        self._index = -1

        # Incremental Wilder ATR, reproducing indicators.atr() exactly so the
        # streaming path and the vectorised one cannot diverge (parity-tested).
        self._atr: float | None = None
        self._seed_ranges: list[float] = []

        self._next_zone_id = 0

        self.pruned_count = 0
        """BROKEN zones dropped by the bookkeeping bound. Reported, never hidden."""

    # ---------------------------------------------------------------- feeding

    def update(self, bar: Candlestick) -> None:
        """Advance by one bar."""
        self._index += 1
        self._bars.append(bar)
        self._update_atr()

        atr_now = self._atr
        if atr_now is None or atr_now <= 0:
            # No ATR yet: every threshold in this module is ATR-scaled, so there
            # is nothing meaningful to compute. Returning early is honest;
            # substituting a fallback would invent levels from nothing.
            return

        self._detect_pivot(atr_now)
        self._update_touches_and_state(bar, atr_now)
        self._finalise_pending(atr_now)
        # The count check is O(1), so the `max_zones` cap holds on every bar.
        # The age sweep walks every zone, so it runs periodically — it only
        # reclaims memory from long-dead zones and nothing depends on its timing.
        if (
            len(self._zones) > self.params.max_zones
            or self._index % _PRUNE_EVERY_BARS == 0
        ):
            self._prune()

    def extend(self, bars: list[Candlestick]) -> None:
        for bar in bars:
            self.update(bar)

    def _update_atr(self) -> None:
        period = self.params.atr_period
        if self._index == 0:
            return  # no previous close, so no true range (indicators.true_range)

        previous_close = self._bars[self._index - 1].close
        bar = self._bars[self._index]
        bar_range = max(
            bar.high - bar.low,
            abs(bar.high - previous_close),
            abs(bar.low - previous_close),
        )

        if self._atr is None:
            self._seed_ranges.append(bar_range)
            if len(self._seed_ranges) == period:
                self._atr = statistics.fmean(self._seed_ranges)
            return

        self._atr = (self._atr * (period - 1) + bar_range) / period

    @property
    def atr(self) -> float | None:
        return self._atr

    # --------------------------------------------------------------- pivots

    def _detect_pivot(self, atr_now: float) -> None:
        """Confirm the pivot at ``index - strength``, if there is one.

        The lag is not a limitation to work around — it is the correct answer.
        A fractal pivot needs ``strength`` bars on each side, so the candidate
        is always ``strength`` bars back (``core.structure`` §2.2).
        """
        strength = self.params.pivot_strength
        candidate = self._index - strength
        if candidate < strength:
            return

        window = range(candidate - strength, candidate + strength + 1)
        pivot = self._bars[candidate]

        if all(pivot.high > self._bars[j].high for j in window if j != candidate):
            self._place_pivot(candidate, pivot.high, PivotKind.HIGH, atr_now)
        if all(pivot.low < self._bars[j].low for j in window if j != candidate):
            self._place_pivot(candidate, pivot.low, PivotKind.LOW, atr_now)

    def _place_pivot(
        self, index: int, price: float, kind: PivotKind, atr_now: float
    ) -> None:
        """Add a pivot to the nearest compatible zone, or open a new one (§3.1)."""
        zone_kind = (
            ZoneKind.RESISTANCE if kind is PivotKind.HIGH else ZoneKind.SUPPORT
        )
        tolerance = self.params.cluster_atr_multiple * atr_now

        best: _LiveZone | None = None
        best_gap = math.inf
        for zone in self._zones:
            if zone.kind is not zone_kind or zone.state is not ZoneState.INTACT:
                continue
            gap = min(
                abs(price - p) for p in zone.pivot_prices
            )
            if gap <= tolerance and gap < best_gap:
                best, best_gap = zone, gap

        if best is not None:
            best.pivot_prices.append(price)
            best.pivot_indices.append(index)
            self._set_boundaries(best, atr_now)
            best.last_active = self._index
            # No replay here: bars `index..self._index - 1` were already fed
            # through the touch logic while this zone existed, so the visit that
            # produced this pivot is already counted.
            return

        self._next_zone_id += 1
        zone = _LiveZone(
            zone_id=self._next_zone_id,
            kind=zone_kind,
            pivot_prices=[price],
            pivot_indices=[index],
            formed_at_index=self._index,
            lower=price,
            upper=price,
            last_active=self._index,
        )
        self._set_boundaries(zone, atr_now)
        self._zones.append(zone)

        # The pivot window happened BEFORE this zone existed, so those bars
        # never went through the touch logic. Replay them now — they are all in
        # the past, so this is causal, and it keeps the formation visit counted
        # by exactly the same rule as every later visit.
        #
        # Counting the pivot bar as a touch by hand instead (the obvious
        # shortcut) splits one continuous visit into two touches whenever price
        # lingers in the zone, which would let a single visit satisfy SR-10's
        # `min_touches = 2` and publish a level that was never retested.
        for j in range(index, self._index):
            self._apply_touch_bar(zone, self._bars[j], j, atr_now)

    def _set_boundaries(self, zone: _LiveZone, atr_now: float) -> None:
        """§3.2 boundaries: cluster extremes padded by ``edge_atr_multiple``.

        Padding exists because price rarely turns at the exact tick of a prior
        pivot; a zero-width zone would almost never register a touch.

        Widening a zone when a new pivot joins it does **not** retroactively
        rescan history for bars that would now fall inside. That would be
        unbounded work per pivot, and the zone did not have those boundaries at
        the time. Touch counts are therefore as-observed, not as-reconstructed.
        """
        pad = self.params.edge_atr_multiple * atr_now
        zone.lower = zone.anchor_low - pad
        zone.upper = zone.anchor_high + pad

    # ------------------------------------------------------- touches / state

    def _update_touches_and_state(self, bar: Candlestick, atr_now: float) -> None:
        for zone in self._zones:
            if self._index <= zone.formed_at_index:
                continue  # already covered by the formation replay
            self._apply_touch_bar(zone, bar, self._index, atr_now)

    def _apply_touch_bar(
        self, zone: _LiveZone, bar: Candlestick, bar_index: int, atr_now: float
    ) -> None:
        """Apply one bar to one zone: touch tracking and state transitions.

        The single code path for both live bars and the formation replay, so the
        two cannot drift apart.
        """
        inside = bar.low <= zone.upper and bar.high >= zone.lower

        if inside:
            if zone.open_touch is None:
                touch = _LiveTouch(start_index=bar_index, atr_at_touch=atr_now)
                zone.touches.append(touch)
                zone.open_touch = touch
            zone.last_active = bar_index
            if zone.state is ZoneState.BROKEN:
                # §5.2: price has returned to a broken zone from the other side,
                # so it is now acting in the opposite role (SR-7).
                zone.state = ZoneState.ROLE_REVERSED
        elif zone.open_touch is not None:
            zone.open_touch.end_index = bar_index - 1
            self._pending.append((zone, zone.open_touch))
            zone.open_touch = None
            zone.last_active = bar_index

        if zone.state is ZoneState.INTACT and self._broke(
            zone, bar, self.params.break_atr_multiple * atr_now
        ):
            zone.state = ZoneState.BROKEN
            zone.broken_at_index = bar_index
            zone.last_active = bar_index

    def _broke(
        self, zone: _LiveZone, bar: Candlestick, break_distance: float
    ) -> bool:
        """§5.2: a **close** beyond the zone by more than the break distance.

        Close, not wick: ``ICC spec`` MS-10 — "a wick is price attempted to but
        failed to do so". A close marginally past a zone is noise, which is what
        the ATR-scaled margin filters out.
        """
        if zone.kind is ZoneKind.RESISTANCE:
            return bar.close > zone.upper + break_distance
        return bar.close < zone.lower - break_distance

    def _finalise_pending(self, atr_now: float) -> None:
        """Measure how far price moved away from each completed touch (C2)."""
        window = self.params.reaction_window_bars
        still_pending: list[tuple[_LiveZone, _LiveTouch]] = []

        for zone, touch in self._pending:
            end = touch.end_index
            if end is None or self._index < end + window:
                still_pending.append((zone, touch))
                continue

            segment = self._bars[end + 1 : end + 1 + window]
            if not segment:
                touch.move_away = 0.0
                touch.quality = 0.0
                continue

            if zone.kind is ZoneKind.RESISTANCE:
                # Resistance should push price DOWN, away from the lower edge.
                excursion = zone.lower - min(b.low for b in segment)
            else:
                excursion = max(b.high for b in segment) - zone.upper

            scale = self.params.reaction_atr_mult * (touch.atr_at_touch or atr_now)
            touch.move_away = max(0.0, excursion)
            touch.quality = (
                min(touch.move_away / scale, 1.0) if scale > 0 else 0.0
            )

        self._pending = still_pending

    def _prune(self) -> None:
        params = self.params
        before = len(self._zones)

        cutoff = self._index - params.prune_broken_after_bars
        kept = [
            z
            for z in self._zones
            if z.state is ZoneState.INTACT or z.last_active >= cutoff
        ]

        if len(kept) > params.max_zones:
            # Keep the most RECENTLY ACTIVE zones, not the highest-scoring ones.
            #
            # Score-based pruning was the first implementation and it is wrong:
            # it lets the scoring model decide which zones exist, so switching
            # models silently changes the zone population and no two models can
            # be compared on the same data. It also makes a bookkeeping bound
            # into an analysis judgement.
            #
            # Recency is model-independent and defensible on its own terms: a
            # zone price has not been near for thousands of bars is the one
            # least likely to matter on the next bar.
            kept.sort(key=lambda z: z.last_active, reverse=True)
            kept = kept[: params.max_zones]

        if len(kept) != before:
            self.pruned_count += before - len(kept)
            surviving = {id(z) for z in kept}
            self._pending = [p for p in self._pending if id(p[0]) in surviving]
            self._zones = kept

    # ---------------------------------------------------------------- scoring

    def _score(self, zone: _LiveZone) -> ScoreBreakdown:
        """Score a zone, storing every component regardless of model (SR-13).

        The components are computed either way. Under V2 they are *diagnostics*
        rather than score inputs — keeping them is what lets a future candidate
        feature be tested against recorded data instead of re-run from scratch,
        and it is how ``14-SR-FRESHNESS-REPORT.md`` §2 ruled four of them out.
        """
        params = self.params

        # C1 — touch count, saturating. A zone touched 20 times is not four
        # times stronger than one touched 5 times.
        c1 = min(len(zone.touches) / params.touch_saturation, 1.0)

        # C2 — reaction quality. Only FINALISED touches contribute: a touch
        # whose window has not elapsed has no measurable move-away yet, and
        # scoring it as 0 would understate a live zone.
        qualities = [t.quality for t in zone.touches if t.quality is not None]
        c2 = statistics.fmean(qualities) if qualities else 0.0

        # C3 — timeframe weight (§4.2). Measured to be a composition artefact
        # once touch count is controlled for (14-SR-FRESHNESS-REPORT.md §2.3),
        # so V2 does not use it.
        c3 = TIMEFRAME_WEIGHTS[self.timeframe]

        # C4 — recency, exponential decay.
        last = max(
            (t.end_index or t.start_index for t in zone.touches),
            default=zone.formed_at_index,
        )
        c4 = math.exp(-max(0, self._index - last) / params.recency_halflife_bars)

        # C5 — maturity. Flat within every touch bucket when measured, i.e. it
        # was a proxy for C1 rather than independent information.
        span = self._index - zone.formed_at_index
        c5 = min(max(0, span) / params.maturity_saturation_bars, 1.0)

        if params.scoring is ScoringModel.FRESHNESS_V2:
            total = score_freshness(len(zone.touches), params.calibration)
            strong, moderate = (
                params.v2_strong_threshold,
                params.v2_moderate_threshold,
            )
        else:
            total = score_composite_v1(
                touch_count=c1,
                reaction_quality=c2,
                timeframe=c3,
                recency=c4,
                maturity=c5,
                weights={
                    "touch_count": params.w_touch_count,
                    "reaction_quality": params.w_reaction_quality,
                    "timeframe": params.w_timeframe,
                    "recency": params.w_recency,
                    "maturity": params.w_maturity,
                },
            )
            strong, moderate = params.strong_threshold, params.moderate_threshold

        if total >= strong:
            band = StrengthBand.STRONG
        elif total >= moderate:
            band = StrengthBand.MODERATE
        else:
            band = StrengthBand.WEAK

        return ScoreBreakdown(
            touch_count=c1,
            reaction_quality=c2,
            timeframe=c3,
            recency=c4,
            maturity=c5,
            total=total,
            band=band,
            model=params.scoring,
        )

    # ----------------------------------------------------------------- output

    def _freeze(self, zone: _LiveZone) -> Zone:
        return Zone(
            zone_id=zone.zone_id,
            kind=zone.kind,
            lower=zone.lower,
            upper=zone.upper,
            timeframe=self.timeframe,
            formed_at_index=zone.formed_at_index,
            origin_pivot_indices=tuple(zone.pivot_indices),
            touches=tuple(t.freeze() for t in zone.touches),
            state=zone.state,
            score=self._score(zone),
            as_of_index=self._index,
            atr_at_snapshot=self._atr or 0.0,
            broken_at_index=zone.broken_at_index,
        )

    def _is_published(self, zone: Zone) -> bool:
        """§4.5 suppression, with thresholds matched to the scoring model.

        The two models disagree about which zones are worth showing, because
        they disagree about which are strong. Sharing one threshold would mean
        one of them is always wrong.
        """
        params = self.params
        if params.scoring is ScoringModel.FRESHNESS_V2:
            minimum_touches = params.v2_min_touches
            minimum_score = params.v2_min_publish_score
        else:
            minimum_touches = params.min_touches
            minimum_score = params.min_publish_score
        return (
            zone.touch_count >= minimum_touches
            and zone.score.total >= minimum_score
        )

    def zones_near(
        self, price: float, max_atr_distance: float, *, published_only: bool = True
    ) -> list[Zone]:
        """Published zones within ``max_atr_distance`` ATR of ``price``.

        Scores only the zones that could matter, instead of all of them. That is
        what makes a bar-by-bar walk over a 600k-bar series affordable, and it is
        also the shape every consumer actually wants — the scalper asks "is
        anything in my way", never "list every level".
        """
        atr_now = self._atr
        if atr_now is None or atr_now <= 0:
            return []

        reach = max_atr_distance * atr_now
        out: list[Zone] = []
        for live in self._zones:
            if live.lower - reach <= price <= live.upper + reach:
                frozen = self._freeze(live)
                if published_only and not self._is_published(frozen):
                    continue
                out.append(frozen)
        out.sort(key=lambda z: z.score.total, reverse=True)
        return out

    def zones(self, *, published_only: bool = True) -> list[Zone]:
        """Zones as known at the current bar, strongest first.

        ``published_only`` applies §4.5's suppression. SRS §4.3 explicitly
        requires not "presenting insignificant levels as major market zones",
        and publishing every pivot would do exactly that. Pass ``False`` for
        diagnostics, never for signal confirmation.
        """
        out = [self._freeze(z) for z in self._zones]
        if published_only:
            out = [z for z in out if self._is_published(z)]
        out.sort(key=lambda z: z.score.total, reverse=True)
        return out


def build_zones(
    bars: list[Candlestick],
    timeframe: str,
    params: SRParams | None = None,
    *,
    published_only: bool = True,
) -> list[Zone]:
    """Convenience wrapper: zones as known at the LAST bar of ``bars``.

    Fine for charting and reporting. **Not** appropriate for measuring whether
    a score predicts future reactions — those scores reflect every touch in the
    series, including ones that happened after the moment being evaluated. Use
    the streaming engine directly for that (see ``cli/sr_report.py``).
    """
    engine = SupportResistanceEngine(timeframe, params)
    engine.extend(bars)
    return engine.zones(published_only=published_only)


def nearest_zones(
    zones: list[Zone], price: float
) -> tuple[Zone | None, Zone | None]:
    """Nearest support below and nearest resistance above ``price`` (SR-8).

    Uses :attr:`Zone.effective_kind`, so a broken resistance that has reversed
    role is offered as support — which is the whole point of tracking SR-7.
    """
    support: Zone | None = None
    resistance: Zone | None = None

    for zone in zones:
        if zone.state is ZoneState.BROKEN:
            continue  # broken and not yet reversed: no established role
        below = zone.effective_kind is ZoneKind.SUPPORT and zone.upper <= price
        above = zone.effective_kind is ZoneKind.RESISTANCE and zone.lower >= price

        if below and (support is None or zone.upper > support.upper):
            support = zone
        elif above and (resistance is None or zone.lower < resistance.lower):
            resistance = zone

    return support, resistance


def confirms_signal(
    zones: list[Zone],
    direction: str,
    entry_price: float,
    params: SRParams | None = None,
) -> tuple[bool, str]:
    """§6.3 — "do not buy into a wall". Returns ``(confirmed, reason)``.

    A BUY is blocked by STRONG resistance within ``confirm_atr_distance * ATR``
    above entry, and a SELL by STRONG support below. Returns a reason string
    either way so a journal entry can say *why* a signal was dropped rather
    than just that it was.

    Whether this filter actually improves results is an empirical question
    settled in ``docs/13-SR-REPORT.md``, not by this function existing.
    """
    settings = params or SRParams()
    limit = settings.confirm_atr_distance
    normalised = direction.strip().upper()
    if normalised not in {"BUY", "SELL"}:
        raise ValueError(f"direction must be BUY or SELL, got {direction!r}")

    blocking = ZoneKind.RESISTANCE if normalised == "BUY" else ZoneKind.SUPPORT

    for zone in zones:
        if zone.score.band is not StrengthBand.STRONG:
            continue
        if zone.state is ZoneState.BROKEN:
            continue
        if zone.effective_kind is not blocking:
            continue

        beyond = (
            zone.lower >= entry_price
            if normalised == "BUY"
            else zone.upper <= entry_price
        )
        if not beyond:
            continue

        distance = zone.distance_in_atr(entry_price)
        if distance <= limit:
            return False, (
                f"strong {blocking.value} at {zone.lower:.5f}-{zone.upper:.5f} "
                f"is {distance:.2f} ATR away (limit {limit:.2f})"
            )

    return True, "no strong opposing zone within range"


def annotate_confluence(zones_by_timeframe: dict[str, list[Zone]]) -> list[Zone]:
    """Count overlapping zones across timeframes (§6.2).

    Reported as a separate field rather than folded into the score. Folding it
    in would double-count the C3 timeframe weight and make the score harder to
    take apart — the opposite of what SR-13 asks for.
    """
    flattened = [(tf, z) for tf, zones in zones_by_timeframe.items() for z in zones]
    out: list[Zone] = []

    for timeframe, zone in flattened:
        others = {
            other_tf
            for other_tf, other in flattened
            if other_tf != timeframe
            and zone.lower <= other.upper
            and zone.upper >= other.lower
        }
        out.append(
            Zone(
                zone_id=zone.zone_id,
                kind=zone.kind,
                lower=zone.lower,
                upper=zone.upper,
                timeframe=zone.timeframe,
                formed_at_index=zone.formed_at_index,
                origin_pivot_indices=zone.origin_pivot_indices,
                touches=zone.touches,
                state=zone.state,
                score=zone.score,
                as_of_index=zone.as_of_index,
                atr_at_snapshot=zone.atr_at_snapshot,
                confluence_count=1 + len(others),
                broken_at_index=zone.broken_at_index,
            )
        )
    return out
