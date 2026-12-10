# Start scalping on demo — the short version

**You do not need Python. You do not need the backend. You do not need the
dashboard.** The scalper now runs inside the EA.

**3 steps. About 3 minutes.**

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

## Step 1 — run one command

```bash
cd ~/projects/KancyGold
./scripts/install-to-mt5.sh
```

That copies all 16 files into MetaTrader, **verifies every one byte-for-byte**,
compiles the EA, and tells you whether an emergency stop is active. You want to
see:

```
copied and verified:
  10 headers
  1 expert(s)
  5 script(s)

compiling with MetaEditor...
  Result: 0 errors, 1 warnings, ...

emergency stop: clear
```

One `warning 68 ... MQL5 Market` is expected and harmless — it is about
publishing to MetaQuotes' store, not about this code.

> **Why a script.** Copying eleven files across three folders by hand is how
> `Experts/GoldAiTrader/` ended up empty last time: the headers went across and
> the EA did not, so there was nothing to attach and no inputs to see — and
> nothing said so. The script verifies instead of assuming.

If it says **EMERGENCY STOP IS ACTIVE**, it prints the exact command to clear
it. Run that, then run the script again.

## Step 2 — AutoTrading ON, then refresh the Navigator

1. The **AutoTrading** button in the top toolbar must be **green**. If red, click it.
2. **Right-click in the Navigator panel → Refresh.** MetaTrader caches the list;
   without this the newly compiled EA may not appear.

## Step 3 — attach the EA to a chart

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

## Step 3b — tick the first two boxes

The Inputs tab now opens with this at the very top:

```
=== 1. SCALPING ENGINE (set this to trade) ===
  InpScalpingEnabled         false    <-- set to TRUE
  InpScalpIgnoreTimeFilters  false    <-- set to TRUE
  InpScalpSessionStartUtc    13
  InpScalpSessionEndUtc      17
  ...
```

**Two rows. First two. No scrolling.** Double-click a value to change it, then
click **OK**.

### What those two do

`InpScalpingEnabled` turns the engine on.

`InpScalpIgnoreTimeFilters` turns off **both** time windows at once:

| Window | Default | Why it blocks you |
|---|---|---|
| Session | 13:00–17:00 UTC | Only 4 hours a day |
| Rollover exclusion | 20:00–23:00 UTC | Blocks the evening entirely |

Setting the session hours to `0` was not enough on its own — the rollover
exclusion is separate, and an evening test run was silently inside it. One
switch now covers both.

> **Turn it back OFF for any run whose result you care about.** Trading outside
> 13:00–17:00 UTC is measurably worse — a 27–37 % worse cost ratio.

### Why set both session hours to 0

Normally the scalper only trades **13:00–17:00 UTC**, because that window is
measured to have a 27–37 % better cost ratio. But that is only 4 hours a day —
if you attach the EA at 09:00 you will sit there seeing nothing happen and
wonder if it is broken.

Setting both to **0 disables the time filter**, so you can watch it work right
away.

**Put them back to 13 and 17 once you have seen a trade.** Trading all day is
measurably worse.

## Step 4 — watch it

In MetaTrader, bottom panel → **Experts** tab. The line that matters is:

```
scalper_initialised  "symbols":3  "time_filters":"IGNORED (plumbing test)" ...
GOLD AI TRADER: scalping engine ON for 3 symbol(s). Watch for 'scalp_signal' lines.
```

**`"symbols":3` is the number to check.** If it says `"symbols":0` the engine
has nothing to scan and will never fire — that was a real bug, now fixed, and
the EA refuses to start rather than running uselessly.

### The EA now tells you when it is idle

Once a minute, if it is not going to open anything, it says why:

```
GOLD AI TRADER: not opening trades - inside the EA rollover window (21:00-23:00 server time)
```

You should never again have to wonder whether it is working. If it is blocked,
it says so, in plain words, with the numbers.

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
| **`./scripts/install-to-mt5.sh`** | Copies, verifies and compiles in one command. Hand-copying 11 files is how the EA went missing |
| **Inputs have numbered sections, scalping first** | It was input 40 of 62 in a flat list. Now it is input 1 |
| **`InpScalpIgnoreTimeFilters`** | One switch for both time windows. Zeroing the session hours left the rollover exclusion in force, which silently blocked an evening test |
| **The EA says why it is idle** | Once a minute, in plain words. Four gates could silently stop an entry and nothing said which |

---

## If you only remember one thing

```bash
cd ~/projects/KancyGold && ./scripts/install-to-mt5.sh
```

Then: AutoTrading green → Navigator refresh → drag **GoldAiTrader** onto
**XAUUSDm M1** → tick the **first two boxes** to `true`.

Check the Experts tab says `"symbols":3`. That is it.
