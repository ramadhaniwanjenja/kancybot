"""Cleveland Fed inflation nowcasts (free, daily, since mid-2013).

The Federal Reserve Bank of Cleveland publishes a daily model estimate of this
month's CPI and core CPI (month-on-month %). Before a CPI release it is one of the
best free guides to whether the print will run hot or cool.

Source: https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting
(the page's own chart data file). One file holds every month's chart; each chart
is the nowcast path for one target month, ending when that month's CPI is released.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

import httpx

URL = "https://www.clevelandfed.org/-/media/files/webcharts/inflationnowcasting/nowcast_month.json?sc_lang=en"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; gold-news-ai/1.0)"}


class NowcastError(RuntimeError):
    pass


def parse(charts: list[dict]) -> dict[str, list[tuple[dt.date, float | None, float | None]]]:
    """{target month 'YYYY-MM': [(date, cpi_mm, core_cpi_mm), ...]} in date order."""
    out = {}
    for ch in charts:
        target = ch["chart"].get("subcaption", "")
        try:
            ty, tm = map(int, target.split("-"))
        except ValueError:
            continue
        labels = [c.get("label", "") for c in ch["categories"][0]["category"]]
        series = {d["seriesname"]: d["data"] for d in ch["dataset"]}
        cpi = series.get("CPI Inflation", [])
        core = series.get("Core CPI Inflation", [])
        rows = []
        # Vertical-line labels ("CPI Nov") are markers, not dates, and carry no data point.
        data_i = 0
        for lab in labels:
            if "/" not in lab or not lab.replace("/", "").isdigit():
                continue
            mm, dd = map(int, lab.split("/"))
            year = ty if mm >= tm else ty + 1  # the path runs into the following month(s)
            if mm < tm and tm - mm > 6:
                year = ty + 1
            elif mm > tm and mm - tm > 6:
                year = ty - 1
            try:
                day = dt.date(year, mm, dd)
            except ValueError:
                data_i += 1
                continue

            def val(seq):
                try:
                    v = seq[data_i]["value"]
                    return float(v) if v not in ("", None) else None
                except (IndexError, KeyError, ValueError):
                    return None
            rows.append((day, val(cpi), val(core)))
            data_i += 1
        out[f"{ty:04d}-{tm:02d}"] = rows
    return out


def fetch(cache_dir: Path | None = None, max_age_s: int = 6 * 3600) -> dict:
    cache = cache_dir / "nowcast_month.json" if cache_dir else None
    if cache and cache.exists() and time.time() - cache.stat().st_mtime < max_age_s:
        return parse(json.loads(cache.read_text()))
    try:
        r = httpx.get(URL, headers=HEADERS, timeout=60)
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        if cache and cache.exists():  # stale beats nothing; the report says how old
            return parse(json.loads(cache.read_text()))
        raise NowcastError(f"Cleveland Fed nowcast unavailable: {exc}") from exc
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data))
    return parse(data)


def latest_before(nowcasts: dict, target_month: str, before: dt.date) -> tuple[float | None, float | None, dt.date | None]:
    """Last nowcast for `target_month` dated strictly before `before`."""
    rows = [r for r in nowcasts.get(target_month, []) if r[0] < before and (r[1] is not None or r[2] is not None)]
    if not rows:
        return None, None, None
    d, cpi, core = rows[-1]
    return cpi, core, d
