"""Rebuild gna/data/fomc_dates.txt from federalreserve.gov.  Run: python -m gna.research.fetch_fomc"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import httpx

OUT = Path(__file__).resolve().parents[1] / "data" / "fomc_dates.txt"
BASE = "https://www.federalreserve.gov/monetarypolicy/"
MN = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
      "november", "december"]
SKIP = re.compile(r"unscheduled|cancel|call|notation", re.I)


def _mon(s: str) -> int:
    s = s.strip().lower()
    return next(i + 1 for i, m in enumerate(MN) if m.startswith(s[:3]))


def main() -> None:
    get = lambda url: httpx.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"}).text  # noqa: E731
    out: dict[dt.date, bool] = {}
    for y in range(2010, 2021):  # older years live on per-year history pages
        h = get(f"{BASE}fomchistorical{y}.htm")
        pcs = set(re.findall(r"fomcpresconf(\d{8})", h))
        for t in re.findall(r"<h5[^>]*>([^<]*)</h5>", h):
            if "Meeting" not in t or SKIP.search(t):
                continue
            mo, da = re.match(r"([A-Za-z/]+)\s+([\d\-]+)", t).groups()
            d = dt.date(y, _mon(mo.split("/")[-1]), int(re.findall(r"\d+", da)[-1]))
            out[d] = d.strftime("%Y%m%d") in pcs or y >= 2019
    h = get(f"{BASE}fomccalendars.htm")
    for blk in re.split(r"<h4><a[^>]*>", h)[1:]:
        y = int(blk[:4])
        for mo, da in re.findall(r'fomc-meeting__month[^>]*><strong>([^<]+)</strong></div>\s*'
                                 r'<div class="fomc-meeting__date[^>]*>([^<]+)</div>', blk):
            if SKIP.search(da) or not re.search(r"\d", da):
                continue
            d = dt.date(y, _mon(mo.split("/")[-1]), int(re.findall(r"\d+", da)[-1]))
            out[d] = True  # every meeting has had a press conference since 2019
    lines = [
        "# FOMC scheduled meetings, decision (last) day. Unscheduled, cancelled, calls and notation votes excluded.",
        "# Statement 14:00 America/New_York (14:15 before 2013; 12:30 on 2011-2012 press-conference days).",
        "# Press conference: from the meeting page link before 2019; every meeting from 2019.",
        f"# Source: federalreserve.gov fomccalendars.htm and fomchistoricalYYYY.htm, fetched {dt.date.today()}.",
        "# Format: FOMC|decision date|press conference 1/0",
        *[f"FOMC|{d}|{int(v)}" for d, v in sorted(out.items())],
    ]
    OUT.write_text("\n".join(lines) + "\n")
    print(f"wrote {len(out)} meetings to {OUT}")


if __name__ == "__main__":
    main()
