# GOLD AI TRADER

Automated multi-asset trading system for MetaTrader 5 — **gold, oil, bitcoin and nasdaq** — with an
MQL5 execution engine, a Python analysis layer, a database of record, a secure backend API, and a
control surface for **Linux and Windows**.

> **Project status: PHASE 7 COMPLETE — there is now an app you can open and control.**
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
> **This strategy must not be deployed.**
>
> Phase 4 ran in two halves. First the support/resistance strength score was measured
> and **falsified** — it predicted reactions *backwards*, with STRONG zones holding
> 49.7 % and WEAK zones 62.8 % ([`docs/13-SR-REPORT.md`](docs/13-SR-REPORT.md)).
> The cause was that the SRS's premise is inverted: a **fresh, untested level holds
> ~69 %** while one with five or more touches holds ~50 %.
>
> With that decision taken, the score was **replaced by a calibrated hold probability**
> and validated out-of-sample: **0.4 % calibration error**, AUC 0.550 versus the old
> model's 0.440, and an **+18.6 pp** fresh-minus-stale gap that holds on all four
> instruments ([`docs/14-SR-FRESHNESS-REPORT.md`](docs/14-SR-FRESHNESS-REPORT.md)).
> A zone's score is now literally "how often zones like this held".
>
> The scalping engine was then redesigned per your three-module clarification and
> measured across **12 configurations** (3 signal models × 4 exit modes, both splits).
> **None is deployable** — and the more important finding is structural: at the approved
> **10 % risk per trade, five consecutive losses is a 41 % drawdown**, so the 35 %
> safety halt fires on arithmetic alone and truncated every single run to 15–77 trades.
> At 1–2 % risk the measurement becomes trustworthy and says the strategy loses money
> consistently — the 10 % setting was hiding that behind noise.
> Full accounting in [`docs/15-SCALPER-V2-REPORT.md`](docs/15-SCALPER-V2-REPORT.md).
>
> The **news engine** (module 3) is now built: CPI/PPI/NFP/FOMC blackout enforcement,
> an economic-calendar loader with revision-safe as-of queries, and scenario
> generation that **deliberately emits no probabilities** — there is no
> forecast-vs-actual history to calibrate against, and a percentage from no data
> invites you to size a position on nothing.
> [`docs/16-NEWS-ENGINE-REPORT.md`](docs/16-NEWS-ENGINE-REPORT.md).
>
> **Phase 7 is complete**: a FastAPI backend, a SQLite database, and a responsive
> single-page dashboard you open in a browser — with the **emergency stop as the
> first thing on the page**. All three exit-gate clauses are verified, including
> the hard one: the stop works **with the backend killed**, because the local path
> is a file whose mere existence halts the EA. Config is append-only, so the audit
> trail cannot be skipped — there is no UPDATE statement to bypass. And the backend
> has **no order-placing code at all**, asserted against its own OpenAPI schema.
> [`docs/17-CONTROL-SURFACE-REPORT.md`](docs/17-CONTROL-SURFACE-REPORT.md) ·
> [how to run it](docs/operations/running-the-app.md). **885 tests passing.**
>
> Honest limits: no trading strategy in this project has positive measured expectancy,
> nothing has left demo, and the app controls modules rather than showing live trades —
> because there are none.
>
> **Want to see scalping run on demo right now?**
> [`docs/operations/START-SCALPING-ON-DEMO.md`](docs/operations/START-SCALPING-ON-DEMO.md)
> — 6 steps, no Python, no backend. The scalper now runs inside the EA.
> Read the warning at the top first: all 12 measured configurations lost money,
> so this validates the *plumbing*, not the strategy.
>
> Outstanding — three things, two of them five-minute jobs for you:
> - **Run `CalendarExport.mq5`** (~5 min) → unblocks the news blackout.
>   [Step-by-step](docs/operations/running-calendarexport.md).
> - **Risk per trade vs the drawdown halt** — [`docs/15-SCALPER-V2-REPORT.md`](docs/15-SCALPER-V2-REPORT.md)
>   §5.1. The two approved settings cannot coexist; recommendation is 1–2 %.
> - ~~Approval of the ICC spec~~ — ✅ approved 2026-12-13. ICC is now a chart indicator for
>   manual trading ([MT5 guide](docs/operations/using-icc.md), [TradingView guide](docs/operations/using-icc-tradingview.md)); measured on 2026 gold: stop beyond
>   the 4H swing with a 1:2 target averaged +0.50R on 48 trades, **not a proven edge** ([`docs/18-ICC-BACKTEST-REPORT.md`](docs/18-ICC-BACKTEST-REPORT.md)).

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
| [`docs/12-MODULE-ARCHITECTURE.md`](docs/12-MODULE-ARCHITECTURE.md) | **The three independent modules** — scalping, ICC swing, news — and their isolation |
| [`docs/13-SR-REPORT.md`](docs/13-SR-REPORT.md) | **S/R scoring — NEGATIVE result.** The score predicts reactions backwards, and the freshness effect that does work |
| [`docs/14-SR-FRESHNESS-REPORT.md`](docs/14-SR-FRESHNESS-REPORT.md) | **The replacement, validated.** A score that is a measured hold probability — calibration, out-of-sample test, and what it is still not |
| [`docs/15-SCALPER-V2-REPORT.md`](docs/15-SCALPER-V2-REPORT.md) | **Scalper v2 — NEGATIVE result**, and the 10 %-risk/35 %-halt conflict that made the measurement untrustworthy |
| [`docs/specs/scalper-v2-spec.md`](docs/specs/scalper-v2-spec.md) | Scalper v2 specification, written before the code — the cost arithmetic, the four exit modes, the acceptance criteria |
| [`docs/16-NEWS-ENGINE-REPORT.md`](docs/16-NEWS-ENGINE-REPORT.md) | **News engine** — blackout enforcement, and why the scenarios carry no percentages |
| [`docs/specs/news-engine-spec.md`](docs/specs/news-engine-spec.md) | News engine specification — the split between what event *times* buy you and what needs years of history |
| [`docs/17-CONTROL-SURFACE-REPORT.md`](docs/17-CONTROL-SURFACE-REPORT.md) | **The app** — backend, database, dashboard, and the dual-path emergency stop |
| [`docs/specs/control-surface-spec.md`](docs/specs/control-surface-spec.md) | Control-surface specification — why config is append-only and the stop has two paths |
| [`docs/specs/momentum-spec.md`](docs/specs/momentum-spec.md) | Momentum technical specification, written before the code |
| [`docs/specs/support-resistance-spec.md`](docs/specs/support-resistance-spec.md) | S/R technical specification, written before the code — with its falsifiable claim, and the outcome |
| [`docs/operations/`](docs/operations/) | **Step-by-step guides** — the MT5 tools (incl. [CalendarExport](docs/operations/running-calendarexport.md)), testing each phase, and [reproducing the S/R report](docs/operations/running-sr-report.md) |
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

9. **Much-tested support/resistance levels are the WEAK ones.** The SRS ranks levels by repeated
   reactions (SR-2, SR-5). Measured over **95,293 approaches**, that is backwards: a fresh untested
   level holds **~69 %** of the time, a level with five or more touches **~50 %** — a ~19 point gap
   that reproduces on M5, M15, H1 and H4 independently, on all four instruments, and survives six
   robustness variants. Each test appears to consume the liquidity that made the level work.
   → SR-2/SR-4/SR-5/SR-10 amended with your approval (ADR-015); the score is now a **calibrated
   hold probability** validated out-of-sample at 0.4 % calibration error. Caveat: a 69 % hold rate
   is **not** a 69 % win rate — applied as an entry filter it improves the momentum baseline by
   ~3 pp, and those trades still lose money.

10. **Transparent scoring is what made that finding possible.** SR-13 forced every score to be
    stored as five named components rather than one number. That is the only reason the report can
    say *which* component is broken (C1 and C5 inverted; C2 saturated and confounded with age; C3
    contributes exactly zero within a timeframe) and therefore why re-weighting cannot rescue it.
    A single opaque score would have produced "it does not work" with no explanation.

11. **A safety feature was biasing the backtest in its own favour.** With 10 % risk per trade,
    five consecutive losses is a **41 %** drawdown, so the 35 % halt fires on arithmetic alone — it
    tripped in all 12 scalper configurations on all 3 symbols. Worse, it ends runs *mid-losing-streak*,
    so the completing losses are never recorded: measured win rate reads **48.3 %** at 10 % risk and
    **30.2 %** at 1 %, for a strategy whose win probability does not depend on size at all.
    → Survivorship bias created by a protection. Documented so no future report quotes a
    halt-truncated win rate as real. The two approved settings need reconciling (`15-SCALPER-V2-REPORT.md` §5.1).

12. **The news engine shows no probabilities, and that is the feature.** NW-5 asks for
    *calibrated* probabilities. There is no forecast-vs-actual history, so there is nothing to
    calibrate — and the refusal is structural rather than a convention: the only way to populate a
    probability is a measured calibration object, and the builder returns **nothing** below 30
    matched releases rather than "0.58 (low confidence)". A caveat is easy to drop on the way to a
    UI; a missing object cannot be rendered. → This is the order the S/R score got wrong (invent,
    then validate, then get falsified) and the freshness scorer got right (measure first).

13. **The emergency stop is a file, and that is the design.** SRS §7 wants it "accessible at all
    times"; a button in a web page is not accessible when the backend is down. So the EA halts on
    the mere **existence** of `goldai_emergency_stop.txt` — content irrelevant. That gives three
    ways to stop trading in descending order of dependency: the dashboard button, a shell command,
    or creating the file by hand in any file manager. → Verified by **killing the backend process**
    and engaging anyway, not by a mock.

14. **One of my own findings was Simpson's paradox, and I caught it by controlling for a
    confounder.** `13-SR-REPORT.md` §3 reported that higher timeframes react more often (M5 52.2 %
    → H4 54.7 %). Within each touch-count bucket that ordering **vanishes and mildly reverses**:
    H4 only looked better because 23.5 % of its approaches were to fresh zones versus M5's 7.7 %.
    → SR-6's timeframe weighting is **withdrawn**, not merely reduced. The correction is recorded
    in both reports rather than edited away.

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
