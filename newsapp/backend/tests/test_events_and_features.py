import datetime as dt

import numpy as np
import pandas as pd

from gna.calendar_feed import parse_feed, parse_number
from gna.engine.features import FEATURES, MarketPanel, build_dataset, market_features
from gna.events import Event, EventType, fomc_statement_time, load_all, load_upcoming, ny_to_utc

UTC = dt.timezone.utc


def test_dst_is_handled_by_the_tz_database():
    # 08:30 New York is 13:30 UTC in winter (EST) and 12:30 UTC in summer (EDT)
    assert ny_to_utc(dt.date(2027, 1, 13), 8, 30) == dt.datetime(2027, 1, 13, 13, 30, tzinfo=UTC)
    assert ny_to_utc(dt.date(2027, 7, 14), 8, 30) == dt.datetime(2027, 7, 14, 12, 30, tzinfo=UTC)
    # the Friday after the March 2027 switch (Mar 14) is already EDT
    assert ny_to_utc(dt.date(2027, 3, 12), 8, 30).hour == 13
    assert ny_to_utc(dt.date(2027, 3, 15), 8, 30).hour == 12


def test_fomc_statement_times():
    assert fomc_statement_time(dt.date(2024, 1, 31), True) == (14, 0)
    assert fomc_statement_time(dt.date(2012, 4, 25), True) == (12, 30)
    assert fomc_statement_time(dt.date(2012, 3, 13), False) == (14, 15)


def test_schedule_is_complete_and_sane():
    evs = load_all()
    by = {}
    for e in evs:
        by.setdefault((e.type, e.release_utc.year), 0)
        by[(e.type, e.release_utc.year)] += 1
    for y in range(2011, 2025):
        # 2020: the March 17-18 meeting was cancelled (emergency moves were unscheduled)
        assert by[(EventType.FOMC, y)] == (7 if y == 2020 else 8)
        assert 11 <= by[(EventType.CPI, y)] <= 13
    nfp = [e for e in evs if e.type == EventType.NFP]
    fridays = sum(e.release_ny.weekday() == 4 for e in nfp)
    assert fridays / len(nfp) > 0.9  # NFP is a Friday release except around holidays/shutdowns
    assert all(e.release_ny.weekday() < 5 for e in evs)
    keys = [e.key for e in evs]
    assert len(keys) == len(set(keys))


def test_upcoming_has_2027():
    up = load_upcoming(now=dt.datetime(2026, 12, 16, tzinfo=UTC))
    assert {e.type for e in up} == set(EventType)
    assert up[0].release_utc > dt.datetime(2026, 12, 16, tzinfo=UTC)


def test_features_never_see_release_day_or_later(panel):
    """Corrupt everything from the release day on: features must not change."""
    day = dt.date(2026, 6, 10)
    before = market_features(panel, day)
    corrupt = MarketPanel(*(s.where(s.index < day, s * 50) for s in
                            (panel.gold, panel.dxy, panel.us10y, panel.us3m, panel.vix)))
    after = market_features(corrupt, day)
    assert before == after


def test_dataset_outcome_is_release_day_close(panel):
    ev = Event(EventType.CPI, ny_to_utc(dt.date(2026, 6, 10), 8, 30), "2026-05")
    df = build_dataset([ev], panel, {})
    g = panel.gold
    expected = g[dt.date(2026, 6, 10)] / g[g.index < dt.date(2026, 6, 10)].iloc[-1] - 1
    assert np.isclose(df["ret"].iloc[0], expected)
    assert set(FEATURES) <= set(df.columns)


def test_feed_parsing():
    assert parse_number("0.3%") == 0.3 and parse_number("175K") == 175 and parse_number("") is None
    items = [
        {"title": "CPI m/m", "country": "USD", "date": "2027-01-13T08:30:00-05:00", "forecast": "0.2%", "previous": "0.3%"},
        {"title": "Core CPI m/m", "country": "USD", "date": "2027-01-13T08:30:00-05:00", "forecast": "0.3%", "previous": "0.2%"},
        {"title": "CPI m/m", "country": "EUR", "date": "2027-01-13T05:00:00-05:00", "forecast": "9%", "previous": ""},
        {"title": "FOMC Press Conference", "country": "USD", "date": "2027-01-27T14:30:00-05:00", "forecast": "", "previous": ""},
        {"title": "Federal Funds Rate", "country": "USD", "date": "2027-01-27T14:00:00-05:00", "forecast": "3.75%", "previous": "3.75%"},
    ]
    evs = parse_feed(items)
    cpi = next(e for e in evs if e.type == EventType.CPI)
    assert cpi.forecast == {"cpi_mm": 0.2, "core_cpi_mm": 0.3}
    assert cpi.release_utc == dt.datetime(2027, 1, 13, 13, 30, tzinfo=UTC)
    fomc = next(e for e in evs if e.type == EventType.FOMC)
    assert fomc.release_utc == dt.datetime(2027, 1, 27, 19, 0, tzinfo=UTC)  # statement, not the press conference
    assert "press_conference_utc" in fomc.forecast


def test_nowcast_parse_and_no_lookahead():
    import datetime as dt
    from gna import nowcast
    chart = {"chart": {"subcaption": "2026-11"},
             "categories": [{"category": [{"label": "12/09"}, {"label": "12/10"}, {"label": "CPI Nov", "vline": "true"},
                                          {"label": "12/11"}]}],
             "dataset": [{"seriesname": "CPI Inflation", "data": [{"value": "0.30"}, {"value": "0.31"}, {"value": ""}]},
                         {"seriesname": "Core CPI Inflation", "data": [{"value": "0.25"}, {"value": "0.26"}, {"value": ""}]}]}
    n = nowcast.parse([chart])
    assert [r[0] for r in n["2026-11"]] == [dt.date(2026, 12, 9), dt.date(2026, 12, 10), dt.date(2026, 12, 11)]
    assert nowcast.latest_before(n, "2026-11", dt.date(2026, 12, 10)) == (0.30, 0.25, dt.date(2026, 12, 9))
    assert nowcast.latest_before(n, "2026-11", dt.date(2026, 12, 9)) == (None, None, None)


def test_confirming_markets_ignore_release_day(panel):
    import datetime as dt
    import numpy as np
    from conftest import series
    from gna.engine.features import market_features, reversal_votes
    days = list(panel.gold.index)
    panel.extra = {"silver": series(days, 25, 0, 7), "miners": series(days, 30, 0, 8)}
    day = dt.date(2026, 6, 10)
    before = market_features(panel, day)
    for s in panel.extra.values():
        s[s.index >= day] = 1e9
    after = market_features(panel, day)
    assert before["silver_ret_5d"] == after["silver_ret_5d"] and np.isfinite(before["silver_ret_5d"])
    assert np.isnan(before["oil_ret_5d"])  # a market that failed to load is skipped, not invented
    votes = {k: v for k, _, v in reversal_votes(before)}
    assert votes["oil_ret_5d"] == 0 and votes["silver_ret_5d"] in (-1, 1)
