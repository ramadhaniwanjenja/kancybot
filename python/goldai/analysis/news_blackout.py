"""News blackout enforcement (NW-6 … NW-10).

Implements ``docs/specs/news-engine-spec.md`` §3 — the half of the news module
that protects the account, and the only half buildable without historical
surprise data.

**Two asymmetries carry the safety argument.**

1. **A blackout blocks ENTRIES ONLY.** It never blocks an exit, a stop, a
   drawdown halt or the kill switch (NW-7). Same rule as the scalper's minimum
   hold: a risk control that can delay limiting a loss is not a risk control.
   :func:`may_open` and :func:`may_close` are separate functions so a caller
   cannot accidentally gate an exit on news.

2. **Stale data blocks; absent data does not** (spec §3.3). An empty
   "upcoming events" list reads identically whether there genuinely are no
   events or the calendar simply ends — so age is checked explicitly. Meanwhile
   a module that is simply switched off must not silently halt all trading.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from goldai.core.calendar import CalendarEvent, EconomicCalendar, EventKind

__all__ = [
    "BlackoutParams",
    "BlackoutState",
    "BlackoutVerdict",
    "evaluate_blackout",
    "may_close",
    "may_open",
]


class BlackoutState(StrEnum):
    CLEAR = "clear"
    BLACKOUT_PRE = "blackout_pre"
    """Inside the pre-event window; entries blocked."""

    BLACKOUT_POST = "blackout_post"
    """Inside the post-release wait; entries blocked."""

    STALE = "stale"
    """Calendar is older than the limit — entries blocked (spec §3.3).

    The dangerous case: a stale calendar has no upcoming events in it, so it
    looks perfectly clear.
    """

    NO_DATA = "no_data"
    """No calendar at all — entries ALLOWED.

    A module that is off must not silently halt trading. Distinct from STALE on
    purpose; the two need opposite answers.
    """

    DISABLED = "disabled"
    """Module switched off by the user — entries allowed."""


@dataclass(frozen=True, slots=True)
class BlackoutParams:
    """Spec §5."""

    enabled: bool = False
    """Default OFF.

    The blackout is correct and tested, but it has never run against a real
    exported calendar — nothing has been measured against live event times yet.
    Enabling an untested gate by default would block trading for reasons nobody
    has verified. Flip it on once ``CalendarExport.mq5`` has been run.
    """

    pre_event_minutes: int = 30
    """SRS §5.4, stated explicitly in the requirement."""

    post_event_minutes: int = 15

    fomc_statement_pre_minutes: int = 30
    fomc_statement_post_minutes: int = 60
    fomc_conference_pre_minutes: int = 30
    fomc_conference_post_minutes: int = 90
    """NW-9: the statement and the press conference get separate windows.

    They are different events about 30 minutes apart, and the conference
    routinely moves gold more than the statement did. One combined window
    either under-covers the conference or over-blocks the afternoon.
    """

    max_calendar_age_hours: float = 48.0
    resume_requires_spread_check: bool = True
    """NW-8: verify spread and volatility before resuming."""

    def validate(self) -> list[str]:
        problems: list[str] = []
        for name in (
            "pre_event_minutes",
            "post_event_minutes",
            "fomc_statement_pre_minutes",
            "fomc_statement_post_minutes",
            "fomc_conference_pre_minutes",
            "fomc_conference_post_minutes",
        ):
            if getattr(self, name) < 0:
                problems.append(f"{name} cannot be negative")
        if self.max_calendar_age_hours <= 0:
            problems.append("max_calendar_age_hours must be positive")
        return problems

    def window_for(self, kind: EventKind) -> tuple[timedelta, timedelta]:
        """``(pre, post)`` for this event kind."""
        if kind is EventKind.FOMC_STATEMENT:
            return (
                timedelta(minutes=self.fomc_statement_pre_minutes),
                timedelta(minutes=self.fomc_statement_post_minutes),
            )
        if kind is EventKind.FOMC_PRESS_CONFERENCE:
            return (
                timedelta(minutes=self.fomc_conference_pre_minutes),
                timedelta(minutes=self.fomc_conference_post_minutes),
            )
        return (
            timedelta(minutes=self.pre_event_minutes),
            timedelta(minutes=self.post_event_minutes),
        )


@dataclass(frozen=True, slots=True)
class BlackoutVerdict:
    """Whether news permits a new entry, and why."""

    state: BlackoutState
    reason: str
    event: CalendarEvent | None = None
    minutes_until: float | None = None
    minutes_since: float | None = None

    @property
    def entries_allowed(self) -> bool:
        return self.state in {
            BlackoutState.CLEAR,
            BlackoutState.NO_DATA,
            BlackoutState.DISABLED,
        }

    @property
    def blocked(self) -> bool:
        return not self.entries_allowed


def evaluate_blackout(
    calendar: EconomicCalendar | None,
    moment: datetime,
    params: BlackoutParams | None = None,
) -> BlackoutVerdict:
    """Decide the blackout state at ``moment`` (spec §3.2).

    Checks run cheapest-first, and the order is part of the behaviour: the
    staleness check precedes the event scan, because scanning a stale calendar
    returns "nothing upcoming" and would report CLEAR.
    """
    settings = params or BlackoutParams()
    problems = settings.validate()
    if problems:
        raise ValueError("invalid BlackoutParams: " + "; ".join(problems))

    if not settings.enabled:
        return BlackoutVerdict(
            BlackoutState.DISABLED, "news blackout is switched off"
        )

    if calendar is None:
        return BlackoutVerdict(
            BlackoutState.NO_DATA,
            "no economic calendar loaded; entries allowed (spec §3.3)",
        )

    age = calendar.age_hours(moment)
    if age > settings.max_calendar_age_hours:
        return BlackoutVerdict(
            BlackoutState.STALE,
            (
                f"calendar is {age:.1f} h old (limit "
                f"{settings.max_calendar_age_hours:.0f} h); entries blocked "
                "because a stale calendar looks clear"
            ),
        )

    # Post-release first: being inside a post window is a stronger statement
    # than being 29 minutes from the next event, and reporting the pre window
    # would hide that a release just landed.
    post = _in_post_window(calendar, moment, settings)
    if post is not None:
        event, elapsed = post
        _, window = settings.window_for(event.kind)
        return BlackoutVerdict(
            BlackoutState.BLACKOUT_POST,
            (
                f"{event.name} released {elapsed:.0f} min ago; waiting "
                f"{window.total_seconds() / 60:.0f} min"
                + (
                    " then re-checking spread and volatility"
                    if settings.resume_requires_spread_check
                    else ""
                )
            ),
            event=event,
            minutes_since=elapsed,
        )

    pre = _in_pre_window(calendar, moment, settings)
    if pre is not None:
        event, remaining = pre
        return BlackoutVerdict(
            BlackoutState.BLACKOUT_PRE,
            f"{event.name} in {remaining:.0f} min; no new entries (NW-6)",
            event=event,
            minutes_until=remaining,
        )

    return BlackoutVerdict(
        BlackoutState.CLEAR, "no monitored event within the blackout windows"
    )


def _in_pre_window(
    calendar: EconomicCalendar, moment: datetime, params: BlackoutParams
) -> tuple[CalendarEvent, float] | None:
    """The nearest monitored event whose pre-window contains ``moment``."""
    longest = max(
        params.window_for(kind)[0] for kind in EventKind if kind is not EventKind.OTHER
    )
    for event in calendar.upcoming(moment, longest):
        pre, _ = params.window_for(event.kind)
        remaining = (event.event_time - moment).total_seconds() / 60.0
        if 0 < remaining <= pre.total_seconds() / 60.0:
            return event, remaining
    return None


def _in_post_window(
    calendar: EconomicCalendar, moment: datetime, params: BlackoutParams
) -> tuple[CalendarEvent, float] | None:
    """The most recent monitored event whose post-window contains ``moment``.

    Uses the SCHEDULE rather than ``available_at``: the window must start the
    moment the release is due, not when its value reaches our records. Waiting
    for the value would leave the account exposed through the actual spike.
    """
    best: tuple[CalendarEvent, float] | None = None
    for event in calendar.events:
        if not event.monitored:
            continue
        if event.event_time > moment:
            continue
        _, post = params.window_for(event.kind)
        elapsed = (moment - event.event_time).total_seconds() / 60.0
        if elapsed <= post.total_seconds() / 60.0 and (
            best is None or elapsed < best[1]
        ):
            best = (event, elapsed)
    return best


def may_open(
    calendar: EconomicCalendar | None,
    moment: datetime,
    params: BlackoutParams | None = None,
) -> BlackoutVerdict:
    """Whether a NEW position may be opened (NW-6)."""
    return evaluate_blackout(calendar, moment, params)


def may_close(
    calendar: EconomicCalendar | None,
    moment: datetime,
    params: BlackoutParams | None = None,
) -> bool:
    """Whether a position may be CLOSED. **Always true** (NW-7).

    A separate function taking the same arguments and ignoring them, rather
    than no function at all, so that a caller reaching for "can I act?" during
    a blackout finds an answer that is correct for exits. The alternative —
    one combined gate — is how an exit ends up blocked by news, and the SRS is
    explicit that open positions keep being managed and protected throughout.

    The parameters exist for signature symmetry with :func:`may_open` and are
    intentionally unused; there is no condition under which this returns False.
    """
    return True
