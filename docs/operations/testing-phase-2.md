# How to test Phase 2 — the execution engine and risk gate

**Step-by-step, for beginners.** You've done `SpecDump` and `HistoryExport`, so this follows the
same pattern.

**What Phase 2 is:** the part that places orders and enforces every risk limit. **There is no
strategy yet** — that's Phase 3. So we test execution and risk using a mock signal you trigger by
hand, which is exactly the point: the risk gate gets proven *before* a strategy exists, so it can't
be bent to fit one.

**Three things to run, in this order:**

| | What | Risk |
|---|---|---|
| 1 | `RiskGateSelfTest` | **None** — read-only, places nothing |
| 2 | `MockSignal` (dry run) | **None** — evaluates and prints, places nothing |
| 3 | `MockSignal` (execute) | Opens **one real demo order** |

Then optionally attach the EA itself.

---

## Step 1 — Copy the files in

1. **File → Open Data Folder** in MetaTrader 5.
2. Open the **`MQL5`** folder.
3. Copy from this project, keeping the folder structure:

   | From the project | Into |
   |---|---|
   | `mql5/Include/GoldAiTrader/` *(whole folder, 8 files)* | `MQL5/Include/GoldAiTrader/` |
   | `mql5/Scripts/GoldAiTrader/RiskGateSelfTest.mq5` | `MQL5/Scripts/GoldAiTrader/` |
   | `mql5/Scripts/GoldAiTrader/MockSignal.mq5` | `MQL5/Scripts/GoldAiTrader/` |
   | `mql5/Experts/GoldAiTrader/GoldAiTrader.mq5` | `MQL5/Experts/GoldAiTrader/` |

   You'll need to **create** the `Include/GoldAiTrader` and `Experts/GoldAiTrader` folders.

> The `Include` folder matters: the scripts do `#include <GoldAiTrader/Config.mqh>`, and MetaEditor
> looks for that under `MQL5/Include/`. If the folder name or location is wrong you'll get
> "cannot open source file" errors.

---

## Step 2 — Run the self-test (safest first)

This checks the MQL5 risk code produces the **same numbers** as the Python model, which has 292
tests behind it. It also verifies the HMAC-SHA256 implementation against a published test vector —
that one matters, because a subtly wrong HMAC would either accept forged signals or reject every
valid one, and neither failure is visible without a known-answer test.

1. Press **F4** for MetaEditor.
2. In the **Navigator**, open **Scripts → GoldAiTrader → RiskGateSelfTest**.
3. Press **F7** to compile. You want **`0 errors`**.
4. Back in MetaTrader, open any chart.
5. In the **Navigator** (**Ctrl+N**), double-click **RiskGateSelfTest**.
6. Leave `InpTestLiveSymbols = true`, click **OK**.
7. Open the **Toolbox** (**Ctrl+T**) → **Experts** tab.

**What you want to see at the bottom:**

```
=====================================================================
RESULT: 71 passed, 0 failed
The MQL5 risk core agrees with the Python model on every checked value.
=====================================================================
```

**If anything says `FAIL`** — send me the whole log. A failure means the MQL5 and Python
implementations disagree, and the right response is to fix it, not to trade.

Two notes you may see and need not worry about:
- `SKIP not connected` — just means the market data wasn't available; the arithmetic tests still ran.
- `NOTE <symbol> stops_level is now N (was 0 when measured)` — the broker changed something and I
  need to update the docs. Tell me if you see it.

---

## Step 3 — Run MockSignal as a dry run

This builds a realistic signal, runs it through the full risk gate, and **prints what would happen
without placing anything.**

1. Compile `MockSignal` (**F7**).
2. Double-click it in the Navigator.
3. Settings:

   | Setting | Value |
   |---|---|
   | `InpSymbolPattern` | `XAUUSD` |
   | `InpBuy` | `true` |
   | `InpStopDistance` | `0` *(uses the measured 1.5 × p75 range)* |
   | `InpStrategy` | `momentum_m1` |
   | **`InpExecute`** | **`false`** ← leave this false |
   | `InpShowBasket` | `true` |

4. Click **OK**, then read the **Experts** tab.

**What a healthy dry run looks like:**

```
Symbol        : XAUUSDm  (pattern 'XAUUSD')
Account       : equity 100.00, free margin 100.00, DEMO / HEDGING
Spread now    : 0.200 (limit 0.260)
Usable floor  : 0.400 (max of broker floor 0.000 and 2.0 x spread)
Stop distance : 3.936 (measured 1.5 x p75 true range, M1)
Request       : BUY XAUUSDm  entry 3819.547  stop 3815.611  strategy 'momentum_m1'
Basket        : none open
VERDICT       : approved
SIZE          : 0.02 lots
STOP          : 3815.611
RISK          : 7.87 (7.87% of equity)
CARRY         : -1.2548 per night if held
DRY RUN - approved, but nothing was placed.
```

### First: turn AutoTrading ON

Look at the **AutoTrading** button in the MetaTrader toolbar. It must be **green/enabled**.

If it's off, every verdict will be **`trading_disabled`** — which is correct behaviour (an order from
a script still needs AutoTrading), but it masks every other check, so no other test tells you
anything until this is on.

### Now prove the gate actually refuses things

> ⚠️ **CHANGE ONE SETTING AT A TIME AND PUT IT BACK.** The gate stops at the **first** reason, by
> design, so a leftover setting hides what you're trying to test. If `InpStrategy` is still
> `icc_h4h1` from a previous run, *everything* comes back `strategy_not_executable` no matter what
> else you change.
>
> **Baseline to return to between each test:**
> `InpSymbolPattern=XAUUSD`, `InpStrategy=momentum_m1`, `InpStopDistance=0`, `InpExecute=false`,
> and **no** `goldai_emergency_stop.txt` file.

| Change (from baseline) | Expected verdict | Why |
|---|---|---|
| `InpStrategy` = `icc_h4h1` | `strategy_not_executable` | ICC is analysis-only (ADR-007) |
| `InpStrategy` = `anything_else` | `strategy_not_executable` | It's an allow-list, not a deny-list |
| `InpSymbolPattern` = `USOIL` | `symbol_disabled_by_config` | Oil isn't scalpable — spread is 29% of a median M1 bar |
| `InpStopDistance` = `0.1` | `not_feasible` | Inside 2× the spread; refused, **not** silently widened |
| `InpStopDistance` = `50` | `sizing_refused` | A $50 stop needs less than the minimum lot at 10% risk |

If any of those is **approved**, that's a bug — tell me which one.

**Why the order of refusals matters.** The gate reports the *most important* reason, not the first
one it happens to notice. So the priority is:

```
emergency stop  >  AutoTrading / account  >  symbol allowed  >  strategy allowed
                >  news  >  session  >  loss limits  >  basket  >  spread
                >  cooldown  >  sizing  >  exposure  >  margin
```

That's why `USOIL` + AutoTrading-off reports `trading_disabled` rather than
`symbol_disabled_by_config` — the terminal blocking all trading is the more fundamental fact. During
a real incident you want the gate naming the actual cause, not an incidental one.

### Test the emergency stop

1. **File → Open Data Folder → MQL5 → Files**
2. Create an empty text file called **`goldai_emergency_stop.txt`**
3. Re-run `MockSignal` → verdict should be **`emergency_stop`**
4. **Delete the file** when you're done

That's the local kill-switch path — it works with no network, no backend and no Python, which is the
whole reason it exists.

---

## Step 4 — Place one real demo order

Only after Steps 2 and 3 look right.

1. Make sure **`goldai_emergency_stop.txt` is deleted**.
2. Check the **AutoTrading button** is **green/enabled**.
3. Run `MockSignal` with **all of these** — not just `InpExecute`:

   | Setting | Value |
   |---|---|
   | `InpSymbolPattern` | `XAUUSD` |
   | **`InpStrategy`** | **`momentum_m1`** ← reset this if you were testing refusals |
   | **`InpStopDistance`** | **`0`** ← reset this too |
   | `InpBuy` | `true` |
   | **`InpExecute`** | **`true`** |

4. Click **OK**.

> The commonest mistake here is leaving `InpStrategy` on `icc_h4h1` from the refusal tests. You'll
> get `strategy_not_executable` and no order — which is the gate working correctly, just not the
> test you meant to run.

**Expected:**

```
EXECUTING...
FILLED        : 0.02 lots at 3819.550  (deal 12345678, position 12345678, 1 attempt(s))
```

**Then check in MetaTrader's Trade tab** that the position:
- exists on `XAUUSDm` with **0.02 lots**
- has a **stop-loss** set (around 3815.6) — **this is the important one**
- has the mock signal id in its **comment**

That stop-loss being present and server-side is what protects the account if the terminal closes or
the VPS dies. If there's no stop-loss on the position, stop and tell me.

**Close the position manually** when you've confirmed it.

---

## Step 5 — Optionally attach the EA

The EA will manage positions and enforce risk, but **will not open anything** — it has no strategy
and no signal endpoint configured yet. Attaching it is mostly a check that it initialises cleanly.

1. Compile `GoldAiTrader.mq5` (**F7**).
2. Drag **GoldAiTrader** from the Navigator onto an `XAUUSDm` chart.
3. On the **Common** tab, tick **Allow Algo Trading**.
4. Click **OK**.

**What you should see in the Experts tab:**

```
{"event":"ea_starting",...}
{"event":"account","is_demo":true,"is_hedging":true,...}
{"event":"symbol_ready","symbol":"XAUUSDm",...}
{"event":"symbol_ready","symbol":"BTCUSDm",...}
{"event":"symbol_ready","symbol":"USTECm",...}
{"event":"reconcile_complete","adopted":0,...}
{"event":"phase_2_limitations","detail":"Phase 2 provides execution and risk only..."}
{"event":"ea_ready","symbols":3,...}
```

Note `"symbols":3` — gold, bitcoin and nasdaq. Oil is deliberately excluded from scalping.

It also logs a warning that **the news blackout is not active** (that's Phase 6). I'd rather it say
so plainly than let the absence look like "no event due".

Everything is written to **`MQL5/Files/goldai_journal.jsonl`** — one JSON object per line, including
every refusal. Send me that file if anything looks wrong; it's the audit trail.

**Remove the EA** from the chart when you're done testing.

---

## Troubleshooting

**"cannot open source file GoldAiTrader/Config.mqh"**
The `Include/GoldAiTrader/` folder is missing or in the wrong place. It must be
`MQL5/Include/GoldAiTrader/` with all 8 `.mqh` files in it.

**Compile errors**
Send me the full Errors tab. My code, my job to fix.

**`VERDICT: account_not_hedging`**
Your account isn't in Hedging mode. Tell me — the SRS requires it for basket management.

**`VERDICT: spread_too_wide`**
Normal outside active hours. Try again during London or New York (07:00–21:00 server time; your
server is GMT+0).

**`VERDICT: trading_disabled`**
The AutoTrading button is off, or the terminal blocks EA trading. Check the toolbar button is green.

**`FILLED` but no stop-loss on the position**
Stop immediately and tell me. Every position must carry a server-side stop.

**Nothing in the Experts tab**
Check the **Journal** tab next to it, and confirm the script actually ran.
