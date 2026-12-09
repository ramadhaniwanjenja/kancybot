# Open Questions

Version 0.3 · updated 2026-12-09 — **all blocking questions resolved**

---

## ✅ Answered

| # | Question | Decision | ADR |
|---|---|---|---|
| **Q1** | ICC methodology of record | **SCI (`@tradesbysci`)** is the standard; Koddz's variants configurable | [ADR-005](DECISIONS.md) |
| **Q2** | ICC entry timeframe | **4H markup + 1H entry**; 30M/15M selectable for A/B testing | [ADR-005](DECISIONS.md) |
| **Q3** | ICC vs M1 scalping | **ICC is analysis-only** — signals, markup, alerts; no execution | [ADR-007](DECISIONS.md) |
| **Q4** | Risk per trade and account size | **10 % of equity, configurable per account**; any deposit accepted, owner prefers $10 start. Three guards added (pre-flight feasibility, basket cap, hard cap) — see [`07-RISK-POLICY.md`](07-RISK-POLICY.md) §2 | [ADR-010](DECISIONS.md) |
| **Q5** | Control surface | **Responsive web + Tauri desktop (Linux/Windows)**; native mobile deferred | [ADR-002](DECISIONS.md) |
| **Q6** | Where MT5 runs | **Split deployment** — Linux native throughout, MT5 + EA on a Windows VPS | [ADR-001](DECISIONS.md) |
| **Q7** | Basket directionality under Hedging | **One directional basket at a time**; opposing baskets off by default | [ADR-006](DECISIONS.md) |
| **Q8** | Economic calendar source | **Hybrid**: MT5 built-in calendar (live, archived to our DB) + **BLS** public API + **FRED**. All free, verified reachable. Historical *consensus forecast* gap declared explicitly. | [ADR-009](DECISIONS.md) |
| **Q9** | Python↔MQL5 transport | **HTTPS `WebRequest` + HMAC + TTL**; Python never places orders | [ADR-003](DECISIONS.md) |
| **Q10** | Database | **PostgreSQL**; SQLite for local dev | [ADR-004](DECISIONS.md) |
| **Q11** | EA local momentum pre-filter | **Yes** — local pre-filter + Python confirmation | [ADR-011](DECISIONS.md) |

---

## Standing defaults (no decision needed; change any time)

| # | Item | Default |
|---|---|---|
| Q12 | Wicks or body closes for level marking | Configurable; **default body close** (SCI is firm on this in the ICC UPDATE, relaxed in Crash Course #5) |
| Q13 | Candle-close confirmation on ICC entry | Configurable; **default `true`** (SCI is discretionary; close confirmation is testable and avoids repainting) |
| Q14 | Confidence scores and news probabilities | Component sub-scores plus an explicit `calibration` status. No single number published that cannot be justified — SRS §5.3 forbids uncalibrated probabilities presented as meaningful. |
| Q15 | Backtesting, which SCI explicitly rejects | We backtest anyway. SRS §10 and dev rule §11.13 require evidence before capital; his position is a learning philosophy, not a risk standard. Recorded as a deliberate divergence. |
| Q16 | Git | ✅ Done — repo initialised, docs committed, remote `github.com/ramadhaniwanjenja/kancybot` |
| Q17 | Learning/ML module timing | Deferred to Phase 8, per the SRS's own closing principle |
| Q18 | Windows VPS provider and sizing | Requirements (vCPU, RAM, region near the Exness server, uptime) are a Phase 1 deliverable; procurement is yours |

---

## The one thing still needed from you

**Approve [`02-ICC-RESEARCH-SPEC.md`](02-ICC-RESEARCH-SPEC.md).** It gates Phase 5 (the ICC analyzer)
and nothing else — Phases 1–4 and 6–7 can proceed without it.

What to look at, in priority order:

1. **§2–§6 rule tables** — these are the rules that get coded. An error here propagates into every ICC
   signal. Each rule cites a video and timestamp so you can check any of them directly.
2. **§5.1** — SCI's timeframe guidance changed between his crash course and his ICC UPDATE. Confirm
   that 4H markup + 1H entry (no 15M) matches your understanding.
3. **§7** — the discretionary points where SCI acts on judgement and we must substitute an explicit
   rule. These are labelled as *our* engineering decisions, never as his methodology.
4. **§10 gaps G-1 and G-2** — pivot strength and the "level broken" threshold. Neither is stated in
   any source, and together they determine every level the engine draws. I will calibrate both against
   SCI's own charts and bring you the results before locking them.

---

## Two items I will raise again at the right time

Not blocking now, but they will need you later:

- **Starting deposit.** I recommend $100 for the demo rather than $10 — it is what SRS §2 specifies,
  it supports the 5-position basket the SRS requires, and it keeps 10 % risk above the broker's stop
  floor. $10 works and will fail safe, but will refuse most signals. Your call; raising it once here
  and then proceeding as instructed.
- **Paid forecast history**, if calibrated news probabilities need more than we can accumulate
  (ADR-009). I will bring licence terms and pricing rather than commit the cost.
