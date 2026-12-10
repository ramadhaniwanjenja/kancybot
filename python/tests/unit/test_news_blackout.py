"""News calendar and blackout tests.

Three classes carry the safety argument:

- ``TestEntryExitAsymmetry`` — a blackout blocks entries and never blocks
  exits (NW-7). The inverse would hold a losing position through a news spike
  because a *risk control* said so.
- ``TestStaleVersusAbsent`` — a stale calendar blocks, an absent one does not.
  These look identical to naive code (both yield no upcoming events) and need
  opposite answers.
- ``TestRevisions`` — a revised figure must be invisible before it existed.
  News data is revised, which makes this leak easy to introduce by accident.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from goldai.analysis.news_blackout import (
    BlackoutParams,
    BlackoutState,
    evaluate_blackout,
    may_close,
    may_open,
)
from goldai.core.calendar import (
    LONG_MIN,
    CalendarEvent,
    EconomicCalendar,
    EventKind,
    Importance,
    classify,
    load_calendar,
)

BASE = datetime(2026, 1, 13, 13, 30, tzinfo=UTC)  # a typical CPI release slot


def event(
    kind: EventKind = EventKind.CPI,
    *,
    at: datetime = BASE,
    name: str | None = None,
    revision: int = 0,
    available_at: datetime | None = None,
    forecast: float | None = 2.9,
    actual: float | None = None,
) -> CalendarEvent:
    return CalendarEvent(
        kind=kind,
        name=name or f"US {kind.value.upper()}",
        event_time=at,
        available_at=available_at or at,
        importance=Importance.HIGH,
        revision=revision,
        previous=3.0,
        forecast=forecast,
        actual=actual,
    )


def calendar(
    *events: CalendarEvent, exported_at: datetime | None = None
) -> EconomicCalendar:
    return EconomicCalendar(
        events=tuple(events),
        exported_at=exported_at or (BASE - timedelta(hours=1)),
    )


ON = BlackoutParams(enabled=True)


class TestClassify:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("US Consumer Price Index YoY", EventKind.CPI),
            ("Producer Price Index MoM", EventKind.PPI),
            ("Nonfarm Payrolls", EventKind.NFP),
            ("Non-Farm Payrolls", EventKind.NFP),
            ("FOMC Statement", EventKind.FOMC_STATEMENT),
            ("Fed Interest Rate Decision", EventKind.FOMC_STATEMENT),
            ("FOMC Press Conference", EventKind.FOMC_PRESS_CONFERENCE),
            ("Retail Sales", EventKind.OTHER),
            ("German ZEW Survey", EventKind.OTHER),
            ("", EventKind.OTHER),
            # Brokers publish abbreviations as well as full names.
            ("US CPI YoY", EventKind.CPI),
            ("Core PPI MoM", EventKind.PPI),
            ("NFP", EventKind.NFP),
            ("FOMC Minutes", EventKind.FOMC_STATEMENT),
        ],
    )
    def test_names_map_to_kinds(self, name: str, expected: EventKind) -> None:
        assert classify(name) is expected

    @pytest.mark.parametrize(
        "name",
        ["Shipping Index", "Happiness Survey", "Copper Inventories", "Scpioni"],
    )
    def test_abbreviations_do_not_match_inside_other_words(self, name: str) -> None:
        """"Shi-PPI-ng Index" must not become a PPI blackout.

        Matching abbreviations as bare substrings silently creates blackouts
        for unrelated events — which blocks trading for a reason nobody can
        find. Word boundaries prevent it.
        """
        assert classify(name) is EventKind.OTHER

    def test_press_conference_is_not_a_statement(self) -> None:
        """NW-9 depends on telling them apart; order of patterns matters."""
        assert classify("FOMC Press Conference") is EventKind.FOMC_PRESS_CONFERENCE
        assert classify("FOMC Statement") is EventKind.FOMC_STATEMENT

    def test_matching_is_case_insensitive(self) -> None:
        assert classify("us CONSUMER price INDEX") is EventKind.CPI

    def test_unmonitored_events_are_not_monitored(self) -> None:
        assert not event(EventKind.OTHER, name="Retail Sales").monitored
        assert event(EventKind.CPI).monitored


class TestCalendarEvent:
    def test_rejects_naive_timestamps(self) -> None:
        with pytest.raises(ValueError, match="timezone-aware"):
            CalendarEvent(
                kind=EventKind.CPI, name="x",
                event_time=datetime(2026, 1, 13, 13, 30),
                available_at=BASE,
            )

    def test_rejects_availability_before_the_event(self) -> None:
        """A release is not knowable before it happens."""
        with pytest.raises(ValueError, match="cannot precede"):
            event(available_at=BASE - timedelta(minutes=1))

    def test_rejects_negative_revision(self) -> None:
        with pytest.raises(ValueError, match="revision"):
            event(revision=-1)

    def test_surprise_needs_both_sides(self) -> None:
        assert event(forecast=2.9, actual=3.2).surprise == pytest.approx(0.3)
        assert event(forecast=2.9, actual=None).surprise is None
        assert event(forecast=None, actual=3.2).surprise is None

    def test_surprise_is_not_normalised(self) -> None:
        """Dividing by the forecast breaks on a zero or negative forecast.

        That happens on PPI and on rate decisions, and the broken case would
        silently produce a huge surprise rather than an error.
        """
        assert event(forecast=0.0, actual=0.4).surprise == pytest.approx(0.4)
        assert event(forecast=-0.2, actual=0.1).surprise == pytest.approx(0.3)

    def test_is_released_tracks_the_actual(self) -> None:
        assert not event(actual=None).is_released
        assert event(actual=3.1).is_released


class TestRevisions:
    """A revised figure must be invisible before it existed."""

    def test_a_later_revision_is_not_visible_earlier(self) -> None:
        original = event(revision=0, actual=3.1)
        revised = event(
            revision=1, actual=3.4, available_at=BASE + timedelta(days=21)
        )
        book = calendar(original, revised)

        on_release_day = book.latest_known(BASE + timedelta(hours=1), EventKind.CPI)
        assert on_release_day is not None
        assert on_release_day.revision == 0
        assert on_release_day.actual == pytest.approx(3.1)

        later = book.latest_known(BASE + timedelta(days=30), EventKind.CPI)
        assert later is not None
        assert later.revision == 1
        assert later.actual == pytest.approx(3.4)

    def test_visible_at_filters_on_availability(self) -> None:
        book = calendar(
            event(revision=0),
            event(revision=1, available_at=BASE + timedelta(days=21)),
        )
        assert len(book.visible_at(BASE)) == 1
        assert len(book.visible_at(BASE + timedelta(days=22))) == 2

    def test_nothing_is_visible_before_the_release(self) -> None:
        book = calendar(event())
        assert book.visible_at(BASE - timedelta(minutes=1)) == ()

    def test_upcoming_counts_a_slot_once_despite_revisions(self) -> None:
        """Otherwise a revised record reads as a second upcoming event."""
        book = calendar(
            event(revision=0),
            event(revision=1, available_at=BASE + timedelta(days=21)),
        )
        found = book.upcoming(BASE - timedelta(hours=2), timedelta(hours=3))
        assert len(found) == 1

    def test_history_uses_the_final_revision(self) -> None:
        """Calibration is research over completed history, so final is right."""
        book = calendar(
            event(revision=0, actual=3.1),
            event(revision=1, actual=3.4,
                  available_at=BASE + timedelta(days=21)),
        )
        rows = book.history(EventKind.CPI)
        assert len(rows) == 1
        assert rows[0].actual == pytest.approx(3.4)

    def test_history_excludes_unreleased_by_default(self) -> None:
        book = calendar(event(actual=None))
        assert book.history(EventKind.CPI) == ()
        assert len(book.history(EventKind.CPI, released_only=False)) == 1


class TestEntryExitAsymmetry:
    """NW-7: open positions keep being managed and protected throughout."""

    def test_entries_are_blocked_inside_the_pre_window(self) -> None:
        book = calendar(event())
        verdict = may_open(book, BASE - timedelta(minutes=10), ON)
        assert verdict.blocked
        assert verdict.state is BlackoutState.BLACKOUT_PRE

    def test_exits_are_never_blocked(self) -> None:
        """The inverse would hold a loser through a news spike."""
        book = calendar(event())
        for offset in (-45, -30, -10, 0, 5, 14, 60, 10_000):
            moment = BASE + timedelta(minutes=offset)
            assert may_close(book, moment, ON) is True

    def test_exits_are_allowed_even_with_a_stale_calendar(self) -> None:
        book = calendar(event(), exported_at=BASE - timedelta(days=30))
        assert may_close(book, BASE, ON) is True

    def test_exits_are_allowed_with_no_calendar(self) -> None:
        assert may_close(None, BASE, ON) is True


class TestWindows:
    def test_clear_well_before_an_event(self) -> None:
        book = calendar(event())
        verdict = evaluate_blackout(book, BASE - timedelta(hours=5), ON)
        assert verdict.state is BlackoutState.CLEAR

    def test_pre_window_boundary_is_thirty_minutes(self) -> None:
        """SRS §5.4 states 30 minutes; an off-by-one is a real exposure."""
        book = calendar(event())
        assert evaluate_blackout(
            book, BASE - timedelta(minutes=30), ON
        ).state is BlackoutState.BLACKOUT_PRE
        assert evaluate_blackout(
            book, BASE - timedelta(minutes=31), ON
        ).state is BlackoutState.CLEAR

    def test_post_window_runs_from_the_scheduled_time(self) -> None:
        """Not from when the value arrived — the spike happens on schedule."""
        book = calendar(event(actual=None))
        assert evaluate_blackout(
            book, BASE + timedelta(minutes=5), ON
        ).state is BlackoutState.BLACKOUT_POST

    def test_post_window_ends_after_the_wait(self) -> None:
        book = calendar(event())
        assert evaluate_blackout(
            book, BASE + timedelta(minutes=15), ON
        ).state is BlackoutState.BLACKOUT_POST
        assert evaluate_blackout(
            book, BASE + timedelta(minutes=16), ON
        ).state is BlackoutState.CLEAR

    def test_post_takes_precedence_over_pre(self) -> None:
        """A release that just landed is the more important fact to report."""
        first = event(EventKind.CPI, at=BASE)
        second = event(EventKind.PPI, at=BASE + timedelta(minutes=10))
        book = calendar(first, second)
        verdict = evaluate_blackout(book, BASE + timedelta(minutes=2), ON)
        assert verdict.state is BlackoutState.BLACKOUT_POST
        assert verdict.event is not None
        assert verdict.event.kind is EventKind.CPI

    def test_unmonitored_events_never_trigger_a_blackout(self) -> None:
        """NW-1: exactly CPI, PPI, NFP and FOMC."""
        book = calendar(event(EventKind.OTHER, name="Retail Sales"))
        assert evaluate_blackout(
            book, BASE - timedelta(minutes=5), ON
        ).state is BlackoutState.CLEAR

    def test_the_verdict_reports_time_to_the_event(self) -> None:
        book = calendar(event())
        verdict = evaluate_blackout(book, BASE - timedelta(minutes=12), ON)
        assert verdict.minutes_until == pytest.approx(12.0)

    def test_every_verdict_carries_a_reason(self) -> None:
        book = calendar(event())
        for offset in (-120, -20, 5, 600):
            verdict = evaluate_blackout(book, BASE + timedelta(minutes=offset), ON)
            assert verdict.reason


class TestFomcSeparateWindows:
    """NW-9: the statement and the press conference get their own windows."""

    def test_the_conference_window_is_longer_after(self) -> None:
        conference = event(
            EventKind.FOMC_PRESS_CONFERENCE, name="FOMC Press Conference"
        )
        book = calendar(conference)
        # 75 minutes after: inside the 90-minute conference window...
        assert evaluate_blackout(
            book, BASE + timedelta(minutes=75), ON
        ).state is BlackoutState.BLACKOUT_POST
        # ...and beyond the 60-minute statement window.
        statement = event(EventKind.FOMC_STATEMENT, name="FOMC Statement")
        assert evaluate_blackout(
            calendar(statement), BASE + timedelta(minutes=75), ON
        ).state is BlackoutState.CLEAR

    def test_both_are_tracked_independently(self) -> None:
        statement = event(EventKind.FOMC_STATEMENT, name="FOMC Statement", at=BASE)
        conference = event(
            EventKind.FOMC_PRESS_CONFERENCE, name="FOMC Press Conference",
            at=BASE + timedelta(minutes=30),
        )
        book = calendar(statement, conference)
        # The afternoon is covered continuously by the two windows together.
        for offset in (-10, 5, 35, 90, 115):
            verdict = evaluate_blackout(book, BASE + timedelta(minutes=offset), ON)
            assert verdict.blocked, offset

    def test_windows_are_configurable_per_kind(self) -> None:
        params = BlackoutParams(
            enabled=True,
            fomc_conference_post_minutes=5,
            fomc_statement_post_minutes=5,
        )
        book = calendar(
            event(EventKind.FOMC_PRESS_CONFERENCE, name="FOMC Press Conference")
        )
        assert evaluate_blackout(
            book, BASE + timedelta(minutes=10), params
        ).state is BlackoutState.CLEAR


class TestStaleVersusAbsent:
    """Spec §3.3 — the two cases look identical and need opposite answers."""

    def test_absent_calendar_allows_entries(self) -> None:
        """A module that is off must not silently halt trading."""
        verdict = may_open(None, BASE, ON)
        assert verdict.state is BlackoutState.NO_DATA
        assert verdict.entries_allowed

    def test_stale_calendar_blocks_entries(self) -> None:
        """The dangerous case: a stale calendar has no upcoming events."""
        book = calendar(event(), exported_at=BASE - timedelta(days=30))
        verdict = may_open(book, BASE, ON)
        assert verdict.state is BlackoutState.STALE
        assert verdict.blocked

    def test_the_age_boundary_is_respected(self) -> None:
        now = BASE
        fresh = calendar(event(), exported_at=now - timedelta(hours=47))
        old = calendar(event(), exported_at=now - timedelta(hours=49))
        assert may_open(fresh, now, ON).state is not BlackoutState.STALE
        assert may_open(old, now, ON).state is BlackoutState.STALE

    def test_an_empty_but_fresh_calendar_is_clear(self) -> None:
        """No events and recent data genuinely means nothing is scheduled."""
        book = calendar(exported_at=BASE - timedelta(minutes=5))
        assert may_open(book, BASE, ON).state is BlackoutState.CLEAR

    def test_age_never_goes_negative(self) -> None:
        book = calendar(exported_at=BASE + timedelta(hours=5))
        assert book.age_hours(BASE) == 0.0


class TestModuleSwitch:
    def test_disabled_allows_everything(self) -> None:
        """NW-10 from the other side: off means off, not 'block everything'."""
        book = calendar(event())
        verdict = may_open(book, BASE - timedelta(minutes=5), BlackoutParams())
        assert verdict.state is BlackoutState.DISABLED
        assert verdict.entries_allowed

    def test_default_is_disabled(self) -> None:
        """An untested gate must not block trading by default."""
        assert BlackoutParams().enabled is False

    def test_enabled_blocks_the_same_moment(self) -> None:
        book = calendar(event())
        moment = BASE - timedelta(minutes=5)
        assert may_open(book, moment, BlackoutParams()).entries_allowed
        assert may_open(book, moment, ON).blocked

    @pytest.mark.parametrize(
        ("kwargs", "fragment"),
        [
            ({"pre_event_minutes": -1}, "pre_event_minutes"),
            ({"post_event_minutes": -5}, "post_event_minutes"),
            ({"fomc_conference_post_minutes": -1}, "fomc_conference_post"),
            ({"max_calendar_age_hours": 0.0}, "max_calendar_age_hours"),
        ],
    )
    def test_invalid_params_are_refused(
        self, kwargs: dict[str, float], fragment: str
    ) -> None:
        with pytest.raises(ValueError, match="invalid BlackoutParams"):
            evaluate_blackout(
                None, BASE, BlackoutParams(enabled=True, **kwargs)  # type: ignore[arg-type]
            )
        problems = BlackoutParams(**kwargs).validate()  # type: ignore[arg-type]
        assert any(fragment in p for p in problems)


class TestLoader:
    def _write(self, tmp_path: Path, payload: dict[str, object]) -> Path:
        path = tmp_path / "goldai_calendar.json"
        path.write_text(json.dumps(payload))
        return path

    def test_long_min_becomes_none(self, tmp_path: Path) -> None:
        """The single most likely silent bug in this module (spec §2.2).

        As a number, LONG_MIN is -9.2e12: it passes any range check and
        corrupts every surprise calculation downstream.
        """
        path = self._write(tmp_path, {
            "exported_at": "2026-01-13T14:00:00+00:00",
            "server_gmt_offset_sec": 0,
            "events": [{
                "name": "US Consumer Price Index YoY",
                "event_time": "2026-01-13T13:30:00+00:00",
                "previous": 3_000_000,
                "forecast": LONG_MIN,
                "actual": LONG_MIN,
            }],
        })
        book = load_calendar(path)
        assert len(book.events) == 1
        row = book.events[0]
        assert row.previous == pytest.approx(3.0)
        assert row.forecast is None
        assert row.actual is None

    def test_values_are_scaled_by_a_million(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, {
            "exported_at": "2026-01-13T14:00:00+00:00",
            "server_gmt_offset_sec": 0,
            "events": [{
                "name": "Nonfarm Payrolls",
                "event_time": "2026-01-13T13:30:00+00:00",
                "forecast": 180_000_000_000,
            }],
        })
        assert load_calendar(path).events[0].forecast == pytest.approx(180_000.0)

    def test_server_offset_is_converted_to_utc(self, tmp_path: Path) -> None:
        """A calendar an hour out mis-times every blackout window."""
        path = self._write(tmp_path, {
            "exported_at": "2026-01-13T16:00:00+00:00",
            "server_gmt_offset_sec": 7200,  # server is GMT+2
            "events": [{
                "name": "US Consumer Price Index YoY",
                "event_time": "2026-01-13T15:30:00+00:00",
            }],
        })
        book = load_calendar(path)
        assert book.events[0].event_time == datetime(
            2026, 1, 13, 13, 30, tzinfo=UTC
        )
        assert book.exported_at == datetime(2026, 1, 13, 14, 0, tzinfo=UTC)

    def test_mt5_dotted_timestamps_are_accepted(self, tmp_path: Path) -> None:
        """MT5's TimeToString uses dots and is NOT ISO-8601.

        ``fromisoformat`` cannot read it, so a loader that only tried ISO would
        reject every real export from CalendarExport.mq5.
        """
        path = self._write(tmp_path, {
            "exported_at": "2026.01.13 14:00:00",
            "server_gmt_offset_sec": 0,
            "events": [{
                "name": "US Consumer Price Index YoY",
                "event_time": "2026.01.13 13:30:00",
            }],
        })
        book = load_calendar(path)
        assert book.events[0].event_time == datetime(
            2026, 1, 13, 13, 30, tzinfo=UTC
        )
        assert book.exported_at == datetime(2026, 1, 13, 14, 0, tzinfo=UTC)

    def test_an_unparseable_timestamp_is_refused(self, tmp_path: Path) -> None:
        """Better a loud failure than a calendar silently dated to 1970."""
        path = self._write(tmp_path, {
            "exported_at": "not a time",
            "server_gmt_offset_sec": 0,
            "events": [],
        })
        with pytest.raises(ValueError, match="not a recognised timestamp"):
            load_calendar(path)

    def test_epoch_timestamps_are_accepted(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, {
            "exported_at": 1_768_314_600,
            "server_gmt_offset_sec": 0,
            "events": [{
                "name": "FOMC Statement", "event_time": 1_768_314_600,
            }],
        })
        assert load_calendar(path).events[0].kind is EventKind.FOMC_STATEMENT

    def test_availability_is_clamped_to_the_event_time(self, tmp_path: Path) -> None:
        """A malformed export must not create a record knowable too early."""
        path = self._write(tmp_path, {
            "exported_at": "2026-01-13T14:00:00+00:00",
            "server_gmt_offset_sec": 0,
            "events": [{
                "name": "US Consumer Price Index YoY",
                "event_time": "2026-01-13T13:30:00+00:00",
                "available_at": "2026-01-01T00:00:00+00:00",
            }],
        })
        row = load_calendar(path).events[0]
        assert row.available_at == row.event_time

    def test_events_are_sorted(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, {
            "exported_at": "2026-01-20T00:00:00+00:00",
            "server_gmt_offset_sec": 0,
            "events": [
                {"name": "US CPI", "event_time": "2026-01-15T13:30:00+00:00"},
                {"name": "US CPI", "event_time": "2026-01-13T13:30:00+00:00"},
            ],
        })
        times = [e.event_time for e in load_calendar(path).events]
        assert times == sorted(times)

    def test_an_empty_export_loads(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, {
            "exported_at": "2026-01-13T14:00:00+00:00",
            "server_gmt_offset_sec": 0,
            "events": [],
        })
        book = load_calendar(path)
        assert book.events == ()
        assert book.monitored_count == 0

    def test_monitored_count_excludes_other(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, {
            "exported_at": "2026-01-13T14:00:00+00:00",
            "server_gmt_offset_sec": 0,
            "events": [
                {"name": "US CPI YoY", "event_time": "2026-01-13T13:30:00+00:00"},
                {"name": "Retail Sales", "event_time": "2026-01-13T13:30:00+00:00"},
            ],
        })
        book = load_calendar(path)
        assert len(book.events) == 2
        assert book.monitored_count == 1
