# Momentum Scalping — Technical Specification

Version 0.1 · 2026-12-10 · **Written before implementation** (roadmap Phase 3, dev rule §11.3)

---

## 0. What this document is for

SRS §3.2 lists EMA 9, EMA 21, RSI 14, ATR 14, recent highs/lows, candle momentum and
spread/volatility filters, then says plainly:

> "These indicators are initial candidates. Their effectiveness must be established through
> historical testing."

So this specification does **not** claim these rules work. It states them precisely enough to be
*tested*, which is the only way the claim could ever be earned. Every rule below is a predicate that
is either true or false on a given bar — no discretion, no "looks like", nothing that cannot be
checked by a machine against 100,000 bars.

**If the backtest shows no edge, that is the finding, and it gets reported as the finding.** SRS §10
requires demonstrated out-of-sample performance before live deployment; it does not promise there
will be any.

---

## 1. Scope

| | |
|---|---|
| Timeframe | **M1** (SRS §2) |
| Symbols | **XAUUSDm, BTCUSDm, USTECm** — oil excluded, see below |
| Direction | BUY and SELL (SRS §3.3, §3.4) |
| Decision point | **Bar close only.** Never intrabar. |
| Position management | Individual stop-loss per position; exits managed as a basket (SRS §3.6) |

**Oil is excluded** (`USOILm`). Measured spread is **29 % of a median M1 true range**, so a round trip
costs 59 % of an average bar (`docs/10-DATA-REPORT.md` §4). No momentum rule recovers that reliably.
Oil remains in the analysis set for H1/H4 and as a portfolio diversifier.

### 1.1 Decisions are made on closed bars

Every indicator and every predicate below is evaluated using bars with
`available_at <= decision_time` — the leakage guard from `goldai/core/candles.py`. A rule that reads
the *current* bar's close at the current bar's open is reading the future, produces a beautiful
backtest, and makes no money. This is risk S-2 and it is tested directly, not assumed.

---

## 2. Indicators — exact definitions

Implemented from scratch rather than from a library, so each has one unambiguous definition that is
unit-tested against hand-computed fixtures. "EMA" and "RSI" both have several conventions in
circulation; these are the ones used here.

### 2.1 EMA (Exponential Moving Average)

```
alpha      = 2 / (period + 1)
EMA[0]     = SMA(close[0 .. period-1])          <- seeded with a simple average
EMA[i]     = close[i] * alpha + EMA[i-1] * (1 - alpha)
```

Seeding with an SMA rather than with `close[0]` matters: seeding from a single price leaves a visible
transient for roughly `3 x period` bars, which on M1 is long enough to generate false signals at the
start of every backtest window.

Periods: **9** (fast) and **21** (slow), per SRS §3.2.

### 2.2 RSI (Relative Strength Index) — Wilder

```
change[i]  = close[i] - close[i-1]
gain[i]    = max(change[i], 0)
loss[i]    = max(-change[i], 0)

avg_gain[period]  = mean(gain[1 .. period])     <- simple mean to seed
avg_loss[period]  = mean(loss[1 .. period])

avg_gain[i] = (avg_gain[i-1] * (period - 1) + gain[i]) / period     <- Wilder smoothing
avg_loss[i] = (avg_loss[i-1] * (period - 1) + loss[i]) / period

RS  = avg_gain / avg_loss
RSI = 100 - (100 / (1 + RS))
```

Edge cases, specified rather than left to the implementation:
- `avg_loss == 0 and avg_gain == 0` → **RSI = 50** (a flat series is neutral, not overbought)
- `avg_loss == 0 and avg_gain > 0` → **RSI = 100**

Period: **14**.

> Wilder smoothing, not a simple moving average of gains. The two give materially different values,
> and "RSI 14" without saying which is ambiguous.

### 2.3 ATR (Average True Range) — Wilder

```
TR[i]  = max( high[i] - low[i],
              |high[i] - close[i-1]|,
              |low[i]  - close[i-1]| )

ATR[period] = mean(TR[1 .. period])
ATR[i]      = (ATR[i-1] * (period - 1) + TR[i]) / period
```

Period: **14**. Units: **price**.

Including the previous close is what makes gaps count. These instruments gap over weekends and the
daily rollover, and ignoring that understates volatility exactly where a stop is most exposed.

### 2.4 Candle momentum (body ratio)

```
body_ratio[i] = |close[i] - open[i]| / (high[i] - low[i])      , if high > low
              = 0                                               , if high == low
```

Range 0.0 to 1.0. A decisive directional bar has a high body ratio; a doji is near 0. This is the
"short-term candle momentum" of SRS §3.2 made measurable.

### 2.5 Donchian extremes (recent highs and lows)

```
prior_high[i] = max(high[i-N .. i-1])      <- EXCLUDES bar i
prior_low[i]  = min(low[i-N .. i-1])
```

`N = DonchianPeriod`. **Excluding the current bar is essential**: including it would make
"close above the recent high" trivially true on every up bar, which is not a breakout, it is an
arithmetic identity.

---

## 3. Entry conditions

### 3.1 BUY — all six must hold on the closed bar

| # | Predicate | SRS §3.3 clause | Rationale |
|---|---|---|---|
| **B1** | `ema_fast > ema_slow` | "EMA alignment supports bullish direction" | Trend filter |
| **B2** | `ema_fast[i] > ema_fast[i-1]` | "short-term momentum is bullish" | The fast EMA must be *rising*, not merely above |
| **B3** | `close > prior_high` | "price action confirms upward momentum" | A genuine break of the recent range |
| **B4** | `RsiBuyMin <= rsi <= RsiBuyMax` | "RSI supports the entry" | Above neutral, below exhaustion (§3.3.1) |
| **B5** | `body_ratio >= MinBodyRatio` **and** `close > open` | "candle momentum" | A decisive bar, not a doji that happened to tick up |
| **B6** | `AtrMinPct <= atr/close <= AtrMaxPct` | "volatility is within acceptable conditions" | §3.3.2 |

### 3.2 SELL — exact mirror

| # | Predicate |
|---|---|
| **S1** | `ema_fast < ema_slow` |
| **S2** | `ema_fast[i] < ema_fast[i-1]` |
| **S3** | `close < prior_low` |
| **S4** | `RsiSellMin <= rsi <= RsiSellMax` |
| **S5** | `body_ratio >= MinBodyRatio` **and** `close < open` |
| **S6** | `AtrMinPct <= atr/close <= AtrMaxPct` |

Mirroring is enforced by a test: a price series and its mirror image must produce mirrored signals.
Any asymmetry means one direction is quietly riskier than the other.

### 3.3 Why the RSI band has an upper bound

A momentum strategy wants RSI confirming direction (`> 50` for longs) but **not** at an extreme.
Entering a long at RSI 85 is buying the end of the move, which is also where the stop is furthest
away. So the band is two-sided:

```
RsiBuyMin = 55    RsiBuyMax = 78
RsiSellMin = 22   RsiSellMax = 45
```

These are **starting values to be tested, not conclusions.** They are the first thing a parameter
sweep should attack.

### 3.4 Why ATR is bounded on both sides

- **Too quiet** → there is no movement to capture, and the spread becomes a larger share of it.
- **Too wild** → the ATR-scaled stop becomes so wide that the risk budget buys sub-minimum size, and
  the trade is refused anyway.

Measured M1 median true range as a percentage of price (`10-DATA-REPORT.md` §3):

| Symbol | Median TR % | p90 TR % |
|---|---|---|
| XAUUSDm | 0.047 % | ~0.098 % |
| BTCUSDm | 0.104 % | ~0.264 % |
| USTECm | 0.049 % | ~0.118 % |

Starting band: `AtrMinPct = 0.02 %`, `AtrMaxPct = 0.30 %`. Wide on purpose — a first pass should not
reject most of the data before the rules have been measured.

---

## 4. Entry confirmation and invalidation

### 4.1 Confirmation

**The closed bar IS the confirmation.** No second bar is required.

Considered and rejected: waiting one further bar for confirmation. On M1 that surrenders a full
bar of a move whose median size is 1.8 price units on gold, against a spread of 0.20 — roughly 11 %
of the available range given away per trade. It is listed here as a **testable variant**
(`ConfirmBars = 0 | 1`) rather than decided by assertion.

### 4.2 Invalidation before entry

A signal is void if, between generation and the gate, **any** of:

| Condition | Why |
|---|---|
| Spread exceeds the symbol's limit | `RiskGate` rejects it anyway; checked early to save work |
| A newer bar has closed | The signal was computed on a bar that is no longer the latest |
| The TTL has expired (45 s) | EX-19 |
| EMA alignment has flipped | The premise is gone |

### 4.3 Exit

| Exit | Rule |
|---|---|
| **Stop-loss** | `StopAtrMultiple x ATR` from entry, **1.5** (approved). Server-side, mandatory. |
| **Basket target** | Handled by `BasketManager`: `2 x` measured round-trip cost plus one night of carry |
| **Basket max loss** | 20 % of equity |
| **Opposite signal** | Does **not** close the basket. `ADR-006` already blocks an opposing entry, and closing on a contrary signal would convert a stop-managed position into a signal-managed one, which is a different strategy. |
| **Session end** | Basket closes — avoids carrying overnight and paying gold's $0.63/night |

**No individual take-profit.** Exits are basket-level by SRS §3.6. An individual TP would fight the
basket target.

### 4.4 Cooldown

`EntryCooldown = 300 s` (5 M1 bars) after any entry, enforced in `RiskGate` (RM-11).

Purpose: a breakout bar is often followed by several bars that each independently satisfy B1–B6,
which would stack five correlated positions on one signal. That is not five trades; it is one trade
at five times the size, and it would reach the volume cap on a single move.

---

## 5. Parameters

All configurable. **None of these values is a finding** — they are starting points chosen to be
reasonable and then measured.

| Parameter | Default | Source |
|---|---|---|
| `ema_fast_period` | 9 | SRS §3.2 |
| `ema_slow_period` | 21 | SRS §3.2 |
| `rsi_period` | 14 | SRS §3.2 |
| `atr_period` | 14 | SRS §3.2 |
| `donchian_period` | 20 | **Proposed** |
| `rsi_buy_min` / `rsi_buy_max` | 55 / 78 | **Proposed** |
| `rsi_sell_min` / `rsi_sell_max` | 22 / 45 | **Proposed** |
| `min_body_ratio` | 0.50 | **Proposed** |
| `atr_min_pct` / `atr_max_pct` | 0.02 % / 0.30 % | Bounded by measured §3.4 |
| `stop_atr_multiple` | 1.5 | **Approved** (`10-DATA-REPORT.md` §5.4) |
| `confirm_bars` | 0 | **Proposed**, variant to test |
| `warmup_bars` | 50 | Derived: max period + margin |

### 5.1 Warm-up

No signal is emitted until **50 closed bars** exist. Wilder smoothing carries its seed forward
indefinitely, so early values are biased by the seed rather than by the data.

---

## 6. How this will be tested

### 6.1 Indicator correctness

Hand-computed fixtures for each indicator — exact values, not approximations. Plus property tests:

- EMA of a constant series equals that constant
- RSI of a monotonically rising series approaches 100; of a flat series equals exactly 50
- ATR is never negative, and is ≥ the largest single bar range in its window
- `body_ratio` is always within [0, 1]
- Donchian `prior_high` never includes the current bar

### 6.2 Signal correctness

- **Causality**: replay bar by bar; a signal emitted at bar *i* must never change when later bars
  arrive. Guards risk S-2.
- **Mirror symmetry**: a mirrored price series produces mirrored signals.
- **No signal during warm-up.**
- **Every rejection names which predicate failed** — needed to audit why the bot did *not* trade, and
  the most useful diagnostic when the signal rate is wrong.

### 6.3 Backtest

Cost model built from **measured** values, not advertised ones:

| Cost | Source |
|---|---|
| Spread | per-bar recorded spread from the history export — not a fixed assumption |
| Commission | measured; currently 0 on this account, included anyway |
| Swap | measured per symbol and direction, charged per night held, triple on the rollover weekday |
| Slippage | configurable, default 0; demo fills flatter live, risk P-9 |
| Broker constraints | `volume_min`, `volume_step`, `stops_level` all enforced |

Risk limits enforced **identically to live**, via the shared `goldai/core/risk.py`. A backtest that
ignores the risk gate measures a different system than the one trading.

### 6.4 Honest reporting

Every report must state: data range, bar count, **trade count**, in-sample vs out-of-sample, cost
model, and **gross and net separately**. Net is the headline.

**Known limitations that must appear in every report** (`10-DATA-REPORT.md` §2):
- Data spans ~11 months for gold/nasdaq; **bitcoin has only 42 days and cannot be validated at all**
- Demo spread is flat across all 24 hours, so it does not model live intraday dynamics (risk P-9)
- Metrics will carry confidence intervals, or an explicit note that the sample is too small

**Nothing here will be described as profitable without out-of-sample evidence.** If the result is
negative or inconclusive, the report says so.

---

## 7. What is deliberately NOT in this specification

| Not included | Why |
|---|---|
| Parameter optimisation | Phase 3 establishes whether the *rules* have any edge. Tuning before that is fitting noise. |
| Support/resistance confirmation | Phase 4. SRS §6B.2 Step 3 wires it in then. |
| News filtering | Phase 6. The EA currently warns that the blackout is inactive. |
| Machine learning | Phase 8, per the SRS's own closing principle |
| Multi-timeframe confirmation | Would be a different strategy; ICC already covers higher-timeframe structure |

---

## 8. Approval

- [ ] The predicates in §3 match what you expect "momentum scalping" to mean
- [ ] The parameter starting points in §5 are acceptable as starting points
- [ ] §4.3's choice to let the basket manage exits, with no individual take-profit, is right
- [ ] You accept that the honest outcome of Phase 3 may be **"these rules have no measurable edge"**

Implementation may proceed on the understanding that §5 values are provisional and §6.4 governs how
results are reported.
