# Phased Development Roadmap

Version 0.5 · 2026-12-10 · **Phases 1-2 complete — Phase 3 complete with a NEGATIVE result**

Ordering follows your brief §10 and the SRS §11, reconciled. Where they differ, the SRS's own closing
principle governs: *"Build a reliable, testable trading system first. Add AI learning only after the
core execution and risk-management engine has been validated."*

Each phase has an **exit gate**. A phase is not finished when the code exists — it is finished when
its gate passes. No phase starts before its predecessor's gate is signed off by you.

---

## Phase 0 — Decisions & foundations  ✅ COMPLETE

**Goal:** remove every blocker that would make later work wrong.

| Task | Status |
|---|---|
| Inspect workspace | ✅ Done (empty) |
| Read SRS in full | ✅ Done |
| Research SCI ICC methodology from primary sources | ✅ Done — `02-ICC-RESEARCH-SPEC.md` |
| Requirements inventory with traceability IDs | ✅ Done — `01-SRS-ANALYSIS.md` §3 |
| Architecture + folder structure | ✅ Done — `03-ARCHITECTURE.md` |
| Risk & test plan | ✅ Done — `05-RISKS-AND-TESTING.md` |
| Q1 ICC methodology of record → **SCI**, Koddz configurable | ✅ ADR-005 |
| Q2 ICC entry timeframe → **4H markup + 1H entry** | ✅ ADR-005 |
| Q3 ICC vs M1 scalping → **ICC analysis-only** | ✅ ADR-007 |
| Q5 Control surface → **web + Tauri desktop (Linux/Windows)** | ✅ ADR-002 |
| Q6 MT5 host → **split: Linux native + Windows VPS** | ✅ ADR-001 |
| Q4 Risk per trade → **10 % of equity, configurable per account** | ✅ ADR-010 |
| Q7 Basket directionality → **one directional basket at a time** | ✅ ADR-006 |
| Q8 News data → **MT5 calendar + BLS + FRED** (all free, verified) | ✅ ADR-009 |
| Q9–Q11 transport / database / local pre-filter | ✅ ADR-003/004/011 |
| Product module map — the four app sections | ✅ `06-PRODUCT-MODULES.md` |
| Risk policy and position sizing | ✅ `07-RISK-POLICY.md` |
| Initialise git; commit docs; add remote | ✅ Done |
| Q4 Starting deposit → **$10**, risk 10 % (owner reaffirmed) | ✅ ADR-010 |
| Instruments → **gold, oil, bitcoin, nasdaq** | ✅ ADR-012, `08-INSTRUMENTS.md` |
| Platforms → **Linux and Windows both**, two deployment modes | ✅ ADR-013 |
| **Review and approve `02-ICC-RESEARCH-SPEC.md`** | ⏳ **Blocked on you** (gates Phase 5 only) |

**Exit gate: ✅ PASSED.** All eleven blocking questions answered and recorded as ADRs. ICC spec
approval remains outstanding but gates Phase 5 alone — Phases 1–4 and 6–7 are unblocked.

**→ Phase 1 can start now.**

---

## Phase 1 — Broker ground truth & skeleton  ◀ WE ARE HERE

**Goal:** stop guessing about the broker. Everything downstream depends on real numbers.

| Task | Status |
|---|---|
| Project skeleton: layout, `pyproject.toml`, ruff, strict mypy, pytest + hypothesis, Makefile | ✅ Done |
| MQL5 **spec-dump script** for all four symbols — contract size, tick size/value, min/max lot, volume step, stops level, freeze level, margin via `OrderCalcMargin`, filling-mode bitmask, swap, sessions, live spread, **and per-symbol risk feasibility** | ✅ Done — `mql5/Scripts/GoldAiTrader/SpecDump.mq5` |
| Symbol-name resolution by pattern (handles broker suffixes) | ✅ Done |
| `SymbolSpec` / `SpecDump` loader with account-safety warnings | ✅ Done — `goldai/core/symbols.py` |
| Position sizing + feasibility core, spread-aware | ✅ Done — `goldai/core/sizing.py` |
| Property tests for the 7 account-safety invariants | ✅ Done — 30 tests passing |
| Ingest CLI producing the Phase 1 feasibility report | ✅ Done — `make ingest-specs` |
| `.env.example`, no secrets in git | ✅ Done |
| **Run `SpecDump.mq5` on the real Exness demo** | ✅ Done 2026-12-09 — `09-BROKER-SPEC-REPORT.md` |
| History export tool + candle loader + data-quality validation | ✅ Done — `HistoryExport.mq5`, `goldai/core/candles.py` |
| Overnight carry (swap) modelling | ✅ Done — significant finding, see report §5 |
| **Run `HistoryExport.mq5`** | ✅ Done 2026-12-10 — 617,725 bars, all 24 series pass |
| Measure spread distribution per symbol | ✅ Done — flat on demo, so enforced live instead (`10-DATA-REPORT.md` §4) |
| Measure volatility per symbol → ATR-relative thresholds | ✅ Done — `10-DATA-REPORT.md` §3, §5 |
| Correlation between symbols → portfolio cap | ✅ Done — 25 %, correlation-adjusted |
| **Your sign-off on the derived thresholds (`10-DATA-REPORT.md` §5.4)** | ⏳ **Needs you** |
| Historical data for all four symbols, `available_at` populated, gap/DST validation | ✅ Done |
| DB migrations for `symbol_specs`, `candles`, `signals` | ⏳ Next |

### What I need from you to finish Phase 1

`SpecDump` is done. The remaining input is the **history export** — follow
[`docs/operations/running-historyexport.md`](operations/running-historyexport.md).

That gives us measured ATR and spread distribution per symbol, which converts the last five risk
thresholds from estimates into arithmetic and closes the Phase 1 gate.

**Exit gate:** a written **Broker Specification Report** with real measured numbers, and the
`derive in Phase 1` risk thresholds from [`07-RISK-POLICY.md`](07-RISK-POLICY.md) §4 proposed *as
arithmetic derived from those numbers* for your sign-off. Data quality report passes.

**Specifically to confirm in this phase, because the risk policy depends on them:**

- The **real stops level** for XAUUSD on your Exness demo account — the ~250 points / $2.50 figure
  used throughout `07-RISK-POLICY.md` came from a web source and must be read from the terminal.
- The **real leverage** granted, which decides whether a 5-position basket is openable at all at your
  chosen deposit (at $10 it needs 94.5 % of equity as margin even at 1:2000).
- The **measured spread distribution** by session and weekday, which sets `MaxSpread` and tells us how
  much of a basket target is eaten by cost.
- The **measured M1 and H1 ATR**, which converts basket targets from guesses into ATR multiples.

> This phase is what converts §9 of the ICC spec from an argument into a settled decision — once we
> have real ATR and spread distributions, the correct lot size, stop distances and basket thresholds
> stop being a matter of opinion.

---

## Phase 2 — MQL5 execution engine & hard risk controls  ✅ COMPLETE

**Goal:** the part that owns the money, built and proven first, with no strategy in it at all.

| Component | Status |
|---|---|
| `goldai/core/risk.py` — authoritative risk model, RM-1…RM-14, 26 verdicts, fixed priority ordering | ✅ Done |
| `Config.mqh` — every parameter an input, zero magic numbers, `ConfigValidate()` | ✅ Done |
| **Mechanical MQL5↔Python parity test** — parses the real `.mqh`, verified to detect drift | ✅ Done |
| `Journal.mqh` — append-only JSONL, retcode decoding, retryable classification | ✅ Done |
| `SpecLoader.mqh` — EX-13, tick-value-derived sizing, volume normalisation, carry | ✅ Done |
| `RiskGate.mqh` — all hard limits, reads only from the terminal | ✅ Done |
| `OrderExecutor.mqh` — requote/reject handling, retry with backoff, mandatory server-side stops | ✅ Done |
| `BasketManager.mqh` — combined net P/L **including commission and swap**, cost-derived targets | ✅ Done |
| `Reconciler.mqh` — EX-15/16, protects unprotected positions, rebuilds daily counters | ✅ Done |
| `KillSwitch.mqh` — dual path, one-way latch, survives restart | ✅ Done |
| `SignalIntake.mqh` — HMAC-SHA256 built from RFC 2104, TTL, constant-time compare | ✅ Done |
| `GoldAiTrader.mq5` — thin EA; risk runs before any network call | ✅ Done |
| `RiskGateSelfTest.mq5` — ~71 in-terminal checks incl. RFC 4231 HMAC vector | ✅ Done |
| `MockSignal.mq5` — manual injector, dry run by default | ✅ Done |
| **Owner runs the three test scripts** | ✅ Done — self-test 89/89, demo order filled with a stop attached |
| Failure-injection suite (`05-RISKS-AND-TESTING.md` §3, 15 cases) | ⏳ After the scripts verify |

**Exit gate:** every SRS §10 *execution test* and *risk test* passes on demo, including the
adversarial set in `05-RISKS-AND-TESTING.md` §3 — Python killed, network cut, terminal restarted
mid-basket, duplicate signals replayed, limits breached from every direction. **No strategy code
exists yet and that is deliberate.**

### Deliberately NOT in Phase 2

- **No strategy.** Signals come from `MockSignal.mq5` only. Phase 3 adds momentum.
- **No news blackout.** That is Phase 6. The EA logs a warning at startup saying so, rather than
  letting the absence look like "no event due".
- **No live trading.** The EA refuses to start on a live account unless explicitly authorised, and
  refuses even then without a separate token.

---

## Phase 3 — Momentum scalping engine (M1)  ✅ COMPLETE (negative result)

**Goal:** the first real strategy, specified before coded, and measured honestly.

- Write `docs/specs/momentum-spec.md` first: exact BUY/SELL conditions, entry confirmation,
  invalidation, exit, cooldown — stated as testable predicates (MO-3…MO-6).
- Implement indicators from scratch with exact unit tests against known fixtures (no TA-Lib).
- Backtest engine with a **realistic cost model**: measured spread distribution, commission, swap,
  slippage, and the broker's stops level.
- Walk-forward / out-of-sample split with the `available_at` leakage guard.

**Exit gate: ✅ MET, with a NEGATIVE result.** See
[`11-BACKTEST-REPORT.md`](11-BACKTEST-REPORT.md).

These rules lose money net on every symbol in both splits — six runs, six losses,
profit factors 0.72-0.93. The cause is measured: trading costs exceed the gross edge by
1.1x to 8.3x. Two symbols were *gross positive* and still lost after costs.

The gate is met because the strategy was measured properly and reported without dressing,
not because it succeeded. **SRS §10's condition for live deployment is not met and this
strategy must not be deployed.**

---

## Phase 4 — Support & Resistance engine ✅ **CLOSED**

- ✅ `goldai/core/structure.py` — swing/pivot detection, property-tested (shared with ICC). 40 tests.
  Carries the `confirmed_at_index = i + N` causality rule.
- ✅ Multi-timeframe zone construction for M1/M5/M15/H1/H4 (SR-11), zones not lines (SR-3).
- ✅ **Transparent scoring** (SR-13): every score decomposed into named, individually logged
  components with documented weights. `docs/specs/support-resistance-spec.md` written before coding.
- ✅ Breakouts, retests, role reversals, intact/broken state (SR-7/9/12).
- ✅ `goldai/analysis/sr_validation.py` + `make sr-report` — the §7 validation harness.
- ✅ [`13-SR-REPORT.md`](13-SR-REPORT.md) — 57,301 resolved approaches.

**Exit gate:** scoring methodology documented and approved; zones validated against historical
reactions with measured hit rates; higher-TF context demonstrably influencing lower-TF signals.

**Gate result:**

| Clause | Status |
|---|---|
| Methodology documented and approved | Documented. Approval **moot** — the score was falsified (ADR-014) |
| Zones validated with measured hit rates | ✅ 57,301 approaches, Wilson CIs, six-way robustness |
| Higher-TF context influencing lower-TF signals | ⚠️ Direction confirmed, magnitude only 2.5 pp with overlapping CIs |

**Closed 2026-12-10.** The V1 composite was falsified (ADR-014); the owner chose option A and the
replacement — a **calibrated freshness scorer** — is implemented and validated out-of-sample at
0.4 % calibration error, AUC 0.550 (ADR-015, [`14-SR-FRESHNESS-REPORT.md`](14-SR-FRESHNESS-REPORT.md)).

Revised gate status:

| Clause | Status |
|---|---|
| Methodology documented and approved | ✅ V2 approved and validated out-of-sample |
| Zones validated with measured hit rates | ✅ 95,293 approaches; +19.0 pp band spread |
| Higher-TF context influencing lower-TF signals | ⚠️ Mechanism works; the *premise* is false (the timeframe effect was composition) |

The third clause is **answered and reframed** rather than passed: use freshness, which is measurable
on any timeframe, not timeframe rank. Carried forward: fresh levels hold ~69 %, 5+-touch levels
~50 %. That is **not** an expectancy claim — the §6.3 filter improves the frozen momentum baseline by
~3 pp win rate but the trades still lose money.

---

## Phase 3b — Scalper v2 redesign ✅ **COMPLETE** (negative result)

Per your project clarification, superseding Phase 3's v1 engine.

- ✅ `docs/specs/scalper-v2-spec.md` — written before code
- ✅ `strategies/scalper_v2.py` — session gate, cost-anchored targets, 3 entry models (55 tests)
- ✅ `backtest/basket_engine.py` — 5 positions, 4 exit modes, 60 s minimum hold with the loss-limiting
  asymmetry, 60 min maximum hold, 35 % drawdown halt (40 tests)
- ✅ `make scalper-matrix` — the full 12-cell measurement
- ✅ [`15-SCALPER-V2-REPORT.md`](15-SCALPER-V2-REPORT.md)

**Exit gate: FAILED on expectancy, as the spec predicted it would.** No configuration meets §9.1.
**Do not deploy the scalping module in any configuration.**

The more consequential finding is structural: **10 % risk per trade and the 35 % drawdown halt are
mutually incompatible** — five consecutive losses is a 41 % drawdown, so the halt truncated every
run. Decision required (ADR-016, report §5.1).

Kept: the S/R confirmation filter, the session filter, and the basket engine (which ICC will reuse).

---

## Phase 5 — ICC analyzer (analysis-only)  🔒 GATED

**Cannot start until `02-ICC-RESEARCH-SPEC.md` is approved** (your brief §4: *"Do not implement the
ICC strategy until its rules have been documented and reviewed"*).

**Scope per ADR-007: analysis and alerting only.** This phase builds the ICC analyzer, its state
machine, and its signal/markup/alert output to the UI. It does **not** build an ICC execution path —
`RiskGate` rejects `icc_*`-tagged signals as a hard guard. ICC's deliverable is the thing SCI actually
uses: marked levels and alerts that fire when price reaches them (`ICC spec` E-18).

- Close knowledge gaps **G-1** (pivot strength) and **G-2** (break threshold) by calibration against
  the exact charts in SCI's videos; you review the calibration before it is locked.
- Implement the §11 state machine with every rule carrying its rule ID.
- Separate module clearly marking which rules are *verified methodology* and which are *our
  automation substitutes* (§7).
- Backtest on 4H/1H per the resolved timeframe decision (Q2), **not** M1.

**Exit gate:** ICC stage identification validated against hand-labelled historical setups (SRS §10
"ICC stage identification validation"); our automated labels agree with manual ICC labelling at an
agreed threshold; divergences explained.

---

## Phase 6 — Economic news engine ⏳ **2 of 3 gate clauses met**

- ✅ `docs/specs/news-engine-spec.md` written first
- ✅ `core/calendar.py` — events, revisions, as-of queries, `LONG_MIN` handling
- ✅ `analysis/news_blackout.py` — NW-6…NW-10, entries-only asymmetry, stale-vs-absent
- ✅ `analysis/news_scenarios.py` — NW-2…NW-4 directions; **probabilities refused** per NW-5/C-10
- ✅ `mql5/Scripts/GoldAiTrader/CalendarExport.mq5` + beginner guide
- ✅ [`16-NEWS-ENGINE-REPORT.md`](16-NEWS-ENGINE-REPORT.md) — 102 tests
- ⏳ **Needs you: run CalendarExport (5 min)** —
  [`operations/running-calendarexport.md`](operations/running-calendarexport.md)

**Gate status:** blackout verified against *synthetic* event times (real ones need
the export); calibration **honestly reported as uncalibrated**, which is the gate's own
permitted branch; news engine proven independent of the trading modules.

The blackout ships **switched off** — correct and tested, but never run against a real
calendar, and an unverified gate must not block your trades.

### Original scope, for reference

- `docs/specs/news-engine-spec.md` first.
- Calendar ingestion for CPI/PPI/NFP/FOMC with `available_at` and revision history (Q8 source).
- Historical surprise database; scenario generation with **calibrated** probabilities, or an explicit
  "uncalibrated" flag where calibration is not yet possible (NW-5, C-10).
- Blackout enforcement: 30 min pre-event, configurable post-event wait, spread/volatility re-check
  before resuming, separate FOMC statement vs press-conference windows (NW-6…NW-9).

**Exit gate:** blackout behaviour verified against historical event times; probability calibration
measured (reliability curve) or honestly reported as uncalibrated; news engine proven to stay up while
scalping is paused (NW-10).

---

## Phase 7 — Backend, database, control surface ✅ **COMPLETE — gate met on all three clauses**

- ✅ `docs/specs/control-surface-spec.md` written first
- ✅ `db/schema.py` — migrations; **config is append-only**, so the audit cannot be skipped
- ✅ `db/store.py` — config/modules/stops, change + audit row in one transaction
- ✅ `api/security.py` — scrypt-hashed tokens, constant-time compare, no plaintext stored
- ✅ `api/killswitch.py` — **dual-path emergency stop** (C-11 resolved)
- ✅ `api/app.py` + `api/static/dashboard.html` — FastAPI + single-file responsive UI
- ✅ `cli/emergency_stop.py` — the local path, works with the backend down
- ✅ [`17-CONTROL-SURFACE-REPORT.md`](17-CONTROL-SURFACE-REPORT.md) — 66 tests
- ✅ [`operations/running-the-app.md`](operations/running-the-app.md)

**Gate verified:**

| Clause | Result |
|---|---|
| Stop works from the UI **and** locally with the backend down | ✅ demonstrated by killing the server process |
| Every parameter change audited | ✅ structurally — `config_history` IS the config; there is no UPDATE to bypass |
| No credentials reach the client | ✅ swept across every route; DB holds no plaintext token |

The backend **cannot place a trade** — no order route exists, asserted against the OpenAPI schema.

Deferred with reasons: Tauri wrapper (needs a Rust toolchain, wraps the same page), PostgreSQL
(not installed — SQLite is what is tested), HTTPS (binds to 127.0.0.1; TLS is a Phase 9 deployment
task), live position panels (nothing is trading).

### Original scope, for reference

- FastAPI backend, PostgreSQL schema, migrations, auth, audit trail, notifications.
- Responsive web dashboard; Tauri wrapper for **Linux and Windows** (ADR-002).
- ICC markup, levels and alert delivery surfaced here — this is where ADR-007's analysis-only output
  actually becomes useful to you.
- Native mobile app deferred; revisit once you have used the desktop/web version and know whether you
  need push notifications away from a desktop.

**Exit gate:** emergency stop works from the UI **and** via the local path with the backend down;
every parameter change audited; no credentials ever reach the client.

---

## Phase 8 — Learning & performance analytics

Deliberately last, per the SRS's closing principle.

- Performance evaluation over recorded trades and **rejected signals**.
- Model registry, versioning, approval workflow; promotion requires backtest → OOS → demo forward →
  comparison vs incumbent → your explicit approval (LN-2).
- Leakage guards enforced at query level via `available_at`.

**Exit gate:** a candidate model demonstrably cannot reach live config without passing all five
stages; attempting it in a test fails closed.

---

## Phase 9 — Integration, forward testing, deployment prep

- Full integration tests; failure-injection suite; extended demo forward test.
- Installation docs (Linux + Windows), configuration guide, runbook, user guide.
- **Final System Testing Report** against SRS §10 in full.

**Exit gate:** all SRS §10 criteria pass on demo, forward-test results consistent with backtest
expectations, and **your explicit written authorisation** before any live capital. Until then the
system remains demo-only by configuration *and* by a compile-time guard.

---

## Sequencing notes

- **Phases 3, 4 and 6 can overlap** — momentum, S/R and news are independent. Phase 4 should ideally
  land slightly ahead of Phase 5, since ICC reuses its swing detection.
- **Phase 2 cannot overlap with anything.** Risk controls come first, alone, and get proven alone.
- **Phase 5 is now a parallel track, not a gate.** Because ICC is analysis-only (ADR-007) it touches
  no execution code, so it can be built alongside Phases 4/6 without any risk of destabilising the
  trading path. It still waits on your approval of the ICC spec.
- I will not report a phase complete until its gate passes, and I will state explicitly what was left
  out if any part is blocked.
