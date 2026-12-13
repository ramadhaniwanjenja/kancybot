# Architectural Decision Record

Every architectural decision gets an entry here: what was decided, why, what was rejected, and what
would make us revisit it. Entries are append-only; superseded decisions are marked, not deleted.

Format: `ADR-nnn · date · status (Proposed | Accepted | Superseded by ADR-nnn)`

---

## ADR-000 · 2026-12-09 · Accepted

**Decision:** Specifications and research precede implementation. No ICC code is written until
`02-ICC-RESEARCH-SPEC.md` is approved by the project owner.

**Why:** Project brief §4 requires it explicitly, and the ICC rules are only knowable from
third-party educational material — guessing them would produce code that looks right and trades
wrong.

**Rejected:** Starting with the EA and backfilling the strategy spec. Rejected because the risk
parameters depend on which strategy and timeframe we are actually trading (see ICC spec §9).

**Revisit if:** never — this one is structural.

---

## ADR-001 · 2026-12-09 · Accepted (owner decision)

**Decision:** **Split deployment.** All analysis engines, backtesting, the FastAPI backend,
PostgreSQL and the UI run **natively on Linux**. The MT5 terminal and the `GoldAiTrader` EA run on a
**Windows VPS**. They communicate over HTTPS with HMAC-signed, TTL-stamped signal envelopes.

**Why:** The official `MetaTrader5` Python package publishes only `win_amd64` wheels (verified: PyPI
v5.0.6231, nine wheels, all Windows), and MT5 runs on Linux only under Wine. Splitting keeps the one
Windows-coupled component where MetaQuotes actually supports it, keeps 95 % of the codebase
Linux-native as the owner requested, and puts **no Wine bridge in the money path**. A VPS also
supplies the 24/5 uptime that M1 trading requires regardless of platform.

**Rejected:** (b) All-Linux with MT5 under Wine plus a Wine+RPC Python bridge — workable for demo, but
places a third-party bridge between Python and live orders. (c) All-Windows — gives up the
Linux-native workflow the owner asked for.

**Revisit if:** MetaQuotes ships a supported native Linux terminal, or a Linux wheel for the Python
package appears.

---

## ADR-002 · 2026-12-09 · Accepted (owner decision)

**Decision:** Control surface is a **responsive web dashboard** served by the backend, wrapped as a
**Tauri desktop app for Linux and Windows**. Native Android/iOS apps are **deferred**, not cancelled.

**Why:** One codebase satisfies the owner's Linux + Windows request natively and still gives phone
access via the browser. The backend API is identical for all clients, so a native mobile app can be
added later without touching it. Tauri over Electron for a far smaller footprint.

**Rejected:** Desktop-only (no phone access); desktop + native mobile now (an extra phase and two
more toolchains before the trading engine is even validated); mobile-only (contradicts the owner's
platform request).

**Supersedes:** SRS §3.D / §7's mobile-app requirement **as the first deliverable**. The requirement
itself remains on the roadmap — this is a sequencing decision, recorded so the SRS and implementation
stay aligned.

**Revisit if:** the owner needs push notifications away from a desktop, which is the main thing a
native mobile app buys us.

---

## ADR-005 · 2026-12-09 · Accepted (owner decision)

**Decision:** **SCI (`@tradesbysci`) is the ICC methodology of record.** Koddz's variants are
implemented as **configurable alternatives** so both can be tested against the same historical data.

Consequently (resolving Q2): **4H markup + 1H entry**, per SCI's *MY ICC UPDATE*, is the default;
15M/30M entry remain selectable options for A/B testing rather than for argument.

**Why:** SCI is the originator of ICC and the educator the SRS names. The owner's supplied videos were
from Koddz, a different educator — flagged, researched, and attributed separately rather than
conflated.

**Rejected:** Koddz as the standard (not who the SRS names, and his videos omit the no-trade-zone
precondition and the "original creator" invalidation that are central to SCI's version).

**Revisit if:** the owner supplies primary SCI material (paid course, Telegram) that contradicts the
public videos.

---

## ADR-007 · 2026-12-09 · Accepted (owner decision)

**Decision:** **ICC is analysis-only.** It produces signals, chart markup, levels and alerts. It does
**not** place trades. The M1 momentum engine is the only executing strategy.

**Why:** ICC's structurally-correct stops are $20–40 on XAUUSD, which is 20–40 % of a $100 account at
the broker-minimum 0.01 lot (1 oz; $1 of gold movement = $1.00 P/L). No smaller lot exists, so the
risk cannot be sized down. Separately, ICC produces ~1 setup per week against an SRS that specifies
M1 scalping. Analysis-only resolves both at once — and matches how SCI himself operates, trading
manually off alerts (`ICC spec` E-18).

**Rejected:** (b) separate larger account — two engines to validate instead of one, premature.
(c) same account with a capped risk-per-trade — the cap would refuse most structurally-correct setups,
producing a crippled version of the method. (d) dropping M1 for ICC — departs from SRS §2/§3.

**Consequence for the roadmap:** Phase 5 builds the ICC *analyzer* and its signal/alert output, not an
ICC execution path. The `RiskGate` will reject any ICC-sourced signal by strategy tag, as a hard
guard rather than a convention.

**Revisit if:** the owner moves to an account size that can carry ICC stops at 0.01 lot — roughly
$800–2,000 for 2 % risk per trade at a $20–40 stop.

---

## ADR-003 · 2026-12-09 · Accepted (default, owner delegated)

**Decision:** Python→MQL5 transport is **HTTPS via MQL5 `WebRequest`**, carrying an **HMAC-signed,
TTL-stamped** signal envelope. Python never places an order.

**Why:** Native to MQL5, TLS by default, works across machines (required by ADR-001's split
deployment), and needs no unmanaged DLL. Polling latency of ~100 ms–1 s is irrelevant at ICC
timeframes and acceptable for M1 given the EA's local momentum pre-filter (ADR-011).

**Rejected:** Python driving orders through the `MetaTrader5` package (violates P1 — puts Python in the
money path, and is Windows-only). ZeroMQ/named pipes via DLL (requires "Allow DLL imports", a security
hole, for latency we do not need). Shared files (kept **only** as the local kill-switch path).

---

## ADR-004 · 2026-12-09 · Accepted (default, owner delegated)

**Decision:** **PostgreSQL** for the backend; **SQLite** for local development and the EA-side journal.

**Why:** Concurrent writers, real timestamp/numeric types, and partitioning for candle and tick data.
SQLite keeps single-machine development and offline backtesting frictionless.

---

## ADR-006 · 2026-12-09 · Accepted (owner delegated: "do what's best")

**Decision:** **One directional basket at a time.** All positions in a basket share a direction, and
no opposite-direction basket may open until the current one has closed. Hedging mode is used for its
independent position tickets, not to run simultaneous long and short baskets. Resolves Q7.

**Why:** SRS §3.5 says "one directional basket at a time" explicitly; §2's Hedging requirement is
about ticket handling, not about netting-off opposing exposure. Simultaneous opposing baskets would
also make "combined basket P/L" ambiguous, which is the quantity every basket exit rule in §3.6
depends on — and would pay spread twice to hold a net-flat position.

**Rejected:** Simultaneous long and short baskets. Available later as a config flag if you want it,
but off by default and not in the validated path.

**Revisit if:** you want to hedge an open basket rather than close it.

---

## ADR-009 · 2026-12-09 · Accepted (owner delegated)

**Decision:** Economic calendar data comes from a **hybrid** of three free sources. Resolves Q8.

| Source | Role | Verified |
|---|---|---|
| **MT5 built-in calendar** (`CalendarValueHistory`, `CalendarValueLast`) | Primary live source: event schedule, `prev_value`, `revised_prev_value`, `forecast_value`, `actual_value`, importance level. Archived continuously into `news_events` with `available_at`. | ✅ `MqlCalendarValue` confirmed to carry all four value fields plus `HasForecastValue()`/`HasActualValue()` helpers; `ENUM_CALENDAR_EVENT_IMPORTANCE` provides a HIGH tier for filtering |
| **BLS public API v2** (`api.bls.gov`) | Authoritative historical actuals and revisions for CPI, PPI, NFP | ✅ Tested live, no API key required, returned CPI-U series successfully |
| **FRED** (`api.stlouisfed.org`) | Cross-check and macro context (PAYEMS, fed funds target) | ✅ Reachable; requires a **free** API key |

**Why:** Free, no licence risk, no vendor commitment made on your behalf, and the MT5 calendar is
already present in the terminal we are running. BLS and FRED are the issuing authorities, so they are
the most reliable possible source for actuals.

**Critical constraint this works around:** MQL5 calendar functions **do not work in the Strategy
Tester** — they return error 4014 `FUNCTION_NOT_ALLOWED` because they need a live server connection.
This is why the architecture archives calendar data into our own database as it arrives: news-aware
backtesting runs in the **Python** engine against our archive, never against the MT5 calendar.

**Declared gap — historical consensus forecasts.** BLS and FRED publish *actuals*, not the consensus
*forecast* that existed beforehand. Forecast history is what commercial vendors sell. Consequences,
stated plainly rather than papered over:
- **Going forward**, forecasts are captured from the MT5 calendar as events approach, so our own
  forecast history accumulates from the moment this is deployed.
- **Backwards**, pre-deployment surprise analysis (SRS §5.2 "historical surprises") will be limited by
  whatever forecast history the broker's calendar feed exposes. Where forecast data is missing, the
  surprise metric is reported as **unavailable**, not estimated.
- If you later want deep forecast history, that needs a paid vendor and I will bring you options with
  licence terms and pricing rather than commit the cost.

**Revisit if:** calibrated scenario probabilities (SRS §5.3) turn out to need more forecast history
than we can accumulate.

---

## ADR-010 · 2026-12-09 · Accepted (owner decision)

**Decision:** **`RiskPercentPerTrade` = 10 % of equity by default, configurable per account.** Any
deposit amount is accepted. Resolves Q4.

**AMENDED 2026-12-09:** starting deposit is **$100**, not $10. The owner initially specified $10, was
shown that the broker's minimum stop costs more than a $1.00 risk budget allows on gold and oil, and
chose $100. At $100 all four instruments are feasible at a genuine 10 % risk — verified, see table
below. The guards remain in place regardless, because they are what makes any deposit size safe.

| Symbol | Budget | Usable stop | Costs | Implied risk | At $100 |
|---|---|---|---|---|---|
| XAUUSD | $10.00 | $2.50 | $2.50 | 2.5 % | ✅ feasible |
| USOIL | $10.00 | $0.30 | $3.00 | 3.0 % | ✅ feasible |
| BTCUSD | $10.00 | $80.00 | $0.80 | 0.8 % | ✅ feasible |
| USTEC | $10.00 | 4.0 pts | $0.20 | 0.2 % | ✅ feasible |

This also restores agreement with SRS §2, which specified $100 from the start.

Accompanied by three engineering guards, added because the arithmetic requires them:

1. **Pre-flight feasibility check** — if `equity × risk%` is below the cost of the broker's minimum
   stop, the EA **refuses to trade** and reports the minimum deposit that would work at the configured
   risk %. It never silently widens the stop or oversizes the lot.
2. **`MaxBasketRiskPercent`** (proposed default 20 %) — a separate portfolio-level cap, so 5 positions
   at 10 % each cannot put 50 % of equity at risk.
3. **`RiskPercentHardCap`** (proposed default 25 %) — prevents a mistyped risk figure.

**Why guards are needed rather than just the number:** 10 % of $10 is $1.00 of risk, which at 0.01 lot
(1 oz) means a $1.00 stop = 100 points. Exness's XAUUSD stops level is ~250 points ($2.50), so the
*tightest stop the broker allows* already risks **25 %** of a $10 account. Minimum viable equity at
10 % risk is **$25** arithmetically, **~$50** with headroom for spread and slippage. Separately, a full
5-position basket is $18,900 notional, needing 94.5 % of a $10 account as margin even at 1:2000 — so
$10 supports about one position, not five. Full workings in
[`07-RISK-POLICY.md`](07-RISK-POLICY.md) §2.

**Owner was advised** that a $100 demo start (as SRS §2 already specifies) keeps 10 % risk comfortably
above the broker's floor and supports the required 5-position basket. The decision on starting amount
remains the owner's; the guards ensure a small account fails safe and explains itself rather than
behaving dangerously.

**Rejected:** Silently reducing the effective risk % to fit the broker floor (hides the problem);
silently widening the stop (changes the strategy without saying so); blocking small deposits outright
(contradicts the owner's explicit instruction that any amount be accepted).

---

## ADR-011 · 2026-12-09 · Accepted (default, owner delegated)

**Decision:** The EA runs a **local momentum pre-filter** and uses Python for **confirmation**, rather
than waiting on Python for every entry decision. Resolves Q11.

**Why:** Satisfies M1 latency without putting a network round-trip on the critical path, and keeps the
EA useful when Python is unavailable (P2) — it simply stops confirming, and therefore stops entering,
rather than stalling. Risk checks always run locally and first.

---

## ADR-012 · 2026-12-09 · Accepted (owner decision)

**Decision:** The system trades **four instruments across four asset classes** — gold (`XAUUSD`),
oil (`USOIL`), bitcoin (`BTCUSD`) and nasdaq (`USTEC`) — not XAUUSD alone.

**Supersedes:** SRS §2's "Trading instrument: XAUUSD" and the single-instrument assumption running
through §3–§5. Recorded as a scope change so the SRS and implementation stay aligned (dev rule
§11.15, §11.18).

**Why it is more than a config change:** $1 of price movement at the broker minimum lot is worth
**$1.00** on gold, **$10.00** on oil, **$0.01** on bitcoin and **$0.05** on nasdaq. Minimum lots
differ (nasdaq is 0.05, not 0.01). Trading hours differ (bitcoin is 24/7; nasdaq gaps over the cash
close). ATR in price terms spans four orders of magnitude. Any absolute price threshold is therefore
wrong for at least three of the four.

**Consequences built into the design:**

1. **No absolute price thresholds anywhere.** Every threshold is an ATR multiple or a % of equity,
   with the currency value displayed (`docs/08-INSTRUMENTS.md` §6).
2. **Symbol resolution by pattern, not literal.** Exness suffixes symbols per account type
   (`XAUUSDm`, `BTCUSD.r`); `SpecDump.mq5` resolves each pattern against the broker's real symbol
   list and reports every candidate (risk P-8).
3. **Per-symbol feasibility gate.** Assessed at startup and before every signal; infeasible symbols
   are refused with a cited reason rather than traded at the wrong risk.
4. **Tick-value-derived sizing, not contract-size-derived.** `USTEC` reports contract size 1 while
   `USTEC_x100` reports 100. Deriving exposure from `contract_size` alone would misprice index risk by
   100x, so `value_per_price_unit()` uses the broker's tick value instead.
5. **Portfolio-level risk cap.** Four symbols at 10 % each is up to 40 % of the account at risk, and
   gold/nasdaq/bitcoin can fall together on one dollar move. A `MaxPortfolioRiskPercent` cap is
   enforced independently of per-trade risk.
6. **One basket per symbol** (assumption Q19) — a basket spanning instruments makes "combined basket
   P/L" in SRS §3.6 meaningless.

**Declared gap — oil has no news coverage.** SRS §5.1 limits the news engine to CPI/PPI/NFP/FOMC,
which are USD macro events. Oil's scheduled drivers are **EIA weekly inventories** and **OPEC+
meetings**, neither of which is in the SRS. The blackout will apply to all four symbols (a CPI print
spikes spreads everywhere), but oil will not be protected from EIA or OPEC events. Extending coverage
is a clean change to the same machinery but alters SRS §5.1, so it needs an owner decision — raised
again at Phase 6, tracked as Q21.

---

## ADR-013 · 2026-12-09 · Accepted · **clarifies, does not change, ADR-001**

**Decision:** The **application ships for both Linux and Windows**, as the owner requested. Two
deployment modes are supported and both are documented:

| Mode | Who it is for | MT5 runs | Status |
|---|---|---|---|
| **A — Split** (default) | Linux development, VPS for uptime | Windows VPS | ✅ Primary, validated for live |
| **B — All-Linux** | One machine, no VPS | Linux under Wine | ✅ Supported and documented; demo-first |

**Why this clarification exists:** ADR-001 chose split deployment, which the owner reasonably read as
"so it is a Windows app". It is not. To be explicit about what ships on each platform:

| Component | Linux | Windows |
|---|---|---|
| Desktop control app (Tauri) | ✅ native | ✅ native |
| Web dashboard | ✅ | ✅ |
| Analysis engines (momentum, S/R, ICC, news) | ✅ native | ✅ native |
| Backtesting engine | ✅ native | ✅ native |
| Backend API + PostgreSQL | ✅ native | ✅ native |
| MQL5 EA | ✅ (inside the terminal) | ✅ (inside the terminal) |
| **MT5 terminal** | ⚠ via Wine (MetaQuotes' own script) | ✅ native |

So **every component we write runs natively on both**. The single exception is MetaQuotes' terminal,
which is their constraint, not a choice we made — and even that runs on Linux through MetaQuotes'
officially documented Wine path.

**What changes in the plan:** `goldai/gateway/mt5_wine.py` is promoted from "optional, best-effort"
to **a supported deliverable**, with `deploy/linux/` carrying the Wine setup (Wine 11.x; 10.0 is
unsupported by MetaQuotes) and a documented install runbook. Mode A remains the recommendation for
*live* trading because a VPS gives 24/5 uptime that M1 trading needs regardless of operating system —
that is an uptime argument, not a platform one.

---

## ADR-014 · 2026-12-10 · Accepted (measurement) · **awaiting owner decision on the consequence**

**Title:** The S/R strength score is suspended, not inverted, after being falsified.

**Context:** `specs/support-resistance-spec.md` §0 committed in advance to a falsifiable claim: a
zone's score must predict how often price actually reacts there. The engine was built to that spec
and the §7 validation run over **57,301 resolved approaches** across four symbols and four
timeframes.

The score does not predict reactions. It predicts them **backwards**:

| Band | Approaches | Hit rate |
|---|---|---|
| WEAK (< 0.45) | 7,278 | **62.8 %** |
| MODERATE | 8,842 | 57.0 % |
| STRONG (≥ 0.70) | 41,181 | **49.7 %** |

The cause is that C1's premise is inverted. A fresh untested level holds **69.0 %** of the time; one
with five or more touches holds **49.9 %**. The effect reproduces on every timeframe independently
and survives six robustness variants (symmetric thresholds, strict reaction, loose break, short
horizon, pivot strength 5), with the gap ranging +11.9 to +26.0 pp. Full numbers in
[`13-SR-REPORT.md`](13-SR-REPORT.md).

**Decision:**

1. The §4 composite score is **not used for signal confirmation**.
2. The §6.3 "do not buy into a wall" rule is **not enabled** — it keys on `band is STRONG`, which
   selects the 49.7 % group.
3. The scoring code is **kept and left as specified**, not inverted or re-weighted.
4. The zone *mechanics* — pivots, ATR-scaled clustering, the lifecycle, nearest-zone queries,
   confluence — are **kept and used**. Nothing about them depends on the score.

**Why not just invert C1?** It would take one line and produce a positive-looking report. It would
also silently reverse **SR-2 and SR-5**, which are approved requirements, breaching rule §11.18. The
owner decides that, not me. Options are set out in [`13-SR-REPORT.md`](13-SR-REPORT.md) §5.3, with
option A (replace the score with a freshness measure) as the recommendation.

**Why not re-parameterise until it passes?** Every one of the five components measured as inverted or
inert, so there is nothing to re-weight toward. And `11-BACKTEST-REPORT.md` set the standard that a
negative result is reported rather than tuned away.

**Consequences:**

- Opens conflict **C-15** in [`01-SRS-ANALYSIS.md`](01-SRS-ANALYSIS.md).
- Phase 4's exit gate is met on *measurement* and fails on *usefulness*; Phase 5 is not blocked,
  since ICC consumes `core/structure.py`, not the score.
- A real finding the project did not have before: level freshness is a large, robust effect. It is
  **not** an expectancy claim — `11-BACKTEST-REPORT.md` §5 showed costs dominate at these targets,
  and "price moved 1 ATR away from a level" is not a trade. Converting it to expectancy needs its own
  backtest, which has not been run.
- ADR-012's discipline (thresholds in ATR, never price) held up: the same code runs unchanged across
  instruments priced 81 to 50,283, and the §4.2 scale test asserts it.

---

## ADR-015 · 2026-12-10 · Accepted (owner decision — option A)

**Title:** The S/R score becomes a calibrated hold probability keyed on level freshness.

**Context:** ADR-014 suspended the §4 composite after it measured as actively misleading. The owner
chose **option A** from [`13-SR-REPORT.md`](13-SR-REPORT.md) §5.3: replace the score with a freshness
measure, accepting that this reverses approved requirements SR-2 and SR-5.

**Decision:**

1. **The score is a measured hold rate, not an index.** Three bins, fitted on the first 70 % of each
   series: 1 touch → **0.692**, 2-4 touches → **0.556**, 5+ touches → **0.500**. A zone scoring 0.692
   means "approaches to zones like this held 69.2 % of the time in the calibration sample".
2. **One feature, not five.** Age, timeframe, reaction quality, recency and zone kind were each
   cross-tabulated *within* touch-count buckets and all measured flat. Keeping them would be
   decoration, which SR-13 forbids.
3. **V1 is frozen, not deleted** — `ScoringModel.COMPOSITE_V1` still reproduces ADR-014's report.
4. **Requirements SR-2, SR-4, SR-5, SR-6 and SR-10 are amended**, listed in
   [`14-SR-FRESHNESS-REPORT.md`](14-SR-FRESHNESS-REPORT.md) §7. SR-6 is **withdrawn** outright.
5. **The §6.3 confirmation filter is available but OFF by default**, and not enabled in the live EA.

**Validation (out-of-sample, 29,450 held-out approaches):** calibration error **0.4 %**, AUC
**0.550** versus V1's **0.440**, Brier 0.2456 versus 0.3298, hold rate falling monotonically with a
**+18.6 pp** fresh-minus-stale gap. Per instrument the gap is +18.5 to +19.4 pp across four asset
classes.

**Why only one feature, when more usually scores better:** because the others measured as proxies.
Within the 1-touch bucket, age bands give 68.9 / 71.2 / 70.9 %; within 5+, 49.6 / 50.3 / 49.9 %. A
component that does not move the outcome within a stratum is restating the stratum.

**Two corrections this forced, both recorded rather than silently applied:**

- **SR-6's timeframe effect was Simpson's paradox.** ADR-014's report concluded "right direction,
  wrong magnitude". Controlling for touch count, the ordering vanishes and mildly reverses; H4 only
  looked better because 23.5 % of its approaches were to fresh zones versus M5's 7.7 %.
- **Zone pruning was coupled to the scoring model** — it kept the highest-*scoring* zones, so the
  model decided which zones existed and no two models were comparable. It now keeps the most recently
  *active* zones, which is model-independent.

**A bug this caused, worth recording because it was nearly invisible:** inverting SR-2 broke SR-10.
`min_touches = 2` suppressed single-touch zones, which are now the strongest, so the §6.3 filter
vetoed **zero** entries across the whole dataset. Without a veto counter it would have been written
up as "the filter does not help". The publish rule is now model-specific.

**Consequences:**

- Closes conflict **C-15**; Phase 4 closes.
- The filter shows a small, *consistent* effect on the frozen momentum baseline: +3.0 pp win rate
  in-sample and +2.9 pp out-of-sample, +$0.57 per trade. **Not statistically established** — the
  intervals overlap — and the allowed trades still lose money. A 3.0 ATR variant looked better
  in-sample and went negative out-of-sample, which is why the default stays 1.5.
- Nothing changes in the live EA, and nothing leaves demo without explicit approval.

---

## ADR-016 · 2026-12-10 · Accepted (measurement) · **awaiting owner decision on risk sizing**

**Title:** Scalper v2 measured; no configuration deployable, and 10 % risk conflicts with the 35 %
drawdown halt.

**Context:** v1 was frozen and losing. The redesign in
[`12-MODULE-ARCHITECTURE.md`](12-MODULE-ARCHITECTURE.md) was specified in
[`specs/scalper-v2-spec.md`](specs/scalper-v2-spec.md), built, and measured across 12 configurations
(3 signal models x 4 exit modes), both splits, against the frozen baseline.

**Decision:**

1. **The scalping module is not deployed in any configuration** — not to demo for evaluation, not
   live. No cell passes spec §9.1's four acceptance criteria.
2. **The S/R confirmation filter and the session filter are kept.** S2 beat S0 in every
   out-of-sample cell (+3.33 to +4.19 expectancy), consistent with ADR-015's independent measurement.
3. **The basket engine is kept** — correct multi-position machinery with the minimum-hold asymmetry
   enforced and tested. The ICC module needs position management too.
4. **Exit mode C (blue/red) is rejected.** Worst three cells in-sample (−5.53 to −7.49).

**⚠️ The finding that matters more than the matrix.** At 10 % risk per trade, five consecutive losses
is a **41 %** drawdown, so the 35 % halt fires on arithmetic alone, independent of strategy. It
tripped on **all three symbols in all twelve configurations**, truncating every run to 15-77 trades.

Measured across risk settings (same data, same strategy):

| Risk | Out-of-sample trades | Expectancy | Win % | Symbols halted |
|---|---|---|---|---|
| 10 % | 28 | +0.53 in-sample / **−3.82** out | 48.3 % / 25.0 % | **3/3** |
| 5 % | 125 | −0.82 | 37.6 % | 3/3 |
| 2 % | 128 | −0.45 | 32.8 % | 1/3 |
| 1 % | 51 | **−0.21** | 35.3 % | **0/3** |

Three consequences:

- **The 10 % setting was hiding a consistent loss behind noise**, in the flattering direction. At
  1-2 % risk both splits agree on negative expectancy; at 10 % the sign flips between them.
- **The drawdown halt biases backtest win rates upward** — 48.3 % at 10 % risk versus 30.2 % at 1 %.
  Position size does not change win probability; the halt ends the run mid-losing-streak so the
  completing losses are never recorded. This is survivorship bias created by a safety feature, and it
  applies to every report in this project that uses a halt.
- **ADR-010's 10 % and spec §6's 35 % are mutually incompatible.** This needs your decision; options
  in [`15-SCALPER-V2-REPORT.md`](15-SCALPER-V2-REPORT.md) §5.1, recommendation **1-2 % per trade**.

10 % per trade was your explicit instruction, so it has not been changed unilaterally. Lowering it
does not make the strategy profitable — it makes the measurement trustworthy, and the trustworthy
answer is that it loses money.

**A prediction I got half wrong, recorded as such:** spec §7.1 predicted mode C would show a *high*
win rate with negative expectancy. The expectancy half was right and strong; the win-rate half was
backwards — mode C produced the *lowest* win rates measured (10.5 %, 16.7 %, 0.0 %). Its 3-of-5 blue
gate rarely triggers because concurrency stays low, so it degrades into "hold until stop or maximum
hold" rather than into flower-cutting.

**Consequences:**

- Phase 3's module remains non-functional; the scalping section of the app has no deployable engine.
- `simultaneous BUY/SELL` (spec §8) is **deferred untested**, stated rather than left as a silent gap.
- Nothing changes in the live EA, and nothing leaves demo without explicit approval.

---

## ADR-017 · 2026-12-10 · Accepted

**Title:** The news engine emits scenario directions with **no probabilities**, and the blackout
ships switched off.

**Context:** NW-5 requires probabilities "calibrated against historical data where possible; never
presented as guaranteed". Conflict **C-10** resolved in advance what to do when calibration is
impossible. There is no forecast-vs-actual history in this project, so it is impossible today.

**Decision:**

1. **Scenario probabilities are `None`**, with `calibration_status = UNCALIBRATED` and a
   `display_warning` any UI must show. The refusal is **structural**: the only way to populate a
   probability is a `SurpriseCalibration`, and `calibrate_from_history` returns `None` — not a
   caveated object — below 30 matched releases. A caveat is easy to drop on the way to a UI; a
   missing object cannot be rendered.
2. **Directions ARE emitted**, as documented economic relationships with a confidence in the *sign*
   only and no magnitude. "CPI above forecast is bearish for gold" is a different kind of claim from
   "68 % chance".
3. **The blackout ships with `enabled = False`.** It is correct and covered by 70 tests, but has
   never run against a real exported calendar. An unverified gate must not block the owner's trades.
4. **Blackouts block entries and never block exits** (NW-7). `may_open` and `may_close` are separate
   functions; `may_close` returns True unconditionally, including when the calendar is stale.
5. **Stale data blocks, absent data does not.** A stale calendar has no upcoming events in it, so it
   *looks clear* — the dangerous case. An absent calendar means the module is off, which must not
   silently halt trading.

**Why this order.** This project already ran the experiment the other way: the S/R score invented
five weighted components and validated later, and was falsified (ADR-014). Its replacement works
because the score *is* a measured rate (ADR-015). News probabilities get that treatment from the
start instead of after being caught.

**Bugs this avoided, named because each fails silently:**

- **`LONG_MIN`.** MT5's unset-value sentinel, scaled by 1e6, becomes −9,223,372,036,854.775 — which
  passes any range check and corrupts every surprise calculation. Handled in the exporter (writes
  JSON `null`) and the loader (maps to `None`). The exporter writes the **raw** scaled integer so
  scaling lives in one place.
- **Revisions.** A CPI print revised three weeks later must be invisible on release day, and the
  revised row looks like a better version of the same fact. Every query is an as-of query.
- **Abbreviations inside other words.** Found while testing: `"Shi`*`ppi`*`ng Index"` contains
  "ppi" and would have become a PPI blackout — a gate blocking trades for a reason nobody could find
  in the logs. Fixed with word boundaries in both the Python classifier and the MQL5 exporter.
- **MT5's dotted timestamps.** `TimeToString` emits `2026.01.13 13:30:00`, which is not ISO-8601;
  `fromisoformat` cannot read it, so an ISO-only loader would have rejected every real export.

**Consequences:**

- Phase 6's exit gate is met on 2 of 3 clauses. The third needs ~5 minutes of owner time running
  `CalendarExport.mq5`.
- Once that file exists: verify windows against real release times, measure whether ~36 CPI prints
  can calibrate anything, and enable the blackout.
- BLS/FRED ingestion (ADR-009) is deferred — it is a cross-check on MT5's calendar and pointless
  before there is one.

---

## ADR-018 · 2026-12-10 · Accepted

**Title:** Control surface: append-only config, a dual-path emergency stop, and no order path.

**Context:** Phase 7's exit gate requires an emergency stop that works with the backend down, an
audit trail on every parameter change, and no credentials reaching the client. Each clause rules
something out.

**Decisions:**

1. **The backend has no order-placing code.** Not "is not permitted to trade" — there is no route
   that could. `test_the_api_cannot_place_an_order` walks the OpenAPI schema and asserts no path
   mentions an order, trade, position, buy or sell. A compromised backend still cannot trade, which
   is stronger than an authorisation check (principle P6).

2. **Config is append-only. `config_history` IS the config**, and the current value of a key is its
   newest row. The usual shape — a mutable settings row plus an audit log written alongside — can
   diverge, and nothing in the schema prevents a code path from forgetting the log. There is no
   UPDATE statement to bypass because there is no UPDATE. LN-3 becomes structural rather than
   disciplined.

3. **Every change carries a mandatory reason**, stored permanently. A trail of *what* changed
   without *why* answers the wrong question; an incident review asks why.

4. **The emergency stop has two independent paths** (resolves **C-11**):
   - remote: the EA polls `GET /halt`
   - local: the sentinel **file** exists — content irrelevant, existence is the signal
   The local path is deliberately the dumbest mechanism available, because it must work when
   everything else does not. An operator with only a file manager can stop the system.
   Verified by killing the backend process and engaging via the CLI.

5. **The sentinel is written BEFORE the database record**, and a failed removal reports failure. If
   the process dies mid-engage, the outcome that matters has already happened; and reporting a clear
   while the EA stays halted would be a lie the operator acts on.

6. **Tokens are scrypt-hashed, shown once, never recoverable.** Comparison is constant-time and does
   not short-circuit on a match. A stolen database file is not a working credential.

7. **Undecided config values are flagged as undecided** in the API and rendered in orange. A settings
   screen showing `risk_percent_per_trade = 10` with no comment implies someone chose 10 on purpose
   and that it works. Neither is currently true (ADR-016).

8. **SQLite is what is built and tested.** ADR-004's PostgreSQL remains the target and the DDL stays
   portable, but Postgres is not installed here and claiming it works would be untested.

**⚠️ Limitation stated rather than hidden.** Under ADR-001's split deployment the backend cannot
write a file on another machine, so the local path requires VPS access there. The API reports which
paths are actually live and the dashboard says "local file path unavailable from this host" rather
than implying a protection that is absent. The case neither path covers — backend down *and* no VPS
access — is why the EA's `RiskGate` holds the hard limits independently (EX-18).

**Bugs found while building, both silent:**

- `from __future__ import annotations` made FastAPI resolve the auth dependency against module
  globals, where a factory-local alias was invisible — so every authenticated route answered **422
  instead of 401**. Looks like a validation error, not a wiring fault.
- `vars()` raises on `slots=True` dataclasses. Second time this project has hit it; `asdict` is the
  accessor.
- The one-time bootstrap token was print-buffered and appeared after uvicorn's output. For a
  credential shown once and unrecoverable, that is a real usability defect. Now flushed.

**Deferred with reasons:** Tauri wrapper (Rust toolchain absent; wraps the same page), PostgreSQL
deployment, HTTPS (binds to localhost; TLS is Phase 9), native mobile (ADR-002), multi-user roles
(one operator), live position panels (nothing trading).

---

## ADR-019 · 2026-12-10 · Accepted (owner request)

**Title:** The scalper runs inside the EA; the emergency-stop Alert and the change-reason prompts
are removed.

**Context:** The owner asked to run scalping on demo, and reported two usability failures: the
emergency-stop `Alert()` froze the MetaTrader UI, and every module toggle demanded a typed reason.

**Decisions:**

1. **`InpAlertOnEmergencyStop`, default `false`.** `Alert()` opens a MODAL window that blocks the
   whole terminal until dismissed, and under Wine it often appears behind the main window or
   off-screen — presenting as MetaTrader having frozen, which is exactly what the owner hit. The
   stop is already recorded in the Journal, the JSONL log and the sentinel file, so the popup
   carried no information those lack. A `Print()` replaces it.

2. **Reasons on config and module changes are now OPTIONAL**, stored as `"(no reason given)"` when
   blank. LN-3 forbids a *silent* rule change; recording what changed, from what, by whom and when
   satisfies that. Demanding a typed justification as well was my addition, and it made the three
   switches this app exists to operate tiresome without making the trail more complete. The
   emergency-stop confirmation phrase is **unchanged** — that one guards against a stray click, which
   is a different thing.

3. **The scalper is implemented in MQL5** (`ScalperV2.mqh`) rather than driven from Python.
   ADR-001 means the Python side has no live price feed on Linux; the EA already has every bar. This
   removes the feed problem, the HTTPS round trip, the HMAC envelope and the backend from the path
   between a bar closing and an order.

   It bypasses nothing. The signal goes through the same `SignalFetch` → `CRiskGate::Evaluate` →
   `COrderExecutor::Open` path MockSignal used in Phase 2. `SubmitSignal()` was extracted so both
   signal sources share one code path — two copies would let a risk check be added to one and missed
   on the other, and the missed one would be the untested one.

   `signature_valid = true` on local signals, which is correct rather than a bypass: the HMAC proves
   a signal crossed the network from the authorised service. This one never left the EA's memory, so
   there is no transport to spoof. The gate's other checks all still run.

4. **Default OFF, and parity-tested.** `InpScalpingEnabled = false` because measured expectancy is
   negative (ADR-016). `test_scalper_mql5_parity.py` checks every MQL5 default against
   `ScalperV2Params`, because two implementations of one strategy drift silently — and if they
   diverge, the demo run tests rules the report never measured with nothing to say so.

**Caught by an existing test:** adding `scalp_v2_local` to the MQL5 whitelist broke
`test_executable_strategies_agree`, because the Python `RiskConfig` still listed only
`momentum_m1`. That is the mechanical parity test earning its keep — a divergence there would have
made one side refuse every signal with no explanation.

**Two details worth recording:**

- The session gate reads **`TimeGMT()`, not `TimeCurrent()`**. The measured 13:00-17:00 window is
  UTC and this broker's server runs GMT+2/+3, so server time would shift the whole window two or
  three hours onto the wrong part of the day. Asserted by a source test.
- Signals are evaluated on **bar 1**, the last closed bar, never bar 0. Bar 0's close, high and low
  all still change, so a rule tested against it would fire and un-fire within the same minute.

**Honesty note carried into the UI and the guide:** the EA journals, on startup, that measured
expectancy is negative. Demo running validates the plumbing — a trade opens, carries a server-side
stop, is managed, closes with a recorded reason — not the strategy.

---

## ADR-020 · 2026-12-10 · Accepted (found in use)

**Title:** The emergency-stop CLI reports by default; the EA announces an active stop in plain words.

**Context:** The owner ran `goldai-emergency-stop <dir>` once to try it. The bare command **engaged**
the stop, which then halted the EA for an hour. Every signal was refused with verdict
`emergency_stop`, correctly, but the only trace was one JSON line among hundreds — nothing said where
the sentinel file was or how to remove it.

**Decisions:**

1. **The bare CLI command now only REPORTS.** Engaging requires `--engage`. The original reasoning
   was that the shortest command should work in a panic; that is the wrong trade for a command
   somebody might run out of curiosity. In a genuine emergency the fastest stop is MetaTrader's own
   AutoTrading button — one click, already in front of the operator — and `--engage` is nine more
   characters. The status output now names the command that engages, so exploring teaches the right
   flag without consequence.

2. **The EA announces an active stop at startup, in plain words**, not only as JSON:
   `## EMERGENCY STOP IS ACTIVE - NOTHING WILL TRADE ##`, with the sentinel path and how to undo it.
   A protection that silently refuses everything is indistinguishable from a broken system.

3. **The guides gained a Step 0**: check for an active stop before anything else. And
   `running-the-app.md` no longer says "press it now to see what it does" without saying "clear it
   straight after" — that instruction is how this started.

**Also clarified in the guide**, from the same session's log: `MockSignal` is a Phase 2 *script* that
fires one fake signal, not the scalper, and the EA must be on an **M1** chart (the owner's earlier
run was M15, where the scalper reads bars that are not there).

**The underlying lesson.** Every one of these failures was a *reporting* failure rather than a logic
failure. The risk gate refused correctly, the sentinel worked correctly, the audit row was written
correctly — and the operator still could not tell what was happening. A safety control that cannot
explain itself costs an hour the first time and trust the second.

---

## ADR-021 · 2026-12-13 · Accepted (owner approval)

### ICC spec approved; ICC built as a chart indicator and measured

**Context.** The owner chose manual trading from chart markup over automated scalping (all 12
scalper configurations lost money, `15-SCALPER-V2-REPORT.md`), approved
[`02-ICC-RESEARCH-SPEC.md`](02-ICC-RESEARCH-SPEC.md), and supplied 13 more SCI/Koddz videos.

**Decisions (owner).**
1. Spec approved in full: rules §2–§6, substitutions §7, backtesting divergence §8.
2. 4H markup + 1H entry; the Daily trend is displayed, not required.
3. Both stop placements are drawn and measured (SL tight on the 1H correction, SL wide on 4H).

**Decisions (ours, labelled as such in code).** Pivot strength 3 on all timeframes (G-1); a break
is a body close beyond the swing's body level (G-2); setups expire after 30 4H candles (G-3);
entries only 07–21 UTC and not in the first 4 hours after the weekly open; stop buffer 0.1 × 1H
ATR.

**Result.** [`18-ICC-BACKTEST-REPORT.md`](18-ICC-BACKTEST-REPORT.md): 51 signals in 2026, ≈1 per
week. SL tight −0.07R average; SL wide +0.18R (95 % range +0.00 to +0.35), positive in both
halves but the best of four on a small sample. **Not a proven edge.** ADR-007 stands: ICC never
executes.

**Consequences.** `GoldAiICC.mq5` (indicator) and `goldai.analysis.icc` (engine) must stay in
step: constants are checked by `test_icc.py`, behaviour by `make icc-parity`.

---

## ADR-022 · 2026-12-13 · Accepted (owner request)

### ICC plans with a 1:2 / 1:3 target from the 4H-swing stop

**Context.** The owner wants 1:2 or 1:3, not ~1:1. The videos hold to the next level for larger
R:R (`KODDZ-eurusd-01`, `KODDZ-gold-06`).

**Decision.** The indicator draws one stop (beyond the 4H swing) and targets at 1:2 and 1:3 of
that distance. The tight 1H stop and TP2 become inputs, off by default. TP1 (the indication peak)
stays as a grey "may stall here" line. This partly supersedes ADR-021 decision 3: both stops are
still measured, but only the wide one is drawn by default.

**Evidence.** [`18-ICC-BACKTEST-REPORT.md`](18-ICC-BACKTEST-REPORT.md) §3a: SL wide / 1:2 +0.50R
(95 % range +0.08 to +0.92, 48 trades); 1:3 +0.39R; the tight stop loses at both. Chosen after
seeing the data, about 16 variants deep, and it depends on holding for days. **Not a proven
edge**; it needs 2027 data to confirm. ADR-007 stands.

---

### Remaining open

*None blocking.* All owner decisions are recorded. Outstanding items:

- ~~**Approval of the ICC spec**~~ — ✅ approved 2026-12-13 (ADR-021).
- **Q19–Q23** in [`08-INSTRUMENTS.md`](08-INSTRUMENTS.md) §7 — proceeding on stated assumptions; the
  Phase 1 spec dump answers the factual half of all of them.
- ~~**S/R scoring replacement**~~ — ✅ resolved: owner chose option A (ADR-015).
- **Run `CalendarExport.mq5`** (~5 min) — unblocks the Phase 6 gate's third clause and lets the
  news blackout be enabled. [`operations/running-calendarexport.md`](operations/running-calendarexport.md).
- **Risk per trade versus the drawdown halt** — [`15-SCALPER-V2-REPORT.md`](15-SCALPER-V2-REPORT.md)
  §5.1. ADR-010's 10 % and the 35 % halt cannot coexist; recommendation is 1-2 %. Blocks any
  meaningful scalper measurement, and affects ICC sizing too.
