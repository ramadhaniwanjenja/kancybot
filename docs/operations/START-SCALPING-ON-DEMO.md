# Start scalping on demo — the short version

**You do not need Python. You do not need the backend. You do not need the
dashboard.** The scalper now runs inside the EA.

**7 steps. About 10 minutes.**

---

## ⚠ Read this once, then decide

I measured this strategy over 12 configurations
([`15-SCALPER-V2-REPORT.md`](../15-SCALPER-V2-REPORT.md)). **All twelve lost
money.** Running it on demo is worth doing — it proves the plumbing works: a
trade opens, carries a stop, gets managed, closes with a recorded reason. That
is real progress.

It is **not** expected to make money. If it does over a few days, that is luck,
not evidence. The EA refuses to start on a live account.

---

## Step 0 — make sure no emergency stop is active ⚠

**Do this first.** If the stop is on, the EA refuses every single trade and the
only clue is one line of JSON among hundreds. This cost an hour the first time.

```bash
cd ~/projects/KancyGold
.venv/bin/goldai-emergency-stop "/home/kancy/.mt5/drive_c/Program Files/MetaTrader 5/MQL5/Files"
```

That command **only reports** — it changes nothing. You want:

```
No emergency stop engaged — trading is permitted by this gate.
```

If instead it says **ENGAGED**, clear it:

```bash
.venv/bin/goldai-emergency-stop "/home/kancy/.mt5/drive_c/Program Files/MetaTrader 5/MQL5/Files" \
  --clear --confirm 'RESUME TRADING'
```

> The EA now also shouts about this at startup, in the Experts tab:
> `## EMERGENCY STOP IS ACTIVE - NOTHING WILL TRADE ##`, with the file path and
> how to undo it. You should not have to go looking again.

## Step 1 — copy the files into MetaTrader

1. MetaTrader 5 → **File → Open Data Folder**
2. Copy from this project into the matching folders:

| From | To |
|---|---|
| `mql5/Include/GoldAiTrader/*.mqh` (all of them) | `MQL5\Include\GoldAiTrader\` |
| `mql5/Experts/GoldAiTrader/GoldAiTrader.mq5` | `MQL5\Experts\GoldAiTrader\` |

There is a **new** file this time: `ScalperV2.mqh`. Make sure it goes across.

## Step 2 — compile

1. Press **F4** (MetaEditor)
2. Open `Experts\GoldAiTrader\GoldAiTrader.mq5`
3. Press **F7**
4. You want **0 errors**

If you get errors, paste the exact text from the bottom panel and I will fix
them. Do not try to work around them.

## Step 3 — check AutoTrading is ON

The **AutoTrading** button in the top toolbar must be **green**. If it is red,
click it. Nothing trades while it is red, and that catches everyone.

## Step 4 — attach the EA to a chart

> ⚠ **`GoldAiTrader` is the EA. `MockSignal` is not.**
>
> `MockSignal` is a Phase 2 *script* that fires one fake signal to test the
> risk gate. It does not run the scalper and it finishes immediately. If your
> log shows `MockSignal (XAUUSDm,M1)` lines, you ran the wrong thing — you want
> `GoldAiTrader (XAUUSDm,M1)`.
>
> Scripts live under **Navigator → Scripts**; the EA is under
> **Navigator → Expert Advisors**.

1. Open an **XAUUSDm** chart, **M1** timeframe — **not M15**. The scalper reads
   M1 bars, so on another timeframe you will see the EA start and then nothing
2. Drag **GoldAiTrader** from the Navigator onto the chart
3. In the dialog, the **Common** tab: tick **Allow Algo Trading**
4. Go to the **Inputs** tab

## Step 5 — set these three inputs

Leave everything else alone.

| Input | Set to | Why |
|---|---|---|
| `InpScalpingEnabled` | **true** | Turns the scalper on. Default is off |
| `InpScalpSessionStartUtc` | **0** | See the note below |
| `InpScalpSessionEndUtc` | **0** | See the note below |

Click **OK**.

### Why set both session hours to 0

Normally the scalper only trades **13:00–17:00 UTC**, because that window is
measured to have a 27–37 % better cost ratio. But that is only 4 hours a day —
if you attach the EA at 09:00 you will sit there seeing nothing happen and
wonder if it is broken.

Setting both to **0 disables the time filter**, so you can watch it work right
away.

**Put them back to 13 and 17 once you have seen a trade.** Trading all day is
measurably worse.

## Step 6 — watch it

In MetaTrader, bottom panel → **Experts** tab. You should see:

```
GOLD AI TRADER: starting
scalper_initialised  symbols:4  session_utc:"00:00-00:00" ...
scalping_enabled     local scalping engine ON ...
```

Then, when a signal fires:

```
scalp_signal   signal_id:"scalp-XAUUSDm-..."  side:"BUY"  entry:... stop:... target:...
```

And in the **Trade** tab, a position with a **Stop Loss already filled in**.
That is the thing worth checking — the stop is server-side from the first
moment, never added later.

---

## How long until something happens?

Honestly: **it might be a while.** The scalper is fussy on purpose — EMA
alignment, an RSI band, a candle-body minimum, a volatility band, a breakout,
*and* the target has to clear 4× the spread. Most minutes fail at least one.

If after an hour you have seen nothing, send me the **`goldai_journal.jsonl`**
file from `MQL5\Files\` and I will tell you exactly which rule is rejecting
everything. Every rejection is recorded with a reason — you do not have to
guess.

---

## Turning it off

Any of these, strongest first:

1. **Click AutoTrading** (red) — stops everything instantly
2. **Remove the EA** from the chart
3. **Set `InpScalpingEnabled` back to false**
4. **Emergency stop** — the dashboard button, or:
   ```bash
   cd ~/projects/KancyGold
   .venv/bin/goldai-emergency-stop "/home/kancy/.mt5/drive_c/Program Files/MetaTrader 5/MQL5/Files" --engage
   ```
   Note **`--engage`**. Without it the command only reports, which is
   deliberate — the first version engaged by default and halted the system
   when it was only being tried out.

Open positions keep their stop-loss in all four cases. The stop is on the
broker's server, not in the EA.

---

## What changed in this version

| Change | Why |
|---|---|
| **The emergency-stop popup is gone** (`InpAlertOnEmergencyStop`, default **false**) | `Alert()` is a modal window that freezes the whole terminal — that is why your Toolbox got stuck on Mailbox. The stop is still recorded in the Journal, the JSONL log and the sentinel file |
| **Module switches are one click** | No more typing a reason. The change is still recorded with who, what and when — that is what the requirement actually asked for |
| **The scalper runs in the EA** | No Python, no network, no backend between a bar closing and an order |

---

## If you only remember one thing

**No emergency stop + AutoTrading green + `GoldAiTrader` on an M1 chart +
`InpScalpingEnabled = true` + both session hours `0`.**

That is it.
