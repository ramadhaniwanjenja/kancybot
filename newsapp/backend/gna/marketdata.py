"""Free market data from Yahoo Finance's public chart endpoint.

Why Yahoo: FRED and bls.gov's website refuse requests from the build machine,
and every paid feed is ruled out (free tools only). Yahoo's chart endpoint needs
no key and serves daily bars back to 2000 and hourly bars for ~730 days.

Licence: Yahoo data is for personal use. Fine for a private app with
admin-approved users; it must not be resold. See newsapp/docs/02-DATA-SOURCES.md.

Symbols
    GC=F      COMEX gold front-month future: the free proxy for XAUUSD.
              Futures trade at a small, slow-moving premium to spot, which
              does not change the direction of a move.
    DX-Y.NYB  US Dollar Index (DXY)
    ^TNX      10-year Treasury yield (x10 in old data, % now: we only use changes)
    ^IRX      13-week T-bill yield: the closest free short-rate series
    ^VIX      equity volatility, a market-stress gauge
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import httpx
import pandas as pd

YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
# A generic client name: no personal details go to outside services.
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; gold-news-ai/1.0)"}

SYMBOLS = {
    "gold": "GC=F",
    "dxy": "DX-Y.NYB",
    "us10y": "^TNX",
    "us3m": "^IRX",
    "vix": "^VIX",
}

# Confirming markets (all free on the same endpoint, daily since 2009).
EXTRA_SYMBOLS = {
    "silver": "SI=F",      # COMEX silver
    "miners": "GDX",       # gold miners ETF
    "tip": "TIP",          # inflation-protected Treasuries ETF
    "ief": "IEF",          # 7-10y Treasuries ETF (TIP/IEF = breakeven proxy)
    "oil": "CL=F",         # WTI crude
    "spx": "^GSPC",        # S&P 500
    "eurusd": "EURUSD=X",
    "usdjpy": "JPY=X",
    "fedfut": "ZQ=F",      # 30-day Fed funds futures (100 - implied rate)
    "us2y_fut": "ZT=F",    # 2-year Treasury note futures
    "gld": "GLD",          # SPDR gold ETF (volume = flows/attention)
}


class MarketDataError(RuntimeError):
    """Raised when a source fails. Callers must turn this into NO TRADE."""


@dataclass(frozen=True)
class Bars:
    symbol: str
    interval: str
    frame: pd.DataFrame  # index: UTC timestamps; columns: open high low close volume
    retrieved_at: dt.datetime

    @property
    def last_bar_time(self) -> dt.datetime | None:
        return None if self.frame.empty else self.frame.index[-1].to_pydatetime()


def fetch_bars(
    symbol: str,
    start: dt.datetime,
    end: dt.datetime,
    interval: str = "1d",
    client: httpx.Client | None = None,
) -> Bars:
    """Download OHLC bars. Raises MarketDataError, never returns invented rows."""
    params = {
        "period1": int(start.replace(tzinfo=dt.timezone.utc).timestamp()) if start.tzinfo is None else int(start.timestamp()),
        "period2": int(end.replace(tzinfo=dt.timezone.utc).timestamp()) if end.tzinfo is None else int(end.timestamp()),
        "interval": interval,
        "includePrePost": "false",
    }
    own = client is None
    client = client or httpx.Client(timeout=30, headers=HEADERS)
    try:
        r = client.get(YAHOO_URL.format(symbol=symbol), params=params)
        r.raise_for_status()
        payload = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise MarketDataError(f"{symbol}: download failed: {exc}") from exc
    finally:
        if own:
            client.close()
    return parse_chart(symbol, interval, payload)


def parse_chart(symbol: str, interval: str, payload: dict) -> Bars:
    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise MarketDataError(f"{symbol}: {chart['error']}")
    results = chart.get("result") or []
    if not results:
        raise MarketDataError(f"{symbol}: empty response")
    res = results[0]
    ts = res.get("timestamp") or []
    quote = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    frame = pd.DataFrame(
        {k: quote.get(k, [None] * len(ts)) for k in ("open", "high", "low", "close", "volume")},
        index=pd.to_datetime(ts, unit="s", utc=True),
    )
    # Yahoo pads holidays and halts with nulls: drop them, never forward-fill.
    frame = frame.dropna(subset=["close"]).astype(float)
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    if frame.empty:
        raise MarketDataError(f"{symbol}: no bars in range")
    return Bars(symbol, interval, frame, dt.datetime.now(dt.timezone.utc))


def load_panel(start: dt.datetime, end: dt.datetime, client: httpx.Client | None = None):
    """Every daily series the engine uses, as a MarketPanel. Core series must load;
    a failed confirming market is left out (its features become 'not available')."""
    from gna.engine.features import MarketPanel, daily_by_ny_date

    own = client is None
    client = client or httpx.Client(timeout=30, headers=HEADERS)
    try:
        core = {k: fetch_bars(sym, start, end, "1d", client) for k, sym in SYMBOLS.items()}
        extra, failed = {}, []
        for k, sym in EXTRA_SYMBOLS.items():
            try:
                b = fetch_bars(sym, start, end, "1d", client)
            except MarketDataError:
                failed.append(sym)
                continue
            if k == "gld":
                extra["gld_volume"] = daily_by_ny_date(b.frame, "volume")
            else:
                extra[k] = daily_by_ny_date(b.frame)
    finally:
        if own:
            client.close()
    g = core["gold"].frame.copy()
    g.index = [ts.tz_convert("America/New_York").date() for ts in g.index]
    g = g[~g.index.duplicated(keep="last")].sort_index()
    panel = MarketPanel(*(daily_by_ny_date(core[k].frame) for k in ("gold", "dxy", "us10y", "us3m", "vix")),
                        extra=extra, gold_ohlc=g)
    return panel, failed
