# Using GoldAi ICC on TradingView

`tradingview/GoldAiICC.pine` is the TradingView version of the MT5 `GoldAiICC` indicator. Same
rules, same lines, same panel (see [`using-icc.md`](using-icc.md) for what each line means and the
trading routine). It **cannot place trades**.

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
5. Timeframe button on the top toolbar: choose **1 hour**. The indicator only works on 1h.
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
- **4H and Daily candles follow TradingView's times** (they start at the session open, not at
  midnight UTC), so they can be cut at different hours from MT5's.
- **A just-fired signal** is drawn from the trigger candle's close, marked "estimate", until the
  next candle opens and gives the real entry.

## For the developer

The Pine engine is a line-by-line port of `GoldAiICC.mq5` / `goldai.analysis.icc` (swings,
indication, correction, triggers, filters, SL/TP). The one structural change: 4H and Daily
candles are aggregated inside the script from the chart's closed 1H candles (period boundaries
from `time("240")` / `time("D")`), so a 4H candle is fed on the 1H candle that closes it, exactly
when `run_icc` feeds it. A signal's wide stop and targets are finished on the next candle using
only the 4H swings known at the trigger, which is what `BuildLevels` sees in MT5.

There is no parity test against TradingView (its data cannot be exported on the free plan).
Change a rule in all three places or the backtest no longer describes the chart.
