# Momentum Backtest Report — **NEGATIVE RESULT**

**Phase 3 exit-gate deliverable.** 2026-12-10

| | |
|---|---|
| Strategy | `momentum_m1`, as specified in [`specs/momentum-spec.md`](specs/momentum-spec.md) §3 |
| Parameters | Spec §5 defaults. **No tuning, no optimisation.** |
| Data | Real Exness demo M1, exported 2026-12-10 |
| Risk | 10 % per trade, enforced through the same `goldai.core.risk` the live EA uses |
| Costs | Measured per-bar spread, measured swap, commission (0 on this account) |
| Code | `goldai/backtest/engine.py`, 370 tests passing |

---

## 1. The finding

**These rules, with these parameters, lose money on every symbol in both the
in-sample and out-of-sample periods.** Six independent runs, six net losses.

The cause is specific and measurable: **trading costs exceed the strategy's gross
edge, by between 1.1× and 8.3×.** On two of the three symbols the rules actually
pick direction well enough to be *gross positive* — and still lose money net.

This is reported as the result. SRS §3.2 called these indicators "initial
candidates" whose effectiveness "must be established through historical testing";
the testing has been done and it does not establish effectiveness.

---

## 2. Two harness bugs fixed before these numbers were trusted

The first run produced a very different picture. Both causes were mine, not the
strategy's, and both are recorded because they changed the conclusion.

**The daily loss limit never reset.** It compared equity against the *starting*
equity, making it a permanent total-drawdown halt instead of a daily one. Once
breached it refused every subsequent signal — 4,931 of 5,062 gold signals —
destroying the sample. Now measured against each broker day's opening equity.

**One lot cap cannot span four contract sizes.** SRS §2 specifies
`max_combined_volume = 0.05` *while also specifying a single instrument*. Applied
literally to four, it stops meaning anything:

| Symbol | 0.05 lots is | Notional |
|---|---|---|
| XAUUSDm | 5 oz | ~$19,095 |
| USOILm | 50 barrels | ~$4,080 |
| BTCUSDm | 0.05 BTC | ~$2,514 |
| **USTECm** | 0.05 index units | **~$1,350** |

Nasdaq was refused on volume for **every single signal** — 6,096 of 6,097 — so it
produced zero trades. The cap is now scaled to equivalent notional per symbol,
with **gold keeping the SRS value exactly** so nothing about the originally
specified instrument changes.

> ⚠️ **This needs your approval.** It is a change to how SRS §2's cap is
> interpreted. Exposure is still bounded properly by `max_symbol_risk_percent`
> and `max_portfolio_risk_percent`, which are expressed in risk rather than lots;
> the lot cap is a secondary guard. Alternatives: set per-symbol caps by hand, or
> drop the lot cap and rely on the risk caps alone.

---

## 3. Results

Starting equity $100 per run. Net is after measured spread and swap.

| Symbol | Split | Signals | Refused by risk | Trades | Gross | **Net** | Cost as % of gross | Win % | Profit factor |
|---|---|---|---|---|---|---|---|---|---|
| XAUUSDm | in-sample | 5,062 | 4,875 | 113 | −$40.28 | **−$88.34** | 119 % | 38.1 % | 0.76 |
| XAUUSDm | out-of-sample | 2,294 | 2,041 | 148 | −$44.62 | **−$87.72** | 97 % | 39.2 % | 0.75 |
| BTCUSDm | in-sample | 3,121 | 2,927 | 112 | −$47.91 | **−$96.68** | 102 % | 33.0 % | 0.72 |
| BTCUSDm | out-of-sample | 1,027 | 773 | 164 | **+$71.80** | **−$77.26** | 208 % | 42.1 % | 0.93 |
| USTECm | in-sample | 6,097 | 5,543 | 307 | **+$82.64** | **−$95.73** | 216 % | 44.0 % | 0.91 |
| USTECm | out-of-sample | 2,504 | 1,880 | 345 | −$38.31 | **−$94.00** | 145 % | 41.4 % | 0.88 |

**Every profit factor is below 1.0.** The two bolded gross figures are the
clearest statement of the problem: the rules made +$71.80 and +$82.64 before
costs and still lost.

### 3.1 Equity path

From $100, in-sample:

| Symbol | Trades | Final equity | Lost |
|---|---|---|---|
| XAUUSDm | 113 | $11.66 | **88 %** |
| BTCUSDm | 112 | $3.32 | **97 %** |
| USTECm | 307 | $4.27 | **96 %** |

The account never went *negative* — risk is a percentage of a shrinking equity,
so the losses shrink too. It simply bleeds to near zero.

---

## 4. Per-trade economics — where the money goes

All splits combined per symbol.

| Symbol | Trades | Avg gross | Avg cost | **Avg net** | Cost ÷ gross | Avg win | Avg loss | Median hold |
|---|---|---|---|---|---|---|---|---|
| XAUUSDm | 261 | −$0.3253 | $0.3493 | **−$0.6746** | 1.1× | $5.26 | −$4.42 | 6.0 min |
| BTCUSDm | 276 | **+$0.0866** | $0.7168 | **−$0.6302** | **8.3×** | $11.76 | −$8.36 | 4.0 min |
| USTECm | 652 | **+$0.0680** | $0.3590 | **−$0.2910** | **5.3×** | $6.06 | −$5.01 | 5.0 min |

Read the bitcoin row carefully: the rules earn **8.6 cents** of gross edge per
trade and pay **71.7 cents** to get it.

### 4.1 Why: the rules are close to a coin flip, and cost does the rest

With a 1.5R target, breakeven win rate is `1 / (1 + 1.5)` = **40 %**. Measured
win rates are **33–44 %** — straddling breakeven. So gross is roughly a wash by
construction, and the measured spread turns a wash into a loss.

Exit distribution confirms it:

| Symbol | Stopped out | Hit target |
|---|---|---|
| XAUUSDm | 160 | 101 |
| BTCUSDm | 170 | 106 |
| USTECm | 374 | 278 |

### 4.2 This was foreseeable from the data report

`docs/10-DATA-REPORT.md` §4 measured one-way spread as a share of a median M1
true range: gold **0.132**, bitcoin **0.122**, nasdaq **0.085** — so **17–26 % of
an average bar per round trip**. A strategy holding 4–6 bars has to beat that
before it earns anything. It does not.

That measurement said oil was unscalpable at 0.294. This backtest says the other
three are unscalpable too, just by a smaller margin.

---

## 5. Why most signals never became trades

5,000+ signals produced only 113–345 trades. Not a bug — the risk gate working.

| Refusal | Why |
|---|---|
| `risk_budget_too_small` (dominant) | As equity falls, 10 % of it stops buying a minimum lot. The gate refuses rather than oversizing. |
| `daily_loss_limit` | Triggered on many days. The strategy loses enough to hit a 20 % daily stop repeatedly. |
| `max_volume` | The notional cap binding, mostly as equity *grew* in the synthetic case |
| `cooldown_active` | RM-11 suppressing stacked entries on one move |
| `spread_too_wide` | Rare — only 2–12 occurrences |

The daily loss limit firing repeatedly is itself a finding: **a 20 %/day limit
does not protect an account over a losing streak.** Ten bad days at −20 % leaves
11 % of the account. There is currently **no total-drawdown halt** — see §8.

---

## 6. What this result does and does not show

### It does show

- These **specific rules** at these **specific parameters** lose money net on
  this data, consistently across six independent runs.
- The cause is **cost exceeding edge**, not a broken implementation: two symbols
  were gross-positive.
- The sample is **adequate to say so**: 261–652 trades per symbol, well past the
  point where this could be a run of bad luck.

### It does NOT show

- ❌ That momentum cannot work. It shows *this* momentum formulation cannot
  overcome *this* cost structure on M1.
- ❌ That tuning is hopeless. No optimisation was run, deliberately — spec §7
  excludes it from Phase 3 because tuning before establishing an edge fits noise.
  But a gross edge of 8 cents against 72 cents of cost is not a tuning-sized gap.
- ❌ That higher timeframes are *inherently* worse. The same spread is a far
  smaller share of an H1 range (0.014–0.031 vs 0.085–0.132 on M1). But see
  **§8.1**: I tested H1 and it fails at $100 for a different reason — the stops
  are too wide to fund at the minimum lot, and there are too few signals to
  validate. Better cost structure, unreachable at this account size.
- ❌ Anything about **bitcoin specifically**. Its history is ~42 days with no
  regime variety; its numbers are included for completeness and should not be
  relied on.

### Caveats that travel with every number

- **Demo spread is identical in all 24 hours**, so it does not model live
  intraday dynamics. Live costs will be **worse**, not better (risk P-9).
- Data spans ~11 months for gold and nasdaq; **42 days for bitcoin**.
- Positions still open at the end of data are **excluded**, not scored on the
  final price.
- The engine is deliberately pessimistic: entries fill at the **next bar's
  open**, and when a bar contains both stop and target the **stop is assumed
  first**. Bar data cannot say which came first, and assuming the favourable one
  inflates every result.

---

## 7. Phase 3 exit gate

The roadmap's gate was: *"honest backtest + out-of-sample report. If the edge is
not there, I will say so plainly."*

**The edge is not there. I am saying so plainly.**

The gate is met — not because the strategy succeeded, but because it was measured
properly and the measurement is reported without dressing. SRS §10 requires
"positive and sufficiently robust out-of-sample performance before live trading is
considered". **That condition is not met and this strategy must not be deployed.**

---

## 8. Recommendations

In the order I would pursue them. **§8.1 records a recommendation I tested and
had to withdraw** — it is kept rather than deleted because the reason it failed
is itself the most useful finding in this section.

### 8.1 ⚠️ H1 — I tested this recommendation and it was wrong

My first instinct was "move to H1, where the cost ratio is 4–10× better":

| Symbol | M1 spread/TR | H1 spread/TR |
|---|---|---|
| XAUUSDm | 0.132 | **0.014** |
| BTCUSDm | 0.122 | **0.014** |
| USTECm | 0.085 | **0.022** |

So I ran it rather than asserting it, and **it fails for two reasons I had not
accounted for.**

**(a) H1 stops are not fundable at $100.** An H1 stop is 10× wider than an M1
stop, so at the broker minimum lot it risks far more than 10 % of a small
account:

| Symbol | H1 1.5×p75 stop | Risk at minimum lot | Equity needed for 10 % |
|---|---|---|---|
| **XAUUSDm** | $38.34 | **$38.34** | **$383** |
| BTCUSDm | $1,089 | $10.89 | $109 |
| USTECm | 207 pts | $10.36 | **$104** |

This is the *same wall* that made ICC analysis-only (ADR-007) — the measured gold
H1 figure here, **$38.34**, is identical to the one in `10-DATA-REPORT.md` §5.2.
Gold on H1 produced **zero trades**: every signal was refused
`risk_budget_too_small`.

**(b) There are almost no H1 signals anyway.** Across the entire dataset:

| Symbol | M1 signals | H1 signals |
|---|---|---|
| XAUUSDm | 7,358 | **9** |
| USTECm | 8,607 | **59** |
| BTCUSDm | 4,153 | **2** |

H1 has 18× fewer bars, and the breakout + RSI + body filters are tight. Nine
signals cannot validate anything.

**What H1 actually produced**, for completeness:

| Symbol | Split | Trades | Net | PF | Final equity |
|---|---|---|---|---|---|
| USTECm | in-sample | 35 | −$12.77 | 0.93 | $87.23 |
| USTECm | out-of-sample | **2** | +$2.36 | 1.24 | $102.36 |
| XAUUSDm | both | **0** | — | — | — |

Losing less than M1 (−$12.77 vs −$95.73) is a real improvement in *cost
structure*, but 35 trades is not evidence and 2 trades is not a number.

**Corrected recommendation:** H1 is the right *direction* on cost grounds, but it
needs either a larger account (gold: ~$383) or years more data to generate enough
signals, or both. It is not a cheap next step after all.

### 8.2 Add a total-drawdown halt

`MaxTotalDrawdownPercent`, proposed **35 %**. The daily limit alone allowed an
88–97 % loss across a long run. This is a gap in the current risk policy that the
backtest exposed, independent of which strategy is used.

### 8.3 Decide the volume-cap question (§2)

Needs your call before Phase 4.

### 8.4 Do NOT optimise the M1 parameters yet

An 8-cent gross edge against 72 cents of cost is not a tuning-sized gap, and
optimising into it would produce an overfitted result that looks like success.
If M1 is revisited, the honest version is a parameter *sweep* reporting the whole
surface — not a search for the best cell.

### 8.5 Recognise that account size constrains everything

The same arithmetic now blocks three separate things at $100:

| | Needs |
|---|---|
| ICC on gold H1 (ADR-007) | ~$383 |
| Momentum on gold H1 (§8.1) | ~$383 |
| Momentum on M1 | fundable, but cost exceeds edge |

At $100 the only fundable combinations are the M1 ones, which is precisely where
the spread is proportionally largest. **This is a structural squeeze, not a
strategy problem**, and it is worth stating plainly: a $100 account can only
afford the timeframe on which costs hurt most.

Options, which are yours to choose between:
- **Stay at $100** and accept that M1 is the only option, pursuing §8.4/§8.6 to
  try to beat the cost
- **Fund to ~$400** and open up H1 for both momentum and ICC, where the cost
  ratio is 10× better
- **Stay analysis-only** on the higher timeframes — generate signals and alerts
  for you to act on manually, as SCI himself does

### 8.6 Phase 4 (support & resistance) may help, and is next anyway

SRS §6B.2 Step 3 wires S/R into signal confirmation. Better entry *location*
raises the win rate, which is exactly the lever that matters here: at 1.5R,
breakeven is 40 % and the strategy sits at 33–44 %. A few points of win rate
changes the sign.

---

## 9. Reproducing this

```bash
make check     # 370 tests
```

The figures come from `goldai/backtest/engine.py` run over the exported history
with `MomentumParams()` and `RiskConfig()` defaults, 30 % held out chronologically
(never randomly — a random split leaks the future across every held-out point).

Nothing in this report was estimated, illustrated or rounded for effect.
