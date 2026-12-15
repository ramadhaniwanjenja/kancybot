"""Features known before a release, and what gold did afterwards.

Leakage rule: every feature uses only DAILY bars whose New York trading date is
strictly before the release date, economic prints already published, and
nowcasts dated before the release day. tests/test_events_and_features.py corrupts
all data on and after the release day and asserts no feature changes.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from gna.events import NY, Event, EventType

CORE = [
    "gold_ret_5d",     # gold momentum, one week
    "gold_ret_20d",    # gold momentum, one month
    "gold_vs_ma50",    # stretch above/below the 50-day average
    "gold_vol_20d",    # realised volatility (regime)
    "dxy_ret_5d",      # dollar direction
    "us10y_chg_5d",    # long yields direction
    "us3m_chg_20d",    # short rates direction
    "vix_level",       # stress regime
]
EXTRA = [
    "silver_ret_5d",   # silver usually leads/confirms gold
    "miners_ret_5d",   # gold miners (GDX) often move first
    "breakeven_5d",    # TIP vs IEF: inflation expectations (real-yield proxy)
    "oil_ret_5d",      # inflation impulse
    "spx_ret_5d",      # risk appetite
    "eurusd_ret_5d",   # dollar vs euro
    "usdjpy_ret_5d",   # dollar vs yen (safe-haven flows)
    "fedfut_chg_20d",  # Fed funds futures: implied policy rate change (bp)
    "us2y_fut_5d",     # 2-year note futures: front-end rate expectations
    "gsr_chg_20d",     # gold/silver ratio change
    "gld_volume_ratio",# GLD ETF volume, 5d vs 60d average (flows / attention)
]
EVENT = [
    "data_trend",      # last print of this event's data vs its 6-month trend
    "nowcast_gap",     # Cleveland Fed core CPI nowcast minus last published core CPI
    "prev_reaction",   # gold's release-day return at the previous same event
]
FEATURES = CORE + EXTRA + EVENT
# The direction model uses the original 10 inputs. The 21-input version was tested
# (study: "expanded_model") and did worse out of sample (overfitting on ~45 releases a
# year), so the extra markets are shown as a confirmation checklist instead.
MODEL_FEATURES = CORE + ["data_trend", "prev_reaction"]


def daily_by_ny_date(frame: pd.DataFrame, col: str = "close") -> pd.Series:
    """Daily values indexed by New York calendar date."""
    s = frame[col].copy()
    s.index = [ts.tz_convert(NY).date() for ts in s.index]
    return s[~s.index.duplicated(keep="last")].sort_index()


@dataclass
class MarketPanel:
    gold: pd.Series
    dxy: pd.Series
    us10y: pd.Series
    us3m: pd.Series
    vix: pd.Series
    extra: dict[str, pd.Series] = field(default_factory=dict)  # see marketdata.EXTRA_SYMBOLS
    gold_ohlc: pd.DataFrame | None = None  # daily open/high/low/close, for reaction profiles

    def before(self, day: dt.date) -> "MarketPanel":
        cut = lambda s: s[s.index < day]  # noqa: E731
        return MarketPanel(cut(self.gold), cut(self.dxy), cut(self.us10y), cut(self.us3m), cut(self.vix),
                           {k: cut(v) for k, v in self.extra.items()},
                           None if self.gold_ohlc is None else self.gold_ohlc[self.gold_ohlc.index < day])


def _ret(s: pd.Series | None, n: int) -> float:
    return float(s.iloc[-1] / s.iloc[-1 - n] - 1) if s is not None and len(s) > n else np.nan


def _chg(s: pd.Series | None, n: int) -> float:
    return float(s.iloc[-1] - s.iloc[-1 - n]) if s is not None and len(s) > n else np.nan


def market_features(panel: MarketPanel, day: dt.date) -> dict[str, float]:
    p = panel.before(day)
    g = p.gold
    out = {k: np.nan for k in CORE + EXTRA}
    if len(g) < 60:
        return out
    logr = np.log(g).diff().dropna()
    out.update({
        "gold_ret_5d": _ret(g, 5),
        "gold_ret_20d": _ret(g, 20),
        "gold_vs_ma50": float(g.iloc[-1] / g.iloc[-50:].mean() - 1),
        "gold_vol_20d": float(logr.iloc[-20:].std() * np.sqrt(252)),
        "dxy_ret_5d": _ret(p.dxy, 5),
        "us10y_chg_5d": _chg(p.us10y, 5),
        "us3m_chg_20d": _chg(p.us3m, 20),
        "vix_level": float(p.vix.iloc[-1]) if len(p.vix) else np.nan,
    })
    x = p.extra
    out["silver_ret_5d"] = _ret(x.get("silver"), 5)
    out["miners_ret_5d"] = _ret(x.get("miners"), 5)
    if x.get("tip") is not None and x.get("ief") is not None:
        ratio = (x["tip"] / x["ief"]).dropna()
        out["breakeven_5d"] = _ret(ratio, 5)
    out["oil_ret_5d"] = _ret(x.get("oil"), 5)
    out["spx_ret_5d"] = _ret(x.get("spx"), 5)
    out["eurusd_ret_5d"] = _ret(x.get("eurusd"), 5)
    out["usdjpy_ret_5d"] = _ret(x.get("usdjpy"), 5)
    # Fed funds futures price = 100 - implied rate, so a price drop is a rate rise
    out["fedfut_chg_20d"] = -_chg(x.get("fedfut"), 20) * 100 if x.get("fedfut") is not None else np.nan
    out["us2y_fut_5d"] = _ret(x.get("us2y_fut"), 5)
    if x.get("silver") is not None:
        gsr = (g / x["silver"]).dropna()
        out["gsr_chg_20d"] = _ret(gsr, 20)
    v = x.get("gld_volume")
    if v is not None and len(v) > 60:
        out["gld_volume_ratio"] = float(v.iloc[-5:].mean() / v.iloc[-60:].mean())
    return out


# Which monthly series measures each BLS event (month-on-month %; payrolls as monthly change).
EVENT_SERIES = {
    EventType.CPI: "CUSR0000SA0L1E",
    EventType.PPI: "WPSFD4",
    EventType.NFP: "CES0000000001",
}


def _published_cutoff(event: Event) -> pd.Timestamp:
    if event.reference_month:
        y, m = map(int, event.reference_month.split("-"))
        return pd.Timestamp(y, m, 1) - pd.DateOffset(months=1)
    d = event.release_ny.date()  # FOMC: newest CPI month released before the meeting ~2 months back
    return pd.Timestamp(d.year, d.month, 1) - pd.DateOffset(months=2)


def data_trend(event: Event, series: dict[str, pd.Series]) -> float:
    """Last published print vs the six before it, in standard deviations (positive = hot)."""
    sid = EVENT_SERIES.get(event.type, "CUSR0000SA0L1E")
    s = series.get(sid)
    if s is None:
        return np.nan
    hist = s[s.index <= _published_cutoff(event)]
    change = hist.diff() if event.type == EventType.NFP else hist.pct_change() * 100
    change = change.dropna()
    if len(change) < 7:
        return np.nan
    last, base = change.iloc[-1], change.iloc[-7:-1]
    sd = base.std()
    return float((last - base.mean()) / sd) if sd > 0 else 0.0


def nowcast_gap(event: Event, series: dict[str, pd.Series], nowcasts: dict | None) -> float:
    """Cleveland Fed core-CPI nowcast for the month being released (CPI) or the
    latest month (other events), minus the last published core CPI m/m.
    Positive = inflation expected to run hotter than last month."""
    if not nowcasts:
        return np.nan
    from gna.nowcast import latest_before

    day = event.release_ny.date()
    if event.type == EventType.CPI and event.reference_month:
        target = event.reference_month
    else:
        prev = pd.Timestamp(day.year, day.month, 1) - pd.DateOffset(months=1)
        target = f"{prev.year:04d}-{prev.month:02d}"
    _, core, _ = latest_before(nowcasts, target, day)
    s = series.get("CUSR0000SA0L1E")
    if core is None or s is None:
        return np.nan
    y, m = map(int, target.split("-"))
    pub = (s.pct_change() * 100).dropna()
    pub = pub[pub.index < pd.Timestamp(y, m, 1)]
    return float(core - pub.iloc[-1]) if len(pub) else np.nan


def release_day_return(gold: pd.Series, day: dt.date) -> float:
    if day not in gold.index:
        return np.nan
    prev = gold[gold.index < day]
    return float(gold[day] / prev.iloc[-1] - 1) if len(prev) else np.nan


def candle_shape(ohlc: pd.DataFrame | None, day: dt.date) -> str | None:
    """Release-day candle: 'trend_up', 'trend_down', 'wick' (sweep and reverse) or 'mixed'."""
    if ohlc is None or day not in ohlc.index:
        return None
    o, h, l, c = (float(ohlc.loc[day, k]) for k in ("open", "high", "low", "close"))
    rng = h - l
    if rng <= 0:
        return None
    body = abs(c - o)
    wick = max(h - max(o, c), min(o, c) - l)
    if body >= 0.6 * rng:
        return "trend_up" if c > o else "trend_down"
    if body <= 0.3 * rng and wick >= 0.45 * rng:
        return "wick"
    return "mixed"


def build_dataset(events: list[Event], panel: MarketPanel, series: dict[str, pd.Series],
                  nowcasts: dict | None = None) -> pd.DataFrame:
    rows = []
    last_reaction: dict[EventType, float] = {}
    for ev in events:
        day = ev.release_ny.date()
        ret = release_day_return(panel.gold, day)
        row = {"key": ev.key, "event": ev.type.value, "date": day, **market_features(panel, day)}
        row["data_trend"] = data_trend(ev, series)
        row["nowcast_gap"] = nowcast_gap(ev, series, nowcasts)
        row["prev_reaction"] = last_reaction.get(ev.type, np.nan)
        row["ret"] = ret
        row["up"] = float(ret > 0) if np.isfinite(ret) else np.nan
        row["shape"] = candle_shape(panel.gold_ohlc, day)
        if panel.gold_ohlc is not None and day in panel.gold_ohlc.index:
            r = panel.gold_ohlc.loc[day]
            row["range_pct"] = float((r["high"] - r["low"]) / r["close"])
        rows.append(row)
        if np.isfinite(ret):
            last_reaction[ev.type] = ret
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ the direction rule
# Each check: (feature, textbook sign, plain-English fact template).
# Textbook sign +1 means "feature > 0 is usually called bullish for gold".
# Measured 2010-2026 on 733 release days: the textbook reading was right only ~46% of the
# time, while the REVERSE reading was right ~54% (58% since 2018). Gold has tended to undo
# the previous week's pressure when the news hits. So each check votes AGAINST its textbook
# direction. See docs/05-STUDY-REPORT.md, "The direction rule".
CHECKS = [
    ("gold_ret_5d", +1, "Gold {dir} {abs:.1f}% over the last 5 days", "pct"),
    ("gold_vs_ma50", +1, "Gold is {pos} its 50-day average ({sgn:.1f}%)", "pct"),
    ("dxy_ret_5d", -1, "US dollar index {dir} {abs:.1f}% this week", "pct"),
    ("eurusd_ret_5d", +1, "EUR/USD {dir} {abs:.1f}% this week", "pct"),
    ("usdjpy_ret_5d", -1, "USD/JPY {dir} {abs:.1f}% this week", "pct"),
    ("us10y_chg_5d", -1, "10-year Treasury yield {dir} {absbp:.0f} bp this week", "yield"),
    ("us3m_chg_20d", -1, "3-month T-bill yield {dir} {absbp:.0f} bp in a month", "yield"),
    ("fedfut_chg_20d", -1, "Fed funds futures (front month): implied rate {dir} {absraw:.0f} bp in a month", "bp"),
    ("us2y_fut_5d", +1, "2-year note futures {dir} {abs:.2f}% this week (price up = yields down)", "pct"),
    ("breakeven_5d", +1, "Inflation expectations (TIP vs IEF) {dir} {abs:.2f}% this week", "pct"),
    ("silver_ret_5d", +1, "Silver {dir} {abs:.1f}% this week", "pct"),
    ("miners_ret_5d", +1, "Gold miners (GDX) {dir} {abs:.1f}% this week", "pct"),
    ("oil_ret_5d", +1, "Crude oil {dir} {abs:.1f}% this week", "pct"),
    ("spx_ret_5d", -1, "S&P 500 {dir} {abs:.1f}% this week", "pct"),
    ("data_trend", -1, "Last published print {dir} its 6-month trend ({sgn:+.1f} sd)", "sd"),
    ("nowcast_gap", -1, "Cleveland Fed core CPI nowcast is {sgn:+.2f} pts vs last month's core CPI", "raw"),
]


def reversal_votes(f: dict) -> list[tuple[str, str, int]]:
    """[(feature, fact text, vote)] with vote +1 = points UP for gold today, -1 = DOWN, 0 = no data/flat."""
    out = []
    for key, sign, tmpl, kind in CHECKS:
        x = f.get(key)
        if x is None or not np.isfinite(x) or x == 0 or (kind == "raw" and abs(x) < 0.005):
            out.append((key, "", 0))
            continue
        up = x > 0
        if kind == "yield":
            word = "rose" if up else "fell"
        elif kind == "sd":
            word = "ran hotter than" if up else "ran cooler than"
        elif kind == "bp":
            word = "rose" if up else "fell"
        else:
            word = "rose" if up else "fell"
        text = tmpl.format(dir=word, abs=abs(x) * 100, absbp=abs(x) * 100, absraw=abs(x), sgn=x * (100 if kind == "pct" else 1),
                           pos="above" if up else "below")
        out.append((key, text, -int(np.sign(x * sign))))  # the reversal reading
    return out


def reversal_score(f: dict) -> int:
    return sum(v for _, _, v in reversal_votes(f))
