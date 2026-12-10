# GOLD AI TRADER

Automated multi-asset trading system for MetaTrader 5 — **gold, oil, bitcoin and nasdaq** — with an
MQL5 execution engine, a Python analysis layer, a database of record, a secure backend API, and a
control surface for **Linux and Windows**.

> **Project status: PHASE 3 complete — momentum measured, result NEGATIVE.**
>
> Phases 0 and 1 are complete: research, architecture, measured broker specifications and
> **617,725 bars** of validated history, with all risk thresholds derived and approved.
>
> Phase 2 is **verified**: the MQL5 risk core self-test passed 89/89 in the terminal,
> and a demo order filled with a server-side stop attached.
>
> Phase 3 is **complete with a negative result**: the momentum rules lose money net on
> every symbol in both in-sample and out-of-sample periods, because measured trading
> costs exceed the gross edge by 1.1x to 8.3x. Full accounting in
> [`docs/11-BACKTEST-REPORT.md`](docs/11-BACKTEST-REPORT.md).
> **This strategy must not be deployed.** 370 tests passing.
>
> Outstanding: approval of [the ICC research spec](docs/02-ICC-RESEARCH-SPEC.md), which gates
> Phase 5 only.

## Platforms

Every component in this project runs **natively on Linux and Windows**. The one exception is
MetaQuotes' own MT5 terminal, which runs natively on Windows and on Linux via MetaQuotes'
documented Wine path. Both deployment modes are supported — see [ADR-013](docs/DECISIONS.md).

| | Linux | Windows |
|---|---|---|
| Desktop app (Tauri) · web dashboard | ✅ native | ✅ native |
| Analysis engines · backtesting · API · database | ✅ native | ✅ native |
| MQL5 Expert Advisor | ✅ | ✅ |
| MT5 terminal | ⚠ via Wine (official script) | ✅ native |

## Instruments

Four instruments across four asset classes ([ADR-012](docs/DECISIONS.md),
[`docs/08-INSTRUMENTS.md`](docs/08-INSTRUMENTS.md)):

| Asset | Symbol | Class | Note |
|---|---|---|---|
| Gold | `XAUUSD` | metal | the SRS's original instrument |
| Oil (WTI) | `USOIL` | energy | 1,000-barrel contract — 10x gold's unit exposure |
| Bitcoin | `BTCUSD` | crypto | 24/7, no session structure |
| Nasdaq 100 | `USTEC` | index | minimum lot 0.05, not 0.01 |

Symbol names are *patterns*; the broker's real suffixed names are resolved at startup.

## Quick start

```bash
make setup          # create the venv, install with dev extras
make check          # lint + strict type-check + full test suite
make demo-report EQUITY=100 RISK=10   # risk feasibility vs ESTIMATED specs

# then, on the MT5 terminal: run mql5/Scripts/GoldAiTrader/SpecDump.mq5
make ingest-specs SPECS=path/to/goldai_specs.json EQUITY=100 RISK=10
```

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
| **Deployment** | Two supported modes: **split** (Linux for everything, MT5 on a Windows VPS — recommended for live, for 24/5 uptime) and **all-Linux** (MT5 under Wine). Everything we write is native on both. ([ADR-001](docs/DECISIONS.md), [ADR-013](docs/DECISIONS.md)) |
| **Control surface** | Responsive **web dashboard** + **Tauri desktop app for Linux and Windows**. Native mobile deferred, not cancelled. ([ADR-002](docs/DECISIONS.md)) |
| **ICC methodology** | **SCI** (`@tradesbysci`) is the methodology of record; **4H markup + 1H entry**. Koddz's variants ship as configurable alternatives. ([ADR-005](docs/DECISIONS.md)) |
| **ICC role** | **Analysis-only** — signals, chart markup, levels and alerts. It does not place trades. The M1 momentum engine is the only executing strategy. ([ADR-007](docs/DECISIONS.md)) |
| **Risk** | **10 % of equity per trade**, configurable per account; any deposit accepted. Guarded by a pre-flight feasibility check, basket/symbol/portfolio caps and a hard cap. ([ADR-010](docs/DECISIONS.md), [`docs/07-RISK-POLICY.md`](docs/07-RISK-POLICY.md)) |
| **Instruments** | **Gold, oil, bitcoin, nasdaq** — four asset classes. All thresholds are ATR- or equity-relative, never absolute prices. ([ADR-012](docs/DECISIONS.md)) |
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
| [`docs/08-INSTRUMENTS.md`](docs/08-INSTRUMENTS.md) | **The four instruments**, per-symbol feasibility, portfolio risk, the oil news gap |
| [`docs/09-BROKER-SPEC-REPORT.md`](docs/09-BROKER-SPEC-REPORT.md) | **MEASURED broker specifications** — real contract specs, spreads, swap, margin, sessions. Supersedes all estimates. |
| [`docs/10-DATA-REPORT.md`](docs/10-DATA-REPORT.md) | **MEASURED volatility, spread, correlation** from 617k bars, and the derived risk thresholds |
| [`docs/11-BACKTEST-REPORT.md`](docs/11-BACKTEST-REPORT.md) | **Momentum backtest — NEGATIVE result.** Why cost beats the edge, and what to do about it |
| [`docs/specs/momentum-spec.md`](docs/specs/momentum-spec.md) | Momentum technical specification, written before the code |
| [`docs/operations/`](docs/operations/) | **Step-by-step guides** for running the MT5 tools and testing each phase |
| [`docs/DECISIONS.md`](docs/DECISIONS.md) | ADR log — every decision, why, and what was rejected |
| [`docs/OPEN-QUESTIONS.md`](docs/OPEN-QUESTIONS.md) | All blocking questions resolved; ICC spec approval outstanding |
| [`docs/research/transcripts/`](docs/research/transcripts/) | Provenance for the ICC research evidence base (transcripts kept local, not published) |

---

## Headline findings so far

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
   by isolating that one coupling behind a gateway interface, and supporting **both** a split
   deployment and an all-Linux Wine deployment. Details in `03-ARCHITECTURE.md` §3 and ADR-013.

4. **The supplied strategy videos were not SCI's.** The three YouTube links are from **Koddz**
   (`@tradesbykoddz`), a different educator who teaches ICC. I researched SCI's own course videos as
   the primary source and documented Koddz's differing rules separately rather than conflating them.
   → Resolved by ADR-005.

5. **Measured broker data corrected three of my estimates.** `stops_level` is **0** on all four
   symbols — there is no broker minimum stop distance on this account, so the floor I originally
   cited against a $10 deposit did not exist. Gold and oil quote to **3 digits**, not 2. And my own
   exporter had a timestamp bug. $100 is still the right deposit, but for better reasons: carry cost,
   basket spread, realistic ATR stops and drawdown headroom. Full accounting in
   `09-BROKER-SPEC-REPORT.md` §2.

6. **Overnight carry is material and I had not quantified it.** Gold long costs **−$0.63 per night**
   per 0.01 lot — **6.3 % of a $10 risk budget, every night**, and 19 % over three nights. ICC holds
   positions for days by design, so carry has to be in any evaluation of it. Now modelled and
   charged. Oil's carry falls on the *short* side; gold rolls triple on Wednesday, the others Friday.

7. **Oil cannot be scalped on M1.** Measured from 100k bars: the spread is **29 % of a median
   one-minute range**, so a round trip costs 59 % of an average bar. Nasdaq is the best M1 candidate
   (8.5 %); gold and bitcoin are marginal (~13 %). Oil stays enabled for H1/H4 analysis, where it is
   also a genuine portfolio diversifier — it is *negatively* correlated with gold and nasdaq while
   bitcoin and nasdaq correlate at **0.51**. Details in `10-DATA-REPORT.md` §4 and §6.

8. **ICC analysis-only is now confirmed by measurement, not estimate.** Gold's real H1 ICC stop is
   **$38.34**, which at the 0.01-lot minimum risks 38 % of a $100 account. My earlier $20–40 estimate
   was close. Nasdaq and bitcoin ICC would be fundable at ~$105–110; gold needs **$383**.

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

## Target configuration

| | | |
|---|---|---|
| Instruments | `XAUUSD` · `USOIL` · `BTCUSD` · `USTEC` | owner decision, ADR-012 (SRS §2 was XAUUSD only) |
| Platform | MetaTrader 5 | SRS §2 |
| Broker | Exness Demo, **Hedging** | SRS §2 |
| Starting balance | **$100** | owner decision, matches SRS §2 |
| Risk per trade | **10 % of equity**, configurable per account | owner decision, ADR-010 |
| Timeframe | M1 (momentum) · 4H markup + 1H entry (ICC) | SRS §2 · ADR-005 |
| Max positions | 5 | SRS §2 |
| Max combined volume | 0.05 lots | SRS §2 |
| News blackout | 30 min before CPI / PPI / NFP / FOMC | SRS §5.4 |

At **$100 with 10 % risk** the budget is $10.00 per trade and **all four instruments are feasible**
with comfortable headroom — 2.5 % to 5 % actual risk against realistic stops. ($10 was tried first
and refused by the arithmetic: the broker's minimum stop alone costs more than a $1.00 budget on gold
and oil. See [`docs/08-INSTRUMENTS.md`](docs/08-INSTRUMENTS.md) §3.)

All broker-specific values — contract size, tick value, stops level, margin, spread, filling modes,
sessions — are **read live from MT5**, never assumed (SRS §2, requirement EX-13). Run
`mql5/Scripts/GoldAiTrader/SpecDump.mq5` to capture them.

---

## Attribution

The ICC (Indication → Correction → Continuation) methodology is the work of **SCI / Trades by SCI**
(`youtube.com/@tradesbysci`). The transcripts under `docs/research/` are auto-generated captions
retained as a private research evidence base so that every rule in the specification can be traced to
its source. Secondary material from **Koddz** (`youtube.com/@tradesbykoddz`) is attributed separately
wherever it differs.
