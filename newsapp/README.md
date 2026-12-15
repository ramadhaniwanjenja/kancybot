# Gold News AI (app name on the phone: **KancyAI**)

An Android app with a research engine behind it. **6 hours before** every **NFP, CPI, PPI and FOMC**
release, it researches what the news could do to gold (XAUUSD) and publishes **BUY or SELL** with a
**confidence %**, the expected **type of move** (sustained, wick, or choppy) and the evidence for and
against. Only users the admin approves can see signals. It never places trades.

## Read this first: what the % means

The confidence % is **how often the same call was right on past releases of the same type** since 2010.
It is a measured record, not a promise, and it can be **below 50%**. That means the call has more often
been wrong than right.

| Measured since 2010 (733 releases) | Right |
|---|---|
| The direction rule on release day (close vs previous close) | **53.6%** (57.5% since 2018) |
| Best cases: CPI BUY / NFP BUY | 61% / 58% (raw), shown as 59% / 57% after a small-sample adjustment |
| Worst case: PPI SELL | 45% (raw), shown as 46% |
| **At your real entry, just before the news, 1 hour later** (last 82 releases) | **54% (not statistically different from a coin flip)** |

So the signals lean on a real but **small** historical edge. Use small positions and always a stop.
The app shows the typical spike size in dollars to help place it. Full detail:
[docs/05-STUDY-REPORT.md](docs/05-STUDY-REPORT.md).

## What's here

| Folder | What |
|---|---|
| `backend/` | Python FastAPI API, scheduler, research engine, study, tests, migrations |
| `app/` | Flutter Android app (users, plus an **Admin** tab for admins) |
| `admin/` | React admin dashboard in the browser (served by the backend at `/admin`) |
| `deploy/` | Optional cloud server setup (Oracle Free Tier + Caddy) |
| `docs/` | Everything below |

## Docs

1. [Architecture](docs/01-ARCHITECTURE.md): how the parts fit together
2. [Data sources](docs/02-DATA-SOURCES.md): the 21 free sources, limits, licences
3. [Methodology](docs/03-METHODOLOGY.md): how a signal is decided
4. [Database and API](docs/04-DATABASE-AND-API.md)
5. [Study report](docs/05-STUDY-REPORT.md): every measured number
6. [Roadmap and risks](docs/06-ROADMAP-AND-RISKS.md)
7. [Testing report](docs/07-TESTING-REPORT.md)
8. [Deployment](docs/08-DEPLOYMENT.md): APK install, cloud server option
9. **[Running on your PC](docs/09-RUNNING-ON-YOUR-PC.md): the fixed address, free limits, request
   counts, everyday commands, fixing problems** ← start here
10. [Session signals](docs/10-SESSION-SIGNALS.md): London / New York ICC on 15 minutes for gold, silver,
    Nasdaq, oil and Bitcoin (v1.2)

## The two addresses

* App → Sign in → **Server**: `https://sleek-chess-demanding.ngrok-free.dev`
* Admin in a browser: `https://sleek-chess-demanding.ngrok-free.dev/admin`

## Quick start (developer)

```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env            # set JWT_SECRET, ADMIN_EMAIL, ADMIN_PASSWORD
.venv/bin/alembic upgrade head && .venv/bin/python -m gna.cli create-admin && .venv/bin/python -m gna.cli sync-calendar
PYTHONPATH= .venv/bin/python -m gna.research.study   # builds gna/data/study_results.json
PYTHONPATH= .venv/bin/uvicorn gna.main:app            # http://127.0.0.1:8000/admin
```
