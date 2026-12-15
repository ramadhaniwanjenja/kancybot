# Gold News AI

An Android app with a research engine behind it. Before every **NFP, CPI, PPI and FOMC** release it researches
what the release could mean for gold (XAUUSD). It then publishes **BUY / SELL / NO TRADE** to
admin-approved users, with the evidence for and against. It never places trades.

## The most important fact first

The engine was tested on **740 real releases (2010–2026)** before any app screen was built. Predicting
gold's direction two hours before these releases came out at **50.1% out of sample**, a coin flip. That
held across every model tried. So, per the specification's own rule (*insufficient validation → NO TRADE*),
**every signal is currently NO TRADE**, each with the full research report. BUY/SELL with a confidence
percentage switches on by itself, per event type, only if future results pass the same statistical test.
Details: [docs/05-STUDY-REPORT.md](docs/05-STUDY-REPORT.md).

## What's here

| Folder | What |
|---|---|
| `backend/` | Python FastAPI API, scheduler, research engine, study, tests, migrations |
| `app/` | Flutter Android app |
| `admin/` | React admin dashboard (served by the backend at `/admin`) |
| `deploy/` | Free server setup: systemd, Caddy (HTTPS), setup script |
| `docs/` | Everything below |

## Docs

1. [Architecture](docs/01-ARCHITECTURE.md): system design, Flutter structure, how app and backend talk
2. [Data sources](docs/02-DATA-SOURCES.md): every source, cost, limits, licence
3. [Methodology](docs/03-METHODOLOGY.md): the 12-step pipeline and validation rules
4. [Database and API](docs/04-DATABASE-AND-API.md)
5. [Study report](docs/05-STUDY-REPORT.md): the measured results
6. [Roadmap and risks](docs/06-ROADMAP-AND-RISKS.md)
7. [Testing report](docs/07-TESTING-REPORT.md)
8. [Installation and deployment](docs/08-DEPLOYMENT.md): free hosting and APK install, step by step

## Quick start (local)

```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env            # set JWT_SECRET, ADMIN_EMAIL, ADMIN_PASSWORD
.venv/bin/alembic upgrade head && .venv/bin/python -m gna.cli create-admin && .venv/bin/python -m gna.cli sync-calendar
PYTHONPATH= .venv/bin/uvicorn gna.main:app        # http://127.0.0.1:8000/admin
```
