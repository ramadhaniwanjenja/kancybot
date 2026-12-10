# Three Independent Modules — Understanding, Conflicts and Redesign Plan

Version 1.0 · 2026-12-10 · **Response to the owner's project clarification. No code changed yet.**

This document answers the five things you asked for before modification, in order.

---

## 1. Confirmation — the three independent modules

Confirmed. Three modules, independently switchable, never blended into one strategy.

| | Module | Trades? | Timeframe | Character |
|---|---|---|---|---|
| **1** | **Automated Scalping Engine** | ✅ Yes | M1 | Active, timing-sensitive, many small net profits |
| **2** | **ICC Swing Trading Engine** | ✅ Yes | 4H markup / 1H entry | Fewer, larger, structural opportunities |
| **3** | **Economic News Prediction** | ❌ No | Event-driven | Independent analysis service |

### What I understand each to require

**Module 1 — Scalping.** Its own ON/OFF. Continuous monitoring, direction from
market conditions (never alternating), 60-second minimum normal hold with
emergency exits exempt, blue/red basket awareness, four exit approaches to be
built and compared, all decisions on **net** profit after spread, commission,
swap and execution costs.

**Module 2 — ICC.** Its own ON/OFF, its own strategy analysis, market structure,
S/R confirmation, entries, stop-loss, take-profit, position management and risk
limits. Entries never mixed with the scalper. Research spec approved before the
trading rules are implemented.

**Module 3 — News.** Its own ON/OFF. Runs even when both trading modules are off.
May inform them; may **never** execute on its own. Probabilities from a
documented, calibrated model, presented as estimates and not instructions.

### Module isolation

Confirmed as a hard requirement, and it is the part most likely to cause a real
incident if done loosely. Each trading module gets:

| | Scalping | ICC |
|---|---|---|
| Magic number | `20261210` | `20261211` |
| Position ownership | only its own magic | only its own magic |
| Risk allocation | its own slice of equity | its own slice |
| Basket accounting | separate | separate |
| Daily counters | separate | separate |
| Kill switch | **shared** — one emergency stop halts everything | **shared** |

Every position scan in `RiskGate`, `BasketManager` and `Reconciler` already
filters by magic number, so the foundation is correct. What changes is that the
magic number becomes **per-module** rather than global.

The kill switch stays shared deliberately: an emergency stop that halts only one
module is not an emergency stop.

---

## 2. The redesigned scalping lifecycle

### 2.1 ⚠️ First — the arithmetic that constrains the design

You asked for "relatively small profits repeatedly". I have to show you why that
specific instruction, taken literally, cannot work — and then how to get what you
actually want.

Breakeven win rate including round-trip cost is:

```
p = (S + C) / (T + S)        T = target, S = stop, C = round-trip cost
```

Measured on your account, with `TR` = median M1 true range:

| Symbol | Target | Stop | Cost as % of target | **Breakeven win rate** |
|---|---|---|---|---|
| XAUUSDm | 0.25×TR | 1×TR | 88 % | **97.7 %** ❌ impossible |
| XAUUSDm | 0.50×TR | 1×TR | 44 % | **81.4 %** ⚠️ |
| XAUUSDm | 1.00×TR | 1×TR | 22 % | 61.0 % |
| XAUUSDm | 2.00×TR | 1×TR | 11 % | **40.7 %** ✅ |
| XAUUSDm | 4.00×TR | 1×TR | 6 % | **24.4 %** ✅ |
| USTECm | 0.25×TR | 1×TR | 68 % | **93.5 %** ❌ |
| USTECm | 1.00×TR | 1×TR | 17 % | 58.5 % |
| USTECm | 2.00×TR | 1×TR | 8 % | **39.0 %** ✅ |
| USOILm | 1.00×TR | 1×TR | 59 % | 79.4 % ⚠️ |

**Smaller targets make the problem worse, not better**, because cost is a fixed
toll per trade. A target of a quarter of an average bar needs a 94–128 % win
rate, which does not exist.

### 2.2 And on the 80 % win rate target

An 80 % win rate sounds like it must be profitable. It is not, on its own:

```
0.80 = (S + C) / (T + S)   ⟹   T = 0.25·S + 1.25·C
```

| Symbol | With stop = 1×TR | Target needed for 80 % to **break even** | Reward : risk |
|---|---|---|---|
| XAUUSDm | 1.812 | 0.953 | **0.53** |
| BTCUSDm | 52.35 | 29.09 | 0.56 |
| USTECm | 13.25 | 6.11 | 0.46 |

So **an 80 % win rate at roughly 1:2 reward:risk is exactly breakeven.** To
profit at 80 % you need a *better* reward:risk than that. Win rate on its own
proves nothing, which is why I will report net expectancy as the headline and
win rate as a secondary statistic.

I am treating 80 % as you framed it — an aspirational research target, with
positive net expectancy, controlled drawdown and out-of-sample validation as the
mandatory conditions.

### 2.3 How I reconcile this with what you actually want

Your intent, as I read it: **many short trades, each banking a modest amount, a
high proportion of them winners, and no deep drawdowns.**

That is achievable. The word that has to change meaning is "small":

| "Small" means | Workable? |
|---|---|
| Small **relative to cost** (target < 0.5×TR) | ❌ Needs an impossible win rate |
| Small in **time** (seconds to minutes) | ✅ Yes |
| Small in **dollars** (modest P/L per trade) | ✅ Yes — achieved via position *size*, not a tiny target |

So: target **1.0–2.0 × TR**, hold **1–10 minutes**, position sized so the dollar
result per trade is modest. That delivers frequent, short, small-dollar wins at a
breakeven win rate of 39–61 % — demanding but real — instead of 94 %+.

### 2.4 A free 27–37 % improvement: trade only the active hours

Newly measured. Median M1 true range varies enormously by hour, while spread does
not, so the cost ratio swings:

| Symbol | All hours | Best 6 hours | Improvement |
|---|---|---|---|
| XAUUSDm | 0.113 | **0.077** | **32 % better** |
| USTECm | 0.076 | **0.047** | **37 % better** |
| BTCUSDm | 0.128 | **0.093** | **27 % better** |

The best hours are **13:00–17:00 UTC** on every symbol — the London/New York
overlap. The worst are 20:00–23:00, around the rollover.

This is the single cheapest improvement available: it changes no strategy logic
and improves the cost ratio by about a third. It also matches SCI's own session
preference (`ICC spec` E-7).

### 2.5 The lifecycle

```
          ┌──────────────── SCALPING: OFF ────────────────┐
          │  no new entries                               │
          │  existing positions still managed & protected │
          └───────────────────────┬───────────────────────┘
                                  │  user switches ON
                                  ▼
  ┌─ 1. GATE ─────────────────────────────────────────────────────────┐
  │  session window (13-17 UTC default)  ·  not rollover              │
  │  spread/ATR below threshold  ·  no news blackout                  │
  │  risk limits clear  ·  kill switch clear                          │
  └───────────────────────────────┬───────────────────────────────────┘
                                  ▼
  ┌─ 2. SIGNAL ───────────────────────────────────────────────────────┐
  │  direction from market conditions ONLY                            │
  │  target = k x ATR, k chosen so cost <= 25% of target              │
  │  stop   = ATR-scaled, never tighter than 2 x spread               │
  └───────────────────────────────┬───────────────────────────────────┘
                                  ▼
  ┌─ 3. RISK GATE (unchanged) ────────────────────────────────────────┐
  │  sizing, exposure caps, portfolio cap, margin                     │
  └───────────────────────────────┬───────────────────────────────────┘
                                  ▼
  ┌─ 4. OPEN ─────────────────────────────────────────────────────────┐
  │  server-side stop ALWAYS  ·  scalping magic number                │
  │  record opened_at for the minimum-hold clock                      │
  └───────────────────────────────┬───────────────────────────────────┘
                                  ▼
  ┌─ 5. MANAGE (every tick) ──────────────────────────────────────────┐
  │                                                                   │
  │  ALWAYS CHECKED — minimum hold NEVER applies:                     │
  │    • emergency stop        • daily loss limit                     │
  │    • total drawdown halt   • basket max loss                      │
  │    • maximum holding time  • individual stop-loss (broker-side)   │
  │                                                                   │
  │  ONLY AFTER 60 SECONDS:                                           │
  │    • individual profit-taking                                     │
  │    • basket profit target                                         │
  │    • majority-profitable (blue/red) evaluation                    │
  │                                                                   │
  │  Every decision on NET: gross − spread + commission + swap        │
  └───────────────────────────────┬───────────────────────────────────┘
                                  ▼
  ┌─ 6. CLOSE ────────────────────────────────────────────────────────┐
  │  per the active exit mode (§2.7)  ·  record reason  ·  cooldown   │
  └───────────────────────────────┬───────────────────────────────────┘
                                  └──────────▶ back to 1
```

### 2.6 The 60-second minimum hold

Implemented exactly as you specified, and the split matters:

| Exit type | Delayed by the minimum hold? |
|---|---|
| Emergency stop (either kill-switch path) | ❌ **Never** |
| Individual stop-loss | ❌ **Never** — it is server-side and we cannot delay it even if we wanted to |
| Daily loss limit | ❌ Never |
| Total drawdown halt | ❌ Never |
| Basket maximum loss | ❌ Never |
| Maximum holding time | ❌ Never (it is the opposite constraint) |
| Individual profit-taking | ✅ Yes |
| Basket profit target | ✅ Yes |
| Majority-profitable evaluation | ✅ Yes |

The rule in one line: **the minimum hold can delay taking a profit; it can never
delay limiting a loss.**

Its purpose is to stop the engine closing a position on the first favourable tick
and paying a full round-trip cost for a few cents of movement — which, given
§2.1, is the fastest way to lose money.

### 2.7 The four exit approaches to build and compare

As you specified. All four will be implemented and backtested on identical data,
with net expectancy as the headline metric.

| # | Mode | Rule |
|---|---|---|
| **A** | Individual profit-taking | Each position has its own target; closes independently |
| **B** | Basket target | Nothing closes until combined **net** reaches the basket target, then all close |
| **C** | Majority-profitable (blue/red) | When ≥ *N* of *M* positions are net-positive, evaluate whether closing the blue subset, or the whole basket, yields the better net result |
| **D** | Hybrid | Individual emergency stops + basket-level profit target (your description) |

> ⚠️ **A warning about mode C, which I will measure rather than assume.**
> Systematically closing winners while keeping losers produces a **high win rate
> and negative expectancy** — it is the classic "cut the flowers, water the
> weeds" pattern. It will look like success on a win-rate chart and lose money.
>
> This is exactly why §2.2 matters: mode C is the approach most likely to hit an
> 80 % win rate *and* lose money. The comparison will therefore rank on **net
> expectancy per trade**, and report win rate alongside it, never instead of it.
>
> Your own instruction already guards against the failure mode: *"it must never
> hold losing trades indefinitely while waiting for them to turn blue."* That
> becomes the **maximum holding time** limit, which overrides mode C.

### 2.8 BUY and SELL, and whether to allow both at once

Direction comes from market conditions only — never alternation, never a
heuristic like "we were long last time".

Simultaneous opposite positions: **I will test it rather than assume it.** It
currently conflicts with ADR-006 (see §3). My prior is that it is harmful,
because a simultaneous long and short on one symbol pays spread twice to hold a
net-flat book, and the measured spread is already the binding constraint. But
that is a prediction, and the comparison will settle it.

---

## 3. Conflicts with the current SRS and prior decisions

Seven, ordered by how much they change.

### 3.1 ⚠️ MAJOR — ICC becomes an executing module, reversing ADR-007

| | |
|---|---|
| **SRS §4** | ICC is part of the *Trading Strategy Analyzer* — it produces setups |
| **ADR-007** | ICC is **analysis-only**; `RiskGate` refuses `icc_*` signals by tag |
| **Your clarification** | ICC is a **Swing Trading Engine** with its own entries, stop-loss, take-profit, position management and risk limits |

This is a direct reversal, and ADR-007 existed for a measured reason:

| Symbol | ICC H1 stop | Risk at minimum lot | Equity needed for 10 % |
|---|---|---|---|
| **XAUUSDm** | **$38.34** | **$38.34** | **$383** |
| BTCUSDm | $1,089 | $10.89 | $109 |
| USTECm | 207 pts | $10.36 | $104 |

**At $100, ICC on gold will be refused every time** — the stop risks 38 % of the
account at the broker minimum lot, and there is no smaller size. Phase 3
independently confirmed this: gold H1 produced **zero trades** for the same
reason.

I will build ICC as an executing module as you have specified. But you should
know in advance that on a $100 account it will trade **nasdaq and bitcoin only**,
and gold ICC will log a refusal every time a setup appears. That is not a bug and
I would rather you hear it now than see it in a log.

**Options:** (a) build it to execute and accept gold being refused until the
account grows; (b) fund to ~$400 and all three become tradeable; (c) ICC executes
on nasdaq/bitcoin and stays analysis-only on gold. **Your call — I will proceed
with (a) unless you say otherwise**, since it matches your instruction literally
and degrades safely.

### 3.2 ⚠️ ADR-006 — "one directional basket at a time"

SRS §3.5 says it; you now want simultaneous BUY/SELL *investigated*. I will add
it as a measured configuration rather than switch the default. Default stays
one-directional; the comparison decides.

### 3.3 ✅ RESOLVED — the volume cap

You wrote *"subject to the approved broker-specific exposure design"*, which I
read as approving the notional-equivalent cap from
[`11-BACKTEST-REPORT.md`](11-BACKTEST-REPORT.md) §2. Gold keeps SRS §2's 0.05
exactly; the others scale to equal notional. **Say so if I have read that wrong**
— it is the one item I am treating as approved by implication rather than
explicitly.

### 3.4 New requirements not in the SRS

Four additions, all of which I regard as improvements:

| Requirement | Status |
|---|---|
| **60-second minimum holding period** | New. Not in the SRS. |
| **Total drawdown protection** | New — and it closes a real gap. The 20 %/day limit allowed an 88–97 % loss across a long run (`11-BACKTEST-REPORT.md` §5). I had recommended this independently; proposing **35 %**. |
| **Maximum holding-time protection** | New. Also what stops mode C holding losers indefinitely. |
| **Blue/red majority-profitable management** | New. Mode C above. |

### 3.5 SRS §3.5's "one directional basket" vs five positions

Minor but worth stating: with a 60-second minimum hold and up to five positions,
the engine can accumulate five same-direction positions on one move. Cooldown
(RM-11) already limits this. I will keep the cooldown and measure whether five
positions is ever reached in practice.

### 3.6 "Prioritize capturing small net profits frequently" vs measured cost

Covered in §2.1–2.3. I am implementing your intent via target sizing and position
sizing, not via sub-cost targets, and saying so explicitly because it is a
deliberate interpretation of your instruction rather than a literal reading.

### 3.7 Phase ordering

Your instruction moves the scalping redesign ahead of Phase 4 (S/R). The roadmap
had S/R next. **Following your ordering**, and noting that S/R was my own
recommended lever for the win rate — so Phase 4 remains directly relevant and is
not being dropped, only deferred.

---

## 4. Proposed updated architecture

```
┌──────────────────────── CONTROL SURFACE ────────────────────────┐
│   [ SCALPING  ON/OFF ]  [ ICC  ON/OFF ]  [ NEWS  ON/OFF ]       │
│                    [ EMERGENCY STOP — halts ALL ]               │
└───────────────────────────────┬─────────────────────────────────┘
                                ▼
┌──────────────────────── BACKEND / API ──────────────────────────┐
│  per-module enable flags · per-module config · audit trail      │
└───────┬─────────────────────┬─────────────────────┬─────────────┘
        ▼                     ▼                     ▼
┌───────────────┐   ┌───────────────────┐   ┌──────────────────────┐
│  MODULE 1     │   │  MODULE 2         │   │  MODULE 3            │
│  SCALPING     │   │  ICC SWING        │   │  NEWS                │
│  M1           │   │  4H markup/1H     │   │  CPI PPI NFP FOMC    │
│               │   │                   │   │                      │
│  magic        │   │  magic            │   │  NO magic —          │
│  20261210     │   │  20261211         │   │  never trades        │
│               │   │                   │   │                      │
│  own risk     │   │  own risk         │   │  advisory only       │
│  own basket   │   │  own basket       │   │  runs when both      │
│  own counters │   │  own counters     │   │  trading modules off │
└───────┬───────┘   └─────────┬─────────┘   └──────────┬───────────┘
        │                     │                        │
        │   ┌─────────────────┴────────────┐           │ blackout +
        │   │  SHARED INFRASTRUCTURE       │◀──────────┘ scenarios
        └──▶│  RiskGate · OrderExecutor    │
            │  SpecLoader · Journal        │
            │  Reconciler · KillSwitch     │
            │  Support & Resistance        │
            └──────────────┬───────────────┘
                           ▼
                   MetaTrader 5 → Exness Demo
```

### 4.1 What changes in the existing code

| Component | Change |
|---|---|
| `Config.mqh` | Per-module enable flags, per-module magic numbers, per-module risk allocation |
| `RiskGate` | Takes a module identity; all scans filter by that module's magic. Adds total-drawdown and maximum-holding-time checks. |
| `BasketManager` | Per-module baskets; four exit modes; minimum-hold clock; blue/red evaluation |
| `OrderExecutor` | Unchanged — already magic-aware |
| `Reconciler` | Reconciles each module separately |
| `KillSwitch` | Unchanged — deliberately global |
| `SpecLoader`, `Journal` | Unchanged |

### 4.2 What stays firmly in place

- **MQL5 owns execution and hard risk**, working with Python dead
- **Every position carries a server-side stop**
- **Demo only.** The EA refuses to start on a live account without explicit
  authorisation *and* a separate token. Nothing in this redesign changes that.
- No martingale, no grid recovery, no lot doubling

---

## 5. Preserving the Phase 3 implementation

As instructed, the existing momentum implementation is **frozen, not replaced**:

| Current | Becomes |
|---|---|
| `goldai/strategies/momentum.py` | `goldai/strategies/momentum_v1.py` — frozen, tests retained |
| — | `goldai/strategies/scalper_v2.py` — the redesign |

Both remain runnable through the same backtest engine, so every v2 result is
reported **against the v1 baseline** on identical data. A redesign that cannot
beat a known-losing baseline is not an improvement, and I want that comparison to
be impossible to skip.

`docs/11-BACKTEST-REPORT.md` stays as the v1 record.

---

## 6. The redesign plan

Not indicator-swapping or parameter tuning — you ruled both out, and §2.1 shows
why tuning cannot close an 8-cents-against-72-cents gap.

### 6.1 What was actually wrong with v1

| Flaw | Why it cost money |
|---|---|
| **Breakout entry** | Entering on a close above the prior 20-bar high buys at the *top* of a bar — the worst fill — then pays the spread. Double penalty. |
| **No session filter** | Traded all 24 hours, including the 20:00–23:00 window where the cost ratio is ~2× worse |
| **Target set by R multiple, not by cost** | 1.5R with no reference to the spread, so cost was whatever it happened to be |
| **No minimum hold** | Round-trip cost paid on trades lasting a single bar |

### 6.2 The v2 candidates to build and compare

Each is a genuinely different method, not a re-parameterisation.

| Candidate | Entry idea | Why it should reduce cost per unit of edge |
|---|---|---|
| **V2-A: pullback / mean reversion** | Buy a dip *within* an established uptrend rather than a breakout | Fills at a *better* price, so effective cost per trade falls. Opposite side of the spread from v1. |
| **V2-B: volatility expansion** | Enter when ATR is rising, not merely inside a band | A larger expected move makes the fixed cost a smaller share |
| **V2-C: cost-anchored targets** | Target set as `k × round-trip cost` with `k ≥ 4`, stop ATR-scaled | Makes "cost ≤ 25 % of target" a structural guarantee instead of an outcome |
| **V2-D: session-restricted** | Trade only 13:00–17:00 UTC | Measured 27–37 % better cost ratio (§2.4) |

**V2-C and V2-D apply to all candidates** — they are filters, not entry logic. The
real comparison is **V2-A vs V2-B vs v1**, each with and without C and D, so the
contribution of each change is separable.

### 6.3 Mandatory conditions before any v2 is recommended

Your conditions, which I will hold to:

- ✅ **Positive net expectancy** per trade, after all measured costs
- ✅ **Controlled drawdown** — total drawdown halt at 35 %, respected in backtest
- ✅ **Out-of-sample validation** — chronological split, never random
- ✅ **Beats the v1 baseline** on identical data
- ✅ **Adequate sample** — ≥ 100 closed trades, with the count stated prominently

And one I am adding: **net expectancy is the headline, win rate is secondary.**
Per §2.2 and §2.7, a high win rate is the most likely way to produce a
convincing-looking losing strategy.

### 6.4 If no candidate passes

I will say so, as I did for v1, and present the evidence rather than tuning until
something looks good. The honest alternatives at that point would be: a larger
account to reach the timeframes where cost is 10× less of the move, or
higher-timeframe analysis with manual execution.

---

## 7. What I need from you

| # | Question | My default if you don't mind |
|---|---|---|
| 1 | **ICC on gold at $100** — accept refusals (a), fund to ~$400 (b), or analysis-only on gold (c)? | **(a)** — matches your instruction literally and degrades safely |
| 2 | **Volume cap** — is my reading of "approved broker-specific exposure design" correct? | Treating as approved |
| 3 | **Total drawdown halt** at 35 %? | 35 % |
| 4 | **Maximum holding time** — propose 60 minutes for scalping | 60 min |
| 5 | **Session window** — 13:00–17:00 UTC is measurably best; widen to 07:00–21:00 for more trades? | **13:00–17:00** for the redesign, since cost is the binding constraint |

None of these block me starting. I will proceed with the defaults and flag
anything that turns out to matter.

---

## 8. Order of work

1. **Freeze v1** as `momentum_v1.py`, baseline preserved
2. **Module isolation**: per-module magic numbers, flags, risk allocation
3. **Scalping lifecycle**: minimum hold, maximum holding time, total drawdown halt
4. **Four exit modes** A/B/C/D, selectable
5. **V2 entry candidates** A and B, plus the C/D filters
6. **Backtest the full matrix** against the v1 baseline, out-of-sample
7. **Report honestly** — `docs/13-SCALPER-V2-REPORT.md`
8. **Then Phase 4** (Support & Resistance), then ICC, News, database, backend, UI
   per the approved roadmap — none of which is dropped

**Demo only throughout.** No live trading without your explicit written
authorisation.
