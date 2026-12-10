"""Economic calendar: events, revisions, and as-of queries.

Implements ``docs/specs/news-engine-spec.md`` §2. Monitors exactly CPI, PPI,
NFP and FOMC (NW-1) — the SRS names those four and nothing else.

**Two things here are the whole reason this module exists separately.**

1. **``available_at`` is not ``event_time``.** News data gets *revised*. A CPI
   print corrected three weeks later must be invisible to a decision made on
   release day, so every record carries its revision number and every query is
   an as-of query. A backtest that reads the revised figure is reading the
   future (risk S-2), and here that is easy to do by accident because the
   revised row looks like a better version of the same fact.

2. **MT5 reports unset numbers as ``LONG_MIN``, scaled by 1e6.** Treated as a
   number, that is -9.2e12 masquerading as a forecast: it passes any range
   check and silently corrupts every surprise calculation downstream. The
   loader maps it to ``None``, and the spec calls it out as the single most
   likely silent bug in this module.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path

__all__ = [
    "LONG_MIN",
    "MONITORED_EVENTS",
    "CalendarEvent",
    "EconomicCalendar",
    "EventKind",
    "Importance",
    "load_calendar",
]

#: MT5's "no value" sentinel for calendar numerics.
LONG_MIN = -9_223_372_036_854_775_808

#: MT5 scales calendar values by one million.
_MT5_VALUE_SCALE = 1_000_000.0


class EventKind(StrEnum):
    """NW-1: exactly these four. Anything else is not monitored."""

    CPI = "cpi"
    PPI = "ppi"
    NFP = "nfp"
    FOMC_STATEMENT = "fomc_statement"
    FOMC_PRESS_CONFERENCE = "fomc_press_conference"
    """Tracked separately from the statement — NW-9.

    They are different events roughly 30 minutes apart, and the conference
    routinely moves gold more than the statement did. One combined window
    either under-covers the conference or over-blocks the whole afternoon.
    """

    OTHER = "other"
    """Present in the calendar but not monitored. Never triggers a blackout."""


MONITORED_EVENTS: frozenset[EventKind] = frozenset(
    {
        EventKind.CPI,
        EventKind.PPI,
        EventKind.NFP,
        EventKind.FOMC_STATEMENT,
        EventKind.FOMC_PRESS_CONFERENCE,
    }
)


class Importance(StrEnum):
    NONE = "none"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


#: Patterns identifying each monitored event, matched case-insensitively
#: against the published name.
#:
#: Matched on NAME rather than MT5's event id because ids are not stable across
#: terminal versions or brokers, whereas the published names are — and an
#: unmatched event fails *silently*, simply never triggering its blackout.
#:
#: Two details matter:
#:
#: * **Order.** The FOMC entries come first so a press conference is never
#:   classified as a statement.
#: * **Word boundaries on the abbreviations.** Brokers publish both "Consumer
#:   Price Index" and plain "CPI", so both must match. But a bare substring is
#:   unsafe: "shi\ *ppi*\ ng Index" contains "ppi", and "Shipping Index" would
#:   silently become a PPI blackout. ``\b`` prevents that.
_PATTERNS: tuple[tuple[EventKind, tuple[str, ...]], ...] = (
    (
        EventKind.FOMC_PRESS_CONFERENCE,
        (r"press conference", r"fomc press"),
    ),
    (
        EventKind.FOMC_STATEMENT,
        (
            r"fomc statement",
            r"fed interest rate decision",
            r"federal funds rate",
            r"fomc economic projections",
            r"\bfomc\b",
        ),
    ),
    (EventKind.NFP, (r"nonfarm payroll", r"non-farm payroll", r"\bnfp\b")),
    (EventKind.CPI, (r"consumer price index", r"\bcpi\b")),
    (EventKind.PPI, (r"producer price index", r"\bppi\b")),
)

_COMPILED: tuple[tuple[EventKind, tuple[re.Pattern[str], ...]], ...] = tuple(
    (kind, tuple(re.compile(p, re.IGNORECASE) for p in patterns))
    for kind, patterns in _PATTERNS
)


def classify(name: str) -> EventKind:
    """Map a calendar event name to a monitored kind, or ``OTHER``."""
    text = name.strip()
    if not text:
        return EventKind.OTHER
    for kind, patterns in _COMPILED:
        if any(pattern.search(text) for pattern in patterns):
            return kind
    return EventKind.OTHER


def _value(raw: object) -> float | None:
    """Decode an MT5 calendar numeric, honouring the ``LONG_MIN`` sentinel."""
    if raw is None:
        return None
    if isinstance(raw, bool):  # bool is an int subclass; never a value here
        return None
    if isinstance(raw, int):
        return None if raw == LONG_MIN else raw / _MT5_VALUE_SCALE
    if isinstance(raw, float):
        return None if raw == float(LONG_MIN) else raw
    return None


@dataclass(frozen=True, slots=True)
class CalendarEvent:
    """One release, at one revision."""

    kind: EventKind
    name: str
    event_time: datetime
    """When the release happens, UTC."""

    available_at: datetime
    """When THIS revision became knowable, UTC.

    A decision at time *t* may only read records where ``available_at <= t``.
    For revision 0 this equals ``event_time``; later revisions are later.
    """

    importance: Importance = Importance.HIGH
    currency: str = "USD"
    revision: int = 0
    previous: float | None = None
    forecast: float | None = None
    actual: float | None = None

    def __post_init__(self) -> None:
        if self.event_time.tzinfo is None or self.available_at.tzinfo is None:
            raise ValueError("calendar timestamps must be timezone-aware UTC")
        if self.available_at < self.event_time:
            raise ValueError(
                "available_at cannot precede event_time: a release is not "
                f"knowable before it happens ({self.available_at} < {self.event_time})"
            )
        if self.revision < 0:
            raise ValueError("revision cannot be negative")

    @property
    def monitored(self) -> bool:
        return self.kind in MONITORED_EVENTS

    @property
    def is_released(self) -> bool:
        return self.actual is not None

    @property
    def surprise(self) -> float | None:
        """``actual - forecast``, or ``None`` if either is missing.

        Deliberately not normalised. Dividing by the forecast breaks when a
        forecast is legitimately zero or negative, which happens on PPI and on
        rate decisions — and the broken case would silently produce a huge
        surprise rather than an error.
        """
        if self.actual is None or self.forecast is None:
            return None
        return self.actual - self.forecast


@dataclass(frozen=True, slots=True)
class EconomicCalendar:
    """A set of calendar records with as-of query semantics."""

    events: tuple[CalendarEvent, ...]
    exported_at: datetime
    """When the export ran. Drives the staleness check (spec §3.3)."""

    source: str = "mt5"

    def __post_init__(self) -> None:
        if self.exported_at.tzinfo is None:
            raise ValueError("exported_at must be timezone-aware UTC")

    def age_hours(self, now: datetime) -> float:
        return max(0.0, (now - self.exported_at).total_seconds() / 3600.0)

    def visible_at(self, moment: datetime) -> tuple[CalendarEvent, ...]:
        """Records knowable at ``moment`` — the leakage-safe accessor.

        Filtering on ``event_time`` instead would expose revised values on
        release day, which is the mistake §2.1 exists to prevent.
        """
        return tuple(e for e in self.events if e.available_at <= moment)

    def latest_known(
        self, moment: datetime, kind: EventKind
    ) -> CalendarEvent | None:
        """The most recent release of ``kind`` knowable at ``moment``.

        "Most recent" is by ``event_time``, then by the highest revision that
        was available — so a revision published later never leaks backwards.
        """
        candidates = [
            e for e in self.visible_at(moment) if e.kind is kind
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda e: (e.event_time, e.revision))

    def upcoming(
        self,
        moment: datetime,
        within: timedelta,
        *,
        monitored_only: bool = True,
    ) -> tuple[CalendarEvent, ...]:
        """Scheduled events in ``(moment, moment + within]``, earliest first.

        Uses the SCHEDULE, not ``available_at`` — an event's existence and time
        are published in advance even though its actual value is not. Taking
        only the lowest revision of each slot avoids counting a revised record
        as a second upcoming event.
        """
        horizon = moment + within
        seen: dict[tuple[EventKind, datetime], CalendarEvent] = {}
        for event in self.events:
            if monitored_only and not event.monitored:
                continue
            if not (moment < event.event_time <= horizon):
                continue
            key = (event.kind, event.event_time)
            existing = seen.get(key)
            if existing is None or event.revision < existing.revision:
                seen[key] = event
        return tuple(sorted(seen.values(), key=lambda e: e.event_time))

    def history(
        self, kind: EventKind, *, released_only: bool = True
    ) -> tuple[CalendarEvent, ...]:
        """All known releases of ``kind``, newest revision per slot.

        For calibration (spec §4.3). Not an as-of query on purpose: calibration
        is a research activity over completed history, and using the final
        revision there is correct — the caller must not feed the result back
        into a live decision.
        """
        by_slot: dict[datetime, CalendarEvent] = {}
        for event in self.events:
            if event.kind is not kind:
                continue
            if released_only and not event.is_released:
                continue
            existing = by_slot.get(event.event_time)
            if existing is None or event.revision > existing.revision:
                by_slot[event.event_time] = event
        return tuple(sorted(by_slot.values(), key=lambda e: e.event_time))

    @property
    def monitored_count(self) -> int:
        return sum(1 for e in self.events if e.monitored)


#: MT5's TimeToString format, which uses dots and is not ISO-8601.
#: ``datetime.fromisoformat`` cannot read it, so it is tried explicitly —
#: the same list ``core/candles.py`` uses for exported bars.
_MT5_TIME_FORMATS = ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M")


def _parse_time(raw: object, field: str) -> datetime:
    """Accept an epoch, an ISO timestamp, or MT5's dotted format."""
    if isinstance(raw, bool):
        raise ValueError(f"{field} must be a timestamp, got {raw!r}")
    if isinstance(raw, int | float):
        return datetime.fromtimestamp(float(raw), tz=UTC)
    if not isinstance(raw, str):
        raise ValueError(
            f"{field} must be an epoch or timestamp string, got {raw!r}"
        )

    text = raw.strip()
    for fmt in _MT5_TIME_FORMATS:
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue

    try:
        parsed = datetime.fromisoformat(
            text.replace(" ", "T", 1) if " " in text else text
        )
    except ValueError as exc:
        raise ValueError(
            f"{field} is not a recognised timestamp: {raw!r}"
        ) from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def load_calendar(path: Path) -> EconomicCalendar:
    """Load a ``CalendarExport.mq5`` JSON file.

    Server-local timestamps are converted to UTC using the exported offset, the
    same discipline ``core/candles.py`` applies to bars — a calendar an hour out
    would mis-time every blackout window.
    """
    payload = json.loads(path.read_text())

    offset_seconds = int(payload.get("server_gmt_offset_sec", 0))
    offset = timedelta(seconds=offset_seconds)
    exported_at = _parse_time(payload["exported_at"], "exported_at") - offset

    events: list[CalendarEvent] = []
    for row in payload.get("events", []):
        name = str(row.get("name", ""))
        event_time = _parse_time(row["event_time"], "event_time") - offset

        revision = int(row.get("revision", 0) or 0)
        raw_available = row.get("available_at")
        available_at = (
            _parse_time(raw_available, "available_at") - offset
            if raw_available is not None
            else event_time
        )
        # A revision is knowable no earlier than the release itself.
        available_at = max(available_at, event_time)

        importance_text = str(row.get("importance", "high")).lower()
        importance = (
            Importance(importance_text)
            if importance_text in {i.value for i in Importance}
            else Importance.HIGH
        )

        events.append(
            CalendarEvent(
                kind=classify(name),
                name=name,
                event_time=event_time,
                available_at=available_at,
                importance=importance,
                currency=str(row.get("currency", "USD")),
                revision=revision,
                previous=_value(row.get("previous")),
                forecast=_value(row.get("forecast")),
                actual=_value(row.get("actual")),
            )
        )

    return EconomicCalendar(
        events=tuple(sorted(events, key=lambda e: (e.event_time, e.revision))),
        exported_at=exported_at,
        source=str(payload.get("source", "mt5")),
    )
