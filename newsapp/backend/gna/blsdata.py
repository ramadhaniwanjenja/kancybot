"""US economic series from the BLS public data API (v1: free, no key).

v1 limits: 25 queries a day, 10 years per query, 25 series per query. A
registered (still free) v2 key raises that to 500 queries/day; set BLS_API_KEY to
use it. Responses are cached on disk, so a normal day uses one or two queries.

Values are TODAY's vintage: history includes later revisions. The research study
records that as a known look-ahead (docs/03-METHODOLOGY.md §4) rather than hiding it.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path

import httpx
import pandas as pd

V1 = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
V2 = "https://api.bls.gov/publicAPI/v2/timeseries/data/"

# Seasonally adjusted series behind each event's headline and detail.
SERIES = {
    "cpi": "CUSR0000SA0",          # CPI-U all items
    "core_cpi": "CUSR0000SA0L1E",  # less food and energy
    "ppi": "WPSFD4",               # PPI final demand
    "core_ppi": "WPSFD4131",       # final demand less foods and energy
    "payrolls": "CES0000000001",   # total nonfarm, thousands
    "unemployment": "LNS14000000", # unemployment rate, %
    "ahe": "CES0500000003",        # average hourly earnings, private
    "participation": "LNS11300000",# labour force participation, %
}


class BLSError(RuntimeError):
    pass


def fetch(series_ids: list[str], start_year: int, end_year: int, cache_dir: Path | None = None) -> dict[str, pd.Series]:
    """Monthly series keyed by series id, indexed by month-start Timestamp."""
    out: dict[str, pd.Series] = {}
    key = os.environ.get("BLS_API_KEY")
    step = 20 if key else 10
    for y0 in range(start_year, end_year + 1, step):
        y1 = min(end_year, y0 + step - 1)
        payload = _cached_query(series_ids, y0, y1, key, cache_dir)
        for s in payload["Results"]["series"]:
            rows = {}
            for d in s["data"]:
                if not d["period"].startswith("M") or d["period"] == "M13":
                    continue
                try:
                    rows[pd.Timestamp(int(d["year"]), int(d["period"][1:]), 1)] = float(d["value"])
                except ValueError:  # "-" marks a month that was not published
                    continue
            prev = out.get(s["seriesID"], pd.Series(dtype=float))
            out[s["seriesID"]] = pd.concat([prev, pd.Series(rows, dtype=float)]).sort_index()
    return {k: v[~v.index.duplicated(keep="last")] for k, v in out.items()}


def _cached_query(ids, y0, y1, key, cache_dir):
    cache = None
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        today = dt.date.today().isoformat()
        digest = hashlib.sha1(",".join(ids).encode()).hexdigest()[:10]
        cache = cache_dir / f"bls_{digest}_{y0}_{y1}_{today}.json"
        if cache.exists():
            return json.loads(cache.read_text())
    body = {"seriesid": ids, "startyear": str(y0), "endyear": str(y1)}
    if key:
        body["registrationkey"] = key
    try:
        r = httpx.post(V2 if key else V1, json=body, timeout=60)
        r.raise_for_status()
        payload = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise BLSError(f"BLS request failed: {exc}") from exc
    if payload.get("status") != "REQUEST_SUCCEEDED":
        raise BLSError(f"BLS refused: {payload.get('message')}")
    if cache is not None:
        cache.write_text(json.dumps(payload))
    return payload
