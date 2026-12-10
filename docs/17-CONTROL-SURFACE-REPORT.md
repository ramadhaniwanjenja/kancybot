# Backend, Database & Control Surface — Implementation Report

Version 1.1 · 2026-12-10 · **Exit gate met on all three clauses**

Implements `docs/specs/control-surface-spec.md`. Roadmap Phase 7, SRS §7.

Run it: [`operations/running-the-app.md`](operations/running-the-app.md) — about
three minutes.

---

## 0. The exit gate, verified

`04-ROADMAP.md` requires three things. All three hold:

| Clause | Status | Evidence |
|---|---|---|
| Emergency stop works from the UI **and** via a local path **with the backend down** | ✅ | §1 — demonstrated by killing the server |
| Every parameter change audited | ✅ | §2 — structural, not disciplined |
| No credentials ever reach the client | ✅ | §3 — swept across every route |

**The backend cannot place a trade.** Not "is not permitted to" — there is no
order-placing code in it. `test_the_api_cannot_place_an_order` walks the OpenAPI
schema and asserts no route mentions an order, trade, position, buy or sell. A
compromised backend still cannot trade, which is a stronger guarantee than an
authorisation check.

---

## 1. The emergency stop has two paths, and the second one was tested by breaking the first

SRS §7 requires it "accessible at all times". Conflict **C-11** recorded why one
path cannot satisfy that: a button in a web page is not accessible when the
backend is down.

| Path | Mechanism | Works when |
|---|---|---|
| **A — remote** | the EA polls `GET /halt` | the backend is up |
| **B — local** | the sentinel **file** exists | always |

Path B is deliberately the dumbest mechanism available: the EA halts whenever
`goldai_emergency_stop.txt` exists in MQL5's `Files` folder. Content is
informational; **existence is the signal**. Anything cleverer would have more
ways to fail at exactly the moment it must not.

### 1.1 Verified by killing the backend

Not a unit test with a mock — the actual sequence run end to end:

```
killing backend PID 230582
backend reachable?
  http 000
  no response — BACKEND IS DOWN

=== engage the LOCAL path with the backend down ===
EMERGENCY STOP ENGAGED — wrote .../files/goldai_emergency_stop.txt
```

`test_the_cli_engages_with_no_server_and_no_database` pins it: no app, no
connection, no network — just the file appearing.

### 1.2 Three ways to stop trading, in descending order of dependency

1. The dashboard button (needs the backend)
2. `goldai-emergency-stop <MQL5/Files>` (needs nothing but a shell)
3. Creating the file by hand in any file manager (needs nothing at all)

The third is why the mechanism is a file. An operator who can open Explorer can
stop the system.

### 1.3 The filename parity is asserted, because divergence fails silently

The backend writes `goldai_emergency_stop.txt`; the EA halts on whatever
`InpKillSwitchFile` names. If those drift apart the backend writes a file
nothing reads and the local path **silently stops working** — no error, no log,
just a protection that is no longer there.

`test_the_sentinel_filename_matches_the_EA_input` reads `Config.mqh` and asserts
the string matches. The same mechanical-parity trick the project already uses
for the MQL5↔Python risk config.

### 1.4 ⚠️ The split-deployment limitation, stated rather than papered over

Under ADR-001 the backend runs on Linux and MT5 on a Windows VPS. **The backend
cannot write a file on another machine.**

| Deployment | Path A | Path B |
|---|---|---|
| Same host | ✅ both written | ✅ CLI or file manager |
| Split | ✅ remote flag only | ✅ **on the VPS** |

So the API reports which paths are actually live, and the dashboard renders
*"local file path unavailable from this host"* rather than implying a protection
that is absent. `test_split_deployment_reports_the_local_path_as_unavailable`
pins it.

The combination neither path covers — backend down *and* no VPS access — is why
the EA's `RiskGate` holds the hard limits independently (EX-18). That is the
real answer to C-11, and it was already built in Phase 2.

### 1.5 Two ordering decisions that matter

**The sentinel is written before the database record.** If the process dies
between them, the outcome that matters — the EA actually halting — has already
happened. Recording first and dying leaves a database saying "stopped" and a
terminal still trading, which is the worse failure.

**A failed clear reports failure.** If the sentinel cannot be removed, the clear
*fails* and the database record stays open. Reporting success while the EA
remains halted would be a lie the operator acts on.
`test_a_failed_sentinel_removal_does_not_report_success` makes the directory
read-only and asserts the stop stays engaged.

### 1.6 Clearing requires a phrase

`RESUME TRADING`, exactly, mirroring the EA's own `Clear()`. A stop that a stray
click or a mistyped command can lift is not a stop. Wrong phrase → HTTP 400 and
the stop stays engaged.

---

## 2. Config is append-only, so the audit cannot be skipped

LN-3 forbids "silent change of trading rules during live operation".

The usual shape — a mutable settings row plus an audit log written alongside —
**can diverge.** Any code path that forgets the log silently defeats the
requirement, and nothing about the schema prevents it.

So there is no settings row. **`config_history` *is* the config**, and the
current value of a key is its newest row:

```sql
SELECT key, new_value FROM config_history
WHERE id IN (SELECT MAX(id) FROM config_history GROUP BY key)
```

There is no `UPDATE` statement to bypass, because there is no `UPDATE` at all.
The audit trail is structural rather than disciplined.

| Property | Test |
|---|---|
| History length equals change count, for any sequence | `test_history_length_equals_change_count` |
| The old value is recorded, not just the new one | `test_the_old_value_is_recorded` |
| A reason is mandatory and non-empty | `test_a_reason_is_mandatory` |
| Defaults need no rows, so first boot does not fabricate history | `test_defaults_need_no_rows` |
| Module switches are audited the same way | `test_module_switches_are_audited_too` |

### 2.1 Reasons are mandatory

Every change — config or module — requires a typed reason, stored permanently.
A trail of *what* changed without *why* answers the wrong question: an incident
review asks why.

### 2.2 Defaults are conservative, and unset keys stay unset

Every default is OFF or safe: `trading_mode=demo`, `automatic_trading=false`,
all three modules OFF, news blackout OFF. A control surface whose first boot
enables trading is a control surface that trades before anyone has looked at it.

Defaults are applied as a base layer rather than seeded as rows, so the history
shows only changes a human actually made.

### 2.3 Undecided values are flagged as undecided

The API marks keys that are live open questions, and the dashboard renders them
in orange rather than as settled settings:

| Key | Why it is flagged |
|---|---|
| `risk_percent_per_trade` = 10 | Incompatible with the 35 % halt — five losses is a 41 % drawdown (`15-SCALPER-V2-REPORT.md` §5.1) |
| `total_drawdown_halt_percent` = 35 | Same decision, other side |
| `news_blackout_enabled` = false | Correct and tested, never run against a real calendar (ADR-017) |

A settings screen that shows `10` with no further comment implies someone chose
10 on purpose and it works. Neither is currently true.

---

## 3. No credentials reach the client

| Secret | Where it lives | Reaches the browser? |
|---|---|---|
| Broker login / password | **Only** the MT5 terminal | Never — the backend has never had it |
| Signal HMAC key | Backend env + EA input | Never |
| API token | **scrypt hash** in the DB | Once, at creation |

- **`test_the_database_holds_no_plaintext_token`** dumps every column of
  `api_tokens` and asserts the token string does not appear. A stolen database
  file is not a working credential.
- **`test_no_endpoint_leaks_a_secret`** mints a token and then sweeps **every**
  GET route checking it is absent — not just the obvious one.
- **`test_the_401_does_not_say_which_half_was_wrong`** asserts "no token" and
  "wrong token" return an identical message. Distinguishing them tells an
  attacker which half to work on.

Token comparison is constant-time and does **not** short-circuit on a match:
every candidate row is hashed and compared, so the time taken does not reveal
which token was supplied. `hashlib.scrypt` from the standard library does the
hashing — no passlib, no bcrypt wheel, nothing extra to audit or keep patched.

Responses are explicit Pydantic models, so a column added to a table later
cannot silently appear in an API response.

---

## 4. The dashboard

One HTML file, served by the backend. No npm, no CDN, no build step.

That is not minimalism for its own sake. An npm toolchain adds a lockfile, a
dependency tree to audit, and one more thing that can break *between the
operator and the emergency stop*.
`test_the_dashboard_has_no_external_dependencies` asserts the page contains no
`http://`, no `https://`, no `cdn.` and no `<script src`.

Layout by priority — emergency stop first, no scrolling needed on a phone; then
halt status, the three module switches, config with its flags, and recent
events. It polls `/halt` every five seconds and nothing else, so a background
refresh cannot fight the operator typing a reason into a prompt.

The token is kept in `sessionStorage`, so closing the tab discards it. A shared
machine does not retain a working credential.

---

## 5. Storage

**SQLite is what is built and tested.** PostgreSQL is not installed in this
environment, so claiming it works would be untested — ADR-004 still stands as
the target and the DDL stays in a portable subset, but the Postgres path is
**unverified** and labelled that way in the spec.

Tables built: `schema_migrations`, `api_tokens`, `config_history`,
`module_state`, `emergency_stops`, `system_events`, `error_log`, `sr_zones`,
`news_events`, `news_scenarios`.

Deferred, with reasons — a table with no producer is speculative structure:

| Deferred | Why |
|---|---|
| `candles`, `ticks` | Already files; loading 617k rows into SQLite buys nothing yet |
| `trades`, `baskets`, `orders` | No live trading — there is nothing to record |
| `icc_setups` | Phase 5 is gated on the ICC spec |
| `model_versions`, `backtest_runs` | Phase 8 is premature per the SRS's own closing principle |

Two schema details worth naming:

- **`sr_zones.score_components` is JSON, not five columns.** SR-13 requires the
  breakdown be reportable, and the component *set* has already changed once —
  V1's five became V2's one measured rate. A JSON column survives that; five
  named columns would need a migration every time the model changes.
- **`news_scenarios.probability` is nullable, and that is the requirement.**
  NW-5 forbids an uncalibrated number, so the column must be able to hold "no
  answer". `test_probability_is_nullable` pins it.

Foreign keys are explicitly enabled — SQLite has them **off** by default, which
would make the `news_scenarios` reference decorative.

---

## 6. Two bugs found while building this

### 6.1 `from __future__ import annotations` broke every authenticated route

FastAPI resolves type hints against **module globals**. The auth dependency
alias was defined *inside* the app factory, so it was invisible there — FastAPI
silently treated the parameter as a query field and every authenticated route
answered **422 instead of 401**.

Silent because it looks like a validation error, not a wiring fault. Fixed by
moving the dependency and its alias to module level, with a comment saying why
they cannot move back.

### 6.2 `vars()` does not work on `slots=True` dataclasses

Serialising store records with `vars()` raised `TypeError: vars() argument must
have __dict__ attribute`. `dataclasses.asdict` is the correct accessor. This is
the **second** time this project has hit it — the backtest engine hit the same
thing on `RiskConfig` and fixed it with `dataclasses.replace`.

### 6.3 ⚠️ Found in use by the owner: the dashboard could not clear the stop

Reported immediately on first use, and the worst of the four because it broke a
**safety control** rather than a convenience.

The 5-second `/halt` poller called `renderStop()`, which rebuilt the panel's
`innerHTML` — **destroying and recreating the `#confirm` input and wiping
whatever had been typed into it.** So `RESUME TRADING` was submitted as an empty
string unless the operator typed and clicked inside the gap between polls. From
the outside the button simply did nothing.

The irony is in the source. The poller's own comment read *"Poll the halt state
only. Re-fetching every table on a timer would fight with the operator typing a
reason into a prompt."* I identified the exact failure mode, guarded the tables
against it, and then introduced it in the one panel where it mattered most.

Three fixes:

1. **Action controls are rebuilt only on a state change** (`stopControlsFor`),
   so the poller updates the status line — which holds no inputs — and leaves
   the controls alone.
2. **Errors render inside the panel**, not only through `alert()`. An alert can
   be dismissed or suppressed, after which a failure looks like nothing
   happening — which is how this was experienced.
3. **The confirmation phrase is now trimmed** before comparison. A trailing
   newline from a shell heredoc or a space from copy-paste carries the same
   intent, and the phrase exists to stop a *stray click*, which whitespace
   cannot be. A genuinely different phrase is still refused.

Pinned by `TestDashboardStopControls` and `TestConfirmationPhrase`, including a
check that **both** branches of `renderStop` are guarded — one unguarded branch
still clobbers the input.

**A lesson worth recording:** the three exit-gate tests all passed while this
bug was live, because every one of them exercised the API directly. Nothing
tested the *page*. A safety control is only as good as its least-tested layer,
and for this one that was the browser.

### 6.4 A usability bug worth fixing: the one-time token was print-buffered

The bootstrap token printed *before* uvicorn started but appeared *after* its
output in the log, because stdout was buffered. For a credential shown exactly
once and unrecoverable, that is a real problem — the operator could miss it.
Now printed with `flush=True`.

---

## 7. Test coverage

| Area | Tests |
|---|---|
| `db/schema.py`, `db/store.py`, `api/security.py`, `api/killswitch.py`, `api/app.py`, `cli/emergency_stop.py` | **72** |
| **Total suite** | **885 passing**, 6 skipped, ruff + strict mypy clean |

The three that carry the gate:

```
test_the_cli_engages_with_no_server_and_no_database
test_history_length_equals_change_count
test_no_endpoint_leaks_a_secret
```

---

## 8. Requirement coverage

| Requirement | Status |
|---|---|
| SRS §7 start/stop | ✅ three module switches, audited |
| SRS §7 configuration | ✅ with mandatory reasons |
| SRS §7 live monitoring | ✅ halt status, events; position data awaits live trading |
| SRS §7 history | ✅ `config_history`, `system_events` |
| SRS §7 **always-accessible emergency stop** | ✅ two paths, §1 |
| LN-3 no silent rule changes | ✅ structurally (§2) |
| C-11 dual stop path | ✅ **resolved** |
| ADR-002 responsive web, Linux + Windows | ✅ via browser; Tauri deferred (§9) |
| ADR-004 PostgreSQL / SQLite | ⚠️ SQLite built and tested; Postgres unverified (§5) |
| P6 UI sends intents, EA validates | ✅ no order path exists |

---

## 9. Not built, with reasons

| | Why |
|---|---|
| **Tauri desktop wrapper** | Needs a Rust toolchain not installed here, and wraps this same page. The browser already satisfies ADR-002's Linux + Windows requirement; the wrapper adds native notifications and a desktop icon — conveniences, not capabilities |
| **PostgreSQL deployment** | §5. Not installed; would be untested |
| **HTTPS / reverse proxy** | Binds to `127.0.0.1` by default, so traffic never leaves the machine. Exposing it to a network needs TLS termination first, which is a deployment task for Phase 9 |
| **Native mobile** | ADR-002 deferred it explicitly |
| **Multi-user roles** | One operator. Roles without a second user is speculative structure |
| **Live position / P&L panels** | Nothing is trading. Panels that would always read empty are not worth the surface area yet |
