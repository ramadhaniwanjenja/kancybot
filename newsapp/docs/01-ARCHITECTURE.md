# Architecture

```
 Android phone (Flutter APK)             Server (one small machine)                        Free data sources
┌──────────────────────────┐  HTTPS   ┌──────────────────────────────────────┐   HTTPS   ┌──────────────────────────────┐
│ Sign in / register       │  REST +  │ FastAPI  /api/*                      │──────────▶│ Yahoo chart API: gold, DXY,  │
│ Home · Calendar · History│  Bearer  │   auth (scrypt, JWT, roles, limits) │           │   yields, VIX                │
│ Signal details           │◀────────▶│   signals, events, admin             │──────────▶│ BLS public API: CPI, PPI,    │
│ Background check (1 hour)│  token   │ Scheduler (every 5 min, UTC)         │           │   payrolls, wages, jobless   │
│ Local notifications      │          │   T−6h: research → decide → publish  │──────────▶│ Weekly calendar feed:        │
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
| 0. Collect | 21 sources: gold daily and hourly, DXY, 10y, 3m, VIX, 11 confirming markets (silver, miners, TIP/IEF, oil, S&P 500, EUR/USD, USD/JPY, Fed funds futures, 2-year futures, GLD volume), the event's BLS series, consensus from the weekly feed, the Cleveland Fed nowcast. Each source is recorded with its URL, retrieval time, data date and status | `marketdata.py`, `blsdata.py`, `calendar_feed.py`, `nowcast.py` |
| Validate | Gold missing, or older than 72 h → research FAILED and **nothing is published**. Older than 3 h → a warning on the signal | |
| A. Expectations | Forecast vs previous vs 6-month average for every component (e.g. NFP: payrolls, unemployment, hourly earnings, participation) | `frameworks.py` |
| B. Macro | What a hot, cool or mixed print means for the Fed, yields and the dollar, plus what short rates are already pricing | |
| C. Gold | Trend vs 50-day average, 20-day support and resistance, momentum, volatility vs its 1-year median, DXY, VIX, and a "priced in?" check | |
| D. Scenarios | Bullish, bearish and mixed, each tied to the consensus number when one exists | |
| E. The 16 checks | Each measured fact votes UP or DOWN for gold, read the way gold has actually reacted on release days (the reversal reading, see `03-METHODOLOGY.md`) | `features.reversal_votes()` |
| F. Decide | More UP → **BUY**, more DOWN → **SELL**, tie → BUY. Always one of the two | `analyse()` |
| G. Confidence and move | Confidence = measured hit rate of this event type + direction. Move type (sustained, wick or choppy), typical $ range and spike, from past release days in the same volatility regime | `study_results.json` (`signal_rule`, `profiles`) |
| H. Warnings | Weak agreement, extreme volatility, stale data, priced in, and always the record at the trader's real entry | |

Explanations are written by templates filled with the measured numbers. An LLM is deliberately left out:
it adds cost (the brief is free tools only), and it is the component most likely to invent a number.
`pipeline.analyse()` is a pure function of its inputs, so every rule is unit-tested.

### Confidence

The % is always a **measured hit rate**: how often this event type + direction call was right on past
release days, shrunk toward 50% for small samples. It is never a model's raw probability. It runs from
46% (PPI SELL) to 59% (CPI BUY). Values below 50% are shown, with a warning.

## Scheduling (SRS §6)

* Official release times are stored as New York wall-clock and converted with the tz database (`zoneinfo`).
  US daylight-saving changes are handled; tests pin winter (13:30 UTC) and summer (12:30 UTC) for an
  08:30 ET release. The phone shows everything in its own local time zone.
* Every 5 minutes the scheduler:
  1. refreshes the calendar hourly. Official schedule first; the weekly feed then corrects times within
     ±3 days (logged in the audit trail) and attaches consensus forecasts;
  2. starts research for any event inside its **T−6h → T** window that has no successful run in that
     window. A failed run is retried, up to 3 attempts. Runs are never started after the release.
     Manual runs (admin) are held for review and never sent to users automatically;
  3. records outcomes for published signals 2 h 15 min after their release, measured from the last
     price **before** the release (the trader's entry) to 2 h after.
* The app's countdown is to the **release**; the status chip shows the **analysis** time separately.

## How the phone app talks to the backend

* **Base URL:** set at build time (`--dart-define=API_BASE=https://…`) or typed once on the sign-in screen
  ("Server"). Release builds refuse anything but `https://`, and the manifest disables cleartext traffic.
* **Auth:** `POST /api/auth/login` returns a JWT (7 days). It is stored in Android's encrypted storage
  (Keystore) and sent as `Authorization: Bearer …`. Each token carries the user's `token_version`.
  Suspending a user or resetting their access bumps the version, so old tokens fail **immediately**.
* **Admin on the phone:** the Admin tab appears only when the signed-in account's role is ADMIN. It calls
  the same `/api/admin/*` routes as the web dashboard, and the server checks the role on every call.
* **Gating:** the server enforces roles. PENDING, REJECTED and SUSPENDED users get `403` on all signal and
  calendar routes. The app then shows only their account status.
* **Notifications:** an Android WorkManager job calls `GET /api/signals/feed?since=…` about every
  **hour** and shows a local notification for anything new. Hourly is early enough because signals come
  6 h ahead, and it keeps each phone at about 720 requests a month on the free tunnel. This works without
  Firebase. If Firebase is configured, the server also pushes instantly through FCM. Signals are saved
  before any push is attempted, so a failed push never loses a signal.
* **Session signals (v1.2):** the same WorkManager job runs every 15 min. Around the London / New York
  windows it also calls `GET /api/sessions/feed?after_id=…`. The server scans the five markets every 5 min
  (`gna/icc/`); see [`10-SESSION-SIGNALS.md`](10-SESSION-SIGNALS.md).

## Flutter project structure

```
app/lib/
  main.dart                  theme; routes on auth state: Login → Status (pending/suspended) → Shell
  core/
    config.dart              build-time settings (API_BASE, optional Firebase ids; no secrets)
    storage.dart             token / server / last-seen in flutter_secure_storage
    api.dart                 typed REST client, timeouts, error messages, https enforcement
    models.dart              Me, AdminUser, EventItem, SignalSummary (with move type), Outcome, Performance
    providers.dart           Riverpod FutureProviders for events, latest, history, detail, performance
  features/
    auth/auth.dart           AsyncNotifier: login, logout, refresh status, notification toggle
    auth/auth_screens.dart   Login, Register, Status (pending / rejected / suspended)
    home/home_screen.dart    bottom-nav Shell + Home (upcoming event + countdown, latest signal)
    signal/signal_screen.dart full analysis: BUY/SELL, %, move type, warnings, entry advice, checks, record
    calendar/calendar_screen.dart  NFP/CPI/PPI/FOMC only, local time, countdown, signal status
    history/history_screen.dart    past signals, outcomes, running tally
    account/account_screen.dart    status, notifications on/off, change password, sign out
    admin/admin_screen.dart        ADMIN accounts only: approve/reject/suspend users, reset passwords,
                                   settings switches, system status, run research now
  notifications/notifications.dart  WorkManager check, local notifications, optional FCM
  widgets/common.dart        colours, Countdown, StatusChip, ErrorRetry, PasswordField (eye icon)
```

State management: Riverpod. Each screen watches a provider; pull-to-refresh invalidates it.

## Security summary

Passwords use scrypt (salted, memory-hard). Failed logins take the same time whether or not the email
exists. Rate limits: 10 auth attempts per 5 minutes per IP, and 120 API calls a minute. All input is
validated with pydantic. Every admin change goes to an audit log. Security headers are set. CORS is off
unless configured. Secrets live only in `.env` (git-ignored); the APK contains none. The release keystore
lives outside the repo. See `07-TESTING-REPORT.md` for what is tested.
