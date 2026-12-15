# Database and API

## Tables (`backend/gna/models.py`, migration `backend/migrations/versions/*_initial_schema.py`)

| Table | Purpose | Key columns |
|---|---|---|
| `users` | accounts | email (unique), name, password_hash (scrypt), role ADMIN/USER, status PENDING/APPROVED/REJECTED/SUSPENDED/DEACTIVATED, token_version, notifications_enabled, created_at, status_changed_at, last_login_at |
| `login_events` | login activity | user_id, email, success, ip, at |
| `device_tokens` | FCM tokens (optional push) | user_id, token |
| `calendar_events` | the four events | key (e.g. `CPI-20270113`), type, release_utc, reference_month, press_conference, forecast/previous (JSON), source |
| `signals` | one row per research run | event_id, run_no, state RUNNING/PUBLISHED/WITHHELD/FAILED, decision BUY/SELL (NO_TRADE only on signals made before 2026-12-15), confidence (measured hit rate), confidence_status, model_p_up (shadow), headline, report (JSON), trigger, started/finished/published_at, error |
| `outcomes` | what gold did | signal_id, gold_at_signal, gold_after, gold_return, decision_correct (NULL for old NO TRADE); gold_at_signal is the last price before the release (the trader's entry), shadow_correct |
| `engine_errors` | failures for the admin | at, where, message, signal_id |
| `audit_log` | every admin action and calendar change | at, actor_id, action, target, detail |
| `settings` | admin settings | auto_publish, notify_research_started, notify_new_signal |

All times are stored as UTC.

## API (`/api`, JSON; interactive docs at `/api/docs`)

### Public
| Method | Path | Notes |
|---|---|---|
| POST | `/auth/register` | `{email, name, password}` → PENDING. Password ≥10 chars, not only digits. Rate-limited |
| POST | `/auth/login` | `{email, password}` → `{token, user}`. Works for any status, so the app can show it. Rate-limited |
| GET | `/health` | liveness |

### Any signed-in user
| GET | `/me` | profile and status |
|---|---|---|
| PATCH | `/me/preferences` | `{notifications_enabled}` |
| POST | `/me/password` | change password; signs out other devices |

### APPROVED users (and admins)
| GET | `/events` | upcoming events with signal status |
|---|---|---|
| GET | `/signals/latest` | newest published signal |
| GET | `/signals?before_id=` | history (published only) |
| GET | `/signals/{id}` | full report |
| GET | `/signals/feed?since=` | for the phone's background check |
| GET | `/performance` | running tally |
| POST | `/me/devices` | register an FCM token |

### ADMIN only (`/api/admin`)
| GET | `/users?q=&status=` | search and list |
|---|---|---|
| POST | `/users/{id}/approve` · `reject` · `suspend` · `reactivate` · `deactivate` · `delete` · `reset-access` | status transitions are validated; suspend/deactivate/reject/reset revoke tokens at once; reset returns a one-time temporary password |
| GET | `/logins?user_id=` | login activity |
| GET | `/status` | user counts, last run, next event, errors in the last 24 h, push mode, validation summary |
| GET | `/signals`, `/signals/{id}` | every run, including withheld and failed |
| POST | `/signals/{id}/publish` · `withhold` | |
| POST | `/research/{event_key}` | manual run (background) |
| GET / PUT | `/events` | list, or correct/add an event time |
| POST | `/calendar/sync` | reload schedule + feed now |
| GET | `/errors`, `/audit` | logs |
| GET / PUT | `/settings` | auto_publish (scheduled runs only; manual runs are always held), notification switches |
| GET | `/study` | full study results |

## What a signal report contains (`signals.report`, JSON)

| Key | Meaning |
|---|---|
| `decision`, `confidence`, `confidence_status` | BUY/SELL, the measured hit rate, `MEASURED` (or `UNMEASURED` if no study is on file) |
| `votes` | how many of the 16 checks point up, down, or had no data |
| `move` | `kind` (sustained / wick / choppy), `shares` of each on similar past days, `typical_range_usd`, `typical_1h_usd`, `typical_adverse_usd`, `lines` (plain text) |
| `warnings` | reasons to be careful; always includes the record at the trader's real entry |
| `sections` | Expected move · Before you enter · Checks for · Checks against · How the call is made · Expectations · Economics · Gold now · Risks |
| `scenarios` | bullish / bearish / mixed, tied to the consensus figure |
| `validation` | this event + direction's record, the whole rule's record, the trader-window record |
| `research_lean` | the statistical model's probability (research only) |
| `sources`, `problems` | every source with status and data date; anything that failed |
