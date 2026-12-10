# Backend, Database & Control Surface — Technical Specification

Version 0.1 · 2026-12-10 · **Written before implementation** (dev rule §11.3)

Covers roadmap Phase 7 and SRS §7. Builds on ADR-002 (responsive web + Tauri),
ADR-003 (HTTPS + HMAC transport), ADR-004 (PostgreSQL / SQLite) and the schema
in `../03-ARCHITECTURE.md` §5.

---

## 0. The exit gate drives the design

Three clauses, and each one rules something out:

| Clause | What it forbids |
|---|---|
| Emergency stop works from the UI **and** via a local path **with the backend down** | A single network-dependent stop path |
| Every parameter change audited | Mutating config without a record |
| No credentials ever reach the client | Returning broker or token secrets in any response |

§2, §3 and §4 are those three clauses made concrete. Everything else is
secondary.

---

## 1. What the backend is, and is not

| | |
|---|---|
| **Is** | A record of decisions, a config store with an audit trail, a read API for the UI, and one of two emergency-stop paths |
| **Is not** | In the money path. It cannot place, modify or close an order |

The UI sends **intents**; MQL5's `RiskGate` validates everything regardless
(principle P6, SRS §8). A compromised backend must not be able to trade — so
there is no order-placing code in it at all, which is a stronger guarantee than
an authorisation check.

---

## 2. ⚠️ The emergency stop has two independent paths

SRS §7 requires it "accessible at all times". Conflict **C-11** recorded why a
single path cannot satisfy that: if the UI talks to a backend and the backend or
network is down, a backend-only stop is not accessible.

The EA already anticipates both — `ENUM_KILL_REASON` carries
`KILL_LOCAL_FILE` and `KILL_REMOTE_COMMAND`.

### 2.1 Path A — remote, through the backend

```
UI  ──POST /emergency-stop──▶  backend  ──records──▶  DB
                                   │
                    EA polls GET /halt every N seconds
                                   ▼
                        KILL_REMOTE_COMMAND engaged
```

### 2.2 Path B — local, no network, no backend

The EA engages on the **mere existence** of `goldai_emergency_stop.txt` in
MQL5's `Files` directory. Content is informational; existence is the signal.

That is deliberately the dumbest possible mechanism, because it has to work when
everything else does not. It requires no network, no backend, no database, and
no running Python — the operator can create it from a file manager.

A CLI (`goldai-emergency-stop`) writes it, and so does the backend **when
co-located with the terminal**.

### 2.3 ⚠️ The split-deployment limitation, stated plainly

Under ADR-001's split deployment the backend runs on Linux and MT5 on a Windows
VPS. **The backend cannot write a file on another machine.** So:

| Deployment | Path A | Path B |
|---|---|---|
| Same host | ✅ remote flag **and** sentinel file written | ✅ CLI or file manager |
| Split (ADR-001) | ✅ remote flag only | ✅ **on the MT5 host**, by the operator |

This is a real constraint, not a gap to paper over. In split deployment the
local path requires access to the VPS. The `/halt` endpoint is what covers the
network case, and the sentinel covers "the backend is gone but I can reach the
VPS". The combination that is NOT covered — backend down *and* no VPS access —
is why the EA's own `RiskGate` holds the hard limits independently (EX-18).

### 2.4 One-way within a run

Engaging is a latch. Clearing requires an explicit confirmation phrase, matching
the EA's `Clear()` behaviour. A stop that can be cleared by a stray request is
not a stop.

---

## 3. Every config change is audited (LN-3)

LN-3 forbids "silent change of trading rules during live operation". So config
is not a mutable row — it is an **append-only history**:

```
config_history(id, key, old_value, new_value, changed_by, changed_at, reason)
```

The current value is the newest row for a key. That makes the audit trail
structural: there is no UPDATE path that could bypass it, because there is no
UPDATE at all.

Writing a change and writing its audit row happen in **one transaction**. If
they could diverge, the audit would be a best-effort log rather than a record.

---

## 4. No credentials reach the client

| Secret | Where it lives | Reaches the browser? |
|---|---|---|
| Broker login / password | **Only** in the MT5 terminal | Never — the backend never has it |
| Signal HMAC key | Backend env + EA input | Never |
| API token | Hashed in the DB | Only the one time it is minted |

Tokens are stored as a **scrypt hash**, never in plaintext. The full token is
returned exactly once, at creation, and cannot be read back — so a database
dump does not yield working credentials.

Response models are explicit Pydantic types rather than raw rows, so a column
added later cannot silently leak into a response.

---

## 5. Storage

ADR-004: PostgreSQL for the backend, SQLite for local development.

**What is actually built and tested now: SQLite.** PostgreSQL is not installed
in this environment, so claiming it works would be untested. The DDL is written
in a portable subset and the migration runner is dialect-agnostic, but the
Postgres path is **unverified** and labelled as such.

Timestamps are stored as ISO-8601 UTC text in SQLite; the Postgres migration
uses `timestamptz`. Broker server time is recorded separately from UTC, because
basket, session and daily-loss boundaries follow the broker day.

### 5.1 Tables built now

Only tables with a real producer. Building the full 20-table schema from
`03-ARCHITECTURE.md` §5 before anything writes to them would be speculative:

| Table | Producer |
|---|---|
| `schema_migrations` | the migration runner |
| `api_tokens` | auth (§4) |
| `config_history` | every config change (§3) |
| `module_state` | the three ON/OFF switches |
| `system_events` | start/stop, mode changes, emergency stops |
| `emergency_stops` | the stop latch and its audit |
| `sr_zones` | the S/R engine |
| `news_events`, `news_scenarios` | the news engine |
| `error_log` | everything |

Deferred, with reasons: `candles`/`ticks` (already files; loading 617k rows into
SQLite buys nothing yet), `trades`/`baskets`/`orders` (no live trading — nothing
to record), `icc_setups` (Phase 5 is gated), `model_versions`/`backtest_runs`
(Phase 8 is premature per the SRS).

---

## 6. API surface

Every endpoint requires a bearer token except `/health`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness. **No auth, no data** |
| GET | `/halt` | **The EA polls this.** `{"halt": bool, "reason": str}` |
| POST | `/emergency-stop` | Engage (Path A) |
| POST | `/emergency-stop/clear` | Clear, with a confirmation phrase |
| GET | `/modules` | The three modules and their ON/OFF state |
| POST | `/modules/{name}` | Switch one module; audited |
| GET | `/config` | Current effective config |
| POST | `/config` | Change a value; audited, requires a reason |
| GET | `/config/history` | The audit trail (LN-3) |
| GET | `/zones` | S/R zones with score components (SR-12, SR-13) |
| GET | `/news/upcoming` | Scenarios — **never with a probability** while uncalibrated |
| GET | `/news/blackout` | Current blackout state |
| GET | `/events` | `system_events`, newest first |

### 6.1 `/halt` is deliberately cheap and unauthenticated-adjacent

The EA polls it frequently and must get an answer even under load. It returns
two fields and touches one indexed row. It still requires a token — an
unauthenticated halt endpoint would let anyone learn whether a system is
trading — but it is exempt from rate limiting, because rate-limiting the
emergency-stop channel is self-defeating.

---

## 7. The web dashboard

Responsive single page, **served by the backend**, no build toolchain.

Vanilla HTML/CSS/JS in one file. Not a preference for its own sake: an npm
toolchain adds a build step, a lockfile, a dependency tree to audit, and a
thing that can break between you and your emergency stop. One file that a
browser opens directly is the most reliable version of this screen.

Layout, by priority:

1. **Emergency stop** — always visible, top of the page, needs no scrolling
2. Connection and halt status
3. Three module switches
4. Current risk config, with the pending decisions flagged
5. S/R zones, news scenarios, recent events

Tauri wrapper: **deferred**, with a reason. It needs a Rust toolchain that is
not installed here, and it wraps the same page. The web app already satisfies
ADR-002's Linux and Windows requirement through the browser; the wrapper adds
native notifications and a desktop icon, which are conveniences rather than
capabilities.

---

## 8. Validation

| Check | How |
|---|---|
| Emergency stop works with the backend down | Write the sentinel via the CLI, with no server running |
| Emergency stop via the API records and latches | API test |
| Clearing requires the confirmation phrase | API test, wrong phrase rejected |
| **Every** config change is audited | Property-style test: for any sequence of changes, history length equals change count |
| Audit row and value change are atomic | Failure-injection test |
| No token plaintext is ever readable | Query the DB after minting and assert no match |
| No endpoint returns a secret | Response-model test across every route |
| `/halt` answers without auth leakage | Test |
| Config is readable with no DB rows (first boot) | Defaults test |

**Exit gate:** emergency stop works from the UI and via the local path with the
backend down; every parameter change audited; no credentials ever reach the
client.

---

## 9. Explicitly out of scope, with reasons

| Not built | Why |
|---|---|
| Order placement | §1. A backend that cannot trade is a stronger guarantee than one that is merely not allowed to |
| PostgreSQL deployment | §5. Not installed here; would be untested |
| Tauri wrapper | §7. Needs a Rust toolchain; wraps the same page |
| Native mobile | ADR-002 deferred it explicitly |
| Push notifications | Depends on the wrapper or mobile |
| Multi-user roles | One operator. Roles without a second user is speculative structure |
