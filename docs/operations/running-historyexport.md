# How to run the HistoryExport script in MetaTrader 5

**Step-by-step, for beginners.** You've already done `SpecDump`, so this will feel familiar.

**What this does:** saves the price history (candles) for gold, oil, bitcoin and nasdaq to CSV files,
so the analysis and backtesting can run on your Linux machine without needing MetaTrader.

**Is it safe?** Yes — **read-only**, exactly like `SpecDump`. It cannot open, close or change a trade.
It only reads candles and writes text files.

**How long?** 5 minutes of your time, but the script itself may take **2–10 minutes to run** because
it downloads a lot of history. That's normal — let it finish.

---

## Step 1 — Raise the history limit (do this first)

By default MetaTrader only keeps a limited number of candles. We want as much M1 history as possible,
so change this before exporting.

1. In MetaTrader 5, click **Tools → Options**.
2. Click the **Charts** tab.
3. Find **"Max bars in chart"**.
4. Set it to **Unlimited** (it's the top entry in the dropdown).
5. Click **OK**.

> If you skip this, the export still works — it just gets less history, and the script will print a
> note telling you so.

---

## Step 2 — Let MetaTrader download the history

MetaTrader only downloads candles for charts you've actually opened. The script nudges it, but doing
this manually first is much faster and more reliable.

For **each of the four symbols**, open a chart and scroll back:

1. In **Market Watch** (press **Ctrl+M** if hidden), **right-click** `XAUUSDm` → **Chart Window**.
2. Press **M1** on the toolbar (or **Charts → Timeframe → 1 Minute**).
3. Press and hold the **Home** key, or scroll left with your mouse wheel, for ~10 seconds.
   You'll see the chart fill in as it downloads.
4. Now repeat for the other timeframes: **M5**, **M15**, **H1**, **H4**, **D1**.

Then repeat all of that for **`USOILm`**, **`BTCUSDm`** and **`USTECm`**.

> **Yes, this is tedious** — 4 symbols × 6 timeframes. It's a one-time cost, and it's the difference
> between getting years of history and getting a few days. If you'd rather not do all 24, just do
> **M1 and H1 for all four symbols** — those two matter most (M1 for scalping, H1 for ICC), and we
> can fill in the rest later.

---

## Step 3 — Copy the script in

1. **File → Open Data Folder**
2. Open **`MQL5`** → **`Scripts`**
3. Copy **`HistoryExport.mq5`** from this project
   (`mql5/Scripts/GoldAiTrader/HistoryExport.mq5`) into that folder.

---

## Step 4 — Compile

1. Press **F4** to open MetaEditor.
2. In the **Navigator** on the left, expand **Scripts** and double-click **HistoryExport**.
3. Press **F7**.
4. Check the **Errors** tab shows **`0 errors`**.

> Warnings are fine. If you see **errors**, copy the whole Errors tab and send it to me — same as
> last time. That's the right thing to do.

---

## Step 5 — Run it

1. Back in MetaTrader 5, open any chart.
2. In the **Navigator** (**Ctrl+N**), expand **Scripts** and **double-click HistoryExport**.
3. The settings box appears. The defaults are already correct:

   | Setting | Value |
   |---|---|
   | `InpSymbolPatterns` | `XAUUSD,USOIL,BTCUSD,USTEC` |
   | `InpTimeframes` | `M1,M5,M15,H1,H4,D1` |
   | `InpMaxBarsM1` | `500000` |
   | `InpMaxBarsOther` | `200000` |
   | `InpOutDir` | `goldai_history` |
   | `InpForceDownload` | `true` |

4. Click **OK**.

**Now wait.** MetaTrader may look frozen — that's the script working through 24 series. Give it up to
10 minutes. Don't close MetaTrader.

---

## Step 6 — Check the output

Open the **Toolbox** (**Ctrl+T**) → **Experts** tab. You should see something like:

```
=====================================================================
GOLD AI TRADER — History Export (read-only, places no orders)
=====================================================================
Terminal 'Max bars in chart' = 2147483647
Broker server time = GMT+0.0  (all exported timestamps use server time)
[OK]   pattern "XAUUSD" -> XAUUSDm
   M1     :  423817 bars  2025.03.14 -> 2026.12.09  (500000 available)
   M5     :  198440 bars  2024.08.01 -> 2026.12.09  (200000 available)
   H1     :   61200 bars  2019.05.02 -> 2026.12.09  (61200 available)
   ...
---------------------------------------------------------------------
Exported 24 of 24 series, 1843220 bars total.
Output folder: MQL5\Files\goldai_history\
```

**Good signs:**
- `[OK]` for all four symbols
- Bar counts in the thousands or hundreds of thousands
- `Exported 24 of 24 series`

**If you see `NO HISTORY (terminal has 0 bars)`** for some timeframe — go back to **Step 2** and open
a chart for that specific symbol and timeframe, scroll back, then re-run the script. Only the missing
ones need redoing.

**Partial success is fine.** If you get M1 and H1 for all four symbols, that's enough to proceed.

---

## Step 7 — Send me the files

1. **File → Open Data Folder** → **`MQL5`** → **`Files`** → **`goldai_history`**
2. You'll see ~25 files: one `.csv` per symbol+timeframe, plus `manifest.json`.
3. **Zip the whole `goldai_history` folder** and send it.

⚠️ **These files may be large** — possibly 50–200 MB before zipping, since M1 history is hundreds of
thousands of rows. Zipping compresses them a lot (usually to under 20 MB).

**If it's still too big to send:** just send `manifest.json` plus the **H1** and **H4** files first.
Those are small, and I can start the ATR and session analysis on them while we sort out the M1
transfer separately.

---

## What happens next

I'll run:

```bash
make ingest-history HIST=goldai_history --atr
```

which validates every series (gaps, duplicates, impossible candles, DST alignment) and reports:

- **Measured ATR** per symbol and timeframe → turns every risk threshold from an estimate into
  arithmetic
- **Spread distribution** by session and weekday → sets `MaxSpread`, and tells us honestly whether
  scalping each symbol survives its costs
- **Correlation** between the four symbols → sets the portfolio risk cap

That completes the Phase 1 gate, and then we build the MQL5 execution engine.

---

## Troubleshooting

**MetaTrader froze / went white while running.**
Normal for a long export. Wait up to 10 minutes before worrying.

**"Exported 0 of 24 series."**
History hasn't been downloaded. Do Step 2 properly — open each chart and scroll back.

**Only some timeframes worked.**
Expected on a fresh account. Open charts for the missing ones and re-run; already-exported files are
simply overwritten.

**The folder is empty.**
Check the Experts tab for a `cannot write` error and send me the message.

**Files are too big to send.**
Send `manifest.json` + H1 + H4 first. Or re-run with `InpMaxBarsM1` set to `100000` for a smaller M1
file — still roughly 3 months of M1 data, which is enough to begin.
