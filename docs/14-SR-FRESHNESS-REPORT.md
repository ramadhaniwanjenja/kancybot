# S/R Freshness Scorer — Calibration and Validation Report

Version 1.0 · 2026-12-10 · **Measured**, not estimated

Implements **option A** of [`13-SR-REPORT.md`](13-SR-REPORT.md) §5.3, approved by
the owner: replace the falsified composite score with a freshness measure.

Reproduce with:

```
make sr-calibrate HIST=path/to/goldai_history     # fit + out-of-sample test
make sr-report    HIST=path/to/goldai_history     # the V2 score, evaluated
make sr-report    HIST=path/to/goldai_history MODEL=composite_v1   # the old one
```

---

## 0. The result

**The V2 score works, modestly, and is honest about it.**

| | V1 composite (falsified) | V2 freshness |
|---|---|---|
| AUC, out-of-sample | **0.440** — ranks backwards | **0.550** |
| Calibration error | 43.4 % | **0.4 %** |
| Brier score | 0.3298 | **0.2456** |
| Mean score-outcome correlation | **−0.107** | **+0.141** |
| Hit rate rises with score | 1 of 16 series | **yes, every band** |

Both models scored on the **identical** 29,450 held-out approaches (and the
correlation figures on the full 95,293), so nothing in this table comes from a
different sample.

An AUC of 0.550 is a real but small edge. It is not dressed up as more than
that anywhere in this document.

---

## 1. What V2 is

**The score is a measured hold rate.** Not an index, not a weighted sum of
invented components — a probability. A zone scoring 0.692 means *"approaches to
zones like this one held 69.2 % of the time in the calibration sample"*.

Three bins, fitted on the **first 70 %** of each series by bar index:

| Bin | Hold rate | Calibration samples | Band |
|---|---|---|---|
| **1 touch** (fresh, first retest) | **0.692** | 7,495 | STRONG |
| **2–4 touches** | **0.556** | 11,595 | MODERATE |
| **5+ touches** | **0.500** | 46,753 | WEAK |

Total calibration sample: **65,843** resolved approaches.

This makes the three things SR-13 asked for finally true at once:

- **Interpretable** — the number is a probability with units.
- **Falsifiable** — you can check predicted against actual, which is §3.
- **Free of invented weights** — there are none left to justify.

The bands now state a checkable claim. "STRONG" means "about 69 % of these
hold", not "scores above 0.70 on an index".

### 1.1 Why exactly one feature

Not for elegance — because everything else measured as inert or redundant. Each
candidate was cross-tabulated *within* touch-count buckets, which is the only
way to see whether it adds information rather than restating touch count:

| Candidate | Result | Verdict |
|---|---|---|
| Zone age / maturity | Within 1-touch: 68.9 / 71.2 / 70.9 % across age bands. Within 5+: 49.6 / 50.3 / 49.9 % | **Flat — a proxy for touch count** |
| Timeframe | See §2.1 | **Composition artefact** |
| Reaction quality (C2) | Saturates at one ATR; its signal was age leaking in | **Confounded** |
| Recency (C4) | 50.8–55.6 %, no monotonic pattern | **No signal** |
| Zone kind | Fresh: support 69.6 %, resistance 68.5 %. Stale: 49.5 / 50.3 % | **No asymmetry** |

`13-SR-REPORT.md` §2 set the standard — "a component with no correlation should
be dropped, not kept for tidiness". This is that standard applied.

---

## 2. Two corrections to `13-SR-REPORT.md`

Working on V2 produced better measurements of two things the earlier report got
partly wrong. Both are recorded here rather than quietly edited there.

### 2.1 ⚠️ The timeframe effect was Simpson's paradox — §3 of that report is wrong

`13-SR-REPORT.md` §3 reported that hit rate rises with timeframe (M5 52.2 % →
H4 54.7 %) and concluded "right direction, wrong magnitude". That conclusion
does not survive controlling for touch count:

| Timeframe | Hit rate, 1-touch zones | Hit rate, 5+-touch zones |
|---|---|---|
| H4 | 64.4 % | 48.4 % |
| H1 | 68.9 % | 48.7 % |
| M15 | 70.0 % | 49.7 % |
| M5 | 68.9 % | **50.1 %** |

Within each touch bucket the ordering **vanishes and mildly reverses** — M5 is
the best of the four in both columns, not the worst.

The pooled effect was composition: H4 has 23.5 % fresh approaches versus M5's
7.7 %, because higher-timeframe zones are retested less often per unit of
history. H4 looked better only because more of its approaches were to fresh
zones.

**So SR-6's timeframe weighting has no support at all**, not merely insufficient
magnitude. V2 does not use a timeframe term. This also means Phase 4's exit-gate
clause "higher-TF context demonstrably influencing lower-TF signals" cannot be
satisfied *in the form it was written* — see §6.

### 2.2 Zone pruning was coupled to the scoring model

The first implementation pruned the zone list by keeping the **highest-scoring**
zones. That lets the scoring model decide which zones exist, which means two
models can never be compared on the same data — the V1 and V2 runs produced
different approach counts for that reason alone.

Pruning now keeps the **most recently active** zones, which is
model-independent and defensible on its own terms: a zone price has not visited
for thousands of bars is the one least likely to matter next.

Consequence: `13-SR-REPORT.md`'s approach counts are superseded. Re-run under
the fixed pruning, V1 gives **95,293** resolved approaches (was 57,301), with
the conclusion unchanged and marginally stronger:

| Measure | As published | Re-run under fixed pruning |
|---|---|---|
| Resolved approaches | 57,301 | **95,293** |
| Series where rate rises with score | 1 / 16 | 1 / 16 |
| Mean bucket spread | −10.9 pp | **−10.5 pp** |
| Mean score-outcome correlation | −0.103 | **−0.107** |

---

## 3. Out-of-sample validation — the real test

V2's score is a *fitted* number, so measuring it on the data it was fitted to
would be guaranteed to look perfect and mean nothing. Fitted on the first 70 %
of each series, tested on the last 30 %:

| Bin | Predicted | Actual | n | 95 % CI | Error |
|---|---|---|---|---|---|
| 1 touch | 69.2 % | **68.3 %** | 3,379 | 66.7 – 69.8 % | −1.0 pp |
| 2–4 touches | 55.6 % | **55.9 %** | 4,895 | 54.5 – 57.3 % | +0.3 pp |
| 5+ touches | 50.0 % | **49.7 %** | 21,176 | 49.0 – 50.4 % | −0.4 pp |

- Hold rate **falls monotonically** with touch count out-of-sample.
- Fresh-minus-stale gap: **+18.6 pp**.
- Every predicted value lands inside its actual 95 % interval.
- Mean absolute calibration error: **0.4 %**.

On the full dataset (95,293 approaches) the bands behave exactly as named:

| Band | Predicted | Actual | n | 95 % CI |
|---|---|---|---|---|
| WEAK (< 0.53) | 50.0 % | 49.9 % | 67,929 | 49.5 – 50.3 % |
| MODERATE (0.53–0.65) | 55.6 % | 55.7 % | 16,490 | 55.0 – 56.5 % |
| STRONG (≥ 0.65) | 69.2 % | 68.9 % | 10,874 | 68.1 – 69.8 % |

Top-minus-bottom: **+19.0 pp**. And per instrument:

| Symbol | STRONG | WEAK | Gap |
|---|---|---|---|
| XAUUSDm | 68.8 % (n=3,924) | 50.2 % (n=26,391) | +18.5 pp |
| USTECm | 68.2 % (n=3,264) | 49.1 % (n=21,301) | +19.2 pp |
| USOILm | 69.2 % (n=2,998) | 50.1 % (n=17,077) | +19.2 pp |
| BTCUSDm | 71.9 % (n=688) | 52.5 % (n=3,160) | +19.4 pp |

Four instruments across four asset classes, gap +18.5 to +19.4 pp. That
consistency is the strongest argument that this is a property of markets rather
than of this dataset.

### 3.1 What the hit rate still does not mean

Unchanged from `13-SR-REPORT.md` §4.2 and worth repeating because V2 makes the
numbers look more authoritative: "reacted" is a 1.0 ATR move away and "broke" is
a close 0.5 ATR beyond. These are different magnitudes, so **50 % is not a
natural null**. The WEAK bin sitting at 49.9 % does not mean "levels are
coin flips in some absolute sense" — it means *under these thresholds*. Only
comparisons between bins, computed identically, carry meaning.

---

## 4. A bug this caused, and what it cost

Inverting SR-2 broke SR-10, silently.

`min_touches = 2` existed because "one touch is not a level, it is a turning
point". Under V2, one touch **is** the signal — so the publish filter was
suppressing precisely the zones the engine now exists to find.

The symptom: the §6.3 confirmation filter ran over the whole dataset and vetoed
**zero** entries. Every STRONG zone was unpublished, so the filter had nothing
to see. Without the veto counter it would have read as "the filter does not
help" and been written up as a second negative result.

Fixed by making the publish rule model-specific:

| | V1 | V2 |
|---|---|---|
| `min_touches` | 2 | **1** |
| `min_publish_score` | 0.30 (index) | **0.53** (probability) |

`v2_min_publish_score = 0.53` sits just above the 5+-touch bin at 0.500, so what
gets suppressed is the population measured at a coin flip. That is SR-10's
actual intent — "do not present insignificant levels as major market zones" —
applied to what the data says is insignificant, rather than to what we assumed
was.

Pinned by `test_v2_PUBLISHES_single_touch_zones` so it cannot regress.

---

## 5. Does it help a trade? Partly, and not enough

The point of §6.3 was to improve the scalper. Tested as **M5 zones gating M1
entries** (SR-11), against the frozen v1 baseline.

### 5.1 The naive A/B is confounded — do not read it

Running the backtest with and without the filter and comparing P/L does not
work. The engine holds one position at a time, so vetoing an entry frees the
slot and a *different* later signal fills it. Gold in-sample goes from 113
trades to **190** with the filter on — the filtered run is not a subset of the
baseline, and any P/L difference mixes selectivity with re-sequencing.

### 5.2 The clean measurement

Take the **baseline** trades, ask the context what it would have said at each
entry, and compare outcomes between allowed and vetoed. Same trades, same order,
no interaction:

| Split | Limit | Group | n | Win rate | Mean P/L |
|---|---|---|---|---|---|
| in-sample | 1.5 ATR | allowed | 355 | 41.4 % | −0.338 |
| in-sample | 1.5 ATR | vetoed | 177 | 38.4 % | −0.908 |
| | | **gap** | | **+3.0 pp** | **+0.570** |
| out-of-sample | 1.5 ATR | allowed | 425 | 42.1 % | −0.190 |
| out-of-sample | 1.5 ATR | vetoed | 232 | 39.2 % | −0.767 |
| | | **gap** | | **+2.9 pp** | **+0.577** |

**The effect reproduces across both splits at the spec's default 1.5 ATR** —
+3.0 and +2.9 pp win rate, +$0.57 and +$0.58 mean P/L per trade. Consistency
across an in/out split is the main reason to take it seriously at all.

### 5.3 Three honest caveats

1. **It is not statistically established.** Out-of-sample, allowed trades sit at
   37.5–46.9 % and vetoed at 33.2–45.6 %. Those intervals overlap heavily. The
   direction is consistent; the magnitude is not pinned down.
2. **The allowed trades still lose money** — −0.190 and −0.527 mean P/L per
   trade. The filter makes a losing strategy lose less. It does not make it
   profitable, and `11-BACKTEST-REPORT.md` §5's cost arithmetic has not changed.
3. **3.0 ATR is an overfit.** It looked better in-sample (+3.2 pp, +0.855) and
   went *negative* out-of-sample (−1.5 pp, −0.237). Had only the in-sample run
   been done, 3.0 ATR would have been the recommendation. It is a clean example
   of why the split exists — and the default stays at **1.5 ATR**.

### 5.4 What is enabled

- The §6.3 filter is **available and off by default**. It is wired into the
  backtest via `sr_context=`; passing `None` reproduces the frozen baseline
  exactly (verified: 7/7 baseline tests still pass).
- It is **not** enabled in the live EA. A +3 pp effect with overlapping
  intervals on a strategy that still loses money is not grounds to change live
  behaviour, and nothing goes live outside demo without your approval anyway.

---

## 6. Phase 4 exit gate — final status

| Clause | Status |
|---|---|
| Scoring methodology documented and approved | ✅ V2 documented, owner-approved (option A), and **validated out-of-sample** |
| Zones validated against historical reactions with measured hit rates | ✅ 95,293 approaches; calibration error 0.4 %; +19.0 pp band spread |
| Higher-TF context demonstrably influencing lower-TF signals | ⚠️ **Demonstrated but weak, and the premise is wrong** |

On the third clause, plainly: the mechanism works — M5 zones do gate M1 entries,
leakage-safely, with a consistent +3 pp effect. But §2.1 showed the *reason* the
clause was written — that higher timeframes carry more authority — is not true
in this data. Higher-timeframe zones are better only because they are fresher,
and freshness is measurable directly on any timeframe.

**Recommendation: close Phase 4.** The gate is met on measurement. The third
clause should be considered answered-and-reframed rather than passed: use
freshness, not timeframe rank.

---

## 7. Requirement changes this makes

Option A amends approved requirements. Recorded explicitly (rule §11.18):

| ID | Was | Now |
|---|---|---|
| **SR-2** | Levels with *repeated* reactions are significant | Levels with **few** reactions are significant; repeated testing weakens a level |
| **SR-4** | Strong / moderate / weak on an index | Strong / moderate / weak as **measured hold probabilities** |
| **SR-5** | Number **and quality** of reactions | **Number only**, inverted; quality measured as non-predictive and dropped |
| **SR-6** | Weight by timeframe importance | **No timeframe term** — the effect was composition (§2.1) |
| **SR-10** | Suppress levels with < 2 touches | Suppress levels measured at a **coin flip** (5+ touches) |

SR-1, SR-3, SR-7, SR-8, SR-9, SR-11, SR-12 and SR-13 are unchanged. This closes
conflict **C-15** in [`01-SRS-ANALYSIS.md`](01-SRS-ANALYSIS.md).

---

## 8. Test coverage

| Area | Tests |
|---|---|
| `analysis/sr_scoring.py` | 42 — calibration bounds, AUC with ties, Brier vs calibration error, shipped values pinned |
| `analysis/sr_context.py` | 20 — bar-by-bar alignment, warmup behaviour, threshold monotonicity |
| `analysis/support_resistance.py` | 107 — incl. both scoring models and both publish rules |
| `core/structure.py` | 40 |
| `analysis/sr_validation.py` | 36 |
| **Total suite** | **616 passing**, 6 skipped, ruff + strict mypy clean |

`TestShippedCalibration` pins the three hold rates and their sample counts. If
someone re-fits the calibration, that test fails and this report has to be
regenerated rather than left claiming stale numbers.

The frozen v1 momentum baseline still reproduces
[`11-BACKTEST-REPORT.md`](11-BACKTEST-REPORT.md) exactly (7/7), which is what
makes §5 a real comparison.
