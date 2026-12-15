import datetime as dt

import numpy as np
import pandas as pd
from sqlalchemy import select

from conftest import hourly
from gna import service
from gna.db import SessionLocal
from gna.engine.pipeline import Inputs
from gna.models import CalendarEvent, EngineError, Signal, SignalState

UTC = dt.timezone.utc
RELEASE = dt.datetime(2026, 6, 10, 12, 30, tzinfo=UTC)


class M:
    def predict_proba(self, X):
        return np.array([[0.4, 0.6]] * len(X))


def event_row(db, release=RELEASE):
    row = CalendarEvent(key=f"CPI-{release:%Y%m%d}", type="CPI", release_utc=release, reference_month="2026-05", source="t")
    db.add(row)
    db.commit()
    return row


def fake_collect(panel):
    def collect(ev, now, cache):
        return Inputs(event=ev, now=now, panel=panel, gold_hourly=hourly(now, 2400.0))
    return collect


def test_scheduled_run_publishes_buy_or_sell(client, panel):
    db = SessionLocal()
    row = event_row(db)
    sig = service.run_research(db, row, "schedule", RELEASE - dt.timedelta(hours=6), fake_collect(panel), lambda: M())
    assert sig.state == SignalState.PUBLISHED
    assert sig.decision.value in ("BUY", "SELL")
    assert 0 < sig.confidence < 1 and sig.model_p_up == 0.6


def test_failed_research_publishes_nothing_and_logs(client):
    db = SessionLocal()
    row = event_row(db)

    def broken(ev, now, cache):
        return Inputs(event=ev, now=now, problems=["Yahoo down"])
    sig = service.run_research(db, row, "schedule", RELEASE - dt.timedelta(hours=6), broken, lambda: M())
    assert sig.state == SignalState.FAILED and sig.decision is None
    assert db.scalar(select(EngineError).where(EngineError.signal_id == sig.id)) is not None


def test_due_window_and_retry(client, panel):
    db = SessionLocal()
    row = event_row(db)
    assert service.due_events(db, RELEASE - dt.timedelta(hours=6, minutes=5)) == []
    assert [r.id for r in service.due_events(db, RELEASE - dt.timedelta(hours=5, minutes=58))] == [row.id]
    assert service.due_events(db, RELEASE + dt.timedelta(minutes=1)) == []  # never after release
    early = Signal(event_id=row.id, run_no=9, state=SignalState.PUBLISHED, started_at=RELEASE - dt.timedelta(hours=9))
    db.add(early)
    db.commit()
    assert [r.id for r in service.due_events(db, RELEASE - dt.timedelta(hours=1))] == [row.id]  # early manual run ignored
    for _ in range(3):
        db.add(Signal(event_id=row.id, run_no=_ + 1, state=SignalState.FAILED, started_at=RELEASE - dt.timedelta(hours=1, minutes=50)))
    db.commit()
    assert service.due_events(db, RELEASE - dt.timedelta(hours=1)) == []  # gave up after 3 failures


def test_outcome_measured_from_entry_just_before_release(client, panel):
    db = SessionLocal()
    row = event_row(db)
    sig = service.run_research(db, row, "schedule", RELEASE - dt.timedelta(hours=6), fake_collect(panel), lambda: M())
    bars = hourly(RELEASE + dt.timedelta(hours=3), 2448.0, n=10)
    bars.loc[bars.index + pd.Timedelta(hours=1) <= RELEASE, "close"] = 2424.0  # the trader's entry price
    n = service.record_outcomes(db, RELEASE + dt.timedelta(hours=3), bars)
    assert n == 1
    db.refresh(sig)
    assert sig.outcome.gold_at_signal == 2424.0
    assert sig.outcome.gold_return == np.float64(2448.0 / 2424.0 - 1)
    assert sig.outcome.decision_correct is (sig.decision.value == "BUY")  # gold rose
    assert sig.outcome.shadow_correct is True     # model leaned up (0.6) and gold rose


def test_push_failure_keeps_signal(client, panel, monkeypatch, tmp_path):
    from gna.config import get_settings
    bad = tmp_path / "sa.json"
    bad.write_text("{not json")
    get_settings().fcm_service_account_file = str(bad)
    try:
        db = SessionLocal()
        row = event_row(db)
        sig = service.run_research(db, row, "schedule", RELEASE - dt.timedelta(hours=2), fake_collect(panel), lambda: M())
        assert sig.state == SignalState.PUBLISHED
    finally:
        get_settings().fcm_service_account_file = ""


def test_calendar_sync_applies_feed_time_change(client, monkeypatch):
    from gna import calendar_feed
    db = SessionLocal()
    now = dt.datetime(2026, 12, 15, tzinfo=UTC)
    service.sync_calendar(db, now, use_feed=False)
    row = db.execute(select(CalendarEvent).where(CalendarEvent.key == "CPI-20270113")).scalar_one()
    moved = row.release_utc + dt.timedelta(hours=1)
    monkeypatch.setattr(calendar_feed, "fetch", lambda *_a, **_k: (
        [calendar_feed.FeedEvent(service.EventType.CPI, moved, {"cpi_mm": 0.2}, {"cpi_mm": 0.3})], now))
    res = service.sync_calendar(db, now)
    db.refresh(row)
    assert res["changed"] == 1 and row.release_utc == moved and row.forecast == {"cpi_mm": 0.2}
