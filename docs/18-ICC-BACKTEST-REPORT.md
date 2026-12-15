# ICC Backtest Report — XAUUSD, 2026

Version 1.0 · 2026-12-13 · **Measured**, not estimated

Implements [`02-ICC-RESEARCH-SPEC.md`](02-ICC-RESEARCH-SPEC.md) v0.3 (approved 2026-12-13) with the
owner's choices: 4H markup, 1H entry, Daily trend reported but not required, both stop placements.

Reproduce:

```
make icc-report HIST=path/to/goldai_history [CSV=signals.csv]
```

---

## 0. The result

**ICC as coded is roughly break-even on 2026 gold. One variant is slightly positive, and the
sample is too small to call that an edge.**

| Variant (all 2026 data) | Trades | Win rate | Avg R | 95 % range of Avg R | Median stop |
|---|---|---|---|---|---|
| SL tight / TP1 | 51 | 57 % | −0.07 | −0.32 to +0.18 | $51 |
| SL tight / TP2 | 50 | 44 % | −0.10 | −0.42 to +0.22 | $51 |
| **SL wide / TP1** | **51** | **86 %** | **+0.18** | **+0.00 to +0.35** | **$117** |
| SL wide / TP2 | 49 | 73 % | +0.15 | −0.10 to +0.39 | $113 |

*R* = profit or loss divided by the amount risked. +0.18R means: risk $100, average result +$18.

The wide-stop/TP1 variant was positive in **both** halves (in-sample +0.13R on 35 trades,
out-of-sample +0.27R on 16). It is also the best of four variants measured on one year, and the
lower end of its range touches zero. Picking the best of four on 51 trades is exactly how a
fluke gets promoted to a strategy, so it is reported, not recommended.

**Update (§3a):** the owner asked for 1:2 / 1:3 targets. With the wide stop, a fixed **1:2** target
averaged **+0.50R** (50 % wins, 48 trades); 1:3 averaged +0.39R. The indicator now plans with
those. Same warning, stronger: it was chosen after seeing the data, and it depends on holding
trades for days.

What the high win rate is made of: a stop **~$117 away** and a target that is usually much closer.
Most wins are +0.1R to +0.3R; one loss costs −1R and wipes out five or more of them.

---

## 1. What was tested

The engine is `python/goldai/analysis/icc.py`; the rules and their spec IDs are in its docstring.
In one paragraph: a 4H candle closes beyond the latest 4H swing (**indication** — never traded);
on 1H, price pulls back and forms a lower high (buys) or higher low (sells) (**correction**); a 1H
candle then closes back through that swing, on the right side of the key level
(**continuation** → signal). Fill at the next 1H open, paying that bar's recorded spread.

| Data | Bars |
|---|---|
| 1H | 5,570 (2026-01-01 → 2026-12-09) |
| 4H | 1,505 |
| D1 | 293 |

In-sample = before 2026-08-29 (70 % of the span); out-of-sample = after. Nothing was tuned on
either half.

Funnel: **133** 4H indications → **51** signals. 71 setups were replaced by a newer indication
before a correction completed, 10 were invalidated by a close beyond the creator, 22 triggers fell
outside 07–21 UTC, 12 crossed the correction swing while still on the wrong side of the key level.

**51 signals in 49 weeks ≈ 1 per week**, matching SCI's own frequency (`S11` 02:27).

---

## 2. Full tables

### All data

| Variant | Trades | Win rate | Avg R | Total R | Profit factor | Worst losing streak | Median stop |
|---|---|---|---|---|---|---|---|
| SL tight / TP1 | 51 | 57% | −0.07 | −3.6 | 0.84 | 4 | $51.26 |
| SL tight / TP2 | 50 | 44% | −0.10 | −4.9 | 0.83 | 5 | $50.53 |
| SL wide / TP1 | 51 | 86% | +0.18 | +9.0 | 2.28 | 1 | $117.07 |
| SL wide / TP2 | 49 | 73% | +0.15 | +7.2 | 1.56 | 2 | $112.93 |
| SL tight / TP1 / Daily agrees | 15 | 47% | −0.17 | −2.6 | 0.68 | 3 | $46.95 |
| SL tight / TP2 / Daily agrees | 15 | 40% | −0.06 | −0.8 | 0.91 | 4 | $46.95 |
| SL wide / TP1 / Daily agrees | 15 | 73% | +0.10 | +1.4 | 1.36 | 1 | $111.85 |
| SL wide / TP2 / Daily agrees | 14 | 64% | +0.19 | +2.7 | 1.54 | 2 | $110.34 |

### In-sample (to 2026-08-29)

| Variant | Trades | Win rate | Avg R | Total R | Profit factor |
|---|---|---|---|---|---|
| SL tight / TP1 | 35 | 60% | −0.10 | −3.4 | 0.75 |
| SL wide / TP1 | 35 | 86% | +0.13 | +4.6 | 1.93 |
| SL wide / TP2 | 35 | 74% | +0.11 | +3.9 | 1.43 |

### Out-of-sample (from 2026-08-29)

| Variant | Trades | Win rate | Avg R | Total R | Profit factor |
|---|---|---|---|---|---|
| SL tight / TP1 | 16 | 50% | −0.01 | −0.2 | 0.98 |
| SL wide / TP1 | 16 | 88% | +0.27 | +4.3 | 3.16 |
| SL wide / TP2 | 14 | 71% | +0.24 | +3.4 | 1.84 |

**The Daily filter (Koddz) did not help**: it cut trades from 51 to 15 and the average did not
improve. With 15 trades that is not evidence against it either — it is no evidence at all.

---

## 3. A filter measured AFTER seeing the data — labelled as such

Several signals had almost nothing to gain: TP1 only $2–5 away with a $30+ stop. Both teachers
quote 1:2 to 1:4 and would not take those. Requiring the target to pay at least 1× the risk
(using TP1, else TP2):

| Variant | Trades | Win rate | Avg R | Total R |
|---|---|---|---|---|
| SL tight, target ≥ 1R | 26 | 42% | +0.02 | +0.6 |
| SL wide, target ≥ 1R | 11 | 55% | +0.37 | +4.1 |

Halves: tight −0.05R (17) / +0.16R (9); wide +0.15R (8) / +0.98R (3). Every cell is too small to
read. This rule was chosen *after* looking at the results, so it cannot validate itself — it needs
a year of data it has not seen. The indicator shows the R:R of every line so the owner can apply
it by eye.

---

## 3a. 1:2 and 1:3 targets (owner request, 2026-12-13) — also measured after seeing the data

The owner asked for 1:2 or 1:3 instead of ~1:1. The videos support it: Koddz holds to "the next
level of buyers/sellers" for 1:5 instead of 1:2 at the indication end (`KODDZ-eurusd-01` 07:11),
quotes a 1:2 on gold (`KODDZ-gold-06`), and moves his stop after a push then lets it run
(`KODDZ-silver-01` 04:53). Same 51 signals, the target is now k × the stop distance from the fill:

| Variant (all 2026 data) | Trades | Win rate | Avg R | 95 % range of Avg R | In / out of sample |
|---|---|---|---|---|---|
| SL tight / 1:2 | 50 | 32 % | −0.04 | −0.43 to +0.35 | +0.03 / −0.20 |
| SL tight / 1:3 | 50 | 16 % | −0.36 | −0.77 to +0.05 | −0.43 / −0.20 |
| **SL wide / 1:2** | **48** | **50 %** | **+0.50** | **+0.08 to +0.92** | **+0.46 / +0.62** |
| SL wide / 1:3 | 46 | 35 % | +0.39 | −0.16 to +0.94 | +0.29 / +0.67 |

Trade management, measured with an exploratory script (not in `make icc-report`):

| Variant | Trades | Win rate | Avg R |
|---|---|---|---|
| SL wide, half off at the indication peak, stop to entry, rest at 1:2 | 50 | 86 % | +0.24 |
| SL wide, half off at the indication peak, stop to entry, rest at 1:3 | 48 | 85 % | +0.16 |
| SL tight, half off at the indication peak, stop to entry, rest at 1:2 | 51 | 61 % | +0.06 |
| Limit order back at the broken 1H level (12 h to fill), SL wide, 1:2 | 43 | 49 % | +0.47 |
| Limit order back at the broken 1H level (12 h to fill), SL wide, 1:3 | 41 | 41 % | +0.66 |

**What the indicator now shows:** the stop beyond the 4H swing, TP 1:2 and TP 1:3. The tight stop
and TP2 are optional inputs, off by default.

**Why this is still not a proven edge:**

- About 16 variants have now been looked at on the same 51 signals. The best of 16 will look good
  by luck alone. Only 2027 data the rules have not seen can confirm it.
- **The result depends on holding.** Median time to exit was ~80 h (3–4 trading days) for 1:2
  and ~100 h for 1:3; a few trades stayed open for weeks or months. With a forced exit at 120 h
  the 1:2 average drops to +0.21R; at 240 h, +0.15R (out-of-sample −0.08R and +0.06R). 2026 gold
  trended strongly, and part of the "1:2" gain is simply holding a trend for a long time.
- The tight stop fails at every target. On 1H gold it is inside normal noise.
- "Daily agrees" shows +1.50R out-of-sample at 1:2 — on **6 trades**. Ignore it.

## 3b. Targets at real levels, R decided by the chart (owner request, 2026-12-15) — also after seeing the data

The owner said fixed 1:2 / 1:3 lines "float in empty space" and asked for stops and targets placed
like Trades by Sci and Koddz do, with R that changes with the chart (1:1.5, 1:2, 1:3...). Koddz
holds "to the next level of buyers/sellers" (`KODDZ-eurusd-01` 07:11), so the target became
**the nearest real 4H swing level (or the indication peak) that pays at least `min R`; if no
level is found before `max R`, the target is `max R`.** Reproduce: `make icc-report`, section
"Structure target".

| Stop | Target | Trades | Win rate | Avg R | In / out of sample |
|---|---|---|---|---|---|
| tight (under the 1H correction) | 1:2 | 50 | 32 % | −0.04 | +0.03 / −0.20 |
| tight | structure 1.5–3R | 50 | 32 % | −0.03 | +0.03 / −0.16 |
| tight, at least 1.5 × 1H ATR | structure 1.5–3R | 50 | 34 % | +0.05 | +0.14 / −0.16 |
| beyond the 4H key level − 0.5 ATR | 1:2 | 49 | 33 % | −0.02 | +0.03 / −0.14 |
| wide (beyond the 4H swing) | 1:2 (before) | 48 | 50 % | +0.50 | +0.46 / +0.62 |
| wide | structure 1.5–3R | 46 | 48 % | +0.39 | +0.38 / +0.45 |
| wide | structure 1.5–4R | 46 | 48 % | +0.48 | |
| wide | structure 2–3R | 46 | 46 % | +0.57 | +0.61 / +0.44 |
| **wide** | **structure 2–4R** | **46** | **46 %** | **+0.70** | **+0.73 / +0.61** |
| wide | structure 2–5R | 46 | 41 % | +0.57 | +0.49 / +0.78 |
| wide | structure 2.5–4R | 46 | 39 % | +0.63 | +0.55 / +0.87 |

**What the TradingView indicator now draws (defaults 2 / 4):** SL beyond the 4H swing; TP at the
nearest level from 1:2 out to 1:4. Planned R on the 46 trades: 1:2 23 times, 1:2.5 9, 1:3 3,
1:4 (no level near, capped) 16 — median 1:2.3. 95 % range of Avg R (bootstrap): +0.14 to +1.25.

**Read this before trusting +0.70R:**

- The stop is what decides the result. **Every stop placed near the correction (what ICC videos
  show) lost or broke even**, whatever the target. On 1H gold that distance is inside normal noise.
  The stop that works is ~$110 away, which needs small lots.
- Every min/max pair tried was positive (+0.39 to +0.70R), so it is not one lucky setting — but
  2–4 is the best of six, picked after seeing the data, and ~25 variants have now been tried on the
  same 51 signals.
- It needs patience: median time to exit **~135 h (5–6 trading days)**, longer than 1:2 (~80 h).
  5 trades were still open at the end of the data and are not counted.
- 2026 gold trended hard. Only 2027 data the rules have not seen can confirm any of this.

The MT5 indicator still draws 1:2 / 1:3; only TradingView changed.

**Update 2026-12-15:** the TradingView default is now the stop at the end of the correction with the
strong-candle filter, plus a 15-minute mode. See [`19-ICC-15M-STUDY.md`](19-ICC-15M-STUDY.md).

---

## 4. Pivot strength (G-1) — sensitivity, not a search

SL tight / TP1, all data:

| 4H strength N | Trades | Win rate | Avg R |
|---|---|---|---|
| 2 | 41 | 54% | −0.17 |
| **3 (used)** | 51 | 57% | −0.07 |
| 4 | 43 | 53% | −0.15 |
| 5 | 47 | 60% | −0.07 |

No value of N turns the tight-stop result positive. N = 3 was fixed before this table was run
(it matches the S/R engine) and is kept.

---

## 5. What this means for a real account

- The stops are **large in dollars**. At 0.01 lot (1 oz), $1 of gold movement = $1. A typical
  tight stop risks **~$51**, a wide one **~$117** — per 0.01 lot, the smallest size.
  At 2 % risk per trade, the wide stop needs a **~$5,900 account**; the tight stop **~$2,600**.
  On a $100 account a single ICC stop at 0.01 lot is 50–117 % of the balance. This is spec §9's
  finding, now measured.
- SCI says he risks 10 % per trade (`S12` 14:20). At the measured −0.07R to +0.18R, 10 % risk
  per trade is a fast route to a halved account on an ordinary losing streak (four in a row
  occurred here). It is not adopted.
- Paper/demo first. The signal count is ~1 per week, so a month of demo is only ~4 trades —
  the honest timescale for learning whether this works *for you* is months.

---

## 6. Limitations

- **One year, one instrument, ~51 trades.** Wide confidence ranges; a different year could differ.
- **News is not filtered**: CPI/NFP/FOMC need `CalendarExport.mq5` (outstanding). Koddz explicitly
  skips post-CPI entries.
- No swap (it matters now: 1:2 trades are held for days), no slippage beyond the recorded spread.
  Partial exits and stop-to-entry were tried only in the exploratory table in §3a.
- The mechanical rules are *our* reading of discretionary teaching (spec §7). SCI and Koddz will
  sometimes see a setup this engine does not, and vice versa.
- One SCI video the owner supplied (`Qnqxu4WfXsI`) could not be downloaded.

---

## 7. Parity

`GoldAiICC.mq5` ports this engine line for line; `test_icc.py` checks the constants match.
Behavioural parity on real data is checked with `make icc-parity` against the CSV the indicator
writes when attached — see [`operations/using-icc.md`](operations/using-icc.md).
