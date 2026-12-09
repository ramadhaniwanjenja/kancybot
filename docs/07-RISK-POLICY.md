# Risk Policy

Version 0.3 · 2026-12-10 · Owner decision: **10 % risk per trade, configurable; starting deposit $100**

All figures use XAUUSD ≈ **$3,780** (2026-12-09) and the Exness XAUUSD contract: **1.00 lot = 100 oz**,
so **0.01 lot = 1 oz** and **$1 of gold movement = $1.00 P/L**. Every broker value below must be
re-read live from MT5 in Phase 1 (`EX-13`) — these are working figures, not final ones.

> ⚠️ **SUPERSEDED BY MEASURED DATA.** The broker figures in this document were
> *estimates* used during planning. Real specifications were captured on
> 2026-12-09 and three of my estimates were wrong — most importantly
> **`stops_level` is 0 on all four symbols**, so no broker minimum stop distance
> exists on this account. See
> [`09-BROKER-SPEC-REPORT.md`](09-BROKER-SPEC-REPORT.md) for the measured
> numbers and §2 there for the corrections.

---

## 1. The policy

| Parameter | Value | Configurable |
|---|---|---|
| `RiskPercentPerTrade` | **10.0 %** of equity | ✅ Yes — per user / per account |
| Starting deposit | **$100** | ✅ Any amount accepted |
| Risk basis | **Equity**, not balance | — |
| Recalculated | Per signal, from live equity | — |

**Owner's intent, as stated:** *"risk 10% per trade of the equity… we can always adjust the risk
percent — that should depend on the account users"*, and subsequently *"if 10 usd is not possible then
we can do 100 usd"*.

So: risk % is a **per-user setting**, 10 % is the default, and the system accepts any deposit. That is
what gets built. The rest of this document is the engineering needed to make that work safely at small
account sizes, plus the facts you should know.

---

## 2. ✅ Resolved: why the deposit is $100, not $10

**A $10 account cannot place a trade at 10 % risk.** Not a design preference — an arithmetic
collision with the broker's own minimum. The owner raised the deposit to **$100** once shown the
figures below, which makes all four instruments feasible at a genuine 10 %. This section is retained
because it is the evidence for that decision, and because the same arithmetic governs any future
change to the risk % or deposit.

10 % of $10 is **$1.00 of risk**. At 0.01 lot (the broker minimum, and already 1 oz of gold), $1.00 of
risk means a **$1.00 stop distance = 100 points**. But Exness's XAUUSD **stops level is ~250 points
($2.50)** — the broker will not accept a stop closer than that. So the tightest stop you are *allowed*
to place already risks **$2.50 = 25 % of a $10 account**.

| Equity | 10 % budget | Max stop it affords @ 0.01 lot | Tradeable? |
|---|---|---|---|
| **$10** | $1.00 | $1.00 (100 pts) | ❌ **No** — broker minimum stop = **25 % risk** |
| **$25** | $2.50 | $2.50 (250 pts) | ⚠️ Exactly at the broker floor; no room for spread/slippage |
| **$50** | $5.00 | $5.00 (500 pts) | ✅ Workable — 2× headroom |
| **$100** | $10.00 | $10.00 | ✅ Comfortable for M1 |
| **$200** | $20.00 | $20.00 | ✅ Also covers 1H ICC stops |

**Minimum viable equity at 10 % risk: $25 arithmetically, $50 in practice.**

There is also a **margin** limit at $10. A full 5-position basket is 0.05 lot = **$18,900 notional**.
At 1:2000 that needs $9.45 margin — **94.5 % of a $10 account**. At 1:1000 it is $18.90, i.e.
impossible. So $10 supports roughly **one** 0.01-lot position, not a basket of five.

**And compounding risk:** 5 positions × 10 % each = **50 % of equity at risk** if the basket stops out
together. On XAUUSD, correlated positions in one direction *do* stop out together.

### How I am handling it

I am building exactly what you asked for — 10 % default, configurable, any deposit accepted — and
adding three guards so the arithmetic above can never silently hurt you:

1. **Pre-flight feasibility check at startup and on every signal.** If
   `equity × RiskPercentPerTrade` is less than the cost of the broker's minimum stop, the EA
   **refuses to trade** and reports exactly why, with the minimum deposit that would work at the
   configured risk %. It will not quietly widen the stop, and it will not quietly oversize the lot.
2. **A separate basket-level cap** (`MaxBasketRiskPercent`, proposed default **20 %**) so five
   positions at 10 % each cannot put 50 % of the account at risk. Per-trade risk and
   portfolio risk are different limits and need different numbers.
3. **An advisory banner, not a block**, when equity is below the practical minimum: *"At $10 and 10 %
   risk, the broker's minimum stop exceeds your risk budget. Minimum workable deposit at 10 % is
   ~$50, or lower the risk % / raise the deposit."* Your call, clearly informed.

**Outcome: the deposit is $100.** At $100 the risk budget is $10.00 per trade, which clears the
broker floor on every configured symbol:

| Symbol | Usable stop | Costs | Implied risk at 10 % budget |
|---|---|---|---|
| XAUUSD | $2.50 | $2.50 | 2.5 % |
| USOIL | $0.30 | $3.00 | 3.0 % |
| BTCUSD | $80.00 | $0.80 | 0.8 % |
| USTEC | 4.0 pts | $0.20 | 0.2 % |

Headroom is comfortable even against realistic volatility-based stops: a $5 gold stop is 5 % of a
$100 account, a $500 bitcoin stop is 5 %, a 100-point nasdaq stop is 5 %. Verify against your own
broker data with `make ingest-specs SPECS=... EQUITY=100 RISK=10`.

The three guards stay in place regardless of deposit size — they are what makes *any* configuration
safe, and they are what will catch it if equity later drops below the feasible threshold through
drawdown.

---

## 2b. Corrected: what actually constrains a small account

Measured data changed the diagnosis. There is **no broker minimum stop** on this account
(`stops_level = 0` on all four symbols), so the floor I cited against $10 did not exist. The real
constraints, in order of how much they bite:

| Constraint | Measured | Why it binds |
|---|---|---|
| **Overnight carry** | Gold long **−$0.63/night** per 0.01 lot | **6.3 % of a $10 risk budget per night**; 19 % over three nights. Decisive for any strategy that holds. |
| **Spread × basket size** | Gold 5-position basket = **$1.00** | 10 % of a $10 account spent on entry alone, before any move |
| **Realistic ATR stops** | not yet measured | A 2×-spread stop is placeable but gets noise-stopped; real stops are ATR-scaled and larger |
| **Drawdown headroom** | — | Two 10 % losses at $10 leave too little equity for the gate to keep passing |
| ~~Broker stop floor~~ | **0 — does not exist here** | My original stated reason. Wrong for this account. |

$100 remains the right call; the reasoning above is the correct justification for it.

---

## 2c. Overnight carry must be charged

Not in the original plan, and large enough to change conclusions. All four symbols use
`swap_mode = POINTS`:

| Symbol | Long $/night | Short $/night | Triple-swap day |
|---|---|---|---|
| **XAUUSDm** | **−$0.627** | $0.000 | **Wednesday** |
| USOILm | $0.000 | −$0.434 | Friday |
| BTCUSDm | −$0.118 | $0.000 | Friday |
| USTECm | −$0.296 | $0.000 | Friday |

Per minimum lot, per night; scales linearly with volume.

Implications now built in:

- `SymbolSpec.swap_cost_per_night()` computes it; the backtest cost model charges it.
- An unimplemented `swap_mode` returns zero **and warns**, rather than silently reporting no cost.
- **ICC's evaluation must include carry.** SCI holds positions 8–12 hours to several days; three
  nights of gold carry is 19 % of a $10 risk budget before the market moves.
- Oil's carry falls on the **short** side, opposite the other three — direction matters.
- Gold rolls triple on **Wednesday**, the others Friday.

---

## 3. Position sizing (how the lot is actually computed)

```
risk_usd        = equity × RiskPercentPerTrade / 100
stop_distance   = |entry − stop_loss|                       in USD of gold
stop_distance   = max(stop_distance, broker_stops_level)    never below the floor
                                                            (if widened → re-check risk)
value_per_lot   = stop_distance × contract_size             = stop × 100 for XAUUSD
raw_lots        = risk_usd / value_per_lot
lots            = floor_to_step(raw_lots, volume_step)      round DOWN, never up
```

Then every one of these must pass or the trade is refused:

| Check | Refuse if |
|---|---|
| Minimum lot | `lots < volume_min` → risk budget too small for this stop |
| Max volume | `lots + open_volume > MaxCombinedVolume` |
| Max positions | `open_positions >= MaxPositions` |
| Basket risk | `basket_risk + this_risk > MaxBasketRiskPercent` |
| Margin | free margin insufficient after this order |
| Stops level | stop inside the broker floor and cannot be honoured |
| Daily loss | realized **+ floating** loss would breach the daily limit |

**Rounding is always down.** A lot size rounded up silently exceeds the risk budget, which is the
exact failure this whole document exists to prevent.

**Never:** increase lot size to recover a loss, double after a loss, or grid into a drawdown
(SRS §3.6, §6B.2 Step 8).

---

## 4. Risk limits summary

| ID | Parameter | Proposed default | Basis |
|---|---|---|---|
| `RiskPercentPerTrade` | **10.0 %** | **Owner decision** |
| `MaxBasketRiskPercent` | 20 % | Proposed — stops 5×10 % becoming 50 % |
| RM-1 | `LotSize` | computed, not fixed | §3 above (SRS §3.7 allows fixed too) |
| RM-2 | `MaxPositions` | 5 | SRS §2 |
| RM-3 | `MaxCombinedVolume` | 0.05 lots | SRS §2 |
| RM-4 | `BasketProfitTarget` | **derive in Phase 1** | ATR-based, USD shown |
| RM-5 | `MaxBasketLoss` | **derive in Phase 1** | ≤ `MaxBasketRiskPercent` |
| RM-6 | `DailyMaxLoss` | **derive in Phase 1**, proposed 20 % | realized **+ floating** |
| RM-7 | `MaxSpread` | **measure in Phase 1** | spread distribution by session |
| RM-8 | `MaxConsecutiveLosingBaskets` | 3 | proposed |
| RM-9 | `MaxDailyTrades` | **derive in Phase 1** | from signal frequency |
| RM-10 | `TradingSessions` | London + New York | SCI's own session preference, `ICC spec` E-7 |
| RM-11 | `EntryCooldown` | **derive in Phase 1** | from M1 signal clustering |
| RM-12 | `PostNewsWait` | 15 min, then spread/vol re-check | proposed |
| RM-14 | `LimitBreachPolicy` | close-all + halt until manual reset | proposed |

Everything marked **derive in Phase 1** will come back to you as arithmetic from measured broker data
(real spread distribution, real M1/H1 ATR, real stops level, real margin), not as a guess. Per dev
rule §11, none of these ships as a silent constant — each is an EA input with its provisional status
marked in the config.

---

## 5. Why risk % is per-user

Your instruction — *"we can always adjust the risk percent, that should depend on the account users"* —
is treated as a first-class requirement, not an afterthought:

- `RiskPercentPerTrade` is stored **per account** in `config_history`, not as a global constant.
- Every change is **audited**: who, when, old value, new value (SRS §6, LN-3 "no silent change").
- The UI shows the **live consequence** of the setting before it is saved: *"10 % of $100 = $10 risk →
  at a $5 stop that is 0.02 lots."* So the number is never abstract.
- Changing it **never** affects positions already open — only new entries.
- A configurable **hard ceiling** (`RiskPercentHardCap`) sits above it so a fat-fingered 100 % cannot
  be entered. Proposed default: 25 %.

---

## 6. What this does not change

The non-negotiables stand regardless of the risk setting:

- **MQL5 owns risk enforcement** and keeps working with Python dead, the network cut, or the terminal
  freshly restarted.
- **Server-side stop-loss on every position**, so the broker protects you even with the terminal off.
- **No live trading** without your explicit written authorisation. Demo only, guarded in code.
- **Capital protection outranks opportunity** (SRS §6.5). A refused trade is a working system, not a
  broken one.
