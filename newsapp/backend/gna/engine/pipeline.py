"""The research and decision pipeline (SRS §3, §11).

    collect()  -> Inputs     stage 0: fetch every source, record what failed
    analyse()  -> Analysis   stages A-F: pure function of the inputs, fully testable

Rules that cannot be bent:
  * nothing is invented: a missing number is shown as missing
  * BUY/SELL only for an event type that passed out-of-sample validation
    (gna/data/study_results.json); otherwise the decision is NO TRADE
  * a confidence percentage is only shown when it is a MEASURED hit rate
  * if gold prices cannot be fetched the research is FAILED and nothing is published
"""
from __future__ import annotations

import datetime as dt
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from gna import blsdata, calendar_feed, marketdata
from gna.engine.features import FEATURES, MarketPanel, daily_by_ny_date, data_trend, market_features
from gna.engine.frameworks import FRAMEWORKS, Component, Framework
from gna.engine.model import make_model
from gna.events import NY, Event, EventType

DATA = Path(__file__).resolve().parents[1] / "data"
STUDY = DATA / "study_results.json"

MAX_GOLD_AGE = dt.timedelta(hours=3)
VIX_ABNORMAL = 40.0
VOL_ABNORMAL_MULT = 2.5


class ResearchFailed(RuntimeError):
    """Critical data is missing: publish nothing (SRS §13)."""


@dataclass
class Source:
    name: str
    url: str
    retrieved_at: str
    data_as_of: str | None
    status: str  # ok | failed | partial
    note: str = ""


@dataclass
class Inputs:
    event: Event
    now: dt.datetime
    panel: MarketPanel | None = None
    gold_hourly: pd.DataFrame | None = None
    series: dict[str, pd.Series] = field(default_factory=dict)
    feed: calendar_feed.FeedEvent | None = None
    sources: list[Source] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ stage 0

def collect(event: Event, now: dt.datetime, cache_dir: Path | None = None) -> Inputs:
    inp = Inputs(event, now)
    iso = now.isoformat()
    # Market data
    try:
        start = now - dt.timedelta(days=500)
        s = {}
        for k, sym in marketdata.SYMBOLS.items():
            b = marketdata.fetch_bars(sym, start, now)
            s[k] = daily_by_ny_date(b.frame)
            inp.sources.append(Source(f"Yahoo Finance {sym} daily", marketdata.YAHOO_URL.format(symbol=sym), iso,
                                      str(s[k].index[-1]), "ok"))
        inp.panel = MarketPanel(s["gold"], s["dxy"], s["us10y"], s["us3m"], s["vix"])
    except marketdata.MarketDataError as exc:
        inp.problems.append(f"Daily market data unavailable: {exc}")
        inp.sources.append(Source("Yahoo Finance daily bars", "query1.finance.yahoo.com", iso, None, "failed", str(exc)))
    try:
        h = marketdata.fetch_bars(marketdata.SYMBOLS["gold"], now - dt.timedelta(days=10), now, "1h").frame
        h = h[h.index + pd.Timedelta(hours=1) <= now]  # completed bars only
        inp.gold_hourly = h
        inp.sources.append(Source("Yahoo Finance GC=F hourly (gold)", marketdata.YAHOO_URL.format(symbol="GC=F"), iso,
                                  h.index[-1].isoformat() if len(h) else None, "ok" if len(h) else "failed"))
    except marketdata.MarketDataError as exc:
        inp.problems.append(f"Hourly gold unavailable: {exc}")
        inp.sources.append(Source("Yahoo Finance GC=F hourly", "query1.finance.yahoo.com", iso, None, "failed", str(exc)))
    # Official economic data
    fw = FRAMEWORKS[event.type]
    ids = sorted({c.series for c in fw.components if c.series} | {"CUSR0000SA0L1E"})
    try:
        inp.series = blsdata.fetch(ids, now.year - 3, now.year, cache_dir)
        last = max((v.index[-1] for v in inp.series.values() if len(v)), default=None)
        inp.sources.append(Source("US Bureau of Labor Statistics API", blsdata.V1, iso,
                                  last.strftime("%Y-%m") if last is not None else None, "ok", ", ".join(ids)))
    except blsdata.BLSError as exc:
        inp.problems.append(f"BLS data unavailable: {exc}")
        inp.sources.append(Source("US Bureau of Labor Statistics API", blsdata.V1, iso, None, "failed", str(exc)))
    # Consensus forecasts
    try:
        feed, retrieved = calendar_feed.fetch(cache_dir)
        match = [f for f in feed if f.type == event.type and abs(f.release_utc - event.release_utc) < dt.timedelta(hours=12)]
        inp.feed = match[0] if match else None
        inp.sources.append(Source("Weekly economic calendar feed (consensus)", calendar_feed.FEEDS[0], retrieved.isoformat(),
                                  retrieved.isoformat(), "ok" if match else "partial",
                                  "" if match else "this event is not in the feed: no consensus forecast available"))
    except calendar_feed.FeedError as exc:
        inp.problems.append(f"Consensus forecasts unavailable: {exc}")
        inp.sources.append(Source("Weekly economic calendar feed", calendar_feed.FEEDS[0], iso, None, "failed", str(exc)))
    inp.sources.append(Source("Official release schedule (BLS / Federal Reserve)",
                              "https://www.bls.gov/schedule/ , https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
                              iso, "2026-12-15", "ok", "stored in gna/data, checked against the weekly feed"))
    return inp


# ------------------------------------------------------------------ gate

@dataclass
class GateInfo:
    validated: bool
    margin: float
    n: int | None
    accuracy: float | None
    base_accuracy: float | None
    brier_skill: float | None
    p_value: float | None
    hit_rate_at_margin: float | None
    generated_at: str | None


def load_gate(event: EventType, path: Path = STUDY) -> GateInfo:
    if not path.exists():
        return GateInfo(False, 0.1, None, None, None, None, None, None, None)
    r = json.loads(path.read_text())
    ev = r["per_event"].get(event.value, {})
    margin = r["gate"]["min_margin"].get(event.value, 0.1)
    sel = ev.get("selective", {}).get(str(margin), {})
    return GateInfo(
        bool(r["gate"]["validated"].get(event.value)), margin, ev.get("n"), ev.get("accuracy"),
        ev.get("base_accuracy"), ev.get("brier_skill"), ev.get("p_value"), sel.get("accuracy"), r.get("generated_at"),
    )


# ------------------------------------------------------------------ helpers

def _transform(s: pd.Series, how: str) -> pd.Series:
    if how == "mm":
        return (s.pct_change() * 100).round(2)
    if how == "yy":
        return (s.pct_change(12) * 100).round(2)
    if how == "diff":
        return s.diff().round(0)
    return s


def _latest_before(event: Event, s: pd.Series) -> pd.Series:
    """Prints already public at analysis time: months before the event's reference month."""
    if event.reference_month:
        y, m = map(int, event.reference_month.split("-"))
        return s[s.index < pd.Timestamp(y, m, 1)]
    d = event.release_ny.date()
    return s[s.index <= pd.Timestamp(d.year, d.month, 1) - pd.DateOffset(months=1)]


def _fmt(x: float | None, unit: str = "", nd: int = 2) -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "not available"
    return f"{x:,.{nd}f}{(' ' + unit) if unit and not unit.startswith('%') else unit}"


def _pct(x: float | None, nd: int = 1) -> str:
    return "not available" if x is None or not math.isfinite(x) else f"{x * 100:+.{nd}f}%"


# ------------------------------------------------------------------ analysis

@dataclass
class Analysis:
    decision: str
    confidence: float | None
    confidence_status: str
    model_p_up: float | None
    headline: str
    report: dict


def analyse(inp: Inputs, gate: GateInfo, min_confidence: float = 0.6, model=None) -> Analysis:
    ev, now = inp.event, inp.now
    fw: Framework = FRAMEWORKS[ev.type]
    if inp.panel is None or inp.gold_hourly is None or inp.gold_hourly.empty:
        raise ResearchFailed("; ".join(inp.problems) or "gold price data missing")

    day = ev.release_ny.date()
    mf = market_features(inp.panel, day)
    gold_now = float(inp.gold_hourly["close"].iloc[-1])
    gold_bar_end = inp.gold_hourly.index[-1] + pd.Timedelta(hours=1)
    gold_age = now - gold_bar_end.to_pydatetime()

    # ---- Stage A: expectations
    comps = []
    for c in fw.components:
        prev = trend = None
        if c.series and c.series in inp.series:
            t = _transform(_latest_before(ev, inp.series[c.series]), c.transform).dropna()
            if len(t):
                prev = float(t.iloc[-1])
                trend = float(t.iloc[-7:-1].mean()) if len(t) > 6 else None
        fc = inp.feed.forecast.get(c.key) if inp.feed else None
        feed_prev = inp.feed.previous.get(c.key) if inp.feed else None
        if prev is None and feed_prev is not None:
            prev = feed_prev
        comps.append({"key": c.key, "label": c.label, "unit": c.unit, "forecast": fc, "previous": prev,
                      "six_month_avg": trend})
    has_consensus = any(c["forecast"] is not None for c in comps)

    lines_a = []
    for c in comps:
        s = f"{c['label']}: forecast {_fmt(c['forecast'], c['unit'])}, previous {_fmt(c['previous'], c['unit'])}"
        if c["six_month_avg"] is not None:
            s += f", 6-month average {_fmt(c['six_month_avg'], c['unit'])}"
        lines_a.append(s + ".")
    if not has_consensus:
        lines_a.append("No consensus forecast is available from the free sources for this release, so the size of a "
                       "surprise cannot be judged in advance.")
    dtrend = data_trend(ev, inp.series)
    if math.isfinite(dtrend):
        lines_a.append(f"The last published print was {abs(dtrend):.1f} standard deviations "
                       f"{'above' if dtrend > 0 else 'below'} its recent average "
                       f"({'running hot' if dtrend > 0.5 else 'running cool' if dtrend < -0.5 else 'close to trend'}).")

    # ---- Stage B: macro interpretation
    lines_b = [fw.what_it_measures, f"If it comes in hot: {fw.hot_means}", f"If it comes in cool: {fw.cold_means}",
               f"If mixed: {fw.mixed_means}"]
    p = inp.panel.before(day)
    if len(p.us3m) > 20:
        ch = float(p.us3m.iloc[-1] - p.us3m.iloc[-21])
        lines_b.append(f"3-month T-bill yield is {p.us3m.iloc[-1]:.2f}% ({ch * 100:+.0f} bp over a month): markets are "
                       f"{'pricing in easier' if ch < -0.05 else 'pricing in tighter' if ch > 0.05 else 'not shifting'} "
                       "Fed policy.")
    if len(p.us10y) > 5:
        lines_b.append(f"10-year yield {p.us10y.iloc[-1]:.2f}% ({(p.us10y.iloc[-1] - p.us10y.iloc[-6]) * 100:+.0f} bp in a week).")

    # ---- Stage C: gold
    g = p.gold
    hi20, lo20 = float(g.iloc[-20:].max()), float(g.iloc[-20:].min())
    vol_hist = np.log(g).diff().rolling(20).std().dropna() * np.sqrt(252)
    vol_med = float(vol_hist.iloc[-252:].median()) if len(vol_hist) else float("nan")
    trend_word = "uptrend" if mf["gold_vs_ma50"] > 0.01 else "downtrend" if mf["gold_vs_ma50"] < -0.01 else "range"
    lines_c = [
        f"Gold (COMEX futures) last {gold_now:,.1f} at {gold_bar_end.tz_convert(NY):%H:%M} New York time.",
        f"Trend: {trend_word}. Price is {_pct(mf['gold_vs_ma50'])} vs its 50-day average; {_pct(mf['gold_ret_20d'])} over 20 days, "
        f"{_pct(mf['gold_ret_5d'])} over 5 days.",
        f"20-day range: support near {lo20:,.0f}, resistance near {hi20:,.0f}.",
        f"Volatility: {mf['gold_vol_20d'] * 100:.0f}% annualised (1-year median {vol_med * 100:.0f}%).",
        f"US dollar index {_pct(mf['dxy_ret_5d'])} over 5 days; VIX {mf['vix_level']:.1f}.",
    ]
    priced_in = abs(mf["gold_ret_5d"]) > 1.5 * mf["gold_vol_20d"] * math.sqrt(5 / 252)
    if priced_in:
        lines_c.append("Gold has moved unusually far this week for its volatility. Part of the expected outcome may "
                       "already be priced in.")

    # ---- Stage D: scenarios
    key = next((c for c in comps if c["forecast"] is not None), comps[0])
    thr = (f" (above {_fmt(key['forecast'], key['unit'])})" if key["forecast"] is not None else "")
    thr_low = (f" (below {_fmt(key['forecast'], key['unit'])})" if key["forecast"] is not None else "")
    scenarios = [
        {"name": "Bullish for gold", "condition": f"{fw.cold_label}{thr_low} in {key['label']}", "reaction": fw.cold_means},
        {"name": "Bearish for gold", "condition": f"{fw.hot_label}{thr} in {key['label']}", "reaction": fw.hot_means},
        {"name": "Mixed / in line", "condition": "Close to forecast, or components disagree", "reaction": fw.mixed_means},
    ]

    # ---- shadow model (research only unless validated)
    p_up = None
    row = pd.DataFrame([{**mf, "data_trend": dtrend, "prev_reaction": np.nan, "event": ev.type.value}])
    if model is not None:
        p_up = float(model.predict_proba(row[FEATURES + ["event"]])[:, 1][0])

    # ---- Stage E: cross-check
    lean_up = p_up is not None and p_up >= 0.5
    lean_known = p_up is not None and abs(p_up - 0.5) >= 0.02
    # (description of the measured fact, True if it points UP for gold)
    evidence = [
        (f"Gold {'rose' if mf['gold_ret_5d'] > 0 else 'fell'} {abs(mf['gold_ret_5d']) * 100:.1f}% over 5 days (short-term momentum)",
         mf["gold_ret_5d"] > 0),
        (f"Gold is {'above' if mf['gold_vs_ma50'] > 0 else 'below'} its 50-day average ({_pct(mf['gold_vs_ma50'])})",
         mf["gold_vs_ma50"] > 0),
        (f"US dollar index {'fell' if mf['dxy_ret_5d'] < 0 else 'rose'} {abs(mf['dxy_ret_5d']) * 100:.1f}% this week",
         mf["dxy_ret_5d"] < 0),
        (f"10-year yield {'fell' if mf['us10y_chg_5d'] < 0 else 'rose'} {abs(mf['us10y_chg_5d']) * 100:.0f} bp this week",
         mf["us10y_chg_5d"] < 0),
        (f"Short-term rates {'fell' if mf['us3m_chg_20d'] < 0 else 'rose'} {abs(mf['us3m_chg_20d']) * 100:.0f} bp in a month "
         f"({'more' if mf['us3m_chg_20d'] < 0 else 'fewer'} Fed cuts priced)", mf["us3m_chg_20d"] < 0),
    ]
    if math.isfinite(dtrend):
        evidence.append((f"Recent {fw.components[0].label} prints running {'cool' if dtrend < 0 else 'hot'} "
                         f"({dtrend:+.1f} sd vs trend)", dtrend < 0))
    bullish = [t for t, up in evidence if up]
    bearish = [t for t, up in evidence if not up]
    supporting = bullish if lean_up else bearish
    contradicting = bearish if lean_up else bullish
    challenge = [
        f"Validation: {'passed' if gate.validated else 'NOT passed'}. Out of sample since 2015 the model called "
        f"{ev.type.value} days right {_pct_plain(gate.accuracy)} of the time over {gate.n or 0} releases "
        f"(always guessing the usual direction: {_pct_plain(gate.base_accuracy)}).",
        "Is the outcome already priced in? " + ("Possibly: gold moved unusually far this week." if priced_in else
                                               "No unusual move this week."),
        "Could the Fed read differ from the headline? Yes. " + fw.cautions[0],
        *[f"Risk: {c}" for c in fw.cautions[1:]],
    ]

    # ---- Stage F: decision
    reasons: list[str] = []
    decision, confidence, status = "NO_TRADE", None, "VALIDATED" if gate.validated else "UNVALIDATED"
    if now >= ev.release_utc:
        reasons.append("The event has already been released.")
    if gold_age > MAX_GOLD_AGE:
        reasons.append(f"Gold price data is stale ({gold_age.total_seconds() / 3600:.1f} h old).")
    if mf["vix_level"] > VIX_ABNORMAL or (math.isfinite(vol_med) and mf["gold_vol_20d"] > VOL_ABNORMAL_MULT * vol_med):
        reasons.append("Market conditions are abnormal (very high volatility).")
    if not gate.validated:
        reasons.append("Insufficient historical validation: in testing on past releases, signals for this event were "
                       "no better than a coin flip.")
    if p_up is None:
        reasons.append("The model could not be evaluated.")
    if not reasons:
        margin = abs(p_up - 0.5)
        measured = gate.hit_rate_at_margin
        if margin < gate.margin or measured is None or measured < min_confidence:
            reasons.append("Confidence is below the validated minimum threshold.")
        elif len(contradicting) > len(supporting):
            reasons.append("Evidence is conflicting: more indicators disagree with the signal than support it.")
        else:
            decision = "BUY" if lean_up else "SELL"
            confidence = measured

    bias = "Neutral" if not lean_known else ("Bullish lean" if lean_up else "Bearish lean")
    if decision == "NO_TRADE":
        headline = f"NO TRADE: {reasons[0].rstrip('.')}"
        summary = ("No trade is recommended for this release. " + " ".join(reasons) +
                   " The research below explains what the release could mean for gold.")
        expected = ("No direction is predicted. " + (
            f"Watch {key['label']} against the forecast of {_fmt(key['forecast'], key['unit'])}."
            if key["forecast"] is not None else "No consensus forecast is available."))
    else:
        headline = f"{decision} GOLD: {int(round(confidence * 100))}% measured hit rate"
        summary = f"The model leans {'up' if lean_up else 'down'} and this event type passed validation."
        expected = scenarios[0]["condition"] if lean_up else scenarios[1]["condition"]

    report = {
        "event": {"type": ev.type.value, "title": ev.type.title, "release_utc": ev.release_utc.isoformat(),
                  "analysis_utc": now.isoformat(), "reference_month": ev.reference_month,
                  "press_conference": ev.press_conference},
        "decision": decision,
        "confidence": confidence,
        "confidence_status": status,
        "bias": bias,
        "headline": headline,
        "summary": summary,
        "expected_scenario": expected,
        "no_trade_reasons": reasons,
        "components": comps,
        "sections": [
            {"id": "expectations", "title": "What the market expects", "lines": lines_a},
            {"id": "economics", "title": "What it means for the economy and the Fed", "lines": lines_b},
            {"id": "gold", "title": "Gold market right now", "lines": lines_c},
            {"id": "supporting", "title": ("Evidence supporting the signal" if decision != "NO_TRADE"
                                           else "Factors pointing UP for gold"),
             "lines": (supporting if decision != "NO_TRADE" else bullish) or ["None."]},
            {"id": "contradicting", "title": ("Evidence against the signal" if decision != "NO_TRADE"
                                              else "Factors pointing DOWN for gold"),
             "lines": (contradicting if decision != "NO_TRADE" else bearish) or ["None."]},
            {"id": "risks", "title": "What could make this wrong", "lines": challenge},
        ],
        "scenarios": scenarios,
        "research_lean": {
            "p_up": p_up,
            "note": "Shown for research and tracked against the outcome. It is not a signal: this model has not "
                    "shown skill on past releases.",
        },
        "validation": asdict(gate),
        "sources": [asdict(s) for s in inp.sources],
        "problems": inp.problems,
        "gold_at_analysis": gold_now,
        "disclaimer": "This is a research estimate, not a guarantee or an instruction to trade.",
    }
    return Analysis(decision, confidence, status, p_up, headline, report)


def _pct_plain(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


# ------------------------------------------------------------------ model training for live use

def train_live_model(history_events: list[Event], panel: MarketPanel, series: dict) -> object:
    """Fit on all released events. Used for the shadow lean and, if ever validated, the signal."""
    from gna.engine.features import build_dataset

    df = build_dataset(history_events, panel, series).dropna(subset=["up"])
    return make_model().fit(df[FEATURES + ["event"]], df["up"].astype(int))
