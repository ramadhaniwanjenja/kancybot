"""Free 15-minute candles from Yahoo Finance's chart endpoint (no key).

Gold, silver, Nasdaq and oil are the front-month FUTURES (COMEX/CME/NYMEX) and arrive
~10 minutes late; Bitcoin (BTC-USD) is live. Futures prices differ from a broker's spot
CFD by a few dollars, so the app shows SL/TP as distances as well as prices.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from gna.icc.candles import Candle

# A generic client name: no personal details go to outside services.
UA = {"User-Agent": "Mozilla/5.0 (compatible; gold-news-ai/1.0)"}
URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=15m&range={rng}"
BAR = dt.timedelta(minutes=15)


@dataclass(frozen=True)
class Market:
    code: str        # our code, used by the app
    name: str
    yahoo: str
    delayed_min: int
    spread: float    # typical broker spread in price, charged in the study
    note: str


MARKETS: tuple[Market, ...] = (
    Market("GOLD", "Gold", "GC=F", 10, 0.24, "COMEX gold futures; your broker's XAUUSD is usually a few $ lower"),
    Market("SILVER", "Silver", "SI=F", 10, 0.03, "COMEX silver futures; spot differs a little"),
    Market("NAS100", "Nasdaq 100", "NQ=F", 10, 2.2, "Nasdaq futures; US100/USTEC CFDs differ by tens of points"),
    Market("OIL", "Oil (WTI)", "CL=F", 10, 0.02, "WTI futures; USOIL CFDs differ a little"),
    Market("BTC", "Bitcoin", "BTC-USD", 0, 6.4, "Bitcoin spot (live)"),
)
BY_CODE = {m.code: m for m in MARKETS}


class FeedError(RuntimeError):
    pass


def _parse(payload: dict) -> list[Candle]:
    res = (payload.get("chart") or {}).get("result") or []
    if not res:
        raise FeedError(str((payload.get("chart") or {}).get("error") or "empty"))
    r = res[0]
    ts = r.get("timestamp") or []
    q = (r.get("indicators") or {}).get("quote", [{}])[0]
    out = []
    for i, t in enumerate(ts):
        o, h, lo, c = (q.get(k, [None] * len(ts))[i] for k in ("open", "high", "low", "close"))
        if None in (o, h, lo, c):
            continue
        ot = dt.datetime.fromtimestamp(t - t % 900, dt.timezone.utc)
        out.append(Candle(ot, ot + BAR, float(o), float(h), float(lo), float(c)))
    return out


def merge(old: list[Candle], new: list[Candle]) -> list[Candle]:
    by = {b.open_time: b for b in old}
    by.update({b.open_time: b for b in new})
    return [by[k] for k in sorted(by)]


def closed(bars: list[Candle], now: dt.datetime, delayed_min: int) -> list[Candle]:
    """Drop the still-forming bar. A delayed feed's bar is complete once now >= close + delay."""
    lag = dt.timedelta(minutes=delayed_min)
    return [b for b in bars if b.available_at + lag <= now]


def fetch(m: Market, cache_dir: Path, now: dt.datetime | None = None, get=httpx.get) -> list[Candle]:
    """60 days of closed 15m bars. Full history once an hour, the last day every call."""
    now = now or dt.datetime.now(dt.timezone.utc)
    f = cache_dir / f"icc15_{m.code}.json"
    bars: list[Candle] = []
    fresh_full = False
    if f.exists():
        raw = json.loads(f.read_text())
        bars = [Candle(dt.datetime.fromisoformat(x[0]), dt.datetime.fromisoformat(x[0]) + BAR, *x[1:5])
                for x in raw["bars"]]
        fresh_full = time.time() - raw.get("full_at", 0) < 3600
    rng = "1d" if fresh_full and bars else "60d"
    try:
        resp = get(URL.format(sym=m.yahoo, rng=rng), headers=UA, timeout=20)
    except httpx.HTTPError as exc:
        raise FeedError(f"{m.yahoo}: {exc!r}") from exc
    if resp.status_code != 200:
        raise FeedError(f"{m.yahoo}: HTTP {resp.status_code}")
    new = _parse(resp.json())
    bars = merge(bars, new)
    cutoff = now - dt.timedelta(days=62)
    bars = [b for b in bars if b.open_time >= cutoff]
    full_at = time.time() if rng == "60d" else json.loads(f.read_text()).get("full_at", 0)  # f exists when rng is 1d
    f.write_text(json.dumps({"full_at": full_at,
                             "bars": [[b.open_time.isoformat(), b.open, b.high, b.low, b.close] for b in bars]}))
    return closed(bars, now, m.delayed_min)
