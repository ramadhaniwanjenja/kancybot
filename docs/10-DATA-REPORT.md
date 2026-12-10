# Historical Data Report & Derived Risk Thresholds

**Phase 1 deliverable.** Source: `HistoryExport.mq5` run on the owner's Exness demo, 2026-12-10.
**617,725 bars across 24 series. All 24 passed the data-quality checks.**

This closes the measurement half of Phase 1: every risk threshold below is arithmetic from real data,
not an estimate.

---

## 1. ⚠️ A unit bug in my first version of this report

The first run printed a `spread/ATR` column comparing **spread in points** against **ATR in price**.
With gold at 3 digits a point is 0.001, so that ratio was wrong by **1000×** — it reported 87.6 where
the real figure is 0.132.

That column is the metric deciding whether a symbol can be scalped at all, so it mattered. Fixed:
`spread_stats()` now *requires* the point size as an argument, `ratio_to()` compares price against
price, and `test_stats.py` pins the corrected values. Figures below are the corrected ones.

I also replaced "ATR over the last 14 bars" with the **true-range distribution over the entire
series**. A 14-bar window is one sample of a noisy quantity; a threshold set from it silently encodes
whatever regime was running that afternoon.

---

## 2. Coverage, and what it does and does not support

| Symbol | Timeframe | Bars | Span | Coverage |
|---|---|---|---|---|
| XAUUSDm | M1 | 100,000 | 2026-08-31 → 12-10 | 68.8 % |
| XAUUSDm | H1 | 5,571 | 2026-01-01 → 12-10 | 67.9 % |
| XAUUSDm | H4 | 1,506 | 2026-01-01 → 12-10 | 73.3 % |
| USOILm | M1 | 100,019 | 2026-06-05 → 12-10 | **37.1 %** |
| USOILm | H1 | 4,191 | 2026-01-01 → 12-10 | 51.0 % |
| BTCUSDm | M1 | 59,037 | **2026-10-30** → 12-10 | 99.9 % |
| BTCUSDm | H1 | 985 | **2026-10-30** → 12-10 | 100 % |
| USTECm | M1 | 100,016 | 2026-06-05 → 12-10 | **37.1 %** |
| USTECm | H1 | 4,200 | 2026-01-01 → 12-10 | 51.2 % |

Coverage below 100 % is expected — weekends close everything except bitcoin, which is why BTC sits at
~100 % and the rest don't.

### Two real data problems

**A 3-month hole in USOILm and USTECm M1.** Both are missing **2026-07-17 → 2026-10-11** (123,900
M1 bars each). This is genuinely absent from the terminal, not a weekend. A backtest spanning that
window would silently skip a quarter of the year; the validator catches it, and any backtest on those
series must either exclude the window explicitly or be re-run after a deeper download.

**Bitcoin has only 42 days of history** (2026-10-30 onward). Its D1 series is 42 bars. **That is far
too little to validate anything** — no regime variety, no meaningful out-of-sample split. BTC
backtest results would be noise presented as a finding.

### What the data honestly supports

| Use | Supported? |
|---|---|
| Measuring volatility and spread for threshold derivation | ✅ Yes — the purpose of this report |
| Preliminary M1 momentum backtests on gold / oil / nasdaq | 🔶 Partially — ~11 months, one regime |
| Out-of-sample validation across market regimes | ❌ **No** — needs multiple years |
| Any bitcoin backtest | ❌ **No** — 42 days |
| ICC validation on H1/H4 | 🔶 Thin — ~5,500 H1 bars on gold is about 11 months, so maybe 40–50 ICC setups. Enough to sanity-check stage detection, not enough to conclude profitability (risk S-8). |

**Recommendation:** treat all backtests from this dataset as *correctness* checks on the engine, not
as evidence of edge. For profitability evidence we need several years, which means a deeper export
(see §8).

---

## 3. Measured volatility — true range in price units

Distribution across the whole series, not a trailing window.

| Symbol | TF | Bars | Median TR | p75 | p90 | Median as % of price |
|---|---|---|---|---|---|---|
| XAUUSDm | M1 | 99,999 | **1.812** | 2.624 | 3.749 | 0.047 % |
| XAUUSDm | H1 | 5,570 | **17.161** | 25.559 | 39.197 | 0.450 % |
| XAUUSDm | H4 | 1,505 | **34.613** | 51.959 | 78.273 | 0.907 % |
| USOILm | M1 | 100,018 | **0.068** | 0.101 | 0.143 | 0.083 % |
| USOILm | H1 | 4,190 | **0.642** | 1.030 | 1.619 | 0.788 % |
| USOILm | H4 | 1,133 | **1.304** | 2.079 | 3.167 | 1.600 % |
| BTCUSDm | M1 | 59,036 | **52.350** | 83.073 | 132.680 | 0.104 % |
| BTCUSDm | H1 | 984 | **463.120** | 726.298 | 1131.745 | 0.923 % |
| BTCUSDm | H4 | 246 | **1004.675** | 1479.640 | 2430.950 | 2.003 % |
| USTECm | M1 | 100,015 | **13.250** | 20.510 | 31.826 | 0.049 % |
| USTECm | H1 | 4,199 | **88.440** | 138.075 | 206.582 | 0.328 % |
| USTECm | H4 | 1,137 | **183.900** | 282.620 | 400.348 | 0.682 % |

**Bitcoin is roughly twice as volatile as the others** in relative terms (2.0 % per H4 bar vs
0.68–1.6 %). Oil is the most volatile of the three non-crypto symbols at H4 (1.6 %).

---

## 4. ⚠️ Spread vs volatility — which symbols can actually be scalped

`spread/TR` = median spread ÷ median true range, **both in price units**. It is the share of a typical
bar's entire range consumed by crossing the spread *once*; double it for a round trip.

| Symbol | TF | Median spread | $/0.01 lot | **spread/TR** | Verdict |
|---|---|---|---|---|---|
| **USTECm** | M1 | 1.12 pts | $0.011 | **0.085** | ✅ good — best M1 candidate |
| **BTCUSDm** | M1 | $6.40 | $0.064 | **0.122** | 🔶 marginal |
| **XAUUSDm** | M1 | $0.240 | $0.240 | **0.132** | 🔶 marginal |
| **USOILm** | M1 | $0.020 | $0.200 | **0.294** | ❌ **NOT VIABLE** |
| XAUUSDm | H1 | $0.240 | $0.240 | 0.014 | ✅ good |
| USOILm | H1 | $0.020 | $0.200 | 0.031 | ✅ good |
| BTCUSDm | H1 | $6.40 | $0.064 | 0.014 | ✅ good |
| USTECm | H1 | 1.92 pts | $0.019 | 0.022 | ✅ good |
| *(all H4)* | H4 | — | — | 0.006–0.015 | ✅ good |

### The headline conclusion

**Oil cannot be scalped on M1 on this account.** The spread is 29 % of a median one-minute range, so
a round trip costs **59 % of an average bar**. No momentum strategy recovers that reliably. Oil
remains viable on H1/H4 and as a portfolio diversifier (§6), but it should be **excluded from the M1
scalper**.

Gold and bitcoin at ~0.12–0.13 are *marginal*: a round trip costs about a quarter of a median bar, so
the strategy must consistently capture more than that. Demanding, but not impossible for momentum.

**Nasdaq is the strongest M1 candidate** at 0.085.

### Why the hourly spread table is useless here — and that's a finding

Median M1 spread is **identical in all 24 hours** for every symbol (gold 0.24, oil 0.02, BTC 6.40,
nasdaq 1.12), with one exception: nasdaq doubles to 2.40 at 22:00 UTC (the rollover).

A live feed would show London and New York materially tighter and the rollover much wider. A flat
24-hour profile is strong evidence this **demo feed does not model intraday spread dynamics**. So:

- A session filter **cannot** be calibrated from this data. It will be driven by volatility and
  session windows instead, with spread as a live runtime gate rather than a backtest parameter.
- This is risk **P-9** confirmed with evidence: demo results will flatter live performance. Every
  backtest report must carry the caveat, and `MaxSpread` must be enforced **live** rather than assumed.

---

## 5. Derived thresholds at $100 / 10 % risk

Stop = **1.5 × p75 true range** — p75 rather than median so the stop survives a busier-than-usual bar.

### 5.1 M1 momentum engine

| Symbol | Stop (price) | Lots | Risk | Entry cost | Round trip as % of risk | Verdict |
|---|---|---|---|---|---|---|
| **USTECm** | 30.77 pts | 0.32 | $9.84 | $0.358 | **7.3 %** | ✅ best |
| **BTCUSDm** | $124.61 | 0.08 | $9.97 | $0.512 | **10.3 %** | ✅ ok |
| **XAUUSDm** | $3.936 | 0.02 | $7.87 | $0.480 | **12.2 %** | ✅ ok |
| **USOILm** | $0.1515 | 0.06 | $9.09 | $1.200 | **26.4 %** | ❌ cost-heavy |

All four are *fundable* at $100 — the risk setting is genuinely expressible, with lot sizes
comfortably above each minimum. But oil surrenders **26 % of its risk budget to spread on every
trade**, which confirms §4 independently.

### 5.2 ICC (H1/H4) — not fundable at $100 on any symbol

| Symbol | TF | Stop | Risk at minimum lot | Equity needed for 10 % |
|---|---|---|---|---|
| USTECm | H1 | 207.11 pts | $10.36 | **$104** |
| BTCUSDm | H1 | $1089.45 | $10.89 | **$109** |
| USOILm | H1 | $1.545 | $15.45 | **$155** |
| USTECm | H4 | 423.93 pts | $21.20 | **$212** |
| BTCUSDm | H4 | $2219.46 | $22.19 | **$222** |
| USOILm | H4 | $3.119 | $31.18 | **$312** |
| **XAUUSDm** | **H1** | **$38.34** | **$38.34** | **$383** |
| **XAUUSDm** | **H4** | **$77.94** | **$77.94** | **$779** |

**This validates ADR-007 (ICC analysis-only) with measured data.** My original estimate of a $20–40
gold ICC stop was close — the measured H1 figure is **$38.34**, which at the 0.01-lot minimum risks
**38 % of a $100 account**.

Worth knowing, though: **nasdaq and bitcoin ICC are nearly fundable at $100** ($104 and $109), because
their minimum lots are small relative to their volatility. Gold is the expensive one. If you ever want
ICC to execute, those two would come within reach at ~$150–250 — while gold would need **$383** (H1)
or **$779** (H4). That is your decision when the time comes; ICC stays analysis-only until its
methodology is validated regardless.

### 5.3 Basket thresholds

A basket target must clear its own round-trip cost before it can be profitable:

| Symbol | 1 median-TR move (at sized lots) | 5-position round-trip cost | Target must exceed |
|---|---|---|---|
| **USTECm** | $4.24 | $3.58 | **0.8 × ATR** |
| XAUUSDm | $3.62 | $4.80 | **1.3 × ATR** |
| BTCUSDm | $4.19 | $5.12 | **1.2 × ATR** |
| **USOILm** | $4.08 | $12.00 | **2.9 × ATR** |

Oil needs nearly **three ATRs of favourable movement just to break even** on a 5-position basket.
Nasdaq needs less than one.

### 5.4 Proposed values for the outstanding SRS §12 thresholds

| ID | Parameter | Proposed | Basis |
|---|---|---|---|
| RM-4 | `BasketProfitTarget` | **2 × round-trip cost**, per symbol | §5.3 — guarantees the target clears cost with margin |
| RM-5 | `MaxBasketLoss` | **20 % of equity** ($20) | = `MaxBasketRiskPercent`; 2 full trade risks |
| RM-6 | `DailyMaxLoss` | **20 % of equity** ($20), realized **+ floating** | SRS §3.7; two losing baskets ends the day |
| RM-7 | `MaxSpread` | **p99 per symbol**: gold 0.26, oil 0.02, BTC 6.40, nasdaq 3.60 (price) | §4 — but enforce **live**, not from demo data |
| RM-8 | `MaxConsecutiveLosingBaskets` | 3 | Proposed; not derivable from data |
| RM-9 | `MaxDailyTrades` | **10** | Proposed; revisit once signal frequency is measured |
| RM-11 | `EntryCooldown` | **5 × bar duration** (5 min on M1) | Proposed; revisit on measured signal clustering |
| RM-12 | `PostNewsWait` | 15 min + spread/volatility re-check | Proposed |
| — | `StopAtrMultiple` | **1.5 × p75 TR** | §5 |
| — | `MaxPortfolioRiskPercent` | **25 %** | §6 — correlation-adjusted |
| — | `RiskPercentHardCap` | 25 % | Guards a mistyped setting |

Everything marked *Proposed* is a judgement call, not a measurement, and is labelled as such in the
config. **These need your sign-off** before Phase 2 wires them in.

---

## 6. Correlation — sizing the portfolio cap

H1 bar-to-bar **returns** (not price levels):

| | BTCUSDm | USOILm | USTECm | XAUUSDm |
|---|---|---|---|---|
| **BTCUSDm** | 1.00 | 0.05 | **0.51** | 0.20 |
| **USOILm** | 0.05 | 1.00 | −0.20 | −0.19 |
| **USTECm** | **0.51** | −0.20 | 1.00 | **0.42** |
| **XAUUSDm** | 0.20 | −0.19 | **0.42** | 1.00 |

Two clear groups:

- **Risk-asset cluster: bitcoin / nasdaq / gold** — correlations 0.20 to 0.51. Bitcoin and nasdaq at
  **0.51** are half the same bet. Three simultaneous longs here are *not* three independent trades.
- **Oil is a genuine diversifier** — negatively correlated with gold (−0.19) and nasdaq (−0.20),
  uncorrelated with bitcoin (0.05).

**Portfolio cap derivation:** for *n* equal positions with average correlation ρ, portfolio risk
scales as `√(n + n(n−1)ρ)` rather than `n`. Three positions in the risk cluster at ρ≈0.38 gives
`√(3 + 6×0.38) = 2.3` individual risks — so three 10 % trades behave like **23 %**, not 30 %.

Hence **`MaxPortfolioRiskPercent` = 25 %**, which permits the realistic worst case without pretending
the positions are independent.

There is also a nice consequence: because oil diversifies, a gold-or-nasdaq position *plus* an oil
position carries less combined risk than two correlated positions — even though oil is the worst
scalping candidate. That argues for keeping oil enabled for **H1/H4 analysis** even while excluding it
from the M1 scalper.

---

## 7. What this changes

| Decision | Change |
|---|---|
| **Exclude oil from M1 scalping** | spread/TR 0.294; 26 % of risk per round trip |
| **Nasdaq is the primary M1 symbol** | best spread/TR (0.085) and lowest cost/target ratio |
| ICC stays analysis-only | Now confirmed by measurement, not estimate (§5.2) |
| Session filter is volatility-driven, not spread-driven | Demo spread is flat across all hours (§4) |
| `MaxSpread` enforced live, never from backtest data | Same reason |
| Backtests are correctness checks, not edge evidence | Data span is ~11 months; BTC is 42 days (§2) |
| Portfolio cap = 25 % | Correlation-adjusted (§6) |

---

## 8. Outstanding

| Item | Needs |
|---|---|
| **Your sign-off on §5.4** | The proposed threshold values |
| Multi-year history for real out-of-sample validation | A deeper export — raise `InpMaxBarsM1`, scroll charts further back |
| Fill the USOILm / USTECm M1 hole (2026-07-17 → 10-11) | Re-download those series specifically |
| More bitcoin history | 42 days is unusable; the broker may simply not have more |
| Live spread distribution by session | Cannot come from demo — needs a live feed or a long demo spread-sampling run (`InpSpreadSamples` in `SpecDump`) |
| Database schema + migrations | Next task |
