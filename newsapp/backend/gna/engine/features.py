"""Features known two hours before a release, and the outcome that followed.

Leakage rule: every feature uses only DAILY bars whose New York trading date is
strictly before the release date, plus economic prints released before the
event. The outcome is never visible to a feature. tests/test_features.py checks
this by corrupting all data on and after the release day and asserting the
features do not change.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np
import pandas as pd

from gna.events import NY, Event, EventType

FEATURES = [
    "gold_ret_5d",     # gold momentum, one week
    "gold_ret_20d",    # gold momentum, one month
    "gold_vs_ma50",    # stretch above/below the 50-day average
    "gold_vol_20d",    # realised volatility (regime)
    "dxy_ret_5d",      # dollar direction
    "us10y_chg_5d",    # long yields direction
    "us3m_chg_20d",    # short rates direction: the Fed-expectations proxy
    "vix_level",       # stress regime
    "data_trend",      # last print vs its 6-month average, standardised (BLS events)
    "prev_reaction",   # gold's release-day return at the previous same event
]


def daily_by_ny_date(frame: pd.DataFrame) -> pd.Series:
    """Daily closes indexed by New York calendar date."""
    s = frame["close"].copy()
    s.index = [ts.tz_convert(NY).date() for ts in s.index]
    return s[~s.index.duplicated(keep="last")].sort_index()


@dataclass
class MarketPanel:
    gold: pd.Series
    dxy: pd.Series
    us10y: pd.Series
    us3m: pd.Series
    vix: pd.Series

    def before(self, day: dt.date) -> "MarketPanel":
        return MarketPanel(*(s[s.index < day] for s in (self.gold, self.dxy, self.us10y, self.us3m, self.vix)))


def _ret(s: pd.Series, n: int) -> float:
    return float(s.iloc[-1] / s.iloc[-1 - n] - 1) if len(s) > n else np.nan


def _chg(s: pd.Series, n: int) -> float:
    return float(s.iloc[-1] - s.iloc[-1 - n]) if len(s) > n else np.nan


def market_features(panel: MarketPanel, day: dt.date) -> dict[str, float]:
    p = panel.before(day)
    g = p.gold
    if len(g) < 60:
        return {k: np.nan for k in FEATURES[:8]}
    logr = np.log(g).diff().dropna()
    return {
        "gold_ret_5d": _ret(g, 5),
        "gold_ret_20d": _ret(g, 20),
        "gold_vs_ma50": float(g.iloc[-1] / g.iloc[-50:].mean() - 1),
        "gold_vol_20d": float(logr.iloc[-20:].std() * np.sqrt(252)),
        "dxy_ret_5d": _ret(p.dxy, 5),
        "us10y_chg_5d": _chg(p.us10y, 5),
        "us3m_chg_20d": _chg(p.us3m, 20),
        "vix_level": float(p.vix.iloc[-1]) if len(p.vix) else np.nan,
    }


# Which monthly series measures each BLS event, as month-on-month % change
# (payrolls as monthly change in thousands).
EVENT_SERIES = {
    EventType.CPI: "CUSR0000SA0L1E",  # core CPI drives the Fed read
    EventType.PPI: "WPSFD4",
    EventType.NFP: "CES0000000001",
}


def data_trend(event: Event, series: dict[str, pd.Series]) -> float:
    """Last published print vs the six before it, in standard deviations.

    'Last published' = the reference month before this event's, which was released
    a month earlier. Positive = the data has been running hot. FOMC has no single
    print, so it uses core CPI.
    """
    sid = EVENT_SERIES.get(event.type, "CUSR0000SA0L1E")
    s = series.get(sid)
    if s is None or event.reference_month is None and event.type != EventType.FOMC:
        return np.nan
    if event.type == EventType.FOMC:
        # Latest CPI month released before the meeting: roughly two months back.
        d = event.release_ny.date()
        cutoff = pd.Timestamp(d.year, d.month, 1) - pd.DateOffset(months=2)
    else:
        y, m = map(int, event.reference_month.split("-"))
        cutoff = pd.Timestamp(y, m, 1) - pd.DateOffset(months=1)
    hist = s[s.index <= cutoff]
    change = hist.diff() if event.type == EventType.NFP else hist.pct_change() * 100
    change = change.dropna()
    if len(change) < 7:
        return np.nan
    last, base = change.iloc[-1], change.iloc[-7:-1]
    sd = base.std()
    return float((last - base.mean()) / sd) if sd > 0 else 0.0


def release_day_return(gold: pd.Series, day: dt.date) -> float:
    """Close on release day vs the previous close: the daily study's outcome."""
    if day not in gold.index:
        return np.nan
    prev = gold[gold.index < day]
    if prev.empty:
        return np.nan
    return float(gold[day] / prev.iloc[-1] - 1)


def build_dataset(events: list[Event], panel: MarketPanel, series: dict[str, pd.Series]) -> pd.DataFrame:
    rows = []
    last_reaction: dict[EventType, float] = {}
    for ev in events:
        day = ev.release_ny.date()
        ret = release_day_return(panel.gold, day)
        row = {"key": ev.key, "event": ev.type.value, "date": day, **market_features(panel, day)}
        row["data_trend"] = data_trend(ev, series)
        row["prev_reaction"] = last_reaction.get(ev.type, np.nan)
        row["ret"] = ret
        row["up"] = float(ret > 0) if np.isfinite(ret) else np.nan
        rows.append(row)
        if np.isfinite(ret):
            last_reaction[ev.type] = ret
    return pd.DataFrame(rows)
