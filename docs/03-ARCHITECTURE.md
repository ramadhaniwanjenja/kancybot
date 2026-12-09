# System Architecture & Project Structure

Version 0.2 · 2026-12-09 · **All architectural decisions accepted — no code written yet**

---

## 1. Design principles (derived from the SRS, not invented)

| # | Principle | Source |
|---|---|---|
| P1 | **MQL5 owns the money.** Execution and hard risk limits live in the EA and work with Python dead. | SRS §8, §9, §6.2.8 |
| P2 | **Python is advisory and replaceable.** It may crash, be restarted, or be absent. | SRS §8 |
| P3 | **Signals expire.** The EA never acts on a signal older than its TTL. | your brief §3.B |
| P4 | **Capital protection outranks opportunity.** Risk components can veto strategy; never the reverse. | SRS §6.5 |
| P5 | **Everything is logged with provenance.** Every trade traces to the signal, the rules satisfied, the market state and the model version. | SRS §6, §6.2.9 |
| P6 | **No component bypasses risk validation.** Including the control surface. | your brief §3.D |
| P7 | **Broker truth beats assumption.** All symbol/account specs read live from MT5. | SRS §2 |
| P8 | **Deterministic core, probabilistic edge.** Risk and execution are deterministic and fully unit-testable; only analysis is probabilistic. | derived from P1/P4 |

---

## 2. Component map

```
┌──────────────────────────────────────────────────────────────────────────────┐
│  CONTROL SURFACE    Linux + Windows desktop (Tauri) + responsive web         │
│  start/stop · analysis-only mode · config · live positions · basket P/L      │
│  daily perf · history · signals · S/R · news · notifications · EMERGENCY STOP│
└───────────────────────────────┬──────────────────────────────────────────────┘
                                │  HTTPS + token auth  (never speaks to MT5)
                                ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│  BACKEND API            (Python · FastAPI)                                   │
│  auth · config store · command queue · read models · notification dispatch   │
└───────┬──────────────────────────────────────────────┬───────────────────────┘
        │                                             │
        ▼                                             ▼
┌───────────────────────────┐              ┌──────────────────────────────────┐
│  DATABASE  (PostgreSQL)   │◀────────────▶│  ANALYSIS SERVICE   (Python)     │
│  candles · signals ·      │              │  ┌────────────────────────────┐  │
│  trades · baskets ·       │              │  │ momentum (M1)              │  │
│  sr_zones · news ·        │              │  │ support/resistance (multi) │  │
│  models · backtests ·     │              │  │ ICC analyzer  [GATED]      │  │
│  events · errors          │              │  │ news engine                │  │
└───────────────────────────┘              │  │ learning / evaluation      │  │
                                           │  └────────────────────────────┘  │
                                           └───────────────┬──────────────────┘
                                                           │ signal (TTL-stamped)
                                      ┌────────────────────┴──────────────────┐
                                      │   TRANSPORT  (see §4)                 │
                                      └────────────────────┬──────────────────┘
                                                           ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│  MQL5 EXPERT ADVISOR                     ** AUTHORITY OVER EXECUTION **      │
│                                                                              │
│   SignalIntake ──▶ RiskGate ──▶ OrderExecutor ──▶ BasketManager              │
│      TTL check      ALL hard limits   retry/error     combined P/L, costs    │
│                     (works offline)   handling        basket exits           │
│                                                                              │
│   KillSwitch · SpecLoader · Reconciler · Journal · StateStore                │
└──────────────────────────────┬───────────────────────────────────────────────┘
                               ▼
                        MetaTrader 5 terminal  →  Exness Demo  (XAUUSD, Hedging)
```

### 2.1 The EA's internal modules

| Module | Responsibility | Must work with Python down? |
|---|---|---|
| `SpecLoader` | Read contract size, tick size/value, min/max lot, volume step, **stops level**, freeze level, margin requirements, filling mode, trading hours — at startup and on symbol change (EX-13) | ✅ Yes |
| `SignalIntake` | Receive, validate and **expire** signals; reject malformed or stale ones (EX-19, P3) | — (no signals = no new trades) |
| `RiskGate` | Every hard limit: max positions, max volume, basket loss, daily loss (realized + floating), max spread, cooldown, consecutive-loss cap, daily trade cap, session window, news blackout window, duplicate-entry guard | ✅ **Yes — this is the critical invariant** |
| `OrderExecutor` | Build and send requests; normalise volume to `volume_step`; clamp SL/TP to `stops_level`; handle requotes, rejects, partial fills, retry with backoff | ✅ Yes |
| `BasketManager` | Track the active basket; compute combined net P/L **including commission and swap**; trigger basket exits (EX-9/10) | ✅ Yes |
| `KillSwitch` | Emergency stop via **two independent paths**: a remote command, and a local path (MT5 global variable / sentinel file) that works with no network (C-11) | ✅ Yes |
| `Reconciler` | On startup/reconnect: enumerate existing positions by magic number, rebuild basket state, never re-send an order already filled (EX-15/16) | ✅ Yes |
| `Journal` | Append-only local log of every decision and order result; survives terminal restart; later shipped to the DB | ✅ Yes |

**The acceptance test for P1/EX-18:** kill the Python service, kill the network, restart the
terminal — the EA must still enforce every limit in `RiskGate`, still manage and exit the basket, and
still honour the local kill switch. This is a named test case, not an aspiration.

---

## 3. ✅ Linux + Windows: the central technical constraint

You asked for Linux and Windows versions. Here is the verified situation.

### 3.1 Verified facts

| Fact | Evidence |
|---|---|
| The official `MetaTrader5` Python package publishes **only Windows x64 wheels**. | PyPI API, v5.0.6231 — all 9 wheels are `*-win_amd64.whl`, for cp36–cp314. No Linux or macOS wheel exists. |
| MT5 terminal itself is a Windows application; MetaQuotes supports Linux **only via Wine**, with their own install script. | MetaQuotes/MQL5 Linux documentation; Ubuntu/Debian/Mint/Fedora listed; Wine 11.x required (10.0 not supported). |
| The MQL5 EA is unaffected — it runs **inside** the terminal, so it works identically wherever the terminal runs. | By construction |
| Everything else in our stack (FastAPI, PostgreSQL, analysis, backtesting, desktop UI) is **natively cross-platform**. | Standard Python/Node tooling |

### 3.2 What this means

The *only* Windows-coupled piece in the entire system is **the MT5 terminal and the Python→MT5
bridge**. Nothing else. So the right architecture is to **isolate that coupling behind one interface**
and keep 95 % of the codebase platform-neutral:

```
          analysis / backend / UI  ──▶  MarketGateway (interface)
                                              │
                   ┌──────────────────────────┼──────────────────────────┐
                   ▼                          ▼                          ▼
          Mt5NativeGateway          Mt5WineGateway            FileCsvGateway
          (Windows: the             (Linux: Wine-hosted       (both: offline
           MetaTrader5 package      Windows Python +           backtesting from
           directly)                RPC bridge)                stored candles)
```

With this, **backtesting, research, the S/R engine, the ICC analyzer, the news engine, the API, the
database and the UI are all fully native on Linux** and need no Wine at all. Wine is required only
when you want *live* Linux→MT5 data/orders.

### 3.3 Three deployment options

| Option | Linux dev experience | Live trading | Complexity | My view |
|---|---|---|---|---|
| **A — Split deployment** (recommended) | Full native: all analysis, API, DB, UI, backtests on Linux | MT5 + EA on a **Windows VPS** (or your Windows box); the EA talks to the Linux analysis service over the network | Low. No Wine. Matches P1/P2 exactly — the EA is *supposed* to be autonomous. | ✅ **Recommended.** Cleanest, and the EA's required independence makes the split natural rather than awkward. A Windows VPS also gives 24/5 uptime, which M1 trading needs regardless. |
| **B — All-in on Linux via Wine** | Native, except the live bridge | MT5 under Wine on the same Linux machine, `mt5linux`-style Wine+RPC bridge for Python | Medium–high. Wine version pinning, an extra RPC hop, third-party bridge in the live path. | ⚠ Viable but adds a fragile dependency *in the money path*. Acceptable for demo; I'd not want it between Python and live orders. |
| **C — All-in on Windows** | Windows-only dev | Everything on one Windows machine | Low | Works, but you said you want Linux. Keep as the fallback. |

**✅ DECIDED — Option A, split deployment ([ADR-001](DECISIONS.md)).**

Option A delivers "Linux version and Windows version" in the way that matters: every piece you
develop, test and operate runs natively on both; only the broker terminal sits where MetaQuotes
actually supports it. The desktop control app ships for both Linux and Windows either way.

Concrete consequences for the build:

- `goldai/gateway/mt5_wine.py` drops to **optional / best-effort**. It stays in the design so a
  Linux-only setup remains possible later, but it is not on the critical path and will not be
  validated for live use.
- `FileCsvGateway` becomes the **primary** gateway for all Linux-side work — research, the S/R
  engine, the ICC analyzer, the news engine, and every backtest. None of these need a live terminal.
- `Mt5NativeGateway` runs on the Windows VPS, used for live data and for pulling history into the
  database. It is **read-only**; orders are placed only by the EA (P1).
- A Windows VPS specification (vCPU, RAM, region near the Exness server, uptime target) is a Phase 1
  deliverable. Procurement is yours.

---

## 4. Python ↔ MQL5 transport

Four candidates, since this choice is hard to reverse:

| Transport | Pros | Cons | Verdict |
|---|---|---|---|
| **MQL5 `WebRequest` → HTTPS poll/push** | Native MQL5; TLS; works across machines; whitelisted per-URL in terminal settings | Polling latency (~100 ms–1 s); blocking call inside the EA tick | ✅ **Recommended for signals.** Latency is irrelevant at ICC timeframes and acceptable for M1 if the EA's own momentum pre-filter runs locally. |
| **Python `MetaTrader5` package drives orders directly** | Simplest to write | ⛔ **Violates P1** — puts Python in the money path, and is Windows-only | ❌ Rejected. Use read-only for research/backtest data, never for orders. |
| ZeroMQ / named pipes via DLL | Low latency, bidirectional | Requires an unmanaged DLL in the terminal; "Allow DLL imports" is a security hole; cross-machine is harder | ❌ Rejected — unnecessary risk for our latency needs |
| Shared file / MT5 global variables | Trivial, no network | Same-machine only, no auth, racy | 🔶 Keep **only** as the local kill-switch path (C-11) |

**Decision (proposed):** HTTPS via `WebRequest`, with a **signed, TTL-stamped signal envelope**:

```json
{
  "signal_id": "uuid",            "issued_at": "2026-12-09T14:30:00Z",
  "expires_at": "2026-12-09T14:30:45Z",
  "symbol": "XAUUSD",             "direction": "BUY",
  "strategy": "momentum_m1",      "model_version": "mom-0.1.0",
  "entry_zone": [3780.10, 3780.60],
  "stop_loss": 3777.00,           "take_profits": [3782.50, 3785.00],
  "rules_satisfied": ["MO-3a", "MO-3b", "SR-8"],
  "invalidation": ["close below 3777.00"],
  "confidence": {"value": 0.0, "components": {}, "calibration": "uncalibrated"},
  "sig": "hmac-sha256(...)"
}
```

The EA verifies the HMAC, checks `expires_at` against server time, then hands it to `RiskGate`.
**A valid signature is permission to be considered — never permission to trade.**

---

## 5. Database schema (proposed)

PostgreSQL. All timestamps `timestamptz` stored UTC; broker server time recorded **separately**
because basket/session/daily-loss boundaries depend on broker day, not UTC day.

| Table | Purpose | Key notes |
|---|---|---|
| `symbol_specs` | Snapshot of live MT5 specs (EX-13) | Versioned — specs change; a backtest must use the specs of its era |
| `candles` | OHLCV per symbol/timeframe | Partitioned by timeframe + month; unique `(symbol, timeframe, open_time)` |
| `ticks` | Tick data where needed | Partitioned by day; optional, large |
| `market_snapshots` | Spread/volatility/session state at decision time | Lets us reconstruct *why* a filter fired |
| `signals` | Every signal **generated**, including rejected ones | Rejected signals are the most valuable training data (LN-1) |
| `signal_rejections` | Which component vetoed, and why | `rejected_by`, `rule_id`, `detail` |
| `orders` | Every order request and broker response | Includes retcode, requote, retry count (EX-14) |
| `trades` | Executed positions, full §6 field list | entry/exit price, lots, SL/TP, spread, commission, swap, gross + net P/L, duration, exit reason, indicators-at-entry (JSONB) |
| `baskets` | Basket lifecycle | direction, open/close time, combined gross + net, exit reason, member trades |
| `sr_zones` | S/R zones (SR-12) | upper/lower bound, origin TF, strength score **+ score components JSONB** (SR-13), reaction history, last test, state |
| `icc_setups` | ICC state machine instances | stage, key level, creator level, correction extreme, targets, rule IDs, invalidation, outcome |
| `news_events` | CPI/PPI/NFP/FOMC | scheduled time, previous, forecast, actual, surprise, source, revision history |
| `news_scenarios` | Scenario outputs (NW-4) | bullish/bearish/neutral, probability, confidence, data-quality flag, explanation |
| `news_blackouts` | Applied blackout windows | Needed to reconstruct why trading was paused |
| `model_versions` | Model registry (LN-4) | version, trained-on range, hyperparams, metrics, **approval status + approver + timestamp** |
| `backtest_runs` | Backtest + OOS results | code commit, config hash, data range, spec snapshot, metrics; `is_out_of_sample` flag |
| `system_events` | Start/stop, connect/disconnect, mode changes, emergency stops | |
| `error_log` | Errors with severity and context | |
| `config_history` | Every parameter change, who and when | Required by LN-3 ("no silent change") |

**Anti-leakage design (LN-5):** `candles` and `news_events` both carry an **`available_at`** column —
the time the data was *actually knowable*. News actuals are knowable only at release; economic data
gets revised. All training and backtesting queries filter on `available_at <= decision_time`, never
on `scheduled_time`. This makes look-ahead bias a schema-level impossibility rather than a code
review item.

---

## 6. Control surface options (question Q5)

| Option | Linux | Windows | Android/iOS | Effort | Notes |
|---|---|---|---|---|---|
| **Web app** (served by the backend, opened in a browser) | ✅ | ✅ | ✅ (responsive) | **Lowest** | One codebase covers everything you asked for, including phones, with no app stores. Weakest at native push notifications. |
| **Desktop app** (Tauri or Electron) | ✅ | ✅ | ❌ | Low–Medium | Real desktop app, native notifications, can hold a local emergency-stop path. Tauri preferred (small, Rust-based, no Chromium bundle). |
| **Mobile app** (Flutter or React Native) | ❌ | ❌ | ✅ | **Highest** | What the SRS asks for. App-store friction, two build toolchains, push infrastructure. |
| **Desktop + responsive web** | ✅ | ✅ | ✅ via browser | Medium | **My recommendation** — satisfies your Linux/Windows request natively, and still gives you phone access without building a mobile app yet. |

**✅ DECIDED — responsive web + Tauri desktop for Linux and Windows; native mobile deferred
([ADR-002](DECISIONS.md)).**

Build order: backend API first (shared by every client), then the **responsive web dashboard**, then
the **Tauri wrapper for Linux and Windows**. The native mobile app stays on the roadmap as an
explicitly deferred item that can be added later without touching the backend.

Security, regardless of option: token auth with short expiry, TLS, no broker credentials ever leaving
the MT5 host, server-side authorisation on every parameter change, full audit trail in
`config_history`, and rate limits. The UI sends **intents**; the EA's `RiskGate` still validates
everything (P6).

---

## 7. Proposed project structure

```
KancyGold/
├── README.md
├── LICENSE
├── .gitignore
├── .env.example                   # never a real .env (§11.10)
├── Makefile                       # make setup / test / lint / backtest
│
├── docs/
│   ├── 01-SRS-ANALYSIS.md
│   ├── 02-ICC-RESEARCH-SPEC.md        [awaiting approval]
│   ├── 03-ARCHITECTURE.md             (this file)
│   ├── 04-ROADMAP.md
│   ├── 05-RISKS-AND-TESTING.md
│   ├── OPEN-QUESTIONS.md
│   ├── DECISIONS.md                   # ADR log — every architectural decision + why
│   ├── specs/
│   │   ├── momentum-spec.md           [Phase 2]
│   │   ├── support-resistance-spec.md [Phase 2]
│   │   └── news-engine-spec.md        [Phase 2]
│   ├── operations/
│   │   ├── installation-linux.md
│   │   ├── installation-windows.md
│   │   ├── configuration.md
│   │   └── runbook.md
│   └── research/
│       ├── transcripts/               # primary-source evidence (present)
│       └── calibration/               # G-1/G-2 pivot & break-threshold studies
│
├── mql5/
│   ├── Experts/GoldAiTrader/
│   │   └── GoldAiTrader.mq5           # EA entry point, thin
│   ├── Include/GoldAiTrader/
│   │   ├── Config.mqh                 # all inputs, no magic numbers
│   │   ├── SpecLoader.mqh             # EX-13
│   │   ├── SignalIntake.mqh           # EX-19, TTL + HMAC
│   │   ├── RiskGate.mqh               # ALL hard limits — the critical file
│   │   ├── OrderExecutor.mqh          # EX-14
│   │   ├── BasketManager.mqh          # EX-9/10
│   │   ├── Reconciler.mqh             # EX-15/16
│   │   ├── KillSwitch.mqh             # C-11, dual path
│   │   ├── Journal.mqh                # P5
│   │   └── Telemetry.mqh
│   └── Scripts/                       # spec-dump and diagnostic scripts
│
├── python/
│   ├── pyproject.toml
│   ├── goldai/
│   │   ├── core/                      # domain types, pure, no I/O
│   │   │   ├── structure.py           # swings, trend, pivots (shared by ICC + S/R)
│   │   │   ├── signal.py              # signal envelope + validation
│   │   │   └── risk.py                # risk model mirrored from the EA (for backtests)
│   │   ├── gateway/                   # §3.2 platform isolation
│   │   │   ├── base.py                # MarketGateway interface
│   │   │   ├── mt5_native.py          # Windows
│   │   │   ├── mt5_wine.py            # Linux via Wine bridge
│   │   │   └── file_csv.py            # offline / backtest
│   │   ├── strategies/
│   │   │   ├── momentum/              # MO-*
│   │   │   └── icc/                   # GATED on spec approval
│   │   ├── analysis/
│   │   │   ├── support_resistance/    # SR-*
│   │   │   └── news/                  # NW-*
│   │   ├── learning/                  # LN-*, Phase 6
│   │   ├── api/                       # FastAPI
│   │   ├── db/                        # SQLAlchemy models + alembic
│   │   └── backtest/                  # engine, cost model, OOS splitter, metrics
│   └── tests/
│       ├── unit/
│       ├── property/                  # hypothesis: structure-detection invariants
│       └── integration/
│
├── ui/                                # web dashboard + Tauri wrapper (pending Q5)
├── db/migrations/
├── scripts/                           # data download, calibration, report generation
└── deploy/
    ├── docker-compose.yml             # postgres + api + analysis (Linux-native)
    ├── linux/                         # systemd units, MT5-under-Wine notes
    └── windows/                       # service install, terminal config
```

**Rationale for the shape:** `goldai/core/structure.py` is shared by the ICC analyzer *and* the S/R
engine — both are built on swing detection, so defining it once (and property-testing it once) removes
the biggest correctness risk in the project. `goldai/core/risk.py` deliberately **mirrors** the EA's
`RiskGate` so backtests enforce the same limits as live; a test asserts the two stay in agreement on
shared fixtures, because a backtest that ignores live risk limits is worse than no backtest.

---

## 8. Architectural decisions

| # | Decision | Status |
|---|---|---|
| A-1 | Deployment topology (§3.3) | ✅ **Split deployment** — Linux native + Windows VPS for MT5 ([ADR-001](DECISIONS.md)) |
| A-2 | Control surface (§6) | ✅ **Responsive web + Tauri desktop (Linux/Windows); mobile deferred** ([ADR-002](DECISIONS.md)) |
| A-3 | Transport (§4) | ✅ **HTTPS `WebRequest` + HMAC + TTL**; Python never places orders ([ADR-003](DECISIONS.md)) |
| A-4 | Database | ✅ **PostgreSQL**; SQLite for local dev ([ADR-004](DECISIONS.md)) |
| A-5 | EA runs a local momentum pre-filter? | ✅ **Yes — local pre-filter + Python confirmation**, so M1 latency and P2 are both satisfied ([ADR-011](DECISIONS.md)) |
| A-6 | Economic calendar data source | ✅ **MT5 built-in calendar (archived to our DB) + BLS public API + FRED** — all free, all verified reachable ([ADR-009](DECISIONS.md)) |
| A-7 | ICC execution | ✅ **Analysis-only.** ICC emits signals/alerts; `RiskGate` rejects ICC-tagged signals by strategy tag ([ADR-007](DECISIONS.md)) |
| A-8 | Basket directionality under Hedging | ✅ **One directional basket at a time**; opposing baskets available as a config flag but off by default ([ADR-006](DECISIONS.md)) |
| A-9 | Risk sizing | ✅ **10 % of equity per trade, configurable per account**, with pre-flight feasibility check, basket-level cap and hard cap ([ADR-010](DECISIONS.md), [`07-RISK-POLICY.md`](07-RISK-POLICY.md)) |

### 8.1 Where ADR-007 lands in the component map

ICC being analysis-only changes the data flow, so it is worth being explicit:

```
ICC analyzer ──▶ icc_setups table ──▶ API ──▶ UI (markup, levels, alerts, notifications)
                                        │
                                        └──▶ ✗ NOT to SignalIntake
                                             RiskGate rejects strategy == "icc_*"

Momentum  ──▶ signals table ──▶ SignalIntake ──▶ RiskGate ──▶ OrderExecutor
```

The guard is enforced in **two independent places**: the analysis service never submits ICC setups to
the signal endpoint, *and* the EA's `RiskGate` rejects any signal whose strategy tag matches `icc_*`
even if one arrives. Two layers, because a single-layer guard is one bug away from trading a strategy
the account cannot afford.
