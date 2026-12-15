# Using GoldAi ICC (manual trading)

`GoldAiICC` is an MT5 **indicator**. It marks ICC structure and plans on the chart; it **cannot
place trades**. You decide and click. It pairs with `GoldAiKeyLevels` (S/R zones). Use either or
both. A TradingView version with the same rules: [`using-icc-tradingview.md`](using-icc-tradingview.md).

How well the rules did in 2026: [`18-ICC-BACKTEST-REPORT.md`](../18-ICC-BACKTEST-REPORT.md).
Short version: with the stop beyond the 4H swing and a **1:2** target, 48 trades won 50 % and
averaged +0.50R; **1:3** won 35 % and averaged +0.39R. That is still **not a proven edge** (see the
caveats in the report), stops are about $110 per 0.01 lot, and trades often take days.

## Install

```
./scripts/install-to-mt5.sh
```

## Attach

1. MT5 → Navigator (Ctrl+N) → right-click **Indicators** → **Refresh**.
2. Open **Indicators → GoldAiTrader → GoldAiICC**.
3. Open an **XAUUSDm** chart on **H1** (the entry timeframe). H4 works too.
4. Drag **GoldAiICC** onto the chart → **Inputs**: leave defaults → **OK**.

## What you see

| On the chart | Meaning |
|---|---|
| **HH / HL** (green) and **LH / LL** (red) | The last 16 4H swings. HH+HL = buyers in control, LH+LL = sellers. |
| Grey dotted box **NO-TRADE ZONE** | No setup yet. Price is between the last 4H swing high and low. Wait for a 4H candle to *close* outside it. |
| Blue line **KEY LEVEL** | The 4H swing that was broken (the indication). Buys only above it / sells only below it. |
| Grey dash-dot **Setup INVALID** | The "original creator". If a 1H candle closes beyond it, the setup is dead. |
| Thick green/red **BUY/SELL if 1H closes above/below** | The entry trigger: the correction's lower high (buys) or higher low (sells). |
| Thick red **SL beyond 4H swing** | The stop, with its dollar distance (per 0.01 lot, $1 move = $1). |
| Thick green **TP 1:2** / green dotted **TP 1:3** | Targets at two and three times the stop distance. |
| Grey dotted **Indication peak** | Where the indication stopped. Price may stall here on the way to the target. |
| Arrow + **SIGNAL - entry** | A trigger fired. Lines stay for 72 hours. |

The top-left panel says, in words, what stage the setup is in and what you are waiting for.

## The routine (what SCI and Koddz do)

1. **Indication alert** (pop-up/phone): a 4H candle closed through a swing. **Do not enter.**
2. Wait. The correction forms on 1H; the entry line appears.
3. **Signal alert**: a 1H candle closed through the entry line.
4. Look at the chart. Check: can you afford the stop (see sizing below)? Is high-impact news
   (CPI, NFP, FOMC) due in the next few hours? Is it Monday morning just after the open? If any
   answer is bad, skip it.
5. If you take it: place the stop at **SL beyond 4H swing** first, then the target at **TP 1:2**
   (or TP 1:3 if you accept losing more often). Then leave it: moving the stop to entry early, or
   closing half at the indication peak, did worse in the backtest.

Optional inputs: **Also show the tight 1H stop** (Koddz's tighter stop: it lost money at 1:2 and
1:3 in the backtest) and **Also show TP2** (next 4H level).

Size so that the stop risks **1–2 % of your account**. If 0.01 lot already risks more than that,
the account is too small for this setup — skip it.

## Phone alerts

MT5 phone app → **Settings → Messages** → copy the MetaQuotes ID. PC → **Tools → Options →
Notifications** → paste it → tick **Enable Push Notifications**.

## Parity check (for the developer)

When attached, the indicator writes `MQL5/Files/goldai_icc_signals.csv`. Compare it with the
Python engine the backtest measured:

```
make icc-parity HIST=".../MQL5/Files/goldai_history" MT5CSV=".../MQL5/Files/goldai_icc_signals.csv"
```
