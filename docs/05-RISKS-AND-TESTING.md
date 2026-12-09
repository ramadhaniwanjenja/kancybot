# Technical Risks & Testing Requirements

Version 0.2 · 2026-12-09

---

## 1. Risk register

Severity = impact if it goes wrong undetected. Ordered worst-first.

### 1.1 Financial / safety risks

| ID | Risk | Severity | Why it happens | Mitigation |
|---|---|---|---|---|
| **F-1** | **Position size is too large for the account at the broker minimum.** 0.01 lot XAUUSD = 1 oz, so $1 of gold movement = $1.00 = **1 % of a $100 account**. A 20-point ICC stop risks 20 %. There is no smaller lot. | 🔴 Critical | Gold's dollar volatility vs the smallest tradeable unit | **Resolved by ADR-007 + ADR-010:** ICC is analysis-only, and `RiskPercentPerTrade` (10 %, configurable) is a hard limit in `RiskGate`. The EA **refuses to open** when the required stop implies more than the cap, rather than oversizing. |
| **F-2** | **Basket limits fire on noise.** At the 0.05-lot cap, $1 of gold movement = $5.00 = 5 % of the account. A $5 basket target is one dollar of gold movement. | 🔴 Critical | Thresholds expressed in whole USD against a high-dollar-volatility instrument | Express basket thresholds in **ATR or % of equity**, with the USD value computed and displayed. Validate against measured M1 ATR from Phase 1. |
| **F-3** | **Trading costs exceed the edge.** 5 positions × 0.01 lot at $0.25 spread = **$1.25 round-trip**; the basket must earn $0.25 of gold movement just to break even. | 🔴 Critical | Scalping small targets with multiple positions | Cost model built from *measured* spread distribution, not advertised spreads. Report gross **and** net in every backtest. Hard `max_spread` gate. |
| **F-4** | Insufficient margin to open the full basket. 0.05 lot = **$18,900 notional**; at 1:500 that is $37.80 = 38 % of a $100 account, at 1:100 it is $189 and impossible. | 🟠 High | High-notional instrument, small account | Read margin requirement live (EX-13); pre-flight margin check before every order; refuse rather than partially fill a basket. |
| **F-5** | Daily-loss limit evaluated on realized P/L only, letting floating losses blow past it. | 🔴 Critical | Easy implementation mistake | SRS §3.7 requires both. Explicit test: open a losing basket, never close it, confirm the limit still trips. |
| **F-6** | Broker rejects SL/TP inside the **stops level** (Exness XAUUSD reported ~250 points = $2.50), leaving a position **unprotected**. | 🔴 Critical | Tight scalp stops below the broker floor | Clamp to `SYMBOL_TRADE_STOPS_LEVEL`; if the strategy's stop is inside the floor, **refuse the trade** rather than widen it silently. Never leave a position with no SL. |
| **F-7** | Duplicate orders after reconnect — the same signal filled twice. | 🔴 Critical | Reconnection without reconciliation | Idempotency key per `signal_id`; `Reconciler` enumerates by magic number before any new order; replay test in the suite. |
| **F-8** | Emergency stop unreachable when the backend or network is down. | 🔴 Critical | Single remote control path | Dual-path kill switch (C-11): remote command **and** local MT5 global variable / sentinel file. |
| **F-9** | Accidental live trading during development. | 🔴 Critical | One wrong config value | Demo-only guard: EA refuses to trade unless the account is demo, unless a live-mode input is explicitly set *and* a separate authorisation token is present. Default is refuse. |
| **F-10** | Stale signal acted on after Python dies. | 🟠 High | No expiry | TTL in the signal envelope (P3); EA rejects expired signals and logs the rejection. |
| **F-11** | **Account too small for the configured risk % to be expressible.** At 10 % risk, a $10 account affords a $1.00 stop, but the broker's minimum stop is $2.50 — so the tightest legal stop already risks 25 %. | 🔴 Critical | Broker minimum stop distance exceeds the risk budget at small equity | Pre-flight feasibility check (ADR-010): refuse to trade and report the minimum workable deposit at the configured risk %. Never silently widen the stop or oversize the lot. See [`07-RISK-POLICY.md`](07-RISK-POLICY.md) §2. |
| **F-12** | **Correlated basket stop-out multiplies per-trade risk.** 5 positions at 10 % each = 50 % of equity at risk; same-direction XAUUSD positions do stop out together. | 🔴 Critical | Per-trade risk applied without a portfolio-level cap | Separate `MaxBasketRiskPercent` cap (proposed 20 %), enforced in `RiskGate` independently of per-trade risk. |
| **F-13** | **Lot size rounded up**, silently exceeding the risk budget. | 🟠 High | Naive rounding to `volume_step` | Always `floor` to `volume_step`; if the result is below `volume_min`, refuse the trade. Unit-tested on both sides of every step boundary. |

### 1.2 Strategy / research risks

| ID | Risk | Severity | Mitigation |
|---|---|---|---|
| **S-1** | **Swing/pivot definition does not match what SCI actually marks**, so every ICC level is wrong while the code looks correct. | 🔴 Critical | ICC spec G-1. Calibrate pivot strength against his actual charts; you review before locking. This is the single largest ICC implementation risk. |
| **S-2** | **Look-ahead bias / data leakage** — pivots that only exist in hindsight, or news actuals used before release. | 🔴 Critical | Pivot detection must be **causal** (confirmed only after N bars right, never using future bars at decision time) — property-tested. `available_at` column enforced at query level. |
| **S-3** | Overfitting to the backtest, especially with ten+ free parameters. | 🟠 High | Strict train/validation/OOS split; parameter-count discipline; report performance across market regimes (SRS §10); walk-forward rather than single-split. |
| **S-4** | Repainting / intrabar signals that could not have been acted on live. | 🟠 High | Default `ICC_RequireCloseConfirm = true` (D-1); backtest on closed bars only unless tick-level modelling is explicitly enabled. |
| **S-5** | Momentum indicators turn out to have no edge — they are stated as *candidates* in SRS §3.2. | 🟡 Medium | Treat a negative result as a valid outcome and report it plainly. Do not tune until it looks profitable. |
| **S-6** | ICC rules partly derived from auto-generated captions of chart-based teaching; visual detail is lost. | 🟠 High | Every rule tagged ✅ Verified / 🔶 Inferred / ⚠ Conflicting. `⚠ VISUAL` items need your confirmation against the videos. Knowledge gaps declared, not filled. |
| **S-7** | Our automation substitutes get mistaken for SCI's methodology. | 🟡 Medium | §7 of the ICC spec isolates them; code comments and reports label them as ours. |
| **S-8** | Backtesting a ~1-trade-per-week strategy yields too few samples for significance. | 🟠 High | At ~50 trades/year, several years of data are needed. Report confidence intervals, not point estimates. Be explicit that the sample may be too small to conclude anything — ICC spec E-17. |
| **S-9** | News scenario probabilities are uncalibrated but presented as meaningful. | 🟡 Medium | Emit `calibration: "uncalibrated"` until a reliability curve exists (NW-5, C-10). Never present as guaranteed. |

### 1.3 Platform / operational risks

| ID | Risk | Severity | Mitigation |
|---|---|---|---|
| **P-1** | **`MetaTrader5` Python package is Windows-only** (verified: all PyPI wheels `win_amd64`). Naive Linux-first development hits a wall at integration. | 🟠 High | `MarketGateway` abstraction (`03-ARCHITECTURE.md` §3.2); deployment option A keeps the terminal on Windows and everything else native on Linux. |
| **P-2** | MT5 under Wine is version-sensitive (Wine 11.x required; 10.0 unsupported) and unsupported configurations fail subtly. | 🟡 Medium | Pin Wine version in deployment docs; prefer option A for live. |
| **P-3** | Terminal/VPS downtime leaves positions unmanaged. | 🟠 High | Server-side SL on **every** position so the broker protects us with the terminal off. Never rely on EA-side virtual stops alone. |
| **P-4** | `WebRequest` blocks the EA tick, delaying risk checks. | 🟠 High | Risk checks run **before** any network call, every tick; network calls are bounded, low-frequency and never on the critical path. |
| **P-5** | Broker server time vs UTC vs local time confusion corrupting daily-loss windows, sessions and news blackouts. | 🟠 High | Store both; derive all day/session boundaries from **broker server time**; explicit DST tests. |
| **P-6** | MT5 Strategy Tester has **no historical economic calendar**, so news-aware backtests silently skip blackouts. | 🟡 Medium | **Confirmed:** MQL5 calendar calls return error 4014 `FUNCTION_NOT_ALLOWED` in the tester. Mitigated per ADR-009 — MT5 calendar data is archived into our DB with `available_at` as it arrives, and news-aware backtesting runs in the Python engine against that archive, never against the MT5 tester. |
| **P-7** | Credential leakage (broker login, API keys) into git or logs. | 🔴 Critical | `.env.example` only; secrets never committed; log redaction; credentials never leave the MT5 host; pre-commit secret scan. |
| **P-8** | Symbol name differs from `XAUUSD` on the account (e.g. suffixed, or a 24/7 variant). | 🟡 Medium | Resolve the symbol from the terminal at startup; fail loudly if ambiguous. |
| **P-9** | Exness demo spreads/fills are more favourable than live, flattering results. | 🟠 High | State this limitation in every report; model costs conservatively; demo forward-test results are evidence of *correctness*, weaker evidence of *profitability*. |

---

## 2. Testing strategy

### 2.1 Layers

| Layer | Scope | Tooling |
|---|---|---|
| **Unit** | Indicators against hand-computed fixtures; volume normalisation; SL/TP clamping; basket P/L arithmetic with commission and swap; signal validation | `pytest`; MQL5 test scripts |
| **Property** | Structure-detection invariants (see §2.2) | `hypothesis` |
| **Risk-invariant** | Every RM-* limit, asserted from multiple directions including adversarial inputs | dedicated suite |
| **Integration** | Python → transport → EA → MT5 demo, end to end | demo account + fixtures |
| **Failure injection** | §3 below | scripted chaos runs |
| **Backtest** | Historical, with realistic costs | own engine (Python) + MT5 Strategy Tester cross-check |
| **Out-of-sample** | Held-out period never used for tuning | enforced by `available_at` + split config |
| **Forward test** | Extended demo, live market conditions | demo account |

### 2.2 Property tests worth naming (highest value for the money)

These catch the bugs that unit tests miss and that would otherwise only show up as mysteriously bad
live performance:

1. **Causality:** a swing detected at bar *t* must be computable using only bars ≤ *t*. Replay the
   series bar-by-bar; assert detected swings never change retroactively. *(Guards S-2, S-4.)*
2. **Fractal consistency:** structure rules must hold identically on any timeframe (ICC spec MS-8).
3. **Trend/structure coherence:** an uptrend label implies the last confirmed low is above the prior
   low (MS-2/MS-5) — no label can contradict the swings it was derived from.
4. **ICC state machine:** no path reaches `SIGNAL` without a valid indication, a valid correction, and
   timeframe alignment (I-1, C-3, E-2); no signal is ever emitted at the indication itself (I-5).
5. **Risk monotonicity:** tightening any limit can never *increase* the set of permitted trades.
6. **Basket arithmetic:** combined net P/L equals the sum of member net P/L including costs, for any
   random mix of fills, partials and swaps.
7. **Risk/backtest parity:** `goldai/core/risk.py` and the EA's `RiskGate` return the same verdict on
   every shared fixture — otherwise the backtest is measuring a different system than the one trading.

### 2.3 Acceptance criteria — SRS §10, adopted verbatim

**Execution:** correct BUY/SELL execution · correct lot sizing · max-5-position enforcement · correct
basket profit closure · correct basket loss closure · no duplicate orders.

**Risk:** daily loss limit · max exposure · emergency stop · news blackout · restart and disconnection
recovery.

**Strategy:** historical momentum evaluation · ICC stage identification validation · S/R zone
validation · signals compared with subsequent market outcomes.

**Performance:** net profitability after costs · max drawdown · win rate · profit factor · average
winning and losing basket · consecutive losses · performance across market regimes.

Plus the explicit SRS conditions: the system must demonstrate **positive and sufficiently robust
out-of-sample performance** before live trading is considered, and profitability is not guaranteed.

---

## 3. Failure-injection suite (the tests that actually matter)

The SRS's independence requirement (§8, §9) is only real if it is tested adversarially. Each of these
is a named, repeatable test with a pass/fail assertion:

| # | Injected failure | Required behaviour |
|---|---|---|
| 1 | Kill the Python service with a basket open | EA keeps managing and exiting the basket; all limits still enforced; **no new trades** |
| 2 | Cut network between EA and backend | Same as 1; local kill switch still works |
| 3 | Restart the MT5 terminal mid-basket | `Reconciler` rebuilds basket state from live positions; no duplicate orders; basket limits resume correctly |
| 4 | Replay the same signal 100× in one tick | Exactly one position opened (EX-6, F-7) |
| 5 | Deliver a signal with `expires_at` in the past | Rejected and logged; no order (F-10) |
| 6 | Deliver a signal with a bad HMAC / malformed fields | Rejected and logged; no order |
| 7 | Broker returns requote, then reject, then success | Correct retry with backoff; exactly one resulting position; full audit trail |
| 8 | Spread spikes above `max_spread` mid-signal | Entry refused; existing positions still managed |
| 9 | Strategy requests SL inside the stops level | Trade **refused**, not silently widened (F-6) |
| 10 | Floating loss crosses the daily limit with nothing realized | Limit trips; liquidation policy executes (F-5) |
| 11 | Signal arrives during a news blackout window | Refused; blackout reason logged (NW-6) |
| 12 | Clock/DST change across a daily boundary | Daily counters roll on **broker** day, not UTC day (P-5) |
| 13 | Insufficient margin for the next basket leg | Refused cleanly; no partial/orphaned basket (F-4) |
| 14 | Attempt to trade on a live account without explicit authorisation | Refused and logged (F-9) |
| 15 | Attempt to promote an unvalidated model to live config | Fails closed (LN-2/LN-4) |

---

## 4. Reporting standards I will hold myself to

- Every backtest report states: data range, bar count, **trade count**, cost model used, symbol-spec
  snapshot, code commit, config hash, and whether the period was in-sample or out-of-sample.
- Results are reported **gross and net**. Net is the headline number.
- Metrics carry confidence intervals or an explicit note that the sample is too small (S-8).
- A negative result is reported as a result. I will not tune until a curve looks good and then present
  it as a finding.
- No performance figure appears anywhere unless I actually produced it from real data (your rule
  §11.14). No illustrative or placeholder numbers in reports, ever.
