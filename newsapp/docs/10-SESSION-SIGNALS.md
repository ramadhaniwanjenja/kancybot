# 10. Session signals: London and New York, 15-minute ICC

Added in v1.2.0 (2026-12-15). It covers gold, silver, Nasdaq 100, oil (WTI) and Bitcoin.

The **Sessions** tab gives, for each market, **BUY**, **SELL** or **NO TRADE**, with:
- entry;
- stop loss;
- take profit;
- the reward in R (1:1.5 to 1:3);
- the time to close the trade if neither is hit.

It follows the ICC rules on 1H analysis with 15-minute entries. It is short term: 8 hours at most.

The research behind it is in [`docs/19-ICC-15M-STUDY.md`](../../docs/19-ICC-15M-STUDY.md) at the repo
root.

## 1. The rule, in plain words

1. **Indication (1H):**
   - A 1-hour candle closes beyond the last 1H swing.
   - It must be a **strong candle**: its body is at least 60 % of its full size.
   - A weak candle gives "NO TRADE".
2. **Correction (15m):** short or long. It is seen with a 2-candle swing, so a quick pullback counts too
   (v1.3, [flexible ICC](../../docs/20-ICC-FLEXIBLE.md)).
   - Price pulls back and makes a lower high (for a buy) or a higher low (for a sell).
3. **Continuation = ENTRY (15m):** a 15m close through the correction's last swing. If the pullback went
   back *through* the indication level, the entry is the close back over the indication level instead.
   - It must close **inside a window**:
     - **London**: 08:00–12:00 London time;
     - **New York**: 08:00–12:00 New York time.
   - Daylight saving is handled; the app shows the times on your phone's clock.
4. **Stop loss:** just past the **end of the correction**, plus 0.1 × the 15-minute ATR.
5. **Take profit:**
   - the nearest real 1H level (a swing, or where the indication stopped) at least **1.5R** away;
   - if no level is found before 3R, the target is 3R.
6. **Close after 8 hours** if neither the stop nor the target was hit.

**Analysis only.** The app cannot place trades.

## 2. What the past data says (read before trading it)

The rule as measured with the strong-candle filter, all data:

| Market | London | New York | Verdict |
|---|---|---|---|
| Gold | **+0.19R**, 38 % won (24 trades) | −0.02R, 41 % won (29) | London positive, New York flat. The 1-hour chart in TradingView did better (+0.32R) |
| Nasdaq 100 | +0.01R (18) | +0.50R, 62 % won (21) | Too few trades to trust |
| Oil | +0.23R (19) | +0.11R (24) | Small positive, few trades |
| Bitcoin | **+0.18R, 45 % won (141)** | −0.10R (144) | **London is the better window** |
| Silver | — | — | Not measured (data). See its line in "Recent" (last 60 days) |

v1.3 numbers ([flexible ICC](../../docs/20-ICC-FLEXIBLE.md)). Overall: train +0.09R, unseen +0.06R, so close to
break-even. London beat New York.

**R** = profit or loss divided by the risk. +0.30R means: risk $10 a trade, average +$3.

Twists that were measured:
- **Strong indication candle: kept.** It improved both the training and the unseen period.
- **Following the 4H or Daily trend: rejected.** It made results worse.

Everything else was noise. See the study for all 18 twists.

## 3. How to use it

1. Open the **Sessions** tab: the second icon in the bottom bar (a candlestick chart). Or tap the
   **Session signals** card on Home. Check **Account → bottom** says *KancyAI version 1.2.1* or later; an
   older version has no Sessions tab. The top shows whether London or New York is **OPEN** and when it closes,
   or when the next one opens.
2. Each market card shows one of these:
   - **BUY / SELL** with Entry, Stop loss, Take profit (with the distance and 1:R) and **Close by**;
   - **NO TRADE**, with what the setup is waiting for. For example: "BUY indication done. Waiting for
     the correction on 15m."
3. Before entering, look at **your broker's chart**:
   - Gold, silver, Nasdaq and oil use **futures** prices, which arrive **~10 minutes late**, and your
     broker's CFD price can differ a few dollars or points.
   - Use the **distances**: put the stop the same distance from your real entry, and the target too.
   - Bitcoin is live.
4. **If price has already moved more than half the stop distance away from the entry, skip the trade.**
   In the test, entering one candle late cut the average gain in half.
5. **Close by** the time shown if neither stop nor target has been hit.
6. The **Recent** list shows the last signals and how each ended:
   - TP hit;
   - SL hit;
   - closed at 8h, with its R.

   Signals the scanner found in past data (before it was switched on) are listed too.

**Notifications:**
- The phone checks every 15 minutes during the windows.
- Android may delay checks when the battery saver is on, so a notice can be up to ~15–25 minutes after
  the candle closed.
- Switch it off on the Sessions tab: **Notify me of session signals**.

## 4. How it works (developer)

| Part | File |
|---|---|
| ICC engine (vendored, identical to `python/goldai/analysis/icc.py`) | `backend/gna/icc/engine.py` |
| 15m candles from Yahoo (`GC=F`, `SI=F`, `NQ=F`, `CL=F`, `BTC-USD`), 60 days cached, last day refreshed each scan | `backend/gna/icc/feed.py` |
| Rule, filters, plan, outcomes, live stage | `backend/gna/icc/scanner.py` |
| Scan, store, notify | `backend/gna/icc/service.py` |
| `GET /api/sessions`, `GET /api/sessions/feed?after_id=` | `backend/gna/sessions_api.py` |
| Table `session_signals` (migration `19c8cf046048`) | `backend/gna/models.py` |
| Measured numbers shown in the app | `backend/gna/data/session_study.json` |
| Sessions tab, background check, window maths | `app/lib/features/sessions/`, `app/lib/notifications/`, `app/lib/core/session_time.dart` |

**How the scanner runs:**
- **Schedule:** every 5 minutes (at :02, :07, …) from 30 minutes before a window opens until 9 hours after
  it closes, so open trades get settled. Outside that it does nothing.
- **Admin switches:**
  - **Session signals** turns the scanner off.
  - **Push session signals** controls Firebase push (phones still check by themselves).
- **Same as the study:**
  - 1H and 4H candles are built from the 15-minute candles at UTC boundaries;
  - a trigger on the newest candle is reported straight away, with the entry marked "estimate" until the
    next candle opens.
- **Parity:** on 2026 Bitcoin the scanner reproduces the study exactly (75 trades, +0.361R).
  `research/icc15/parity.py` re-checks it.
- **"Live":** a signal counts as live when the scanner saw it within the data delay + 20 minutes of the
  candle closing. Only live signals are notified. A phone's first check only records the newest id; it
  does not replay old ones.

**Free-tunnel cost:** about 1,080 extra requests a month per phone with alerts on
([09 §requests](09-RUNNING-ON-YOUR-PC.md)).
