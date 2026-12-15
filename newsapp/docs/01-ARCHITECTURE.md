# Architecture

```
 Android phone (Flutter APK)             Server (one small machine)                        Free data sources
┌──────────────────────────┐  HTTPS   ┌──────────────────────────────────────┐   HTTPS   ┌──────────────────────────────┐
│ Sign in / register       │  REST +  │ FastAPI  /api/*                      │──────────▶│ Yahoo chart API: gold, DXY,  │
│ Home · Calendar · History│  Bearer  │   auth (scrypt, JWT, roles, limits) │           │   yields, VIX                │
│ Signal details           │◀────────▶│   signals, events, admin             │──────────▶│ BLS public API: CPI, PPI,    │
│ Background check (15 min)│  token   │ Scheduler (every 5 min, UTC)         │           │   payrolls, wages, jobless   │
│ Local notifications      │          │   T−2h: research → decide → publish  │──────────▶│ Weekly calendar feed:        │
│ (optional Firebase push) │◀─ FCM ───│   T+2h: record what gold did         │           │   consensus forecasts        │
└──────────────────────────┘          │ Research engine (gna/engine)         │           │ BLS & Fed schedules (stored) │
                                      │ Admin dashboard (React) at /admin    │           └──────────────────────────────┘
 Admin's browser ────── HTTPS ───────▶│ Database: PostgreSQL (SQLite for dev)│
                                      └──────────────────────────────────────┘
```

No broker connection exists anywhere. The system cannot place a trade.

## Components

| Part | Folder | Stack |
|---|---|---|
| Phone app | `newsapp/app` | Flutter 3 / Dart, Riverpod, http, flutter_secure_storage, WorkManager, local notifications, optional Firebase Messaging |
| Backend API + scheduler | `newsapp/backend/gna` | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, APScheduler |
| Research engine | `newsapp/backend/gna/engine` | pandas, scikit-learn |
| Feasibility study | `newsapp/backend/gna/research` | same |
| Admin dashboard | `newsapp/admin` | React 19 + Vite, built into static files the backend serves at `/admin` |
| Database | migrations in `backend/migrations` | PostgreSQL in production, SQLite locally |

## The research engine: a pipeline, not a chatbot

`gna/engine/pipeline.py`

| Stage | What it does | Where the numbers come from |
|---|---|---|
| 0. Collect | Gold daily and hourly, DXY, 10y, 3m, VIX; the event's BLS series; consensus from the weekly feed. Each source is recorded with its URL, retrieval time, data date and status | `marketdata.py`, `blsdata.py`, `calendar_feed.py` |
| Validate | Gold price older than 3 h → NO TRADE. Gold missing entirely → research FAILED and **nothing is published** | |
| A. Expectations | Forecast vs previous vs 6-month average for every component (e.g. NFP: payrolls, unemployment, hourly earnings, participation) | `frameworks.py` |
| B. Macro | What a hot, cool or mixed print means for the Fed, yields and the dollar, plus what short rates are already pricing | |
| C. Gold | Trend vs 50-day average, 20-day support and resistance, momentum, volatility vs its 1-year median, DXY, VIX, and a "priced in?" check | |
| D. Scenarios | Bullish, bearish and mixed, each tied to the consensus number when one exists | |
| E. Cross-check | Lists every factor pointing up and every factor pointing down, states the validation record, and asks what could make the call wrong | |
| F. Decide | NO TRADE unless **all** hold: event not yet released, data fresh, conditions normal, **event type validated out of sample**, model lean strong enough, measured hit rate ≥ the admin minimum, and evidence not mostly against it | `model.py` gate + `study_results.json` |

Explanations are written by templates filled with the measured numbers. An LLM is deliberately left out:
it adds cost (the brief is free tools only), and it is the component most likely to invent a number.
`pipeline.analyse()` is a pure function of its inputs, so every rule is unit-tested.

### Confidence

A percentage appears **only** when the event type passed validation, and it is then the **hit rate measured
out of sample** at that level of model conviction, not the model's raw probability. Today no event type has
passed (see `05-STUDY-REPORT.md`), so the app shows *"No confidence: not validated"*.

## Scheduling (SRS §6)

* Official release times are stored as New York wall-clock and converted with the tz database (`zoneinfo`).
  US daylight-saving changes are handled; tests pin winter (13:30 UTC) and summer (12:30 UTC) for an
  08:30 ET release. The phone shows everything in its own local time zone.
* Every 5 minutes the scheduler:
  1. refreshes the calendar hourly. Official schedule first; the weekly feed then corrects times within
     ±3 days (logged in the audit trail) and attaches consensus forecasts;
  2. starts research for any event inside its **T−2h → T** window that has no successful run in that
     window. A failed run is retried, up to 3 attempts. Runs are never started after the release;
  3. records outcomes for published signals 2 h 15 min after their release.
* The app's countdown is to the **release**; the status chip shows the **analysis** time separately.

## How the phone app talks to the backend

* **Base URL:** set at build time (`--dart-define=API_BASE=https://…`) or typed once on the sign-in screen
  ("Server"). Release builds refuse anything but `https://`, and the manifest disables cleartext traffic.
* **Auth:** `POST /api/auth/login` returns a JWT (7 days). It is stored in Android's encrypted storage
  (Keystore) and sent as `Authorization: Bearer …`. Each token carries the user's `token_version`.
  Suspending a user or resetting their access bumps the version, so old tokens fail **immediately**.
* **Gating:** the server enforces roles. PENDING, REJECTED and SUSPENDED users get `403` on all signal and
  calendar routes. The app then shows only their account status.
* **Notifications:** an Android WorkManager job calls `GET /api/signals/feed?since=…` about every 15
  minutes (Android's minimum) and shows a local notification for anything new. This works without
  Firebase. If Firebase is configured, the server also pushes instantly through FCM. Signals are saved
  before any push is attempted, so a failed push never loses a signal.

## Flutter project structure

```
app/lib/
  main.dart                  theme; routes on auth state: Login → Status (pending/suspended) → Shell
  core/
    config.dart              build-time settings (API_BASE, optional Firebase ids; no secrets)
    storage.dart             token / server / last-seen in flutter_secure_storage
    api.dart                 typed REST client, timeouts, error messages, https enforcement
    models.dart              Me, EventItem, SignalSummary, Outcome, Performance
    providers.dart           Riverpod FutureProviders for events, latest, history, detail, performance
  features/
    auth/auth.dart           AsyncNotifier: login, logout, refresh status, notification toggle
    auth/auth_screens.dart   Login, Register, Status (pending / rejected / suspended)
    home/home_screen.dart    bottom-nav Shell + Home (upcoming event + countdown, latest signal)
    signal/signal_screen.dart full analysis in expandable sections
    calendar/calendar_screen.dart  NFP/CPI/PPI/FOMC only, local time, countdown, signal status
    history/history_screen.dart    past signals, outcomes, running tally
    account/account_screen.dart    status, notifications on/off, sign out
  notifications/notifications.dart  WorkManager check, local notifications, optional FCM
  widgets/common.dart        colours, Countdown, StatusChip, ErrorRetry
```

State management: Riverpod. Each screen watches a provider; pull-to-refresh invalidates it.

## Security summary

Passwords use scrypt (salted, memory-hard). Failed logins take the same time whether or not the email
exists. Rate limits: 10 auth attempts per 5 minutes per IP, and 120 API calls a minute. All input is
validated with pydantic. Every admin change goes to an audit log. Security headers are set. CORS is off
unless configured. Secrets live only in `.env` (git-ignored); the APK contains none. The release keystore
lives outside the repo. See `07-TESTING-REPORT.md` for what is tested.
