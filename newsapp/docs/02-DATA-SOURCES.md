# Data sources (all free)

Checked from the build machine on 2026-12-15. **21 sources per signal**, all free.

How many requests the engine makes per signal: about 13 to Yahoo (one per market plus hourly gold),
0 to 1 to BLS (cached daily), 0 to 1 to the calendar feed (cached hourly), and 0 to 1 to the Cleveland Fed
(cached 6 h). With about 45 releases a year, that is well inside every free limit. These requests go **out**
from the PC, so they do **not** count against the ngrok limit (ngrok only counts requests coming **in**).

| Need | Source used | Cost / limits | Licence notes | Status |
|---|---|---|---|---|
| Gold price | Yahoo Finance chart API, `GC=F` (COMEX gold futures). Daily since 2000, hourly for the last ~730 days | Free, no key, unofficial and undocumented | Personal use. Do not resell | ✅ works |
| Dollar index | Yahoo `DX-Y.NYB` | same | same | ✅ |
| Treasury yields | Yahoo `^TNX` (10y), `^IRX` (13-week bill) | same | same | ✅ |
| Market stress | Yahoo `^VIX` | same | same | ✅ |
| Confirming markets (added 2026-12-15) | Yahoo: silver `SI=F`, gold miners `GDX`, `TIP` and `IEF` (breakeven proxy), crude `CL=F`, S&P 500 `^GSPC`, `EURUSD=X`, `JPY=X`, Fed funds futures `ZQ=F`, 2-year note futures `ZT=F`, `GLD` volume. Daily since 2009 | same | same | ✅ all 11. If one fails, its check is skipped and the report says so |
| Inflation nowcast (added 2026-12-15) | Cleveland Fed Inflation Nowcasting: daily model estimate of this month's CPI and core CPI, since 2013. Read from the chart-data file behind clevelandfed.org/indicators-and-data/inflation-nowcasting | Free, no key; fetched at most every 6 h | Public Federal Reserve research; cite the source | ✅ |
| CPI, PPI, payrolls, unemployment, wages, participation | BLS Public Data API | v1: free, no key, **25 queries/day**, 10 years per query. v2: free key, 500/day | US government data, public domain | ✅ (the engine caches daily; a normal day uses 1–3 queries) |
| Consensus forecasts | Weekly calendar JSON feed (`nfs.faireconomy.media`, behind ForexFactory) | Free, no key; **current and next week only** | Unofficial; personal use; fetched at most hourly | ✅ |
| Release schedule (NFP/CPI/PPI) | BLS schedule pages, stored in `gna/data/bls_schedule.txt` | Free | Public domain | ✅ through Dec 2027 |
| Past release dates | BLS archive pages, stored in `gna/data/bls_release_dates.txt` | Free | Public domain | ✅ 2010 → today |
| FOMC dates & press conferences | federalreserve.gov calendars, stored in `gna/data/fomc_dates.txt` | Free | Public domain | ✅ 2010 → 2027 |

## Tried and not usable from here

| Source | Problem |
|---|---|
| FRED / ALFRED (St. Louis Fed) | Connections from this machine are dropped (HTTP/2 reset, then timeouts). With a free FRED key on a server where it works, ALFRED would give *as-first-published* values. That would remove the revision look-ahead noted in the study. |
| bls.gov web pages | "Access Denied" to scripts. The API works. The schedule pages were read once through a web fetch and stored. |
| Stooq | Now behind a JavaScript challenge. |
| CFTC Commitments of Traders (positioning) | The public reporting API returns 403 Forbidden to this machine. It would add weekly speculator positioning in gold. |

## Paid options (not used: the brief is free tools only)

| Provider | What it adds | Rough cost |
|---|---|---|
| Trading Economics API | Historical consensus forecasts → real surprise studies | from ~$100s/month |
| Refinitiv / Bloomberg | Tick data, official consensus, real-time release values | $1,000s/month |
| Polygon / Twelve Data / OANDA | Spot XAUUSD minute bars, many years | ~$30–200/month |
| OpenAI / Anthropic API | LLM-written explanations | a few cents per report |

**The single most valuable upgrade** would be historical consensus forecasts. They allow measuring the
*surprise → gold* relationship directly (see `05-STUDY-REPORT.md` §Limitations).

## Failure handling

Every source failure is caught, written to the report's *Data sources* section and logged under Admin →
Errors. Missing gold prices make the run **FAILED** (nothing published). A missing consensus or BLS series
is reported as "not available", never filled in.

## Keeping the schedule current

* The stored BLS schedule runs to December 2027. Around November each year, BLS publishes the next year's
  schedule. Add it to `gna/data/bls_schedule.txt` (same format), or enter events by hand in Admin → Calendar.
* The weekly feed also corrects times automatically for anything in the current and next week.
* FOMC dates come from `gna/data/fomc_dates.txt`. To refresh it: `python -m gna.research.fetch_fomc`
  (reads federalreserve.gov and rewrites the file).
