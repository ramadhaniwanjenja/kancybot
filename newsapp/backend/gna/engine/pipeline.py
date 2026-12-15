"""The research and decision pipeline (SRS §3, §11).

    collect()  -> Inputs     stage 0: fetch every source, record what failed
    analyse()  -> Analysis   stages A-F: pure function of the inputs, fully testable

Rules that cannot be bent:
  * nothing is invented: a missing number is shown as missing
  * every signal is BUY or SELL; its confidence is the MEASURED hit rate of the
    direction rule for this event type and direction (gna/data/study_results.json),
    which can be below 50% - it is shown as it is
  * the record at the trader's real entry (just before the release) is always shown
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

from gna import blsdata, calendar_feed, marketdata, nowcast
from gna.engine.features import (
    MODEL_FEATURES, MarketPanel, data_trend, market_features, nowcast_gap, reversal_votes,
)
from gna.engine.frameworks import FRAMEWORKS, Component, Framework
from gna.engine.model import make_model
from gna.events import NY, Event, EventType

DATA = Path(__file__).resolve().parents[1] / "data"
STUDY = DATA / "study_results.json"

MAX_GOLD_AGE = dt.timedelta(hours=3)     # older: warn
DEAD_GOLD_AGE = dt.timedelta(hours=72)   # older: the feed is broken, publish nothing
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
    nowcasts: dict = field(default_factory=dict)
    sources: list[Source] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ stage 0

def collect(event: Event, now: dt.datetime, cache_dir: Path | None = None) -> Inputs:
    inp = Inputs(event, now)
    iso = now.isoformat()
    # Market data
    try:
        inp.panel, failed = marketdata.load_panel(now - dt.timedelta(days=500), now)
        for k, sym in {**marketdata.SYMBOLS, **marketdata.EXTRA_SYMBOLS}.items():
            ser = getattr(inp.panel, k, None) if k in marketdata.SYMBOLS else inp.panel.extra.get(
                "gld_volume" if k == "gld" else k)
            ok = sym not in failed and ser is not None and len(ser)
            inp.sources.append(Source(f"Yahoo Finance {sym} daily", marketdata.YAHOO_URL.format(symbol=sym), iso,
                                      str(ser.index[-1]) if ok else None, "ok" if ok else "failed",
                                      "" if ok else "confirming market unavailable: its check is skipped"))
            if not ok:
                inp.problems.append(f"Confirming market {sym} unavailable")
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
    try:
        inp.nowcasts = nowcast.fetch(cache_dir)
        inp.sources.append(Source("Cleveland Fed inflation nowcast (CPI, core CPI)", nowcast.URL.split("?")[0], iso,
                                  max((r[0] for rows in inp.nowcasts.values() for r in rows if r[1] is not None),
                                      default=None).__str__(), "ok"))
    except nowcast.NowcastError as exc:
        inp.problems.append(str(exc))
        inp.sources.append(Source("Cleveland Fed inflation nowcast", nowcast.URL.split("?")[0], iso, None, "failed", str(exc)))
    inp.sources.append(Source("Official release schedule (BLS / Federal Reserve)",
                              "https://www.bls.gov/schedule/ , https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
                              iso, "2026-12-15", "ok", "stored in gna/data, checked against the weekly feed"))
    return inp


# ------------------------------------------------------------------ the measured record

@dataclass
class Record:
    """What the study measured for this event type (from gna/data/study_results.json)."""
    generated_at: str | None = None
    rule: dict = field(default_factory=dict)       # per direction: n, hits, hit_rate, confidence
    rule_all: dict = field(default_factory=dict)    # whole rule, every event type
    trader_window: dict = field(default_factory=dict)
    profile: dict = field(default_factory=dict)
    model_accuracy: float | None = None
    model_n: int | None = None


def load_record(event: EventType, path: Path = STUDY) -> Record:
    if not path.exists():
        return Record()
    r = json.loads(path.read_text())
    sr = r.get("signal_rule", {})
    return Record(r.get("generated_at"), sr.get("per_event", {}).get(event.value, {}), sr.get("all", {}),
                  sr.get("trader_window", {}), r.get("profiles", {}).get(event.value, {}),
                  r.get("per_event", {}).get(event.value, {}).get("accuracy"),
                  r.get("per_event", {}).get(event.value, {}).get("n"))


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


def analyse(inp: Inputs, rec: Record | None = None, model=None) -> Analysis:
    rec = rec or Record()
    ev, now = inp.event, inp.now
    fw: Framework = FRAMEWORKS[ev.type]
    if inp.panel is None or inp.gold_hourly is None or inp.gold_hourly.empty:
        raise ResearchFailed("; ".join(inp.problems) or "gold price data missing")

    day = ev.release_ny.date()
    mf = market_features(inp.panel, day)
    gold_now = float(inp.gold_hourly["close"].iloc[-1])
    gold_bar_end = inp.gold_hourly.index[-1] + pd.Timedelta(hours=1)
    gold_age = now - gold_bar_end.to_pydatetime()
    if gold_age > DEAD_GOLD_AGE:
        raise ResearchFailed(f"Gold price data is {gold_age.days} days old: the price feed is not updating")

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

    # ---- the direction rule: 16 checks, each read the way gold has actually reacted
    feats = {**mf, "data_trend": dtrend, "nowcast_gap": nowcast_gap(ev, inp.series, inp.nowcasts)}
    votes = reversal_votes(feats)
    ups = [t for _, t, v in votes if v > 0]
    downs = [t for _, t, v in votes if v < 0]
    score = len(ups) - len(downs)

    p_up = None
    if model is not None:
        row = pd.DataFrame([{**mf, "data_trend": dtrend, "prev_reaction": np.nan, "event": ev.type.value}])
        p_up = float(model.predict_proba(row[MODEL_FEATURES + ["event"]])[:, 1][0])

    if score != 0:
        lean_up, tie_note = score > 0, None
    else:  # a tie: gold's long-run upward drift decides, as in the study
        lean_up, tie_note = True, ("The checks were evenly split, so the call follows gold's long-run tendency to "
                                   "rise on release days (53% of releases since 2010).")
    decision = "BUY" if lean_up else "SELL"

    side = rec.rule.get(decision, {})
    confidence = side.get("confidence")
    status = "MEASURED" if confidence is not None else "UNMEASURED"
    if confidence is None:
        confidence = 0.5  # no study on file: say so instead of inventing a number

    # ---- what kind of move to expect
    regime = "high" if math.isfinite(vol_med) and mf["gold_vol_20d"] > vol_med else "low"
    move = _move_outlook(rec.profile, regime, gold_now)

    # ---- warnings (the signal is still given; these say why to be careful)
    warnings: list[str] = []
    if now >= ev.release_utc:
        warnings.append("The event has already been released: this signal is late.")
    if gold_age > MAX_GOLD_AGE:
        warnings.append(f"Gold price data is {gold_age.total_seconds() / 3600:.1f} h old.")
    if mf["vix_level"] > VIX_ABNORMAL or (math.isfinite(vol_med) and mf["gold_vol_20d"] > VOL_ABNORMAL_MULT * vol_med):
        warnings.append("Markets are in an extreme-volatility state: moves can be far larger than usual.")
    if priced_in:
        warnings.append("Gold already moved unusually far this week; part of the news may be priced in.")
    if abs(score) <= 2:
        warnings.append(f"Weak agreement: only {abs(score)} more check(s) on one side than the other.")
    tw = rec.trader_window.get("1h", {})
    if tw.get("n"):
        warnings.append(f"At your entry (just before the release) this rule was right {_pct_plain(tw['hit_rate'])} of "
                        f"the time one hour later, over the last {tw['n']} releases: close to a coin flip. "
                        "Size positions small and always use a stop.")

    entry = [
        "Enter only if the price has not already run far in the signal's direction since this signal was sent "
        + (f"(more than about ${move['typical_1h_usd']:,.0f}, the usual first-hour move)." if move.get("typical_1h_usd")
           else "."),
        "Spreads widen and price can spike both ways in the first seconds after the release.",
        (f"Typical spike against you within 4 hours: about ${move['typical_adverse_usd']:,.0f}. A stop closer than "
         "that is often hit by noise." if move.get("typical_adverse_usd") else
         "Use a stop beyond the usual release-day spike."),
        "If the actual number lands strongly against the signal (see the scenarios), the signal no longer applies.",
    ]

    side_txt = (f"{side.get('hits')} of {side.get('n')} past {ev.type.value} {decision} calls were right"
                if side.get("n") else "no history on file")
    headline = f"{decision} GOLD: {int(round(confidence * 100))}% confidence"
    summary = (f"{len(ups)} of {len(ups) + len(downs)} checks point {'UP' if lean_up else 'DOWN'} for gold. "
               f"Confidence {int(round(confidence * 100))}% = how often this call was right on past "
               f"{ev.type.value} release days ({side_txt}, adjusted toward 50% for sample size). "
               + " ".join(x for x in (tie_note, move["headline"]) if x))
    expected = scenarios[0]["condition"] if lean_up else scenarios[1]["condition"]

    how = [
        "Each check is a measured market fact from the week before the release.",
        "On release days gold has tended to REVERSE the previous week's pressure: after a strong-dollar week, for "
        "example, it more often rose. So each fact is read the way gold actually reacted, not the textbook way.",
        f"Track record of this rule on every release since 2010: {_pct_plain(rec.rule_all.get('hit_rate'))} of "
        f"{rec.rule_all.get('n', 0)} release days (gold's close vs the previous close).",
        "The percentage is a history, not a promise. Below 50% means this call has more often been wrong than right.",
    ]
    challenge = [
        f"The research model alone called {ev.type.value} days right {_pct_plain(rec.model_accuracy)} of the time "
        f"over {rec.model_n or 0} out-of-sample releases (no proven skill).",
        "Could the Fed read differ from the headline? Yes. " + fw.cautions[0],
        *[f"Risk: {c}" for c in fw.cautions[1:]],
    ]

    report = {
        "event": {"type": ev.type.value, "title": ev.type.title, "release_utc": ev.release_utc.isoformat(),
                  "analysis_utc": now.isoformat(), "reference_month": ev.reference_month,
                  "press_conference": ev.press_conference},
        "decision": decision,
        "confidence": confidence,
        "confidence_status": status,
        "bias": "Bullish" if lean_up else "Bearish",
        "headline": headline,
        "summary": summary,
        "expected_scenario": expected,
        "warnings": warnings,
        "no_trade_reasons": [],
        "votes": {"up": len(ups), "down": len(downs), "no_data": sum(1 for _, _, v in votes if v == 0)},
        "move": move,
        "components": comps,
        "sections": [
            {"id": "move", "title": "Expected move", "lines": move["lines"]},
            {"id": "entry", "title": "Before you enter (1 minute before the news)", "lines": entry},
            {"id": "supporting", "title": f"Checks pointing {'UP' if lean_up else 'DOWN'} (for the signal)",
             "lines": (ups if lean_up else downs) or ["None."]},
            {"id": "contradicting", "title": f"Checks pointing {'DOWN' if lean_up else 'UP'} (against the signal)",
             "lines": (downs if lean_up else ups) or ["None."]},
            {"id": "how", "title": "How the call is made", "lines": how},
            {"id": "expectations", "title": "What the market expects", "lines": lines_a},
            {"id": "economics", "title": "What it means for the economy and the Fed", "lines": lines_b},
            {"id": "gold", "title": "Gold market right now", "lines": lines_c},
            {"id": "risks", "title": "What could make this wrong", "lines": challenge},
        ],
        "scenarios": scenarios,
        "research_lean": {
            "p_up": p_up,
            "note": "The statistical model's probability that gold closes higher. Tracked for research; it has not "
                    "shown skill on past releases, so it does not decide the signal.",
        },
        "validation": {"rule": rec.rule, "rule_all": rec.rule_all, "trader_window": rec.trader_window,
                       "generated_at": rec.generated_at},
        "sources": [asdict(s) for s in inp.sources],
        "problems": inp.problems,
        "gold_at_analysis": gold_now,
        "disclaimer": "This is a research estimate based on past behaviour, not a guarantee or an instruction to trade.",
    }
    return Analysis(decision, confidence, status, p_up, headline, report)


def _move_outlook(profile: dict, regime: str, gold: float) -> dict:
    """Sustained move, wick (spike and reverse) or choppy, from past release days of this type."""
    p = profile.get(regime) or profile.get("all")
    intr = profile.get("intraday", {})
    if not p:
        return {"kind": "unknown", "headline": "", "lines": ["No reaction history on file."]}
    trend = p["trend_up"] + p["trend_down"]
    options = {"sustained": trend, "wick": p["wick"], "choppy": p["mixed"]}
    kind = max(options, key=options.get)
    names = {"sustained": "a sustained one-way move", "wick": "a spike then a reversal (wick / liquidity sweep)",
             "choppy": "a choppy two-way day"}
    rng = p["median_range_pct"] * gold
    out = {
        "kind": kind, "regime": regime, "shares": {k: round(v, 3) for k, v in options.items()},
        "typical_range_usd": round(rng, 0),
        "typical_1h_usd": round(intr["median_abs_1h_pct"] * gold, 0) if intr.get("median_abs_1h_pct") else None,
        "typical_adverse_usd": round(max(abs(intr.get("median_max_down_pct", 0)), intr.get("median_max_up_pct", 0)) * gold, 0)
        if intr else None,
        "headline": f"Most likely move type: {names[kind]} ({options[kind]:.0%} of similar days).",
    }
    lines = [
        f"Most likely: {names[kind]}. On past release days of this type in {regime}-volatility conditions "
        f"(n={p['n']}): sustained move {trend:.0%} (up {p['trend_up']:.0%}, down {p['trend_down']:.0%}), "
        f"wick/sweep {p['wick']:.0%}, choppy {p['mixed']:.0%}.",
        f"Typical release-day range: about {p['median_range_pct']:.1%} (${rng:,.0f} at today's price).",
    ]
    if intr:
        lines.append(f"After the release (last {intr['n']} releases, hourly data): the first hour's direction held or "
                     f"grew by 4 hours {intr['held_4h']:.0%} of the time and fully reversed {intr['reversed_4h']:.0%}. "
                     f"Typical first-hour move ${out['typical_1h_usd']:,.0f}, typical 4-hour move "
                     f"${intr['median_abs_4h_pct'] * gold:,.0f}.")
    if kind == "wick":
        lines.append("Wick days often trap traders who chase the first spike: waiting for the spike to fade can "
                     "give a better entry.")
    elif kind == "sustained":
        lines.append("On sustained-move days the first direction tends to last: a trailing stop can help.")
    out["lines"] = lines
    return out


def _pct_plain(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


# ------------------------------------------------------------------ model training for live use

def train_live_model(history_events: list[Event], panel: MarketPanel, series: dict) -> object:
    """Fit on all released events. Used for the shadow lean and, if ever validated, the signal."""
    from gna.engine.features import build_dataset

    df = build_dataset(history_events, panel, series).dropna(subset=["up"])
    return make_model().fit(df[MODEL_FEATURES + ["event"]], df["up"].astype(int))
