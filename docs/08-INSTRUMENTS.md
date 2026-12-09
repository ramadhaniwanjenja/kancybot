# Instruments

Version 0.2 · 2026-12-09 · Owner decisions: trade **gold, oil, bitcoin and nasdaq**; deposit **$100**

> ⚠️ **SUPERSEDED BY MEASURED DATA.** The broker figures in this document were
> *estimates* used during planning. Real specifications were captured on
> 2026-12-09 and three of my estimates were wrong — most importantly
> **`stops_level` is 0 on all four symbols**, so no broker minimum stop distance
> exists on this account. See
> [`09-BROKER-SPEC-REPORT.md`](09-BROKER-SPEC-REPORT.md) for the measured
> numbers and §2 there for the corrections.

---

## 1. Scope change from the SRS

The SRS is single-instrument throughout: §2 sets "Trading instrument: XAUUSD", and §3–§5 are written
around gold. The owner has extended this to **four instruments across four asset classes**.

| # | Asset | Likely Exness symbol | Asset class | Notes |
|---|---|---|---|---|
| 1 | Gold | `XAUUSD` | metal | The SRS's original instrument |
| 2 | Oil (WTI) | `USOIL` | energy | Contract is **1,000 barrels** — 10x gold's unit exposure |
| 3 | Bitcoin | `BTCUSD` | crypto | **24/7**; no session structure |
| 4 | Nasdaq 100 | `USTEC` | index | Minimum lot is **0.05**, not 0.01 |

Symbol names above are *patterns*, not literals. Exness suffixes symbols per account type
(`XAUUSDm`, `BTCUSD.r`), so the system resolves each pattern against the broker's actual symbol list
at startup — `SpecDump.mq5` does this and reports every candidate it found (risk P-8).

**`USTEC` vs `USTEC_x100`:** Exness publishes two Nasdaq contracts. `USTEC` has contract size 1 with
a 0.05 minimum lot; `USTEC_x100` has contract size **100** with a 0.01 minimum lot — a hundred times
the exposure per lot. Confusing them is a 100x risk error. The resolver prefers the shorter name
(`USTEC`), and `SpecDump` lists both so the choice is visible rather than accidental.

---

## 2. Why four instruments is more than four times the work

Not a complaint — a planning fact, so the roadmap stays honest.

| Area | What changes |
|---|---|
| **Contract maths** | Four different contract sizes, tick values, minimum lots and stop floors. $1 of price movement is worth $1.00 on gold, $10.00 on oil and $0.01 on bitcoin at minimum lot. One hardcoded assumption breaks everything. |
| **Trading hours** | Gold 24/5; oil 24/5 with a daily break; **bitcoin 24/7**; nasdaq cash-session driven and gaps over the close. Session logic cannot be one global setting. |
| **Volatility scale** | ATR in price terms spans four orders of magnitude (oil cents, bitcoin hundreds of dollars). Every threshold must be ATR-relative, never absolute. |
| **News drivers** | SRS §5.1 monitors CPI/PPI/NFP/FOMC — **USD macro events**. Those move gold, nasdaq and (loosely) bitcoin. **Oil's main drivers are EIA inventories and OPEC decisions, which are not in the SRS at all.** See §5. |
| **Correlation** | Gold, nasdaq and bitcoin are all risk/dollar-sensitive and can move together. Four positions at 10 % risk each is not 10 % risk — it can be 40 %. Needs a portfolio cap (§4). |
| **Strategy tuning** | Momentum parameters tuned on gold M1 will not transfer to bitcoin M1. Each symbol needs its own validation, and each needs enough out-of-sample data to be meaningful. |
| **S/R and ICC** | Both are structure-based, so they port across symbols — this is the one area where four instruments is genuinely cheap. |

---

## 3. Feasibility: why the deposit is $100

### 3a. ⚠ The $10 problem (resolved — deposit raised to $100)

$10 equity at 10 % risk = **$1.00 budget per trade**. Here is what $1.00 buys, using the
**estimated** specs in `python/tests/fixtures/specdump_estimated.json`:

| Symbol | Min lot | = units | $/price unit | Broker min stop | Spread | Usable stop | Costs | Implied risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| **XAUUSD** | 0.01 | 1 oz | $1.00 | $2.50 | $0.25 | $2.50 | $2.50 | **25 %** | ❌ refuse |
| **USOIL** | 0.01 | 10 bbl | $10.00 | $0.30 | $0.03 | $0.30 | $3.00 | **30 %** | ❌ refuse |
| **BTCUSD** | 0.01 | 0.01 BTC | $0.01 | $0.00 | $40.00 | $80.00 | $0.80 | 8 % | ⚠ technically OK |
| **USTEC** | 0.05 | 0.05 idx | $0.05 | $0.00 | 2.0 pts | 4.0 pts | $0.20 | 2 % | ⚠ technically OK |

Reproduce with `make demo-report`. Replace with your broker's real figures via
`make ingest-specs SPECS=...`.

#### What "usable stop" means

The broker's minimum stop distance alone **understates** the constraint. BTC and USTEC report
`stops_level = 0`, which makes them look tradeable at any size — but BTC's spread is ~$40, and a stop
tighter than the spread is hit by the spread itself at the moment of entry. So feasibility tests
against `max(broker floor, 2 × spread)`.

#### What "technically OK" does NOT mean

BTC passing at an $80 stop is a *technical* pass, not a sensible one. Bitcoin routinely moves $500+
in a session; an $80 stop would be noise-stopped almost immediately. **Feasibility against realistic,
volatility-based stops needs measured ATR per symbol — the other half of the Phase 1 deliverable.**
Expect BTC and USTEC to join gold and oil in the "refuse" column once real ATR is in.

#### Why $10 was abandoned

At **$10 with 10 % risk, gold and oil cannot be traded at all**, and bitcoin/nasdaq only at stops far
tighter than their volatility supports. Minimum equity to trade *all four* at a genuine 10 % is
**~$30** on broker floors alone, and higher once ATR-based stops are measured. **The owner raised the
deposit to $100 on seeing these figures** — see §3b for the configuration now in force.

**Lowering the risk % makes this strictly worse** — a smaller budget buys a smaller stop, pushing
further below the broker's floor. The only levers are more equity, or accepting the higher implied
risk shown above.

### 3b. ✅ Feasibility at $100 with 10 % risk — the configuration now in force

Budget is **$10.00** per trade, which clears every broker floor:

| Symbol | Budget | Usable stop | Costs | Implied risk | Verdict |
|---|---|---|---|---|---|
| **XAUUSD** | $10.00 | $2.50 | $2.50 | 2.5 % | ✅ feasible |
| **USOIL** | $10.00 | $0.30 | $3.00 | 3.0 % | ✅ feasible |
| **BTCUSD** | $10.00 | $80.00 | $0.80 | 0.8 % | ✅ feasible |
| **USTEC** | $10.00 | 4.0 pts | $0.20 | 0.2 % | ✅ feasible |

And against *realistic* volatility-based stops rather than broker minimums, the headroom still holds:

| Symbol | Realistic M1 stop | Risk at min lot | % of $100 |
|---|---|---|---|
| XAUUSD | $5.00 | $5.00 | 5 % |
| USOIL | $0.30 | $3.00 | 3 % |
| BTCUSD | $500 | $5.00 | 5 % |
| USTEC | 100 pts | $5.00 | 5 % |

Reproduce with `make demo-report EQUITY=100 RISK=10`. These are still *estimated* specs — the real
figures arrive with the SpecDump.

### 3c. What the system does regardless of deposit size

Built as instructed, and honest at runtime:

The guards below are not specific to $10 — they are what makes **any** deposit safe, and what will
catch the same problem if equity falls below the feasible threshold through drawdown:

1. **Per-symbol feasibility is assessed at startup** and surfaced in the UI before any strategy runs.
2. **Infeasible symbols are refused, not silently traded** at several times the intended risk.
   `RiskGate` cites the reason (`stop_below_broker_floor`, `stop_below_spread`,
   `risk_budget_too_small`).
3. **The refusal message is actionable** — it states the minimum deposit that would make that symbol
   work at the configured risk.
4. Nothing needs rewriting when the deposit changes; the same code yields a genuine 10 % at $100.

---

## 4. Portfolio risk across four instruments

Per-trade risk is not portfolio risk, and with correlated instruments the gap is dangerous.

```
per trade        RiskPercentPerTrade        10 %   (owner decision, ADR-010)
per basket       MaxBasketRiskPercent       20 %   (proposed)
per symbol       MaxSymbolRiskPercent       20 %   (proposed — all baskets on one symbol)
whole account    MaxPortfolioRiskPercent    30 %   (proposed — all open risk, all symbols)
hard ceiling     RiskPercentHardCap         25 %   (proposed — guards a mistyped setting)
```

Without the portfolio cap, four symbols × 10 % = **40 % of the account at risk simultaneously** — and
gold, nasdaq and bitcoin can all sell off together on the same dollar move, so those losses are not
independent. The portfolio cap is enforced in `RiskGate`, independently of the per-trade check.

**Correlation grouping (proposed, to be measured in Phase 1):** gold / nasdaq / bitcoin share
dollar-and-risk-sentiment exposure; oil is largely separate. A correlation-aware cap would limit
*same-group* exposure rather than treating four positions as four independent bets. I will measure
realised correlation on your broker's data before proposing numbers, rather than asserting them.

---

## 5. ⚠ News coverage gap for oil

SRS §5.1 restricts the news engine to **CPI, PPI, NFP and FOMC**. Those are USD macro events:

| Symbol | Covered by SRS §5.1 events? |
|---|---|
| XAUUSD | ✅ Yes — gold is a direct dollar/rates play |
| USTEC | ✅ Yes — CPI and FOMC are primary index drivers |
| BTCUSD | 🔶 Partly — risk-sentiment linked, but crypto-specific shocks dominate and trade 24/7 |
| **USOIL** | ❌ **No** — oil's scheduled drivers are **EIA weekly inventories** (Wednesdays) and **OPEC+ meetings**, neither of which is in the SRS |

**Decision taken:** build the news engine exactly to SRS §5.1 (four USD events), and apply its
blackout to **all four symbols**, because a CPI or FOMC release spikes spreads across the board. Oil
will therefore be protected from USD-event volatility but **not** from EIA or OPEC events.

**This is a declared gap, not an oversight.** Adding EIA/OPEC coverage is a clean extension — same
blackout machinery, different calendar feed — but it is a change to SRS §5.1 and so needs your
decision rather than my assumption. I will raise it again when Phase 6 starts. Until then, oil
trading around Wednesday EIA releases is unprotected, and that is documented rather than hidden.

---

## 6. Per-symbol configuration model

No global thresholds in price terms. Every symbol carries its own profile, and every price-based
threshold is expressed in **ATR multiples or % of equity** so it is scale-free.

```
symbol_profile:
  pattern:              "XAUUSD"          # resolved to the broker's real name at startup
  asset_class:          metal
  enabled:              true
  strategies:           [momentum_m1, icc_h4h1]   # icc_* is analysis-only (ADR-007)
  sessions:             [london, newyork]          # from SpecDump, in broker server time
  max_spread_atr:       0.30              # measured in Phase 1
  stop_atr_multiple:    1.50              # measured in Phase 1
  min_stop_spread_mult: 2.00              # a stop must clear this many spreads
  max_positions:        5
  max_volume:           <derived from feasibility>
  news_blackout:        true
```

The resolved specs and the live feasibility verdict are stored in `symbol_specs`, versioned rather
than overwritten — a backtest must be evaluated against the specs of its own era.

---

## 7. Open questions this raises

| # | Question | Status |
|---|---|---|
| Q19 | Does a **basket** span symbols, or is there one basket per symbol? | I am assuming **one basket per symbol**, with the portfolio cap across them — mixing instruments in one basket makes "combined basket P/L" (SRS §3.6) meaningless. Flag if you want otherwise. |
| Q20 | Should all four symbols trade **simultaneously**, or one at a time? | Assuming simultaneous, bounded by the portfolio cap. At $10 this is academic — feasibility will refuse most of them anyway. |
| Q21 | Add **EIA / OPEC** events for oil? (§5) | Deferred to Phase 6. Needs your decision; it changes SRS §5.1. |
| Q22 | `USTEC` or `USTEC_x100`? | Assuming `USTEC` (0.05 min lot, contract size 1). `USTEC_x100` is 100x the exposure and unusable on a small account. |
| Q23 | Nasdaq **cash session only**, or extended hours too? | Assuming cash session, where the liquidity is. To be confirmed against measured spread by hour in Phase 1. |

None of these block Phase 1 — the spec dump answers the factual half of all of them.
