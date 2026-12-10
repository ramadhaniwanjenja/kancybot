# Scalping Engine v2 — Measurement Report

Version 1.0 · 2026-12-10 · **Measured**, not estimated

Implements and measures `docs/specs/scalper-v2-spec.md`. Reproduce with:

```
make scalper-matrix HIST=path/to/goldai_history SPECS=goldai_specs.json
```

---

## 0. Two findings, and the second one matters more

**Finding 1 — no configuration is deployable.** Twelve configurations (3 signal
models × 4 exit modes), both splits, measured against the frozen v1 baseline.
**None passes the spec §9.1 acceptance criteria.** The spec predicted this in
advance.

**Finding 2 — and this is the important one.** The reason the measurement is so
weak is not the strategy. It is that **10 % risk per trade and a 35 % drawdown
halt cannot coexist**:

| Consecutive losses at 10 % risk | Equity from $100 | Drawdown |
|---|---|---|
| 3 | $72.90 | 27.1 % |
| 4 | $65.61 | 34.4 % |
| **5** | **$59.05** | **41.0 %** ← halt already tripped |

Five losing trades in a row ends the run. That is arithmetic, independent of any
strategy. At a ~35 % win rate, a five-loss streak inside a hundred-trade run is
close to certain — so **the halt fired on all three symbols in all twelve
configurations**, truncating every single run.

The samples that survive are 15–77 trades. That is not a measurement, and
§2 shows it produced a result that reversed sign between splits.

**This is a conflict between two approved settings** — ADR-010's 10 % risk and
spec §6's 35 % halt — not a strategy defect. §4 sets out your options.

---

## 1. The matrix

Pooled across XAUUSDm, BTCUSDm and USTECm (oil excluded — its spread is 29 % of
a median M1 bar). 10 % risk per trade, as approved.

### Baseline — frozen v1

| Configuration | Split | Trades | Net | Expectancy | Win % |
|---|---|---|---|---|---|
| v1 baseline | in-sample | 532 | −280.74 | **−0.5277** | 40.4 % |
| v1 baseline | out-of-sample | 657 | −258.98 | **−0.3942** | 41.1 % |

v1 never halts — it risks the same 10 % but holds one position at a time, so it
loses more slowly than the basket engine and never reaches 35 % drawdown.

### In-sample, ranked by net expectancy

| Configuration | Trades | Net | Expectancy | Win % | maxDD % |
|---|---|---|---|---|---|
| S2 breakout+SR × B basket target | 68 | +47.25 | **+0.6949** | 50.0 % | 39.7 % |
| S0 breakout × A individual | 60 | +31.69 | +0.5282 | 48.3 % | 39.2 % |
| S0 breakout × B basket target | 77 | +36.26 | +0.4709 | 49.4 % | 43.1 % |
| S2 breakout+SR × A individual | 67 | +21.08 | +0.3147 | 49.3 % | 38.4 % |
| S2 breakout+SR × D hybrid | 67 | +15.49 | +0.2312 | 49.3 % | 40.8 % |
| S0 breakout × D hybrid | 60 | +12.83 | +0.2138 | 48.3 % | 39.0 % |
| S1 pullback × A individual | 31 | −80.07 | −2.5829 | 35.5 % | 39.6 % |
| S1 pullback × B basket target | 31 | −82.37 | −2.6572 | 35.5 % | 40.5 % |
| S1 pullback × D hybrid | 30 | −80.98 | −2.6994 | 36.7 % | 37.4 % |
| S0 breakout × **C majority** | 19 | −105.11 | −5.5320 | 10.5 % | 40.5 % |
| S1 pullback × **C majority** | 18 | −112.02 | −6.2235 | 16.7 % | 40.1 % |
| S2 breakout+SR × **C majority** | 15 | −112.36 | **−7.4907** | 0.0 % | 38.1 % |

### Out-of-sample, ranked by net expectancy

| Configuration | Trades | Net | Expectancy | Win % | maxDD % |
|---|---|---|---|---|---|
| S2 breakout+SR × **C majority** | 47 | +61.91 | **+1.3173** | 36.2 % | 38.1 % |
| S2 breakout+SR × B basket target | 57 | −7.94 | −0.1393 | 43.9 % | 39.9 % |
| S2 breakout+SR × D hybrid | 74 | −36.14 | −0.4884 | 44.6 % | 40.2 % |
| S2 breakout+SR × A individual | 74 | −36.45 | −0.4926 | 44.6 % | 40.2 % |
| S0 breakout × C majority | 28 | −65.17 | −2.3275 | 25.0 % | 36.5 % |
| S1 pullback × B basket target | 36 | −90.96 | −2.5267 | 22.2 % | 52.1 % |
| S0 breakout × A individual | 28 | −106.92 | −3.8187 | 25.0 % | 39.6 % |
| S0 breakout × D hybrid | 28 | −106.92 | −3.8187 | 25.0 % | 39.6 % |
| S1 pullback × A individual | 31 | −127.73 | −4.1204 | 16.1 % | 50.6 % |
| S1 pullback × D hybrid | 31 | −127.73 | −4.1204 | 16.1 % | 50.6 % |
| S1 pullback × C majority | 15 | −62.58 | −4.1721 | 6.7 % | 44.1 % |
| S0 breakout × B basket target | 23 | −99.69 | −4.3342 | 21.7 % | 38.3 % |

---

## 2. Why none of the positive numbers can be believed

Look at `S2 breakout+SR × C majority`:

| Split | Trades | Expectancy |
|---|---|---|
| in-sample | 15 | **−7.4907** — the worst cell in the matrix |
| out-of-sample | 47 | **+1.3173** — the best cell in the matrix |

The same configuration is simultaneously the worst and the best thing measured,
depending on which half of the data you look at. That is a complete sign
reversal on samples of 15 and 47 trades, and it is the clearest possible
demonstration of why §9.1 requires **both** a minimum trade count *and* sign
agreement across splits.

Had the matrix reported only out-of-sample results ranked by expectancy — which
is what a less careful report would do — the headline would have been *"mode C
with S/R confirmation earns $1.32 per trade"*. It earns nothing. It is noise.

The same applies to the in-sample positives: six configurations show positive
in-sample expectancy on 60–77 trades, and every one of them goes negative
out-of-sample.

**Nothing in §1's tables is evidence of an edge.**

---

## 3. What the exit modes actually did

### 3.1 Mode C — prediction half right, and worse than predicted

Spec §7.1 predicted: *"a high win rate and negative expectancy — cut the
flowers, water the weeds"*.

**The expectancy half was right, and strongly so.** Mode C occupies the three
worst cells in-sample: −5.53, −6.22 and −7.49.

**The win-rate half was wrong.** I predicted a *high* win rate. Measured, mode C
has the *lowest* win rates in the matrix — 10.5 %, 16.7 % and **0.0 %**.

The reason is one I had not anticipated: mode C's gate requires 3 of 5 positions
to be net-positive simultaneously, and the engine rarely holds five positions at
once (the RM-11 cooldown and the session window keep concurrency low). So the
gate seldom triggers, and mode C degrades into *"hold everything until the stop
or the maximum holding time"* — which is the worst available behaviour, not a
flower-cutting one. Its trade counts (15–19 versus mode A's 60) show exactly
that: positions are held far longer and resolved by stop.

Recorded as a correction, not folded into the original prediction.

### 3.2 Modes A, B and D are nearly indistinguishable

A and D produce identical out-of-sample numbers for S0 (−106.92, 28 trades) and
near-identical ones for S2. D is specified as "individual stops plus a basket
target", and with so few concurrent positions the basket target almost never
binds before the individual ones — so D collapses into A.

That is a finding about the configuration, not about the modes: at this
concurrency, the basket-level distinctions have nothing to act on.

### 3.3 S1 pullback is clearly worse

Every S1 cell is worse than its S0 equivalent, in both splits, with 30–36
trades. The spec's claim was that a better entry price would reduce adverse
excursion. On this data it did not — it mostly reduced the trade count.

### 3.4 S2's S/R confirmation is the only variant that helps consistently

S2 beats S0 in **every** out-of-sample cell:

| Exit mode | S0 | S2 | Difference |
|---|---|---|---|
| A individual | −3.8187 | −0.4926 | **+3.33** |
| B basket target | −4.3342 | −0.1393 | **+4.19** |
| D hybrid | −3.8187 | −0.4884 | **+3.33** |

That is consistent with `14-SR-FRESHNESS-REPORT.md` §5, which measured the same
filter at +2.9 pp win rate out-of-sample on the v1 trade set. It is the only
component of v2 that improved things in both reports.

It still does not reach positive expectancy, and the trade counts are too small
for the magnitudes above to be taken at face value.

---

## 4. The risk/halt conflict, measured

Running one signal model across risk settings shows how much the halt is
distorting everything. Same data, same strategy, only `risk_percent_per_trade`
changes:

| Risk | Mode | Split | Trades | Expectancy | Win % | Symbols halted |
|---|---|---|---|---|---|---|
| **10 %** | A | in-sample | 60 | **+0.5282** | 48.3 % | **3 / 3** |
| **10 %** | A | out-of-sample | 28 | **−3.8187** | 25.0 % | **3 / 3** |
| 5 % | A | in-sample | 105 | −0.4949 | 41.9 % | 3 / 3 |
| 5 % | A | out-of-sample | 125 | −0.8238 | 37.6 % | 3 / 3 |
| 2 % | A | in-sample | 142 | −0.5073 | 34.5 % | 2 / 3 |
| 2 % | A | out-of-sample | 128 | −0.4512 | 32.8 % | 1 / 3 |
| **1 %** | A | in-sample | 139 | **−0.3404** | 30.2 % | **0 / 3** |
| **1 %** | A | out-of-sample | 51 | **−0.2148** | 35.3 % | **0 / 3** |

Three things fall out of this table.

**4.1 The halt is what destroyed the sample.** 3/3 halts at 10 % and 5 % risk,
dropping to 0/3 at 1 %. Trade counts roughly double as risk falls.

**4.2 At usable risk levels the result is consistently negative, and the two
splits finally agree.** At 1–2 % risk both splits give −0.21 to −0.51 per trade.
The sign no longer flips. **The strategy loses money; the 10 % setting was
hiding that behind noise**, and hiding it in the *flattering* direction.

**4.3 ⚠️ The drawdown halt biases backtest win rates upward.** Win rate falls
from 48.3 % at 10 % risk to 30.2 % at 1 %. That is not because small positions
win less often — position size does not change win probability. It is because at
10 % risk the halt **ends the run during a losing streak**, so the losses that
would have completed the streak are never recorded.

This is a survivorship bias created by a safety feature, and it applies to any
backtest in this project that uses a drawdown halt. It is now documented so no
future report quotes a halt-truncated win rate as if it were the real one.

---

## 5. Decisions needed

### 5.1 The risk/halt conflict — your call

| | Option | Effect |
|---|---|---|
| **A** | **Lower risk per trade to 1–2 %** (recommended) | Makes the module measurable, removes the survivorship bias, and reduces per-trade loss. Amends ADR-010's 10 %. |
| **B** | Raise the halt above 50 % | Keeps 10 % risk but permits a 50 %+ loss, which contradicts SRS §6.5's "prioritize capital protection" |
| **C** | Keep both as approved | The module remains unmeasurable and must not be deployed. Defensible only if scalping is shelved. |

I recommend **A**. Note that 10 % per trade was *your* explicit instruction
(ADR-010), which is why it has not been changed unilaterally. The measurement
above is the argument for revisiting it, not a decision.

Note also that lowering risk does not make the strategy profitable. It makes the
*measurement* trustworthy, and the trustworthy answer is that it loses money.

### 5.2 Scalping module status

**Recommendation: do not deploy, in any configuration.** Not to demo for
evaluation purposes, and certainly not live.

The honest summary across v1 and v2 is that M1 scalping on this account faces a
cost structure that none of the eleven configurations tried has overcome.
`11-BACKTEST-REPORT.md` §5 established why: measured round-trip cost exceeds the
gross edge by 1.1× to 8.3×, and spec §0's arithmetic shows a 2× ATR target is
the minimum that makes the win-rate requirement reachable at all.

### 5.3 What is worth carrying forward

| Kept | Why |
|---|---|
| **The S/R confirmation filter (S2)** | The only component that improved results in both this report and report 14 |
| **The session filter** | A 27–37 % cost-ratio improvement for no logic change; it is in every v2 cell above |
| **The basket engine** | Correct, tested multi-position machinery with the minimum-hold asymmetry enforced — reusable by the ICC module, which needs position management too |
| **The drawdown halt** | It works. §4.3's bias is a reporting caveat, not a reason to remove a protection |

---

## 6. What was built

| Component | Tests |
|---|---|
| `strategies/scalper_v2.py` — session gate, cost floor, three entry models | 55 |
| `backtest/basket_engine.py` — five positions, four exit modes, minimum/maximum hold, drawdown halt | 40 |
| `cli/scalper_matrix.py` — `make scalper-matrix` | — |
| **Total suite** | **711 passing**, 6 skipped, ruff + strict mypy clean |

The frozen v1 baseline still reproduces `11-BACKTEST-REPORT.md` exactly (7/7),
which is what makes §1's comparison rows meaningful.

**The safety-critical test is `TestMinimumHold::test_a_stop_is_never_delayed`.**
The 60-second minimum hold is deliberately asymmetric — it may delay taking a
profit and may **never** delay limiting a loss. A symmetric implementation would
hold losing positions through their stop, which is the most dangerous thing this
module could do. The test drives a 200-point collapse into a 10-hour minimum
hold and asserts every stop still fires.

---

## 7. Requirement coverage

| ID | Requirement | Status |
|---|---|---|
| MO-1 | EMA/RSI/ATR/highs/lows/body/spread/volatility | ✅ inherited from v1 |
| MO-2 | Indicators are candidates to be tested | ✅ and they failed |
| MO-3/4 | Precise BUY/SELL conditions | ✅ |
| MO-5 | Documented entry reason, no trade just because a slot is free | ✅ every bar carries a predicate |
| MO-6 | Confirmation, invalidation, exit, cooldown | ✅ |
| MO-7 | Exact momentum rules were outstanding | ✅ specified; **measured as unprofitable** |
| EX-3/4 | Max 5 positions, volume cap | ✅ |
| EX-5 | One directional basket | ✅ default; both-directions available and untested so far |
| EX-9/10 | Basket profit target / max loss | ✅ modes B and D |
| EX-12 | No martingale, grid or lot doubling | ✅ not implementable — sizing is a pure function of equity and stop distance |
| RM-6 | Daily loss limit | ✅ per broker day |
| New | 60-second minimum hold | ✅ with the asymmetry enforced and tested |
| New | Maximum holding time | ✅ 60 minutes |
| New | Total drawdown halt | ✅ 35 %, one-way — **and see §4** |
| New | Blue/red majority management | ✅ mode C — measured, and it is the worst option |

Still untested: **simultaneous BUY and SELL** (spec §8). The default remains one
direction at a time per ADR-006. Given that every configuration fails on
expectancy already, measuring a variant that pays the spread twice has been
deferred rather than run — stated here rather than left as a silent gap.
