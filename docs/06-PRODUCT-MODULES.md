# Product Modules — the four things this app does

Version 0.1 · 2026-12-09

This document exists because the four capabilities below are **what the app is, from the user's point
of view**. Everything in the architecture serves one of them. If a feature does not belong to one of
these four, it does not belong in the product.

Mapping to the SRS so nothing drifts:

| App section | SRS module | SRS ref |
|---|---|---|
| 1. Scalping (auto-trading) | Module One — Automated Gold Scalping Engine | §3 |
| 2. ICC Strategy (analysis) | Module Two — Trading Strategy Analyzer | §4, §4.2 |
| 3. News Analyzer | Module Three — Economic News Prediction Engine | §5 |
| 4. Trading Signals | Strategy Analyzer Output + Signal Generation | §4.4, §6B.2 Step 5 |

The SRS calls these *"three independent but interconnected modules"* (§1). Section 4 is the shared
output surface the other three feed into — it is how you actually consume the system.

---

## 1. SCALPING OPTION — the only section that places trades

**What it is:** the automated M1 momentum engine. Switch it on and it trades XAUUSD by itself,
managing everything as one basket.

**What the user sees and controls** (SRS §7):

- `ON / OFF` master switch, and an **Analysis-Only mode** that generates signals without executing
- Lot size, max positions, max combined volume
- Basket profit target, max basket loss, daily max loss
- Max spread, entry cooldown, trading session windows
- Live positions, current basket P/L, daily performance, trade history
- **EMERGENCY STOP** — always visible, always reachable

**What runs underneath:**

```
M1 candle closes
   ↓
momentum evaluation (EMA 9/21, RSI 14, ATR 14, candle momentum, recent H/L)   SRS §3.2
   ↓
S/R confirmation — is this a sane place to enter?                             SRS §6B.2 Step 3
   ↓
news blackout check — are we inside 30 min of CPI/PPI/NFP/FOMC?               SRS §5.4
   ↓
spread + volatility filters
   ↓
signal  →  MQL5 RiskGate  →  OrderExecutor  →  BasketManager
```

**The rules that matter most here:**

- Every entry carries a **documented reason**. The engine never opens a position merely because a
  slot is free (SRS §6B.2 Step 6).
- **One basket at a time**, all positions sharing a direction (ADR-006).
- Basket closes on combined profit target, combined max loss, or emergency condition — with
  commission and swap included in the arithmetic (SRS §3.6).
- **No martingale, no lot doubling, no grid** (SRS §3.6).
- Risk limits live in MQL5 and keep working when Python, the network, or the backend is gone
  (SRS §8, §9).

**Status:** Phases 2–3. This is the first thing built, because it is the only thing that touches money.

---

## 2. ICC STRATEGY OPTION — analysis, markup and alerts

**What it is:** SCI's ICC method (Indication → Correction → Continuation) automated as an *analyst*,
not a trader. It watches 4H and 1H, finds setups, marks the levels, and tells you when price reaches
them. You decide whether to take the trade.

**Why it does not auto-trade** ([ADR-007](DECISIONS.md)): ICC's structurally-correct stops are $20–40
on XAUUSD. At the broker-minimum 0.01 lot that is $20–40 of risk, and there is no smaller size. It
also produces roughly **one setup per week**, not the continuous flow an M1 scalper assumes. Critically,
this is also *how SCI himself trades it* — he marks levels, sets alerts, walks away, and enters
manually when an alert fires (`ICC spec` E-18). So automating the analysis and the alerting is a
faithful rendering of the method, not a watered-down one.

**What the user sees:**

- Current **market bias** on Daily / 4H / 1H, and whether the timeframes **align**
- The **No-Trade Zone** — the swing high and the swing low that created it, drawn as a band
- Current **ICC stage**: Scanning → Indicated → Correcting → Continuation
- The **key level** (the broken swing — this is where entry would trigger)
- The **"original creator"** level — break it and the setup is dead
- Proposed entry zone, stop-loss, and TP1/TP2/TP3 with R:R for each
- **Alerts** when price crosses a key level, in the direction that matters
- A plain-language explanation of *why* this is a setup, citing the rules satisfied
- Which rules would **invalidate** it

**Settings, so both teachers' versions can be compared:**

| Setting | Default | Alternatives |
|---|---|---|
| Methodology | **SCI** | Koddz |
| Markup timeframe | H4 | D1, H1 |
| Entry timeframe | **H1** (per SCI's *MY ICC UPDATE*) | M30, M15 |
| Level marking | **Body close** | Wick |
| Close confirmation | **On** | Off |
| Lookback | 3 sessions | 1–5 |
| Pivot strength | *to be calibrated* (gap G-1) | — |

**Hard guard:** ICC signals are tagged `icc_*` and rejected by `RiskGate` by tag, enforced in two
independent places (analysis service never submits them; the EA rejects them anyway). One layer is
one bug away from trading a strategy the account cannot afford.

**Status:** Phase 5, gated on your approval of [`02-ICC-RESEARCH-SPEC.md`](02-ICC-RESEARCH-SPEC.md).

---

## 3. NEWS ANALYZER — scenarios and protection

**What it is:** tracks the four events in SRS §5.1 — **CPI, PPI, NFP, FOMC** — and does two separate
jobs: it *protects* the scalping engine, and it *informs* you.

### 3a. Protection (automatic, non-negotiable)

```
T-30 min   stop opening new positions                          SRS §5.4
           existing positions stay monitored and protected
T=0        release
T+wait     configurable post-news wait
           then re-check spread and volatility before resuming
```

FOMC gets **separate windows for the statement and the press conference** (SRS §5.4) — they are
different volatility events and lumping them together would resume trading into the press conference.

The news engine keeps running while scalping is paused (SRS §5.4).

### 3b. Analysis (informational)

For each upcoming event, per SRS §5.3:

- Event name, release datetime (broker server time **and** local)
- Previous, revised previous, and forecast figures
- Actual, once released, plus the **surprise** vs forecast
- **Bullish gold scenario / bearish gold scenario / neutral scenario**
- Scenario probabilities, with a **calibration status** attached
- Confidence and **data-quality** indicators
- A written explanation
- Expected volatility conditions

**Two honesty rules, both straight from the SRS:**

1. Before a release the engine gives **scenarios, not a predicted actual** (§5.2). It will not pretend
   to know the number.
2. Probabilities are **calibrated against history where possible and never presented as guaranteed**
   (§5.3). Until a reliability curve exists, every probability ships flagged
   `calibration: "uncalibrated"`. A number I cannot justify does not get a confident label.

**Data sources** ([ADR-009](DECISIONS.md)): MT5's built-in calendar for live scheduling and
previous/forecast/actual, continuously archived into our database; **BLS** and **FRED** for
authoritative historical actuals and revisions. See the ADR for the known gap on historical
*consensus forecasts*.

**Status:** Phase 6. The blackout half can land earlier if you want protection before analysis.

---

## 4. TRADING SIGNALS — the shared output surface

**What it is:** one unified feed of every setup the system finds, from any strategy, whether or not it
was traded. This is SRS §4.4, and it is how you actually use the app day to day.

**Every signal carries** (SRS §4.4, verbatim requirement list):

| Field | |
|---|---|
| Instrument | XAUUSD |
| Analysis timeframe | M1 / H1 / H4 |
| Strategy | `momentum_m1` · `icc_h4h1` |
| Directional bias | BUY / SELL / NONE |
| Market condition | trending / ranging / no-trade-zone / high-volatility |
| Entry zone | upper and lower bound, not a single price |
| Stop loss | |
| Take profits | TP1 / TP2 / TP3 |
| Risk-to-reward | per target |
| Key S/R zones | with strength scores |
| ICC stage | where applicable |
| Explanation | plain language, citing the rule IDs satisfied |
| Confidence score | with its **component sub-scores** and calibration status |
| Invalidation conditions | what kills this setup |

**Plus, for traceability** (SRS §6, §6B.2 Step 9):

- Market snapshot at decision time — spread, volatility, session, news state
- Indicator values at entry
- Model version that produced it
- **If rejected: which component vetoed it, and which rule.** Rejected signals are stored, not
  discarded — they are the most valuable training data the system will ever have, and they are how you
  audit why the bot *didn't* trade.

**Two behavioural requirements:**

- The analyzer **must not force a BUY or SELL when conditions are insufficient** (SRS §4.4). "No
  signal" is a valid, expected output. This gets an explicit test case.
- A valid signal is **permission to be considered, never permission to trade**. `RiskGate` has the
  final word (SRS §6B.2 Step 8).

**What the user sees:** live signal feed, filterable by strategy and direction; signal history with
what happened next (SRS §10 "comparison of signals with subsequent market outcomes"); notifications;
and the rejected-signal log with reasons.

**Status:** schema in Phase 1, populated progressively as each strategy lands, surfaced in Phase 7.

---

## How the four fit together

```
┌─ 1. SCALPING ──────────────┐   the only one that trades
│  M1 momentum → basket      │   MQL5 owns execution + risk
└────────────┬───────────────┘
             │
┌─ 2. ICC ───┴───────────────┐   analysis only · 4H/1H · ~1 setup/week
│  markup · levels · alerts  │   RiskGate rejects icc_* by tag
└────────────┬───────────────┘
             │
┌─ 3. NEWS ──┴───────────────┐   protects (1) automatically
│  blackout + scenarios      │   informs you independently
└────────────┬───────────────┘
             │
┌─ 4. SIGNALS ───────────────┐   shared output surface for all of the above
│  unified feed · history    │   includes rejected signals + reasons
│  explanations · alerts     │
└────────────────────────────┘

Support & Resistance (SRS §4.3) is infrastructure, not a section — it feeds
1, 2 and 4, and shares its swing detection with the ICC analyzer.
```

Each section is independently switchable. Turning off scalping does not stop ICC analysis or news
monitoring; killing Python does not stop the EA protecting open positions. That independence is a
requirement (SRS §5.4, §8, §9), not a convenience.
