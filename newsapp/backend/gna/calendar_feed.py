"""Consensus forecasts and time checks from the free weekly calendar feed.

Source: the public JSON export behind ForexFactory's calendar
(nfs.faireconomy.media). It covers only this week and next, which is all the
2-hours-before workflow needs. No key; personal-use terms; fetched at most once
an hour (cached) because the host blocks clients that poll hard.

It is a CHECK, not the master schedule: official dates come from BLS and the
Fed (gna/data). If the feed shows a covered event at a different time, the feed
wins and the change is logged, because it reflects late reschedules.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from gna.events import EventType

FEEDS = [
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
    "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
]
HEADERS = {"User-Agent": "gold-news-ai/1.0"}

# Feed title -> (event, field name in our report)
TITLES = {
    "Non-Farm Employment Change": (EventType.NFP, "payrolls_k"),
    "Unemployment Rate": (EventType.NFP, "unemployment_rate"),
    "Average Hourly Earnings m/m": (EventType.NFP, "ahe_mm"),
    "CPI m/m": (EventType.CPI, "cpi_mm"),
    "Core CPI m/m": (EventType.CPI, "core_cpi_mm"),
    "CPI y/y": (EventType.CPI, "cpi_yy"),
    "PPI m/m": (EventType.PPI, "ppi_mm"),
    "Core PPI m/m": (EventType.PPI, "core_ppi_mm"),
    "Federal Funds Rate": (EventType.FOMC, "fed_funds_upper"),
    "FOMC Statement": (EventType.FOMC, "statement"),
    "FOMC Press Conference": (EventType.FOMC, "press_conference"),
}


@dataclass
class FeedEvent:
    type: EventType
    release_utc: dt.datetime
    forecast: dict = field(default_factory=dict)
    previous: dict = field(default_factory=dict)


class FeedError(RuntimeError):
    pass


def parse_number(text: str | None) -> float | None:
    """'0.3%' -> 0.3, '175K' -> 175.0, '3.75%' -> 3.75, '' -> None."""
    if not text:
        return None
    t = text.strip().replace("%", "").replace(",", "")
    mult = 1.0
    if t[-1:] in "KMB" and t[-1:]:
        mult = {"K": 1.0, "M": 1000.0, "B": 1e6}[t[-1]]
        t = t[:-1]
    try:
        return float(t) * mult
    except ValueError:
        return None


def parse_feed(items: list[dict]) -> list[FeedEvent]:
    """Group the feed's rows into one entry per covered event and day."""
    rows: dict[tuple, list[tuple[str, dt.datetime, dict]]] = {}
    for it in items:
        if it.get("country") != "USD" or it.get("title") not in TITLES:
            continue
        etype, name = TITLES[it["title"]]
        try:
            when = dt.datetime.fromisoformat(it["date"]).astimezone(dt.timezone.utc)
        except (KeyError, ValueError, TypeError):
            continue
        rows.setdefault((etype, when.date()), []).append((name, when, it))
    out = []
    for (etype, _), group in rows.items():
        # The release time is the earliest data row; an FOMC press conference
        # (30 min after the statement) never sets it unless it is all there is.
        main = [w for n, w, _ in group if n != "press_conference"] or [w for _, w, _ in group]
        ev = FeedEvent(etype, min(main))
        for name, when, it in group:
            if name == "press_conference":
                ev.forecast["press_conference_utc"] = when.isoformat()
                continue
            f, p = parse_number(it.get("forecast")), parse_number(it.get("previous"))
            if f is not None:
                ev.forecast[name] = f
            if p is not None:
                ev.previous[name] = p
        out.append(ev)
    return sorted(out, key=lambda e: e.release_utc)


def fetch(cache_dir: Path | None = None, max_age_s: int = 3600) -> tuple[list[FeedEvent], dt.datetime]:
    items: list[dict] = []
    retrieved = dt.datetime.now(dt.timezone.utc)
    for url in FEEDS:
        cache = cache_dir / ("ff_" + url.rsplit("_", 1)[-1]) if cache_dir else None
        if cache and cache.exists() and time.time() - cache.stat().st_mtime < max_age_s:
            items += json.loads(cache.read_text())
            retrieved = min(retrieved, dt.datetime.fromtimestamp(cache.stat().st_mtime, dt.timezone.utc))
            continue
        try:
            r = httpx.get(url, headers=HEADERS, timeout=30)
            r.raise_for_status()
            data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            if url == FEEDS[0]:
                raise FeedError(f"calendar feed failed: {exc}") from exc
            continue  # next-week file is often absent early in the week
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(data))
        items += data
    return parse_feed(items), retrieved
