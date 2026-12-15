# ICC on 15 minutes, and the stop at the end of the correction — study

Version 1.0 · 2026-12-15 · **Measured**, not estimated. Research only: nothing here trades.

The owner asked for three things:
- the stop **at the end of the correction**;
- the target at a "good potential area";
- a **15-minute** mode (1H analysis, 15m entry, short term) for the London and New York sessions on
  gold, silver, Nasdaq, oil and Bitcoin.

The owner also asked for the rules to be trained on past data, with suggested twists for a better
chance of winning.

Scripts: [`research/icc15/`](../research/icc15/). Engine: `goldai.analysis.icc.run_icc`, unchanged,
fed (15m, 1H, 4H) instead of (1H, 4H, Daily).

## 0. The answer in five lines

1. **On its own, ICC on 15 minutes is break-even before twists.** On the training data it
   averaged −0.01R over 422 trades, with the stop at the end of the correction.
2. **One twist held up on unseen data: only trade a STRONG indication candle**
   (body ≥ 60 % of its range).
   - Training: −0.01R → +0.06R.
   - Unseen data: +0.06R → +0.16R.
   - It is now on by default in TradingView and the app.
3. **Following the 4H or Daily trend made it worse** (training −0.10R / −0.05R). This goes against
   common advice, but it held on all four markets, so it is not used.
4. **Per market, gold LOSES on 15 minutes** (London −0.10R, New York −0.14R). Bitcoin in London is
   the best (+0.30R, 105 trades; unseen +0.63R). Nasdaq and oil have too few trades to judge.
5. **On the 1-hour chart, the stop at the end of the correction only works with the strong-candle
   filter and a target at the next 4H level 2–4R away.** That rule made +0.19R on training and
   +0.12R unseen (4 markets). Without the filter, unseen was −0.09R.

**None of this is a proven edge.** Samples are small, gold's year was unusual, and the filter was
picked from 18 candidates. That makes it more likely to be luck than if it had been the only rule
tested.

## 1. Data and method

| Market | Source | Period | Train | Test (unseen) |
|---|---|---|---|---|
| Gold, Nasdaq (USTEC), oil (USOIL) | Exness MT5 export on this PC (15m, 1H, 4H, D1) | 2026-01 → 2026-12 | before 2026-08-01 | from 2026-08-01 |
| Bitcoin | Binance BTCUSDT 15m, aggregated to 1H/4H/D1 | 2024-01 → 2026-11 | 2024–2025 | 2026 |
| Silver | Dukascopy (throttled: too slow to download a year) | — | — | last 60 days only, live in the app |

**Rule tested (the owner's):**
- 1H indication;
- 15m correction and entry;
- **stop = end of the correction + 0.1 × 15m ATR**;
- target = nearest 1H swing level (or the indication peak) ≥ 1.5R, capped at 3R;
- exit after 8 hours if neither is hit;
- entries only in the windows: **London 08:00–12:00 London time** and **New York 08:00–12:00 New
  York time**, with daylight saving handled.

**Costs and fills:**
- One spread is charged at entry: gold $0.24, oil $0.02, Nasdaq 2.2 points, Bitcoin $6.40
  (Exness medians).
- Trades fill at the next candle's open.
- When a candle touches both stop and target, the stop wins.

**Method against fooling ourselves:**
- Every twist was scored on TRAINING data only, pooled over the four markets.
- Twists that helped were combined.
- The combinations were then run once on the TEST data.

## 2. Baseline (owner's rule)

| Period | Trades | Win rate | Avg R |
|---|---|---|---|
| Training | 422 | 38 % | −0.01 |
| Test | 189 | 41 % | +0.06 |

Stop variants on gold, Nasdaq and oil gave the same story: at the end of the correction, with a 1 ATR
minimum, or wide; with structure, fixed, or indication-peak targets. All came out between −0.17R
and +0.04R.

## 3. Twists, one at a time (training only)

| Twist | Trades | Win | Avg R | Markets > 0 |
|---|---|---|---|---|
| none (baseline) | 422 | 38 % | −0.011 | |
| **strong indication candle (body ≥ 60 %)** | 249 | 41 % | **+0.057** | 3/4 |
| London window only | 212 | 40 % | +0.019 | 3/4 |
| stop + 0.5 ATR extra room | 422 | 41 % | +0.016 | 3/4 |
| target 1–3R (closer) | 422 | 45 % | +0.014 | 3/4 |
| wide stop (beyond the 1H swing) | 422 | 47 % | +0.010 | 3/4 |
| correction retests the indication level | 266 | 38 % | +0.004 | 2/4 |
| exit after 24h | 422 | 36 % | −0.002 | 3/4 |
| fixed 1R target | 422 | 50 % | −0.002 | 2/4 |
| fixed 1.5R target | 422 | 41 % | −0.005 | 2/4 |
| setup ≤ 6h old | 103 | 39 % | −0.008 | 1/4 |
| first signal per session | 421 | 38 % | −0.009 | 1/4 |
| fixed 2R target | 422 | 37 % | −0.015 | 1/4 |
| stop + 1 ATR | 422 | 41 % | −0.039 | 2/4 |
| exit after 4h | 422 | 41 % | −0.039 | 1/4 |
| New York window only | 210 | 37 % | −0.042 | 1/4 |
| Daily trend agrees | 132 | 36 % | −0.053 | 1/4 |
| 4H trend agrees | 142 | 34 % | −0.101 | 0/4 |

## 4. Combinations: training, then unseen data

| Combination | Train avg R (n) | **Test avg R (n)** | Test win |
|---|---|---|---|
| baseline | −0.011 (422) | +0.055 (189) | 41 % |
| **strong** | +0.057 (249) | **+0.156 (114)** | 44 % |
| strong + London | +0.072 (120) | +0.395 (42) | 50 % |
| strong + stop +0.5 ATR | +0.009 (249) | +0.203 (114) | 47 % |
| strong + target 1–3R | +0.061 (249) | +0.105 (114) | 49 % |
| strong + London + stop +0.5 ATR | +0.025 (120) | +0.459 (42) | 57 % |
| strong + London + stop +0.5 ATR + target 1–3R | +0.030 (120) | +0.366 (42) | 60 % |

**Chosen default: "strong" only.** It is the simplest rule that improved in both periods. "London
only" looks better on test, but on 42 trades, two-thirds of them Bitcoin. It is shown per market in
the app instead, so the owner can choose.

## 5. Per market and window (strong rule, all data)

| Market | London | New York | Unseen (test) |
|---|---|---|---|
| Gold | −0.10R, 35 % won (26) | −0.14R, 29 % won (28) | London +0.06 (9), NY −0.37 (12) |
| Nasdaq | +0.06R (16) | +0.49R, 57 % won (14) | 4 + 4 trades: no conclusion |
| Oil | −0.34R (15) | +0.30R, 43 % won (23) | 2 + 7 trades: no conclusion |
| Bitcoin | **+0.30R, 49 % won (105)** | −0.02R (136) | **London +0.63 (27)**, NY +0.12 (49) |
| Silver | — | — | not measured (data); the app shows its last 60 days |

**Entering late costs half the edge.** Entering one 15m candle late cut the average from +0.09R to
+0.04R. The app's futures data is ~10 minutes late, so treat its signals as "check the chart now",
and skip a trade once price has moved half the stop distance from the entry.

## 6. The 1-hour chart (4H analysis, 1H entry) with the stop at the end of the correction

Same method: four markets, the same train/test split, holding until stop or target.

| Variant | Train avg R (n) | Test avg R (n) |
|---|---|---|
| SL end of correction / TP 4H level 1.5–3R | +0.088 (242) | −0.091 (121) |
| SL end of correction / TP 4H level 2–4R | +0.114 (242) | +0.001 (121) |
| SL end of correction / TP 4H level 1–3R | +0.085 (242) | −0.227 (121) |
| SL end of correction +0.5 ATR / TP 1.5–3R | +0.016 (242) | +0.010 (121) |
| SL end of correction / **strong** / TP 1.5–3R | +0.107 (145) | +0.019 (73) |
| **SL end of correction / strong / TP 2–4R** | **+0.185 (145)** | **+0.123 (73)** |
| SL end of correction / Daily agrees | −0.043 (64) | +0.067 (45) |
| SL wide / TP 2–4R (the previous default) | +0.124 (241) | +0.196 (112) |

**TradingView default (1-hour chart):**
- stop at the end of the correction (the owner's choice);
- strong indication only;
- target the nearest 4H level from 2R to 4R.

On gold alone the unseen result is +0.04R on 11 trades. The far stop is still one click away
(Inputs → Stop loss) and did better on unseen data (+0.20R).

## 7. What was built

- **TradingView** (`tradingview/GoldAiICC.pine`):
  - a 1-hour chart uses 4H/1H as before;
  - a **15-minute chart switches to 1H/15m** with the London/New York windows and an 8-hour close;
  - stop at the end of the correction;
  - strong-candle filter;
  - the panel shows the measured line for the market on screen.
- **App** (newsapp v1.2.0):
  - a **Sessions** tab with BUY / SELL / NO TRADE for the five markets: entry, stop, target, R and
    close-by time;
  - the measured numbers per window, and a 60-day replay;
  - notifications checked every 15 minutes during the windows;
  - see [`newsapp/docs/10-SESSION-SIGNALS.md`](../newsapp/docs/10-SESSION-SIGNALS.md).
- The app's scanner reproduces this study exactly on the same data: 2026 Bitcoin, 75 trades,
  +0.361R in both.

## 8. Limits

- One year for three markets. Gold, Nasdaq and oil have only 9–34 test trades each, so their
  per-window numbers can flip with a handful of trades.
- 18 twists were tried. The strong-candle filter was chosen because it survived the unseen period,
  but more data in 2027 is the real test.
- The app's live prices are futures, not your broker's CFDs. Levels can be a few dollars or points
  off, so the app also shows distances.
