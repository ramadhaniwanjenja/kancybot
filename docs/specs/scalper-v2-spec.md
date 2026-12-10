# Scalping Engine v2 — Technical Specification

Version 0.1 · 2026-12-10 · **Written before implementation** (dev rule §11.3)

Redesign of Module 1 (Automated Scalping Engine) per your project clarification,
recorded in [`../12-MODULE-ARCHITECTURE.md`](../12-MODULE-ARCHITECTURE.md).

v1 is **frozen and losing** — net negative on every symbol in both in-sample and
out-of-sample periods ([`../11-BACKTEST-REPORT.md`](../11-BACKTEST-REPORT.md)).
Every v2 configuration is measured against it on identical data.

---

## 0. The constraint everything else obeys

Breakeven win rate including round-trip cost:

```
p = (S + C) / (T + S)       T = target, S = stop, C = round-trip cost
```

Measured on your account, this says one thing loudly: **a small target is the
expensive choice.** Cost is a fixed toll per trade, so shrinking the target
raises the toll's share of it.

| Target (× median M1 true range) | Cost as % of target | Breakeven win rate, gold |
|---|---|---|
| 0.25 | 88 % | **97.7 %** — impossible |
| 0.50 | 44 % | 81.4 % |
| 1.00 | 22 % | 61.0 % |
| **2.00** | **11 %** | **40.7 %** ✅ |

So v2's targets are **cost-anchored**, not R-anchored. v1 used a fixed 1.5 ×
stop and never asked what that cost. v2 requires:

```
target >= cost_floor_multiple × round_trip_cost      default 4.0
```

and takes the larger of that and the ATR-based target. §9's matrix measures
whether this alone changes the outcome.

**This is the interpretation of "small profits repeatedly" recorded in
`12-MODULE-ARCHITECTURE.md` §2.3:** small in *time* and in *dollars* (via
position size), never small relative to cost.

---

## 1. Scope and module isolation

| | |
|---|---|
| Symbols | `XAUUSDm`, `BTCUSDm`, `USTECm`. **Oil excluded** — spread is 29 % of a median M1 bar (`10-DATA-REPORT.md` §4) |
| Timeframe | M1 entries; M5 for S/R context |
| Magic number | `20261210` (scalping only; ICC gets `20261211`) |
| Kill switch | **Shared** — an emergency stop that halts one module is not an emergency stop |
| Everything else | Separate: risk slice, basket accounting, daily counters, ON/OFF |

---

## 2. Gate — when the engine may look for a trade at all

Checked before any signal work (cheapest rejections first):

| Gate | Default | Source |
|---|---|---|
| Module enabled | — | your clarification |
| Kill switch clear | — | EX-11 |
| **Session window** | **13:00–17:00 UTC** | measured, §2.1 |
| Not within rollover | 20:00–23:00 excluded | `10-DATA-REPORT.md` §3 |
| Spread / ATR below threshold | 0.15 | RM-7 |
| No news blackout | — | NW-* (inactive until Phase 6) |
| Risk limits clear | — | RM-1…RM-14 |

### 2.1 The session filter is the cheapest improvement available

Median M1 true range varies by hour; spread does not. So the cost ratio does:

| Symbol | All hours | 13:00–17:00 UTC | Improvement |
|---|---|---|---|
| XAUUSDm | 0.113 | 0.077 | **32 % better** |
| USTECm | 0.076 | 0.047 | **37 % better** |
| BTCUSDm | 0.128 | 0.093 | **27 % better** |

It changes no strategy logic. It is tested as its own variant (§8) precisely so
its contribution can be separated from everything else.

---

## 3. Signal — direction from market conditions only

Never alternation, never "we were long last time". Three candidate signal
models, measured against each other and against v1:

| ID | Model | Rationale |
|---|---|---|
| **S0** | v1 rules unchanged | The control. Isolates what the v2 *lifecycle* changes contribute |
| **S1** | v1 rules + pullback entry | v1 bought Donchian breakouts — the worst price in the move, and where an ATR stop is furthest |
| **S2** | v1 rules + S/R freshness confirmation | Phase 4's filter; measured at +2.9 pp win rate out-of-sample |

### 3.1 S1 — pullback entry

Trend is established the same way v1 established it (EMA alignment plus RSI
band), but entry waits for a **retrace toward EMA21** instead of a breakout:

```
BUY  when  trend is up  AND  low <= ema_slow × (1 + pullback_tolerance)
           AND  close > ema_slow        (retrace held, not broken)
SELL mirror
```

`pullback_tolerance` default **0.001**. The claim is narrow and testable: a
better entry price reduces adverse excursion, so the same ATR stop survives more
noise. §9 measures it.

### 3.2 S2 — S/R confirmation

M5 freshness zones gating M1 entries, per
[`../14-SR-FRESHNESS-REPORT.md`](../14-SR-FRESHNESS-REPORT.md). Blocks a BUY
when a STRONG (≈69 % hold) resistance sits within `confirm_atr_distance × ATR`
above entry, and mirror for SELL.

Already measured on the v1 trade set: **+2.9 pp win rate, +$0.58 per trade,
out-of-sample** — consistent in direction, not statistically established, and
the allowed trades still lost money. Carried into v2 as a variant, not as an
assumption.

---

## 4. Position sizing and stops

Unchanged from v1 — `size_position` is shared with the live gate and is not
being re-litigated here:

- Risk 10 % of equity per trade (ADR-010), rounded **down** to volume step
- Stop never tighter than `max(broker stops_level, 2 × spread)`
- Notional-equivalent volume cap (`11-BACKTEST-REPORT.md` §2)
- Stop distance `1.5 × ATR` (approved, `10-DATA-REPORT.md` §5.4)

---

## 5. The 60-second minimum hold

**The minimum hold can delay taking a profit. It can never delay limiting a
loss.** That single line is the whole rule.

| Exit | Delayed? |
|---|---|
| Emergency stop (either path) | ❌ Never |
| Individual stop-loss (server-side) | ❌ Never — and we could not delay it if we wanted to |
| Daily loss limit | ❌ Never |
| Total drawdown halt | ❌ Never |
| Basket maximum loss | ❌ Never |
| Maximum holding time | ❌ Never — it is the opposite constraint |
| Individual profit-taking | ✅ Yes |
| Basket profit target | ✅ Yes |
| Majority-profitable evaluation | ✅ Yes |

Purpose: stop the engine paying a full round-trip cost to capture a few cents on
the first favourable tick, which §0 shows is the fastest way to lose money.

---

## 6. Hard protections (always on, never delayed)

| Protection | Default | Status |
|---|---|---|
| Maximum holding time | **60 minutes** | New — not in the SRS. Also what stops mode C holding losers forever |
| **Total drawdown halt** | **35 %** of peak equity | New. Closes a real gap: the 20 %/day limit permitted an 88–97 % loss over a long run (`11-BACKTEST-REPORT.md` §5) |
| Daily loss limit | 20 % | RM-6, existing |
| Basket max loss | existing | EX-10 |
| Max positions / volume | 5 / notional cap | EX-3, EX-4 |

The drawdown halt is **one-way within a run**: once tripped, no new entries.
A halt that resets itself is not a halt.

---

## 7. The four exit modes

All four built, all four measured on identical data.

| # | Mode | Rule |
|---|---|---|
| **A** | Individual | Each position has its own target and closes independently |
| **B** | Basket target | Nothing closes until combined **net** reaches the basket target; then all close |
| **C** | Majority-profitable (blue/red) | When ≥ *N* of *M* positions are net-positive, compare closing the blue subset against closing everything, and take the better **net** result |
| **D** | Hybrid | Individual stops + basket-level profit target |

### 7.1 ⚠️ Mode C is predicted to fail, and the metric is chosen so it cannot hide

Systematically closing winners while holding losers produces a **high win rate
and negative expectancy** — "cut the flowers, water the weeds". Mode C is the
approach most likely to reach an 80 % win rate *and* lose money.

The comparison therefore ranks on **net expectancy per trade**, with win rate
reported beside it, never instead of it. Your own instruction — *"it must never
hold losing trades indefinitely while waiting for them to turn blue"* — is
enforced by the maximum holding time, which overrides mode C.

This is a prediction, recorded before the measurement. §9 will confirm or refute
it.

---

## 8. Simultaneous BUY and SELL

Default stays **one direction at a time** (ADR-006, SRS §3.5). Both-directions
is a measured configuration, not a changed default.

Prior, recorded now: **harmful.** A simultaneous long and short on one symbol
pays the spread twice to hold a net-flat book, and spread is already the binding
constraint. The comparison settles it.

---

## 9. The measurement matrix

Signal models × exit modes, every cell on identical data, in-sample and
out-of-sample:

```
{S0, S1, S2} × {A, B, C, D}  +  v1 baseline  +  session-filter-only
```

**Headline metric: net expectancy per trade.** Reported alongside, always:

- trade count (an expectancy from 20 trades is not a measurement)
- win rate
- maximum drawdown
- in-sample **and** out-of-sample, stated separately and never pooled

### 9.1 Acceptance

A configuration is a candidate for demo deployment only if **all** hold:

1. Positive net expectancy **out-of-sample**
2. ≥ 100 out-of-sample trades
3. Maximum drawdown < 35 %
4. In-sample and out-of-sample agree in sign

Anything else is reported as a negative result. Given §0's arithmetic and the
v1 result, **the expected outcome is that no configuration passes.** That is a
legitimate finding and will be reported as one rather than tuned away.

### 9.2 What this cannot establish

A backtest on M1 bars cannot resolve intrabar sequencing. Where a bar touches
both stop and target, the **stop is assumed first** — the same convention v1
used, so the comparison stays fair, and it resolves ambiguity against the
strategy.

---

## 10. Parameters

| Parameter | Default | Status |
|---|---|---|
| `session_start_utc` / `session_end_utc` | 13 / 17 | Measured (§2.1) |
| `cost_floor_multiple` | 4.0 | Proposed — target ≥ 4 × round-trip cost |
| `target_atr_multiple` | 2.0 | Proposed (§0) |
| `stop_atr_multiple` | 1.5 | Approved |
| `min_hold_seconds` | 60 | **Your specification** |
| `max_hold_minutes` | 60 | Proposed |
| `total_drawdown_halt_percent` | 35 | Proposed |
| `blue_majority_n` | 3 of 5 | Proposed (mode C) |
| `pullback_tolerance` | 0.001 | Proposed (S1) |
| `allow_both_directions` | false | ADR-006 |

None is a finding. §9 decides what survives.

---

## 11. Requirement coverage

| ID | Requirement | Where |
|---|---|---|
| MO-1 | EMA/RSI/ATR/highs/lows/body/spread/volatility | §3 (inherited from v1) |
| MO-2 | Indicators are candidates to be tested | §9 |
| MO-3/4 | Precise BUY/SELL conditions | §3 |
| MO-5 | Documented entry reason; no trade just because a slot is free | §3, every signal carries its predicate |
| MO-6 | Confirmation, invalidation, exit, cooldown | §3, §5, §7 |
| MO-7 | Exact rules were outstanding | **Closed by this document** |
| EX-3/4 | Max 5 positions, volume cap | §6 |
| EX-5 | One directional basket | §8 |
| EX-9/10 | Basket profit target / max loss | §7 |
| EX-12 | No martingale, no grid, no lot doubling | Not implemented, and not implementable — sizing is a pure function of equity and stop distance |
| RM-6 | Daily loss limit | §6 |

---

## 12. Approval

- [ ] §0's reading of "small profits repeatedly" — small in time and dollars, never relative to cost
- [ ] The 13:00–17:00 UTC session window as the default
- [ ] 35 % total drawdown halt and 60-minute maximum hold
- [ ] §9.1's acceptance criteria, **including** that failing them means no deployment

Implementation proceeds on the understanding that §10 is provisional and §9
governs what survives.
