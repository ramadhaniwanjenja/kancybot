# Broker Specification Report — Exness Demo

**Phase 1 deliverable.** Source: `SpecDump.mq5` run on the owner's account, 2026-12-09 23:08 server
time, terminal build **6380**. Sanitized copy committed as
`python/tests/fixtures/specdump_exness_real.json` (account login redacted).

**Every number below is measured, not estimated.** This supersedes the estimated figures used in
`07-RISK-POLICY.md` and `08-INSTRUMENTS.md` during planning.

---

## 1. Account

| | |
|---|---|
| Broker | Exness Technologies Ltd |
| Server | `Exness-MT5Trial10` |
| Account mode | **DEMO** ✅ |
| Margin mode | **RETAIL_HEDGING** ✅ (SRS §2 requirement, EX-17) |
| Leverage | **1:2000** |
| Currency | USD |
| Equity | $100.00 ✅ |
| Margin call / stop out | 60 % / 0 % |
| Trade allowed / EA allowed | true / true |
| **Server timezone** | **GMT+0** |

The server running at **GMT+0** is worth noting: most Exness servers are GMT+2/+3, so sessions here
map directly onto UTC with no offset. All daily-loss boundaries, session windows and news blackouts
derive from this (risk P-5).

---

## 2. ⚠️ Three corrections to earlier planning

Honest accounting, since these numbers contradict figures I previously gave you.

### 2.1 There is **no** broker minimum stop distance — `stops_level = 0` on all four symbols

I had used a web-sourced figure of 250 points (~$2.50) for gold and concluded a $10 account could not
trade it. **That floor does not exist on this account.** The reasoning I gave you for rejecting $10
was therefore wrong.

With the real figures, at $10 and 10 % risk ($1.00 budget), all four symbols *do* clear the
spread-derived floor:

| Symbol | Usable stop (2× spread) | Costs at min lot | % of $10 |
|---|---|---|---|
| XAUUSDm | $0.40 | $0.40 | 4.0 % |
| USOILm | $0.028 | $0.28 | 2.8 % |
| BTCUSDm | $12.80 | $0.13 | 1.3 % |
| USTECm | 1.80 pts | $0.09 | 0.9 % |

**$100 is still the better choice**, but for reasons I should have led with rather than the broker
floor:

1. **Realistic stops, not minimum stops.** A $0.40 gold stop is 2× the spread and nothing more — it
   would be noise-stopped immediately. A workable stop is ATR-based, and ATR needs the history export
   (§6).
2. **Five-position baskets.** SRS §2 allows 5 positions. Five gold entries cost **$1.00 in spread
   alone** — 10 % of a $10 account before the market moves.
3. **Carry cost.** Gold long costs $0.63/night per 0.01 lot — **63 % of a $10 risk budget per night**
   (§5).
4. **Drawdown headroom.** At $10, two losing trades at 10 % leave too little equity for the
   feasibility gate to keep passing.

So: right decision, wrong stated reason. The code now encodes the correct constraint
(`stops_level = 0` → spread becomes the binding floor), and `test_real_specs.py` pins it so the
mistake cannot silently return.

### 2.2 Gold and oil quote to **3 digits**, not 2

`XAUUSDm` and `USOILm` have `digits = 3`, `point = 0.001`. I had assumed 2 digits. **Any threshold
expressed in points rather than price would have been off by 10×.** This is why the risk policy now
expresses everything in price or ATR terms and converts to points only at the broker boundary.

### 2.3 A bug in my own exporter

`server_gmt_offset_sec` came back as **-1**. `TimeCurrent()` and `TimeGMT()` are read a moment apart,
so their raw difference carries a second of noise. Uncorrected, every converted timestamp would sit
one second early and misalign bars against session boundaries. Both scripts now round to the nearest
15 minutes, and the Python loader does the same so dumps already taken are handled correctly.

---

## 3. Contract specifications (measured)

| | XAUUSDm | USOILm | BTCUSDm | USTECm |
|---|---|---|---|---|
| Description | Gold vs US Dollar | Crude Oil | Bitcoin vs US Dollar | US Tech 100 Index |
| Path | Standard\Forex | Standard\Energies | Standard\Crypto | Standard\Indices |
| Asset class | metal | energy | crypto | index |
| **Digits** | **3** | **3** | 2 | 2 |
| Point | 0.001 | 0.001 | 0.01 | 0.01 |
| Contract size | 100 | **1,000** | 1 | 1 |
| **Min lot** | 0.01 | 0.01 | 0.01 | **0.05** |
| Lot step | 0.01 | 0.01 | 0.01 | 0.01 |
| Max lot | 200 | 100 | 200 | 500 |
| **Stops level** | **0** | **0** | **0** | **0** |
| Freeze level | 0 | 0 | 0 | 0 |
| Trade mode | FULL | FULL | FULL | FULL |
| Calc mode | FOREX | CFDLEVERAGE | FOREX | CFDLEVERAGE |
| Filling modes | FOK, IOC | FOK, IOC | FOK, IOC | FOK, IOC |
| Price at dump | 3819.347 | 81.591 | 50277.52 | 27004.25 |

### 3.1 The number everything depends on

**Account-currency P/L for a 1.0 move in price, at the minimum lot:**

| Symbol | Min lot | = units | **$ per 1.0 price move** | $ per point |
|---|---|---|---|---|
| XAUUSDm | 0.01 | 1 oz | **$1.00** | $0.001 |
| USOILm | 0.01 | 10 bbl | **$10.00** | $0.010 |
| BTCUSDm | 0.01 | 0.01 BTC | **$0.01** | $0.0001 |
| USTECm | 0.05 | 0.05 index | **$0.05** | $0.0005 |

A 1,000× spread between oil and bitcoin at the minimum lot. This is why no absolute price threshold
is used anywhere in the system (ADR-012).

### 3.2 Symbol-resolution traps the resolver avoided

The broker offers near-identical variants. Picking the wrong one is a silent, large risk error:

| Pattern | Candidates found | Chosen | Rejected because |
|---|---|---|---|
| `XAUUSD` | `XAUUSDm`, `XAUUSD247m` | `XAUUSDm` | `247` variant trades weekends with different conditions |
| `BTCUSD` | `BTCUSDm`, `BTCUSDTm` | `BTCUSDm` | `BTCUSDT` is Bitcoin vs **Tether**, a different instrument |
| `USTEC` | `USTECm`, `USTEC_x100m` | `USTECm` | **`_x100` carries 100× the exposure per lot** |
| `USOIL` | `USOILm` | `USOILm` | — |

The shortest-name rule picked correctly in all four cases. Each is pinned by a test.

---

## 4. Spreads (snapshot at 23:08 GMT — Asian session, worst case)

| Symbol | Spread (points) | Spread (price) | **Cost per min lot** | % of a $10 risk budget |
|---|---|---|---|---|
| XAUUSDm | 200 | $0.200 | **$0.200** | 2.0 % |
| USOILm | 14 | $0.014 | **$0.140** | 1.4 % |
| BTCUSDm | 640 | $6.400 | **$0.064** | 0.6 % |
| USTECm | 90 | 0.900 pts | **$0.045** | 0.5 % |

**The counter-intuitive result:** bitcoin's spread looks enormous in price terms ($6.40) but costs
the *least* per minimum lot ($0.064), because 0.01 lot is only 0.01 BTC. Reasoning about spread
without the contract size gets this exactly backwards.

**Five-position basket entry cost** (SRS §2's maximum): gold = **$1.00**, which is 1 % of a $100
account spent before the basket earns anything.

⚠️ **This is one snapshot, taken in the thinnest session.** A spread *distribution* by session and
weekday comes from the history export, where the terminal records spread per bar. London/NY spreads
should be materially tighter, and that matters: `MaxSpread` and the viability of scalping each symbol
both depend on it.

---

## 5. ⚠️ Overnight carry — a finding I had not quantified

All four symbols use `swap_mode = POINTS`.

| Symbol | Long $/night | Short $/night | Triple-swap day | Long cost as % of a $10 budget |
|---|---|---|---|---|
| **XAUUSDm** | **−$0.627** | $0.000 | **Wednesday** | **6.3 % per night** |
| USOILm | $0.000 | −$0.434 | Friday | — (shorts pay) |
| BTCUSDm | −$0.118 | $0.000 | Friday | 1.2 % per night |
| USTECm | −$0.296 | $0.000 | Friday | 3.0 % per night |

Figures are per **minimum lot** per night, and scale linearly with volume.

**Why this matters a great deal:**

- Holding gold long for **three nights costs $1.88 — 19 % of the entire $10 risk budget**, before the
  market moves at all.
- **ICC holds positions for days by design** (SCI reports 8–12 hour to multi-day holds). Carry is not
  a rounding error for that strategy; it is a material drag that must be in any evaluation of it.
- **Gold's triple-swap day is Wednesday**, the others Friday. A position held across the wrong
  midnight pays 3×.
- Direction matters: on **oil the carry falls on the SELL side**, opposite to the other three.

Now implemented as `SymbolSpec.swap_cost_per_night()` and charged in the cost model. Unhandled swap
modes return zero **and raise a warning**, rather than silently understating holding cost.

---

## 6. Margin (server-computed via `OrderCalcMargin`)

| Symbol | Min lot | Notional | **Margin** | % of $100 |
|---|---|---|---|---|
| XAUUSDm | 0.01 | $3,819 | $1.91 | 1.9 % |
| USOILm | 0.01 | $816 | $0.41 | 0.4 % |
| BTCUSDm | 0.01 | $503 | $0.25 | 0.3 % |
| USTECm | 0.05 | $1,350 | $0.68 | 0.7 % |

At 1:2000, margin is a **non-constraint** at this account size. One position in each costs $3.25
total; a full 5-position gold basket costs $9.55 — under 10 % of equity. My earlier concern about
margin at $10 was overstated for this leverage.

---

## 7. Trading sessions (server time = GMT+0)

| Symbol | Mon–Thu | Friday | Sunday | Saturday |
|---|---|---|---|---|
| XAUUSDm | 00:00–21:58, 23:00–24:00 | 00:00–21:58 | 23:01–24:00 | closed |
| USOILm | 00:00–21:59, 23:01–24:00 | 00:00–21:57 | 23:01–24:00 | closed |
| **BTCUSDm** | **00:00–24:00** | 00:00–24:00 | 00:00–24:00 | **00:00–24:00** |
| USTECm | 00:00–22:00, 23:00–24:00 | 00:00–21:55 | 23:00–24:00 | closed |

Notes that affect the session filter:

- **Bitcoin is genuinely 24/7**, including Saturday. It is the only symbol with no closure, so the
  session filter must be per-symbol, not global.
- All three others have a **daily break around 22:00–23:00 GMT** — the rollover window, where spreads
  widen sharply. Trading should be suppressed there.
- **Fridays close early** and at different times per symbol (21:55 to 21:58).
- Because the server is GMT+0, the London session is ~08:00–16:30 and New York ~13:30–20:00 in
  server time directly. SCI's preferred windows (`ICC spec` E-7) map without conversion.

---

## 8. Feasibility at $100 / 10 % risk — all four pass

Budget $10.00 per trade:

| Symbol | Usable stop | Costs | Implied risk | Verdict |
|---|---|---|---|---|
| XAUUSDm | $0.40 | $0.40 | 0.4 % | ✅ |
| USOILm | $0.028 | $0.28 | 0.3 % | ✅ |
| BTCUSDm | $12.80 | $0.13 | 0.1 % | ✅ |
| USTECm | 1.80 pts | $0.09 | 0.1 % | ✅ |

Reproduce: `make ingest-specs SPECS=goldai_specs.json EQUITY=100 RISK=10`

**Caveat, stated plainly:** these are the *minimum placeable* stops, not sensible ones. Feasibility
against realistic ATR-based stops is still outstanding and needs the history export.

### Example sizing at realistic stops

| Symbol | Stop | Lots for $10 risk | Risk |
|---|---|---|---|
| XAUUSDm | $1.00 | 0.10 | $10.00 |
| USOILm | $1.00 | 0.01 | $10.00 |
| BTCUSDm | $500 | 0.02 | $10.00 |
| USTECm | 200 pts | 1.00 | $10.00 |

All comfortably above the minimum lot, so the risk setting is genuinely expressible at $100.

---

## 9. Still outstanding for the Phase 1 gate

| Item | Needs |
|---|---|
| Spread **distribution** by session and weekday, per symbol | History export (spread per bar) |
| **M1/H1/H4 ATR** per symbol → ATR-relative thresholds | History export |
| Feasibility against realistic ATR stops | The above |
| Final values for `MaxSpread`, `BasketProfitTarget`, `MaxBasketLoss`, `DailyMaxLoss`, `EntryCooldown` | The above |
| Correlation between the four symbols → portfolio cap | History export |
| Database schema + migrations | In progress |

**Next action: run `HistoryExport.mq5`.** See `docs/operations/running-historyexport.md`.
