# Database and API

## Tables (`backend/gna/models.py`, migration `backend/migrations/versions/*_initial_schema.py`)

| Table | Purpose | Key columns |
|---|---|---|
| `users` | accounts | email (unique), name, password_hash (scrypt), role ADMIN/USER, status PENDING/APPROVED/REJECTED/SUSPENDED/DEACTIVATED, token_version, notifications_enabled, created_at, status_changed_at, last_login_at |
| `login_events` | login activity | user_id, email, success, ip, at |
| `device_tokens` | FCM tokens (optional push) | user_id, token |
| `calendar_events` | the four events | key (e.g. `CPI-20270113`), type, release_utc, reference_month, press_conference, forecast/previous (JSON), source |
| `signals` | one row per research run | event_id, run_no, state RUNNING/PUBLISHED/WITHHELD/FAILED, decision BUY/SELL/NO_TRADE, confidence (NULL unless validated), confidence_status, model_p_up (shadow), headline, report (JSON), trigger, started/finished/published_at, error |
| `outcomes` | what gold did | signal_id, gold_at_signal, gold_after, gold_return, decision_correct (NULL for NO TRADE), shadow_correct |
| `engine_errors` | failures for the admin | at, where, message, signal_id |
| `audit_log` | every admin action and calendar change | at, actor_id, action, target, detail |
| `settings` | admin settings | min_confidence, auto_publish, notify_research_started, notify_new_signal |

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
| GET / PUT | `/settings` | min_confidence 0.50–0.95, auto_publish, notification switches |
| GET | `/study` | full study results |
