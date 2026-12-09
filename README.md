# GOLD AI TRADER

Automated XAUUSD trading system for MetaTrader 5 — MQL5 execution engine with a Python analysis layer,
a database of record, a secure backend API, and a control surface for Linux and Windows.

> **Project status: PHASE 0 — research and architecture. No application code has been written yet.**
>
> This repository currently contains analysis and specification documents only.
> **All blocking decisions are settled** ([`docs/DECISIONS.md`](docs/DECISIONS.md)). The one
> outstanding item is approval of the ICC research spec, which gates Phase 5 only.
> Next up: **Phase 1 — broker ground truth and project skeleton.**

## What the app does — four sections

Full detail in [`docs/06-PRODUCT-MODULES.md`](docs/06-PRODUCT-MODULES.md).

| | Section | SRS |
|---|---|---|
| **1** | **Scalping** — automated M1 momentum trading, basket-managed. *The only section that places trades.* | Module One, §3 |
| **2** | **ICC Strategy** — SCI's Indication → Correction → Continuation on 4H/1H as chart markup, levels and alerts. Analysis only. | Module Two, §4.2 |
| **3** | **News Analyzer** — CPI / PPI / NFP / FOMC. Protects the scalper via blackout windows; informs you via scenarios. | Module Three, §5 |
| **4** | **Trading Signals** — one unified feed of every setup from any strategy, including the ones that were rejected and why. | §4.4 |

Support & Resistance (§4.3) is infrastructure feeding 1, 2 and 4 — not a user-facing section.

## Decisions in force

| | |
|---|---|
| **Deployment** | Analysis, backtesting, API, database and UI run **natively on Linux**. MT5 + the EA run on a **Windows VPS**. No Wine in the money path. ([ADR-001](docs/DECISIONS.md)) |
| **Control surface** | Responsive **web dashboard** + **Tauri desktop app for Linux and Windows**. Native mobile deferred, not cancelled. ([ADR-002](docs/DECISIONS.md)) |
| **ICC methodology** | **SCI** (`@tradesbysci`) is the methodology of record; **4H markup + 1H entry**. Koddz's variants ship as configurable alternatives. ([ADR-005](docs/DECISIONS.md)) |
| **ICC role** | **Analysis-only** — signals, chart markup, levels and alerts. It does not place trades. The M1 momentum engine is the only executing strategy. ([ADR-007](docs/DECISIONS.md)) |
| **Risk** | **10 % of equity per trade**, configurable per account; any deposit accepted. Guarded by a pre-flight feasibility check, a basket-level cap and a hard cap. ([ADR-010](docs/DECISIONS.md), [`docs/07-RISK-POLICY.md`](docs/07-RISK-POLICY.md)) |
| **Basket** | **One directional basket at a time** under Hedging. ([ADR-006](docs/DECISIONS.md)) |
| **News data** | MT5 built-in calendar (archived to our DB) + **BLS** + **FRED**. All free, all verified reachable. ([ADR-009](docs/DECISIONS.md)) |

---

## Start here

| Document | What it is |
|---|---|
| [`docs/01-SRS-ANALYSIS.md`](docs/01-SRS-ANALYSIS.md) | Understanding of the project, full requirements inventory with traceability IDs, and the conflicts that need resolving |
| [`docs/02-ICC-RESEARCH-SPEC.md`](docs/02-ICC-RESEARCH-SPEC.md) | **ICC Strategy Research & Technical Specification** — primary-source research into the SCI methodology, every rule cited, knowledge gaps declared. *Awaiting approval; no ICC code until then.* |
| [`docs/03-ARCHITECTURE.md`](docs/03-ARCHITECTURE.md) | Component architecture, the Linux/Windows platform constraint, transport design, database schema, project structure |
| [`docs/04-ROADMAP.md`](docs/04-ROADMAP.md) | Phased roadmap with an exit gate per phase |
| [`docs/05-RISKS-AND-TESTING.md`](docs/05-RISKS-AND-TESTING.md) | Risk register, testing strategy, failure-injection suite, reporting standards |
| [`docs/06-PRODUCT-MODULES.md`](docs/06-PRODUCT-MODULES.md) | **The four app sections** — scalping, ICC, news, signals — and how each maps to the SRS |
| [`docs/07-RISK-POLICY.md`](docs/07-RISK-POLICY.md) | Risk policy, position sizing, and the small-account arithmetic |
| [`docs/DECISIONS.md`](docs/DECISIONS.md) | ADR log — every decision, why, and what was rejected |
| [`docs/OPEN-QUESTIONS.md`](docs/OPEN-QUESTIONS.md) | All blocking questions resolved; ICC spec approval outstanding |
| [`docs/research/transcripts/`](docs/research/transcripts/) | Provenance for the ICC research evidence base (transcripts kept local, not published) |

---

## The three headline findings so far

1. **ICC is not a scalping strategy.** As taught by SCI (its originator), ICC is a 4H-markup /
   1H-entry method producing roughly **one trade per week** with deliberately wide stops. The SRS
   mandates M1 scalping. → Resolved by making ICC analysis-only, which is also how SCI himself trades
   it: mark levels, set alerts, enter manually.

2. **A $100 account cannot carry ICC risk.** At XAUUSD ≈ $3,780, the broker-minimum 0.01 lot is 1 oz,
   so $1 of gold movement = $1.00 P/L. A structurally-correct ICC stop of $20–40 risks **20–40 % of a
   $100 account**, and there is no smaller lot size. → Resolved by ADR-007; the revisit threshold is
   roughly an $800–2,000 account. Details in `02-ICC-RESEARCH-SPEC.md` §9.

3. **The Linux requirement has exactly one hard constraint.** The official `MetaTrader5` Python
   package ships **Windows-only wheels**, and MT5 runs on Linux only under Wine. Everything else —
   analysis, S/R, ICC, news, backtesting, API, database, UI — is natively cross-platform. → Resolved
   by split deployment, with that one coupling isolated behind a gateway interface so the rest stays
   portable. Details in `03-ARCHITECTURE.md` §3.

4. **The supplied strategy videos were not SCI's.** The three YouTube links are from **Koddz**
   (`@tradesbykoddz`), a different educator who teaches ICC. I researched SCI's own course videos as
   the primary source and documented Koddz's differing rules separately rather than conflating them.
   → Resolved by ADR-005.

---

## Non-negotiables for this project

- **MQL5 owns execution and hard risk limits**, and keeps enforcing them when Python is dead, the
  network is down, or the terminal has just restarted.
- **No live trading** without explicit written authorisation from the project owner. Demo only, and
  guarded in code.
- **No martingale, no lot doubling, no uncontrolled grid.**
- **No fabricated results.** No backtest figure, win rate or performance claim appears anywhere unless
  it was produced from real data, and out-of-sample evidence is required before any profitability
  claim.
- **No invented strategy rules.** Verified methodology and our automation substitutes are labelled
  separately; unverifiable details are declared as knowledge gaps.
- **No unconfirmed financial threshold hardcoded** as a final value.

## Target configuration (initial, per SRS §2)

| | |
|---|---|
| Instrument | XAUUSD |
| Platform | MetaTrader 5 |
| Broker | Exness Demo |
| Account mode | Hedging |
| Starting balance | $100 |
| Timeframe | M1 (momentum) · 4H/1H (ICC) |
| Initial lot | 0.01 |
| Max positions | 5 |
| Max combined volume | 0.05 lots |
| News blackout | 30 min before CPI / PPI / NFP / FOMC |

All broker-specific values — contract size, tick value, stops level, margin, spread, filling modes —
are **read live from MT5**, never assumed.

---

## Attribution

The ICC (Indication → Correction → Continuation) methodology is the work of **SCI / Trades by SCI**
(`youtube.com/@tradesbysci`). The transcripts under `docs/research/` are auto-generated captions
retained as a private research evidence base so that every rule in the specification can be traced to
its source. Secondary material from **Koddz** (`youtube.com/@tradesbykoddz`) is attributed separately
wherever it differs.
