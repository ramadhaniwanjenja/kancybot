# How to run the SpecDump script in MetaTrader 5

**A step-by-step guide for beginners.** No prior MQL5 experience needed.

**What this does:** reads your broker's real contract specifications for gold, oil, bitcoin and
nasdaq, and saves them to a file you send me.

**Is it safe?** Yes. The script is **read-only**. It cannot open, close or modify a trade — there is
no order-sending code in it at all. It only *reads* numbers and writes them to a text file. You are
also on a demo account, so no real money is involved either way.

**How long will it take?** About 5 minutes.

---

## Before you start

You need:

- ✅ MetaTrader 5 installed and **logged in** to your Exness demo account
- ✅ The file `SpecDump.mq5` from this project, at `mql5/Scripts/GoldAiTrader/SpecDump.mq5`

That's it.

---

## Step 1 — Check you are connected

Look at the **bottom-right corner** of the MetaTrader 5 window.

- You should see something like `3281/1 kb` with a small green or blue bar.
- If it says **"No connection"** or **"Invalid account"**, log in first:
  **File → Login to Trade Account**, enter your demo login, password and server, then click `OK`.

> The script needs a live connection because it asks the broker's server for the specifications. It
> cannot work offline.

---

## Step 2 — Find your MT5 data folder

This is where MetaTrader keeps its scripts. It is **not** the same place as the program itself.

1. In MetaTrader 5, click the **File** menu (top-left).
2. Click **Open Data Folder**.
3. A file-explorer window opens. Double-click the folder called **`MQL5`**.
4. Inside, double-click the folder called **`Scripts`**.

Keep this window open — you need it in the next step.

> **On Linux (MT5 under Wine):** the same menu works. The folder lives under your Wine prefix, along
> the lines of `~/.mt5/drive_c/Program Files/MetaTrader 5/MQL5/Scripts`. Using **File → Open Data
> Folder** is more reliable than hunting for it by hand.

---

## Step 3 — Copy the script in

1. Copy the file `SpecDump.mq5` from this project
   (`mql5/Scripts/GoldAiTrader/SpecDump.mq5`).
2. Paste it into the **`Scripts`** folder you just opened.

You can paste it directly into `Scripts`, or make a `GoldAiTrader` subfolder inside `Scripts` and put
it there. Either works.

---

## Step 4 — Compile it

"Compiling" turns the readable `.mq5` text file into something MetaTrader can run.

1. Go back to MetaTrader 5 and press **F4**.
   *(This opens MetaEditor, a separate window. You can also use **Tools → MetaQuotes Language Editor**.)*
2. In MetaEditor, look at the **Navigator** panel on the left.
3. Expand **Scripts** and double-click **SpecDump** to open it.
4. Press **F7** to compile.
   *(Or click the **Compile** button in the toolbar.)*
5. Look at the **Errors** tab at the bottom.

**What you want to see:**

```
0 errors, 0 warnings
```

A few warnings are harmless. **0 errors** is the thing that matters.

> **If you see errors:** copy the whole Errors tab text and send it to me. Don't try to fix it
> yourself — it's my code, and the error text tells me exactly what to change.

---

## Step 5 — Make sure all four symbols are visible

The script searches your broker's full symbol list, but it helps to confirm the symbols exist on your
account first.

1. Back in MetaTrader 5, find the **Market Watch** panel (top-left). If you can't see it, press
   **Ctrl+M**.
2. **Right-click** anywhere inside Market Watch and choose **Symbols** (or press **Ctrl+U**).
3. In the search box, type each of these and check something appears:
   - `XAUUSD` — gold
   - `USOIL` — oil
   - `BTCUSD` — bitcoin
   - `USTEC` — nasdaq
4. For each one you find, click it and press **Show** so it appears in Market Watch.
5. Click **OK**.

> **Don't worry if the names are slightly different.** Exness often adds a letter or suffix, such as
> `XAUUSDm`, `BTCUSD.r` or `USTECz`. **The script finds those automatically** — it searches by
> pattern, not exact name, and reports every match it found. Just note down what you actually see so
> we can compare.
>
> **If a symbol genuinely isn't there at all**, that's useful information too. Tell me which one and
> we'll adjust — some Exness account types don't carry every instrument.

---

## Step 6 — Run the script

1. In MetaTrader 5, open **any** chart. It doesn't matter which symbol — the script reads all four
   regardless. (If no chart is open: **File → New Chart → XAUUSD**.)
2. Find the **Navigator** panel on the left. If hidden, press **Ctrl+N**.
3. Expand **Scripts**. You should see **SpecDump** in the list.
4. **Double-click** `SpecDump`. *(Or drag it onto the chart — same result.)*
5. **A settings box appears.** This is expected. Set:

   | Setting | Value to enter |
   |---|---|
   | `InpSymbolPatterns` | `XAUUSD,USOIL,BTCUSD,USTEC` *(already the default)* |
   | `InpEquity` | **`100`** |
   | `InpRiskPercent` | **`10`** |
   | `InpSpreadSamples` | `0` *(leave as-is for now)* |
   | `InpOutFile` | `goldai_specs.json` *(leave as-is)* |

   Type the numbers exactly — `100` not `$100`, and `10` not `10%`.

6. Click **OK**.

The script runs instantly — under a second. There's no progress bar; it's simply done.

---

## Step 7 — Check the output

1. Find the **Toolbox** panel at the bottom of MetaTrader 5. If hidden, press **Ctrl+T**.
2. Click the **Experts** tab.
3. Scroll to the bottom. You should see something like:

```
=====================================================================
GOLD AI TRADER — Broker Specification Dump (read-only, places no orders)
=====================================================================
Account   : 12345678 @ Exness-MT5Trial (Exness Technologies Ltd)
Mode      : DEMO / RETAIL_HEDGING / leverage 1:2000
Equity    : 100.00 USD
Testing feasibility at equity $100.00 and risk 10.0%
---------------------------------------------------------------------
[OK]   pattern "XAUUSD" -> XAUUSDm   (candidates: XAUUSDm)
  XAUUSDm        min_lot=0.01     1.0 price move = 1.0000 | stops_level=250 (2.50 price)
     >> feasible: budget $10.00 buys a stop of 10.0000 in price terms
...
Resolved 4 of 4 symbol patterns.
Written to: MQL5\Files\goldai_specs.json
```

**Good signs:**
- `Mode : DEMO / RETAIL_HEDGING` — demo and hedging, exactly what we need
- `[OK]` next to all four patterns
- `Resolved 4 of 4 symbol patterns`

**Warnings you might see, and what they mean:**

| Message | What it means |
|---|---|
| `WARNING: account is NOT in Hedging mode` | Your demo is in Netting mode. Tell me — basket management needs Hedging, and you may need a new demo account. |
| `WARNING: this is NOT a demo account` | **Stop.** Don't go further and tell me immediately. |
| `[MISS] pattern "X" -> no matching broker symbol` | That instrument isn't on your account. Tell me which one. |
| `ERROR: terminal is not connected` | Go back to Step 1. |

---

## Step 8 — Send me the file

1. **File → Open Data Folder** again.
2. Open the **`MQL5`** folder, then the **`Files`** folder.
3. You'll see **`goldai_specs.json`**.
4. Send me that file.

It's a plain text file, a few kilobytes. It contains **no password and no personal data** — just
contract specifications, your account number, server name and leverage. You can open it in a text
editor and look if you want.

---

## That's it

Once I have that file I'll run:

```bash
make ingest-specs SPECS=goldai_specs.json EQUITY=100 RISK=10
```

and every estimated number in this project gets replaced with your broker's real figures — contract
sizes, minimum stop distances, spreads, margin requirements and trading sessions for all four
instruments. That's what Phase 1 is waiting on.

---

## If something goes wrong

**I can't find the Scripts folder.**
Use **File → Open Data Folder** from inside MetaTrader 5 rather than searching your disk. MetaTrader
keeps data in a hidden location that varies by install.

**Compile shows errors.**
Send me the full text of the Errors tab. It's my code to fix, not yours.

**"SpecDump" doesn't appear in the Navigator.**
Right-click inside the Navigator panel and choose **Refresh**. If still missing, the file is probably
in the wrong folder — it must be under `MQL5/Scripts/` (a subfolder of that is fine).

**The settings box didn't appear.**
That's fine — it means it used the defaults. But those default to equity `10`, so re-run it and set
equity to `100` when the box appears. If it never appears, tell me.

**Nothing in the Experts tab.**
Check the **Journal** tab next to it for errors, and confirm the script actually ran (the Experts tab
should show at least a start line). Send me whatever you see.

**Still stuck.**
Send me a screenshot of the MetaTrader window with the Toolbox open on the Experts tab. That usually
tells me what happened straight away.
