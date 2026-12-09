# Open Questions

Version 0.2 · updated 2026-12-09 after owner decisions

⛔ = blocking (work would be wrong if I guessed) · 🔶 = non-blocking (default stated; proceeding)

---

## ✅ Answered — 2026-12-09

| # | Question | Decision | ADR |
|---|---|---|---|
| **Q1** | ICC methodology of record | **SCI (`@tradesbysci`) is the standard.** Koddz's variants ship as configurable alternatives so both can be tested on the same data. | [ADR-005](DECISIONS.md) |
| **Q2** | ICC entry timeframe | **4H markup + 1H entry**, per SCI's *MY ICC UPDATE*. 30M/15M remain selectable options for A/B testing. (Follows from Q1.) | [ADR-005](DECISIONS.md) |
| **Q3** | How ICC and M1 scalping coexist | **ICC is analysis-only** — signals, markup, levels, alerts; no execution. M1 momentum is the only executing strategy. Matches how SCI himself trades (manually, off alerts) and removes the risk conflict entirely. | [ADR-007](DECISIONS.md) |
| **Q5** | Control surface | **Responsive web dashboard + Tauri desktop app for Linux and Windows.** Native mobile deferred, not cancelled; the backend API already supports it. | [ADR-002](DECISIONS.md) |
| **Q6** | Where MT5 runs | **Split deployment** — analysis, backtesting, API, DB and UI native on Linux; MT5 + EA on a Windows VPS. No Wine in the money path. | [ADR-001](DECISIONS.md) |

---

## Still blocking

### Q4 ⛔ — The unspecified risk thresholds

SRS §12 lists these as outstanding. **My proposal: let me derive them from measured broker data in
Phase 1** (real spread distribution, real M1/H1 ATR, real stops level and margin), then bring you
arithmetic to sign off rather than guesses. Say the word and I'll proceed on that basis.

RM-4 basket profit target · RM-5 max basket loss · RM-6 daily max loss · RM-7 max spread ·
RM-8 max consecutive losing baskets · RM-9 max daily trades · RM-10 trading sessions ·
RM-11 entry cooldown · RM-12 post-news wait · RM-14 liquidation policy on limit breach.

Two things I need from you directly, because no measurement can supply them:

1. **Risk per trade as a % of equity** for the momentum engine (common ranges: 0.5–2 %).
2. **Confirmation that $100 is the real starting balance** for the momentum engine, or the figure you
   actually intend to run.

Granularity note that shapes the answer: at the 0.05-lot cap, **$1 of gold movement = $5.00 = 5 % of a
$100 account**. Whole-dollar basket thresholds correspond to sub-dollar gold moves and will trigger on
noise, so I recommend expressing them in **ATR or % of equity** with the USD equivalent displayed.

---

### Q7 ⛔ — "One directional basket at a time" vs Hedging

SRS §3.5 says "one directional basket at a time", but §2 sets **Hedging** mode and §3.3/§3.4 define
both BUY and SELL. Which do you mean?

- **(a)** All positions in a basket share one direction, and no opposite basket may open until the
  current one closes — *safer; my assumption unless you say otherwise*
- **(b)** Simultaneous long and short baskets are permitted

*Low urgency: this only blocks `BasketManager` in Phase 2, not Phase 1.*

---

### Q8 ⛔ — Economic calendar data source

MT5's built-in calendar is broker-dependent and **not available historically in the Strategy Tester**,
so news-aware backtests need an external source. SRS §5.2 also requires *historical surprise* data
(previous / forecast / actual going back years).

Do you have a preferred source or existing subscription? Free options are limited and often
licence-restricted; paid options cost money I won't commit on your behalf. **I can survey the options
with licence terms and pricing** when we reach Phase 6 — this does not block Phases 1–5.

---

## Non-blocking (proceeding with the stated default)

| # | Question | Default I am taking |
|---|---|---|
| Q9 🔶 | Transport between Python and the EA | HTTPS via MQL5 `WebRequest`, HMAC-signed, TTL-stamped. Python never places orders. |
| Q10 🔶 | Database | PostgreSQL for the backend; SQLite for local dev |
| Q11 🔶 | Does the EA run a local momentum pre-filter? | Yes — local pre-filter plus Python confirmation, so M1 latency and the Python-independence requirement are both satisfied |
| Q12 🔶 | Wicks or body closes for level marking | Configurable; **default body close** (SCI is firm on this in the ICC UPDATE, relaxed in Crash Course #5) |
| Q13 🔶 | Candle-close confirmation on ICC entry | Configurable; **default `true`** (SCI is discretionary here; close confirmation is testable and avoids repainting) |
| Q14 🔶 | Confidence scores and news probabilities | Emit component sub-scores plus an explicit `calibration` status. I will not publish a single number I cannot justify — SRS §5.3 forbids uncalibrated probabilities presented as meaningful. |
| Q15 🔶 | Backtesting, which SCI explicitly rejects | We backtest anyway. SRS §10 and your rule §11.13 require evidence before live capital; his position is a learning philosophy, not a risk standard. Recorded as a deliberate divergence. |
| Q16 🔶 | Git | Initialise a repo and commit these docs as the baseline, so model versions and parameter changes are traceable per SRS §6 |
| Q17 🔶 | Learning/ML module timing | Deferred to Phase 8, per the SRS's own closing principle |
| Q18 🔶 | Windows VPS provider and sizing | I will specify requirements (vCPU, RAM, region near the Exness server, uptime) in Phase 1; procurement is yours |
