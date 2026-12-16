# Using GoldAi ICC on TradingView

`tradingview/GoldAiICC.pine` is the TradingView version of the MT5 `GoldAiICC` indicator. Same
entry rules (see [`using-icc.md`](using-icc.md) for the trading routine); since 2026-12-15 it has
its own cleaner lines and a stop/target plan placed at real levels. It **cannot place trades**.

## Two modes: 1-hour chart and 15-minute chart

The indicator follows the chart's timeframe. Change it with the timeframe button on the top toolbar.

| Chart | Analysis (I) | Entry (C, ENTRY) | Trend on the panel | Style |
|---|---|---|---|---|
| **1h** | 4H | 1H | Daily | Hold until SL or TP (usually days) |
| **15m** | 1H | 15m | 4H | **Short term:** entries only in **London 08:00–12:00 London time** and **New York 08:00–12:00 New York time**; close after **8 hours** |

Any other timeframe shows a message asking for 1h or 15m.

## What you see on the chart

Only the current setup is drawn; everything else stays off the chart.

| Line | Colour | Meaning |
|---|---|---|
| **I  indication (4H / 1H)** | blue | The level price closed beyond. Direction starts here. Do not enter yet. If the label says **weak candle, no trade**, this setup will not be traded. |
| **C  correction** | orange, dashed | The end of the pullback after the indication (lowest low for a buy). |
| **ENTRY** | green (buy) / red (sell), thick | The continuation: enter when a candle closes beyond it. After a signal it shows the real fill. |
| **SL  -$...** | red | **Just past the end of the correction** (C + a small buffer), or the recent swing if you choose it. |
| **TP  +$...  1:2.4** | green | The nearest real level on the analysis timeframe that pays enough. On 1h: at least 1:2, cap 1:4. On 15m: at least 1:1.5, cap 1:3. |

So the reward changes with the chart: 1:1.5, 1:2, 1:2.6... depending on where the next level is. The
panel (top right) says which stage you are at, whether a London/New York window is open (15m), when to
close a 15m trade, and the measured result for the market on screen.

**Only strong indication candles are traded** (body at least 60 % of the candle). With the stop at the
end of the correction this was the one rule that held up on data it had not seen
([study](../19-ICC-15M-STUDY.md)).

**What the tests say ([docs/19](../19-ICC-15M-STUDY.md)):**

- **1h chart**, stop at the end of the correction, strong candle, target 2–4R:
  - training +0.19R, unseen +0.12R (gold, Nasdaq, oil, Bitcoin);
  - gold alone, unseen: +0.04R on 11 trades.
  - The far stop (beyond the 4H swing) did better on unseen data (+0.20R). Switch to it in Inputs.
- **15m chart:**
  - **Bitcoin in London** was best: +0.30R on 105 trades;
  - **gold lost** in both windows (−0.10R / −0.14R): use the 1h chart for gold;
  - Nasdaq and oil had too few trades to judge.
- Not a proven edge. You decide.

**Flexible ICC (2026-12-16, [docs/20](../20-ICC-FLEXIBLE.md)):**

- **Short or long corrections both count.** The correction is seen with a small swing: 1 candle each
  side on the 1h chart, 2 on 15m.
- **Deep correction?** If price pulled back *through* the I line, the ENTRY line becomes the I line
  itself: enter when a candle closes back over it (Koddz: "as soon as price came back below this black
  line"). Otherwise the ENTRY is the break of the correction's last swing.
- **HH / HL / LH / LL labels:**
  - big labels for the analysis timeframe (4H on the 1h chart, 1H on 15m);
  - small labels for the entry timeframe (1H / 15m).
- **Tested:** 1h chart, 4 markets: train +0.27R, unseen +0.30R; **gold +0.32R on 41 trades**. On 15m it
  is close to break-even overall; London did better than New York.

**Settings** (hover over **GoldAi ICC** top-left → **gear** → **Inputs**):

- **Trade plan → Stop loss:**
  - **End of correction** (default, tested best);
  - **Recent swing**: the last higher low / lower high, closer, as Koddz places it;
  - **Beyond the analysis swing (far)**.
- **Trade plan → Move the SL to each new swing after entry**: off. Koddz does this by hand, but in the
  tests it lowered the result every time.
- **Trade plan → 1h / 15m chart – correction swing size**: 1 and 2. Bigger = only longer corrections.
- **Trade plan → Deep correction: enter when price closes back over the I line**: on.
- **Trade plan → Only trade a strong indication candle**: on.
- **Trade plan → TP: nearest level at least (R)** and **cap**: 2 / 4 on 1h, 1.5 / 3 on 15m.
- **Trade plan → 15m chart – close the trade after (hours)**: 8.
- **Display → HH/HL/LH/LL labels**: 10 analysis swings and 10 entry swings. Put 0 to hide them.
- **Display → Show the I and C lines**: untick for only Entry / SL / TP.

## What it costs

| | Free (Basic) | Essential (~$12.95/mo billed yearly) |
|---|---|---|
| Use this indicator | ✅ | ✅ |
| Indicators on one chart | 2 (ICC + Key Levels fits) | 5 |
| 1H history | ~5,000 candles (~10 months) | ~10,000 |
| ICC alerts (pop-up / phone) | ❌ | ✅ 20 |

Checked on tradingview.com/pricing on 2026-12-14. On the free plan you check the chart yourself;
the top-right panel tells you what stage the setup is in.

## Install (once, about 5 minutes)

1. Open `tradingview/GoldAiICC.pine` in any text editor. Press **Ctrl+A**, then **Ctrl+C**.
2. Go to **tradingview.com** and sign in (or create a free account).
3. Open a chart: top menu **Products → Supercharts**.
4. Top-left symbol box: type **XAUUSD** and pick **OANDA:XAUUSD** (any gold spot feed works).
5. Timeframe button on the top toolbar: choose **1 hour** (or **15 minutes** for the short-term mode).
6. Bottom of the screen: click **Pine Editor**.
7. Click inside the editor, press **Ctrl+A**, then **Ctrl+V** to replace what is there.
8. Click **Save** and name it `GoldAi ICC`.
9. Click **Add to chart**.

Next time: top toolbar **Indicators** → **My scripts** (or **Personal**) → **GoldAi ICC**.

If the editor shows a red error instead, copy the error text (it names a line number) and send it
to the developer.

## "Script takes too long to calculate"

The free plan gives each script a limited amount of calculation time. The indicator now only calculates
the **last 2,000 1-hour candles** (about 4 months), which is plenty for the 4H setups. If the message still
appears:

1. On the chart, hover over the indicator name **GoldAi ICC** (top-left), then click the **gear** icon (Settings).
2. Tab **Inputs** → section **Structure** → **History to calculate (1H candles)**.
3. Change **2000** to **1500** (or **1000**) and click **OK**.

Avoid scrolling far back in time on the chart: TradingView then loads more history and recalculates.
You do not need a paid plan for this.

## Alerts (paid plans only)

1. Top toolbar: **Alert** (clock icon), or press **Alt+A**.
2. **Condition**: choose **GoldAi ICC**, then **Any alert() function call**.
3. **Notifications**: tick **Notify in app** (phone) and/or **Show pop-up**.
4. **Create**. Install the TradingView phone app and sign in with the same account.

You get two kinds of message, as in MT5:

- **4H indication**: a setup started. **Do not enter.**
- **Signal**: a 1H candle closed through the entry line. Sent a moment after the next candle
  opens, because the entry is that candle's open.

## Differences from MT5

- **Prices differ a little.** TradingView's gold feed is not your broker's. Swings and levels
  can be a few dollars off, and occasionally one platform shows a setup the other does not.
  **Before you trade, check the price in MT5, where the order goes.**
- **The backtest numbers on the panel were measured on MT5 broker data**, not on TradingView's.
- **The plan differs:** MT5 still draws TP 1:2 / 1:3; TradingView draws the level-based target above.
- **4H and Daily candles follow TradingView's times** (they start at the session open, not at
  midnight UTC), so they can be cut at different hours from MT5's.
- **A just-fired signal** is drawn from the trigger candle's close, marked "estimate", until the
  next candle opens and gives the real entry.

## For the developer

The Pine engine is a line-by-line port of `GoldAiICC.mq5` / `goldai.analysis.icc` (swings,
indication, correction, triggers, filters, wide stop). The target is `structure_target` in
`goldai/cli/icc_report.py`, not the MT5 1:2 / 1:3. The one structural change: 4H and Daily
candles are aggregated inside the script from the chart's closed 1H candles (period boundaries
from `time("240")` / `time("D")`), so a 4H candle is fed on the 1H candle that closes it, exactly
when `run_icc` feeds it. A signal's wide stop and targets are finished on the next candle using
only the 4H swings known at the trigger, which is what `BuildLevels` sees in MT5.

There is no parity test against TradingView (its data cannot be exported on the free plan).
Change a rule in all three places or the backtest no longer describes the chart.
