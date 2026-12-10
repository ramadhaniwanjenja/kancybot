# SRS Analysis — Understanding, Requirements Inventory, Conflicts

Version 0.2 · 2026-12-09 (conflicts resolved)
Source of truth: *GOLD AI TRADER — Software Requirements Specification v1.0* (Google Doc, read in full)

---

## 1. Workspace inspection (Phase 1, first task)

```
/home/kancy/projects/KancyGold/
└── (empty — no files, no git repository)
```

**Finding:** the workspace is empty. There is no existing code, no dependency manifest, no git repo,
and therefore nothing to preserve, inherit, or avoid overwriting. Development rule §11.2 ("inspect
before creating") is satisfied; rule §11.1's concern about overwriting existing files does not apply.

The only files now present are the documents in `docs/` produced by this analysis, plus the research
transcripts in `docs/research/transcripts/`. **No application code has been written.**

✅ Git initialised and these documents committed as the Phase 0 baseline, so model versions,
parameter changes and strategy revisions are traceable from here on (SRS §6 requires traceability).
Remote: `github.com/ramadhaniwanjenja/kancybot`.

---

## 2. My understanding of the project

GOLD AI TRADER is a **risk-first automated XAUUSD trading system**, not a signal generator. The
defining design property — stated in the SRS three separate times (§6.2 Step 8, §8, §9) — is that
**MQL5 holds final authority over execution and risk**, and Python is an advisory intelligence layer
that can fail without endangering the account.

Read as a whole, the SRS describes **three loosely-coupled products** that happen to share a data
model:

1. **An execution engine** (MQL5/MT5) — deterministic, offline-capable, owns the money.
2. **An analysis service** (Python) — momentum, ICC, S/R, news, learning. Advisory only.
3. **A control & monitoring surface** — SRS §7 calls for start/stop, configuration, live monitoring,
   history and an always-available emergency stop.

Three analytical modules sit inside (2): the **Automated Scalping Engine** (M1 momentum), the
**Strategy Analyzer** (ICC + momentum analysis + S/R), and the **News Prediction Engine**
(CPI/PPI/NFP/FOMC). Module 1 trades; Modules 2 and 3 inform and restrict it.

The success criterion in the SRS is explicitly *not* profit: §6.5 states the system "must always
prioritize capital protection over opening new positions or pursuing additional profits", and §10
requires demonstrated out-of-sample performance before live deployment, while stating profitability
is not guaranteed. I will hold the project to that standard.

### 2.1 What I read as the system's real spine

Everything hangs off this invariant chain, in priority order:

```
Emergency stop  >  MQL5 hard risk limits  >  Daily loss limit  >  Basket limits
                >  News blackout  >  Spread/volatility filters  >  Strategy signal
```

A strategy signal is the **weakest** input in the system. Any component above it can veto. I will
enforce this ordering in code structure, not just in documentation.

---

## 3. Requirements inventory

Traceability IDs assigned here will be used in code comments, tests and the final test report so SRS
and implementation stay aligned (your rule §11.18).

### 3.1 Execution & position management (MQL5) — SRS §3.5, §3.6, §6.2 Step 6/7

| ID | Requirement | SRS ref | Notes |
|---|---|---|---|
| EX-1 | Execute BUY and SELL on XAUUSD via MT5 | §3.1, §6.2.6 | |
| EX-2 | Configurable lot size (initial 0.01) | §2, §3.7 | |
| EX-3 | Max 5 simultaneous positions | §3.5, §6.2.8 | Hard limit in MQL5 |
| EX-4 | Max combined volume 0.05 lots | §3.5, §6.2.8 | Hard limit in MQL5 |
| EX-5 | **One directional basket at a time** | §3.5 | ⚠ Conflicts with §2 Hedging + §3.4 — see §4, C-6 |
| EX-6 | Prevent duplicate entries on every tick | §3.5, §6.2.8 | Needs idempotency key per signal |
| EX-7 | Configurable entry frequency / cooldown | §3.5, §3.7 | |
| EX-8 | Individual position tracking + combined basket P/L | §3.5 | |
| EX-9 | Basket close on combined profit target | §3.6 | Must include commission + swap |
| EX-10 | Basket close on combined max loss | §3.6 | Must include commission + swap |
| EX-11 | Basket close on emergency risk condition / user emergency stop | §3.6, §7 | |
| EX-12 | **No martingale, no lot doubling, no uncontrolled grid** | §3.6, §6.2.8 | Explicit prohibition |
| EX-13 | Read broker symbol specs from MT5, never assume | §2, §8 (your brief) | contract size, tick value/size, min lot, volume step, stops level, freeze level, margin, spread, filling mode |
| EX-14 | Handle rejected orders, requotes, broker errors | §9 | |
| EX-15 | Detect disconnections; recover and reconcile open positions after restart | §9 | |
| EX-16 | Avoid duplicate orders after reconnection | §9 | Reconciliation by magic number + comment tag |
| EX-17 | Verify account and symbol compatibility at startup | §9 | Hedging mode, symbol exists, trade allowed |
| EX-18 | Critical risk controls operate with Python unavailable | §8, §6.2.8 | **Architectural invariant** |
| EX-19 | EA must not act on stale signals if Python disconnects | your brief §3.B | Signal TTL required |

### 3.2 Risk management — SRS §3.7, §6.2 Step 8

| ID | Configurable parameter | SRS ref | Initial value |
|---|---|---|---|
| RM-1 | Initial lot size | §3.7 | 0.01 |
| RM-2 | Maximum positions | §3.7 | 5 |
| RM-3 | Maximum combined exposure | §3.7 | 0.05 lots |
| RM-4 | Basket profit target (USD) | §3.7, §12 | **UNSPECIFIED** |
| RM-5 | Maximum basket loss (USD) | §3.7, §12 | **UNSPECIFIED** |
| RM-6 | Daily maximum loss (USD or %) | §3.7, §12 | **UNSPECIFIED** |
| RM-7 | Maximum spread | §3.7, §12 | **UNSPECIFIED** |
| RM-8 | Maximum consecutive losing baskets | §3.7 | **UNSPECIFIED** |
| RM-9 | Maximum daily number of trades | §3.7 | **UNSPECIFIED** |
| RM-10 | Trading session restrictions | §3.7, §12 | **UNSPECIFIED** |
| RM-11 | Entry cooldown | your brief §8 | **UNSPECIFIED** |
| RM-12 | Post-news waiting period | §5.4, §12 | **UNSPECIFIED** |
| RM-13 | Daily loss accounts for **realized AND floating** losses | §3.7 | — |
| RM-14 | On limit breach: stop new trades + follow configured liquidation policy | §3.7 | Policy itself **UNSPECIFIED** |

All ten `UNSPECIFIED` values are listed in SRS §12 "Outstanding Requirements". They are now carried
in [`07-RISK-POLICY.md`](07-RISK-POLICY.md) §4, where each is marked either as a proposed default or
as **derive in Phase 1** — meaning it will be computed from measured broker data (real spread
distribution, real ATR, real stops level, real margin) and brought to you as arithmetic rather than a
guess. Per your rule §11 ("do not hardcode unconfirmed financial thresholds as final settings") none
ships as a silent constant; each is an EA input with its provisional status marked in the config.

**Risk sizing is now decided** (ADR-010): `RiskPercentPerTrade` = **10 % of equity**, configurable
per account, with a pre-flight feasibility check, a basket-level cap and a hard cap. See
[`07-RISK-POLICY.md`](07-RISK-POLICY.md).

### 3.3 Momentum scalping engine — SRS §3.2–§3.4

| ID | Requirement | SRS ref |
|---|---|---|
| MO-1 | Evaluate EMA 9, EMA 21, RSI 14, ATR 14, recent highs/lows, candle momentum, spread, volatility | §3.2 |
| MO-2 | Treat these as **candidates whose effectiveness must be established by historical testing** | §3.2 |
| MO-3 | Precise BUY conditions (momentum, EMA alignment, price action, RSI, spread, volatility, no blackout) | §3.3 |
| MO-4 | Precise SELL conditions (mirror) | §3.4 |
| MO-5 | Documented entry reason; no trade merely because a slot is free | §6.2.6, your brief §6 |
| MO-6 | Entry confirmation, invalidation, exit and cooldown rules | your brief §6 |
| MO-7 | Exact momentum entry/exit rules are **outstanding** | §12 |

### 3.4 Support & Resistance engine — SRS §4.3

| ID | Requirement |
|---|---|
| SR-1 | Identify significant historical swing highs/lows |
| SR-2 | ~~Detect repeated price reactions~~ → **AMENDED**: detect *untested* levels; repeated testing weakens a level |
| SR-3 | Represent **zones** (upper/lower boundaries), not only single lines |
| SR-4 | Classify strong / moderate / weak → **AMENDED**: as measured hold *probabilities* |
| SR-5 | ~~Evaluate number **and quality** of historical reactions~~ → **AMENDED**: number only, inverted; quality measured non-predictive and dropped |
| SR-6 | ~~Weight by timeframe importance~~ → **WITHDRAWN**: the effect was composition, not timeframe |
| SR-7 | Detect broken levels and role reversals |
| SR-8 | Identify nearest support and resistance to current price |
| SR-9 | Detect breakout and rejection conditions |
| SR-10 | Suppress insignificant levels → **AMENDED**: suppress levels measured at a coin flip (5+ touches), not levels with < 2 touches |
| SR-11 | Analyse M1, M5, M15, H1, H4; higher TF gives context to lower TF entries |
| SR-12 | Per zone: boundaries, origin timeframe, strength score, reaction history, last test, intact/broken/retested |
| SR-13 | **Transparent, documented scoring methodology** — no arbitrary scores (your brief §5) |
| SR-14 | Scoring methodology itself is **outstanding** (§12) |

**Status after Phase 4.** All fourteen are implemented and specified in
[`specs/support-resistance-spec.md`](specs/support-resistance-spec.md).

The scoring requirements were measured, falsified
([`13-SR-REPORT.md`](13-SR-REPORT.md)), and then **amended with the owner's
approval** — option A, implemented and validated out-of-sample in
[`14-SR-FRESHNESS-REPORT.md`](14-SR-FRESHNESS-REPORT.md) §7. The five
strikethroughs above are that amendment; **C-15 is closed** by it.

The amendments are not a reinterpretation. SR-2 and SR-5 asserted that repeated
reactions make a level strong; measurement showed the reverse, with a +18.6 pp
out-of-sample gap holding on all four instruments. SR-6's timeframe weighting
turned out to be Simpson's paradox. SR-1, SR-3, SR-7 … SR-9 and SR-11 … SR-14
are unchanged.

### 3.5 Strategy Analyzer output contract — SRS §4.4

Every setup must carry: instrument, analysis timeframe, strategy, directional bias, market
condition, entry zone, stop-loss, take-profit levels, R:R, key S/R zones, ICC stage (where
applicable), setup explanation, confidence score, and invalidation conditions. **The analyzer must
not force a signal when conditions are insufficient** (§4.4) — this is a hard behavioural
requirement and will be an explicit test case.

### 3.6 Economic news engine — SRS §5

| ID | Requirement | SRS ref |
|---|---|---|
| NW-1 | Monitor exactly CPI, PPI, NFP, FOMC | §5.1 |
| NW-2 | Analyse previous, forecast, actual-when-released, historical surprises, expectations, USD and gold implications | §5.2 |
| NW-3 | Pre-release output is **scenarios, not predicted actuals** | §5.2 |
| NW-4 | Output: event, datetime, previous/forecast, bullish/bearish/neutral gold scenarios, scenario probabilities, confidence + data-quality indicators, explanation | §5.3 |
| NW-5 | Probabilities calibrated against history where possible; never presented as guaranteed | §5.3 |
| NW-6 | Stop opening new positions **30 min before** supported high-impact events | §5.4 |
| NW-7 | Continue monitoring and protecting existing positions during blackout | §5.4 |
| NW-8 | Configurable post-release wait, then verify spread and volatility before resuming | §5.4 |
| NW-9 | **Separate blackout settings for FOMC statement vs press conference** | §5.4 |
| NW-10 | News engine stays operational while scalping is paused | §5.4 |

### 3.7 Learning & model governance — SRS §6

| ID | Requirement |
|---|---|
| LN-1 | Record every trade and analytical decision with the full §6 field list |
| LN-2 | New models pass: backtest → out-of-sample → demo forward test → comparison vs incumbent → **explicit approval** |
| LN-3 | **No silent change of trading rules during live operation** |
| LN-4 | Model versioning; no auto-deployment of unvalidated models |
| LN-5 | Prevent look-ahead bias and data leakage (your brief §9) |
| LN-6 | No uncontrolled self-modification |

### 3.8 Control surface — SRS §7

Start/stop, automatic vs analysis-only mode, strategy selection, lot size, basket P/L config, daily
risk config, news blackout config, session config, live positions, current basket P/L, daily
performance, trade history, news predictions, S/R levels, ICC results, connection status, and an
**always-accessible emergency stop**.

### 3.9 Reliability & security — SRS §9

Validate every trade request pre-execution; handle rejects/requotes; detect disconnections; recover
and reconcile after restart; no duplicate orders after reconnect; protect broker credentials; log
execution errors; verify account/symbol compatibility; never depend on the AI service for emergency
risk enforcement.

### 3.10 Acceptance criteria — SRS §10

Execution tests, risk tests, strategy tests and performance tests are enumerated in §10 and are
adopted verbatim as the acceptance gate. Nothing goes live until all pass and out-of-sample performance
is demonstrated.

---

## 4. Conflicts, ambiguities and gaps requiring your decision

These are the items where two readings would produce materially different software.
**All blocking items are now resolved** — see [`DECISIONS.md`](DECISIONS.md) for the reasoning behind
each, and [`OPEN-QUESTIONS.md`](OPEN-QUESTIONS.md) for what remains.

| ID | Issue | Detail | Status |
|---|---|---|---|
| **C-1** ✅ | **ICC source mismatch** | SRS §4.2 specifies "ICC Strategy – Trades by SCI". Your three links are from **Koddz** (`@tradesbykoddz`), a different educator teaching ICC. Their rules differ in entry timeframe, target selection, and the "original creator" invalidation. | **Resolved:** SCI is the methodology of record; Koddz's variants configurable ([ADR-005](DECISIONS.md)) |
| **C-2** ✅ | **ICC timeframe vs M1 scalping** | SRS mandates M1 (§2) but ICC as taught is 4H markup / 1H entry yielding ~1 trade/week. These are different products. | **Resolved:** ICC is **analysis-only**; M1 momentum is the sole executing strategy ([ADR-007](DECISIONS.md)) |
| **C-3** ✅ | **$100 account cannot carry ICC risk** | At 0.01 lot (the broker minimum) a structurally-correct ICC stop of $20–40 risks **20–40 % of a $100 account**. There is no smaller size available. | **Resolved by ADR-007** — ICC never sizes a position. Momentum sizing remains Q4. |
| **C-4** ✅ | **Desktop vs mobile** | SRS §7 + your brief §3.D specify an **Android + iOS mobile app**. Your closing message asks for **Linux and Windows** versions. These are different platforms and different amounts of work. | **Resolved:** responsive web + Tauri desktop (Linux/Windows); native mobile deferred, not cancelled ([ADR-002](DECISIONS.md)) |
| **C-5** ✅ | **MT5 + Python on Linux** | The official `MetaTrader5` PyPI package ships **only `win_amd64` wheels** (verified: v5.0.6231, nine wheels, all `win_amd64`). MT5 itself runs on Linux only under Wine, via MetaQuotes' own script. Python→MT5 on Linux requires a Wine bridge. This shapes the whole architecture. | **Resolved:** split deployment — Linux native throughout, MT5 + EA on a Windows VPS, no Wine in the money path ([ADR-001](DECISIONS.md)) |
| **C-6** ✅ | **"One directional basket" vs Hedging + both directions** | §3.5 says "one directional basket at a time", but §2 sets Hedging mode and §3.3/§3.4 define both BUY and SELL. Does this mean (a) all basket positions share one direction and no opposite basket may open until it closes, or (b) simultaneous long and short baskets are permitted? Reading (a) is the safer interpretation. | **Resolved:** reading (a) — one directional basket at a time; opposing baskets off by default ([ADR-006](DECISIONS.md)) |
| **C-7** ✅ | **Basket granularity vs thresholds in whole dollars** | At the 0.05-lot cap, **$1 of gold movement = $5.00 P/L = 5 % of a $100 account**. Whole-dollar basket targets correspond to sub-dollar gold moves and will trigger on noise. Round-trip spread on a full 5-position basket is ~$0.75–$2.00. | **Resolved:** thresholds expressed in ATR / % of equity with the USD equivalent displayed; values derived from measured broker data in Phase 1 ([`07-RISK-POLICY.md`](07-RISK-POLICY.md) §4) |
| **C-8** | **Duplicate section numbering in the SRS** | There are two sections numbered **§6** ("Learning and Performance Improvement" and "System Working Flow"). Cosmetic, but I will renumber the second to §6B in all traceability references to avoid ambiguity. | Non-blocking, flagging only |
| **C-9** ✅ | **Economic calendar data source unspecified** | MT5's built-in calendar is broker-dependent, not guaranteed present, and **is not available in the Strategy Tester historically**, so news-aware backtests need an external historical calendar. §5.2 also requires *historical surprise* data. No source named. | **Resolved:** MT5 calendar archived to our DB + BLS + FRED; MQL5 calendar confirmed unavailable in the Strategy Tester (error 4014), so news-aware backtests run against our own archive ([ADR-009](DECISIONS.md)) |
| **C-10** | **"Confidence score" and "scenario probabilities" undefined** | §4.4 and §5.3 require numeric confidence/probabilities. Without a defined, calibrated basis these become decorative numbers — which §5.3 itself forbids ("calibrated against historical data where possible"). I will not emit a number I cannot justify; I will instead emit component sub-scores plus an explicit calibration status. | Non-blocking, design decision |
| **C-11** | **Emergency stop "accessible at all times"** | If the control surface is a mobile/desktop app talking to a backend, and the backend or network is down, the emergency stop is not accessible. Needs a second, local path (EA-level kill switch file / MT5 global variable) that works with no network. | Non-blocking, I will design both paths |
| **C-12** | **Hedging + basket + MT5 netting assumptions** | Basket accounting must be correct under Hedging (independent tickets). Also note Exness XAUUSD has a non-zero **stops level** (reported ~250 points = $2.50) which sets a floor on SL/TP distance — must be read live, and will reject some tight scalp stops outright. | Non-blocking, will handle in EX-13 |
| **C-13** | **"Learning system" scope is open-ended** | §6 and your brief §9 describe model training but name no target variable, no model family, and no acceptance metric. Building this before the execution engine is validated would be premature — the SRS's own closing principle agrees ("Add AI learning only after the core execution and risk-management engine has been validated"). I will defer it to Phase 6 and specify it then. | Non-blocking, deferring per SRS |
| **C-14** | **No stated handling of XAUUSD weekend/24-7 symbols** | Exness offers both `XAUUSD` and a 24/7 variant. Symbol name and trading hours must be resolved from the terminal, not assumed. | Non-blocking, covered by EX-13 |
| **C-15** | **SR-2/SR-5's premise is contradicted by the data** | SRS §4.3 requires ranking levels by repeated reactions, and treats more reactions as stronger. Measured over 57,301 approaches ([`13-SR-REPORT.md`](13-SR-REPORT.md)), the opposite holds: a fresh untested level holds 69.0 % of the time, a level with 5+ touches 49.9 %, consistently on every timeframe and under six robustness variants. The engine is implemented exactly as specified and the score is **suspended, not inverted** — reversing an approved requirement is the owner's call (rule §11.18). | ✅ **RESOLVED 2026-12-10** — owner chose option A. SR-2/4/5/6/10 amended; see [`14-SR-FRESHNESS-REPORT.md`](14-SR-FRESHNESS-REPORT.md) §7 |

---

## 5. Technical dependencies

### 5.1 Hard external dependencies

| Dependency | Purpose | Platform constraint |
|---|---|---|
| MetaTrader 5 terminal | Execution, market data, symbol specs | Windows native; **Linux via Wine only** (MetaQuotes official script; Ubuntu/Debian/Mint/Fedora; Wine 11.x, not 10.0) |
| MQL5 compiler (MetaEditor) | Build the EA | Ships with MT5 |
| Exness demo account (Hedging) | Broker venue | Account specifics must be read live |
| `MetaTrader5` Python package | Python↔MT5 bridge | **Windows x64 wheels only** (verified on PyPI) |
| Economic calendar data | News engine + news-aware backtests | Source undecided — C-9 |

### 5.2 Python stack (proposed, minimal — your rule §11.7)

Core: `pandas`, `numpy`, `pydantic` (validate every input and API response per §11.8),
`SQLAlchemy` + `alembic`, `fastapi` + `uvicorn`, `httpx`, `structlog`.
Testing: `pytest`, `pytest-cov`, `hypothesis` (property tests for structure detection).
ML (Phase 6 only, not before): `scikit-learn`. No deep-learning stack unless justified by evidence.

Deliberately **not** proposing: TA-Lib (C build friction; indicators here are few and trivial to
implement and unit-test exactly), any broker SDK beyond MT5, any paid data vendor before you approve
cost.

### 5.3 Database

**PostgreSQL** for the backend (concurrent writers, real types, partitioning for tick/candle data),
with **SQLite** as the local/offline option for single-machine development and for the EA-side
journal. Full schema proposal in `03-ARCHITECTURE.md` §5.

### 5.4 Control surface

Decision pending (C-4 / Q5). Candidates compared in `03-ARCHITECTURE.md` §6.

---

## 6. What I will NOT do

Stated explicitly so you can hold me to it:

- I will not write ICC code until `02-ICC-RESEARCH-SPEC.md` is approved by you.
- I will not invent ICC rules or present my automation substitutes as SCI's methodology — §7 of that
  document separates them.
- I will not report a backtest result, win rate or profit factor that I have not actually produced
  from real data, and I will not describe any strategy as profitable without out-of-sample evidence.
- I will not place a live trade, or configure anything to place one, without your explicit written
  authorisation. Demo only.
- I will not hardcode any of the ten `UNSPECIFIED` risk thresholds as final values.
- I will not silently change an approved requirement; changes go through `OPEN-QUESTIONS.md`.
