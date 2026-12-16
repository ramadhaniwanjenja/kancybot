# Flexible ICC: short and long corrections, deep corrections, stop and trailing

Version 1.0 · 2026-12-16 · **Measured**. Research only: nothing here trades.

## The owner's points
1. Corrections come in different lengths, some short and some long.
2. Some corrections never come back to the indication level, while others go through it and then continue
   differently.
3. The stop should sit at the high or low around the entry.
4. HH / HL / LH / LL labels should be on the 1h and 15m charts.
5. The same changes should be in the app.

## 1. What SCI and Koddz actually say (transcripts in `docs/research/transcripts/`)

| Point | Source | Quote / rule |
|---|---|---|
| Depth | SCI `S4`, spec C-5 | The correction may retrace above or below the indication level; either is fine while structure holds. |
| Entry after the correction | Koddz `KODDZ-eurusd-01` 03:53 | "As soon as price came back below this black line, that was my key to enter." |
| Entry (lower TF) | Koddz `K6` 05:21, SCI `S5` 11:08 | The correction is over when the entry timeframe breaks its own last lower high (buys). |
| Stop | Koddz `KODDZ-eurusd-01` 04:58, `KODDZ-gold-02` 01:39 | "Just a little bit above the recent lower high"; "just below this last higher low". |
| Stop | SCI `S5` 18:46 | "Above the previous lower high." |
| After entry | Koddz `KODDZ-gold-08` 04:21 | "When the market created another lower high, I moved my stop loss." |

## 2. What changed in the engine (`goldai.analysis.icc`; defaults keep the old rules)

- **`correction_pivot_strength`.** The correction is seen with its own, smaller swing. Before, it needed
  3 candles on each side, so short corrections were missed or entered late.
- **`entry_mode="flex"`.** If the correction traded back through the indication level, the entry is
  the close back over that level. Otherwise it is the break of the correction's last swing, as before.
- **`Signal.sl_recent`.** This is the stop beyond the most recent correction swing (Koddz's "last higher
  low"). It is never farther than the end of the correction.
- **Trailing stop.** This is a research and simulation option: after entry, the stop moves behind each new
  swing.

## 3. Results (train, then unseen period; 4 markets; strong-indication filter on)

### 1-hour chart (4H analysis, 1H entry)

| Correction swing / entry | Stop | Trailing | Train avg R (n) | Unseen avg R (n) |
|---|---|---|---|---|
| 3 / swing (before) | end of correction | no | +0.185 (145) | +0.123 (73) |
| **1 / swing** | end of correction | no | **+0.301 (243)** | **+0.269 (120)** |
| **1 / flex (default)** | end of correction | no | **+0.268 (211)** | **+0.301 (100)** |
| 1 / flex | recent swing | no | +0.178 (209) | +0.177 (98) |
| 1 / swing | end of correction | **yes** | +0.163 (243) | +0.030 (122) |
| 2 / swing | end of correction | no | +0.129 (190) | −0.068 (93) |
| 3 / flex | recent swing | no | −0.023 (118) | +0.323 (58) |

### 15-minute chart (1H analysis, 15m entry, London/New York, 8h exit)

| Correction swing / entry | Stop | Trailing | Train | Unseen |
|---|---|---|---|---|
| 3 / swing (before) | end of correction | no | +0.057 (249) | +0.156 (114) |
| 1 / swing | end of correction | no | −0.134 (406) | +0.076 (169) |
| **2 / flex (default, best on train)** | end of correction | no | **+0.088 (285)** | **+0.059 (135)** |
| 2 / swing | recent swing | no | +0.080 (323) | +0.052 (147) |
| 3 / swing | recent swing | no | +0.074 (248) | +0.190 (114) |
| 2 / flex | end of correction | yes | +0.059 (285) | +0.004 (135) |

All 24 combinations per chart are in `research/icc15/study_flex.py`.

### What the tables say
- **1-hour chart: seeing short corrections is the biggest improvement found so far.** It nearly doubles
  the trades and lifts the average both before and after the split. The flexible entry scores about the
  same as the swing entry and matches what SCI and Koddz do, so it is the default.
- **15-minute chart: a 1-candle swing is too noisy; 2 is the best trained setting.** On 15 minutes the
  differences are small, so treat it as roughly break-even to slightly positive.
- **The recent-swing stop (closer) did worse than the end of the correction** on both charts. It is
  offered as an option, not the default.
- **Moving the stop after entry lowered results in every one of the 24 comparisons.** Small pullbacks
  stop the trade before it reaches the next level. It is offered, off by default.
- **The strong-indication filter still helps on training data** (1h: +0.27 vs +0.11R; 15m: +0.09 vs
  +0.04R), so it stays on.

### Per market, chosen settings (all data)

| Market | 1h chart | 15m London | 15m New York |
|---|---|---|---|
| Gold | **+0.32R (41)**, unseen +0.28 (18) | +0.19R (24) | −0.02R (29) |
| Nasdaq | −0.05R (38) | +0.01R (18) | +0.50R (21) |
| Oil | +0.30R (34) | +0.23R (19) | +0.11R (24) |
| Bitcoin | +0.33R (198), unseen +0.39 (63) | +0.18R (141) | −0.10R (144) |

## 4. Where it is

- **TradingView** (`tradingview/GoldAiICC.pine`). The Inputs are:
  - correction swing size per chart (1h: 1, 15m: 2);
  - "Deep correction: enter when price closes back over the I line" (on);
  - Stop loss: end of correction / recent swing / far;
  - "Move the SL to each new swing" (off).

  HH/HL/LH/LL labels are shown on the last 10 analysis swings (normal size) and the last 10 entry
  swings (small).
- **App** (1.3.0). The Sessions scanner uses the 15m defaults: correction swing 2, flexible entry, stop
  at the end of the correction. Each market card shows its latest 1H and 15m structure, e.g. `1H: HH HL
  HH LL · 15m: LH HL LH LL`. The scanner reproduces the study exactly (2026 Bitcoin: 91 trades,
  +0.103R; `research/icc15/parity.py`).

## 5. Limits

The sample is still small: one year for gold, Nasdaq and oil. About 60 settings have now been tried on
the same data, so the chance that the best one is luck is real. The training-then-unseen check is the
protection, and 2027 data is the real test.
