# Support & Resistance Validation Report — Phase 4

Version 1.1 · 2026-12-10 · **Measured**, not estimated

> ## ⚠️ Two findings in this report were later corrected
>
> [`14-SR-FRESHNESS-REPORT.md`](14-SR-FRESHNESS-REPORT.md) §2 supersedes two
> things below. They are left in place rather than edited, so the correction is
> visible:
>
> 1. **§3's timeframe conclusion is wrong.** "Direction confirmed, magnitude
>    small" does not survive controlling for touch count — the ordering vanishes
>    and mildly reverses. The pooled effect was Simpson's paradox. SR-6's
>    timeframe weighting has **no** support, not merely weak support.
> 2. **The approach counts are superseded.** Zone pruning was coupled to the
>    scoring model (it kept the highest-*scoring* zones), so the model decided
>    which zones existed. Pruning now keeps the most recently *active* zones.
>    Re-run, V1 gives **95,293** resolved approaches rather than 57,301 — mean
>    spread −10.5 pp, mean correlation −0.107. **The conclusion is unchanged and
>    marginally stronger.**
>
> The owner chose **option A** from §5.3. The replacement scorer is implemented,
> calibrated and validated out-of-sample in
> [`14-SR-FRESHNESS-REPORT.md`](14-SR-FRESHNESS-REPORT.md).

Answers the question `docs/specs/support-resistance-spec.md` §7 committed to in
advance. Reproduce with:

```
make sr-report HIST=path/to/goldai_history
```

Step-by-step, with the output explained:
[`operations/running-sr-report.md`](operations/running-sr-report.md). It takes
about 8 minutes, touches no broker connection, and cannot place an order.

---

## 0. The finding, stated plainly

The spec committed to this before any code was written:

> "A zone's strength score must predict how often price actually reacts there.
> If high-scoring zones do not produce more reactions than low-scoring zones
> when measured on real data, the scoring is decoration and will be reported as
> such." (§0)

**It does not predict reactions. It predicts them backwards.**

| | |
|---|---|
| Resolved approaches | **57,301** |
| Series (4 symbols × M5/M15/H1/H4) | 16 |
| Series where hit rate rises with score | **1 of 16** — and that one has 20 approaches |
| Mean top-bucket minus bottom-bucket hit rate | **−10.9 pp** |
| Mean score-to-outcome correlation | **−0.103** |

Measured on the same exported Exness history as `docs/10-DATA-REPORT.md` and
`docs/11-BACKTEST-REPORT.md` (617,725 bars; Exness-MT5Trial10).

The score bands invert cleanly:

| Band (§4.4) | Approaches | Hit rate | 95 % CI |
|---|---|---|---|
| **WEAK** (< 0.45) | 7,278 | **62.8 %** | 61.7 – 63.9 % |
| **MODERATE** (0.45 – 0.70) | 8,842 | 57.0 % | 55.9 – 58.0 % |
| **STRONG** (≥ 0.70) | 41,181 | **49.7 %** | 49.2 – 50.2 % |

The zones the engine labels STRONG are the ones that hold **least** often. The
confidence intervals do not overlap and the sample is large. This is not noise.

**Consequence, per §0 and §10:** the §4 composite score must not be used for
signal confirmation, and the §6.3 "do not buy into a wall" rule cannot be
adopted as written — it keys on `band is STRONG`, which this data shows selects
the weakest walls.

---

## 1. Why: the premise behind C1 is inverted

The composite's sign comes almost entirely from **C1, touch count** — the
component that encodes SRS §4.3's SR-2 ("identify levels with repeated price
reactions") and SR-5 ("number *and quality* of reactions").

Pooled across all 16 series:

| Touches at approach | Approaches | Hit rate | 95 % CI |
|---|---|---|---|
| **1** (fresh, first retest) | 5,044 | **69.0 %** | 67.7 – 70.3 % |
| 2 | 5,201 | 56.5 % | 55.1 – 57.8 % |
| 3 | 1,723 | 55.3 % | 53.0 – 57.6 % |
| 4 | 1,166 | 57.4 % | 54.5 – 60.2 % |
| **5 or more** | 44,167 | **49.9 %** | 49.4 – 50.4 % |

A ~19 percentage-point decline, and it reproduces on **every timeframe
independently**:

| Timeframe | 1 touch | 5+ touches | Gap |
|---|---|---|---|
| M5 (n = 40,311) | 68.9 % | 50.1 % | 18.8 pp |
| M15 (n = 13,171) | 70.0 % | 49.7 % | 20.3 pp |
| H1 (n = 3,053) | 68.9 % | 48.7 % | 20.2 pp |
| H4 (n = 766) | 64.4 % | 48.4 % | 16.0 pp |

**A fresh, untested level is the one that holds. A level price keeps returning
to is one that is failing.** Each test appears to consume the liquidity that
made the level work.

C5 maturity shows the same thing from the other direction — young zones 62.1 %
(n = 9,502) versus mature zones 50.3 % (n = 37,036) — which is expected, since
maturity and touch count both measure "how long this level has been worked
over".

### 1.1 This contradicts the SRS, so it is not being acted on unilaterally

SR-2 and SR-5 are approved requirements. They state that repeated reactions are
what make a level significant. On this data the opposite holds. Per rule §11.18
("do not silently change approved project requirements"), the scoring has **not**
been inverted. §5 sets out the decision; it is yours.

---

## 2. Component-by-component (§7.3)

Point-biserial correlation with "reacted", pooled, over resolved approaches:

| Component | Weight | Correlation | Reading |
|---|---|---|---|
| C1 touch count | 0.25 | **−0.11 to −0.12** | Inverted — see §1 |
| C2 reaction quality | **0.30** | **−0.07 to −0.11** | Inverted, and mostly confounded (§2.1) |
| C3 timeframe | 0.20 | **exactly +0.000** | Carries no information within a timeframe (§2.2) |
| C4 recency | 0.15 | +0.00 to +0.03 | No usable signal (§2.3) |
| C5 maturity | 0.10 | −0.03 to −0.09 | Inverted, same cause as C1 |

Every component is either inverted or inert. **Not one of the five carries
signal in the direction the spec assumed.** That is why re-weighting cannot
rescue the composite: there is nothing to re-weight toward.

### 2.1 C2 is largely measuring age, not reaction strength

C2 carries the highest weight (0.30) and is the least informative of the five:

- With `reaction_atr_mult = 1.0`, C2 **saturates at 1.0 for any bounce of one
  ATR or more**, which is most real bounces. 6,972 approaches sit at exactly
  1.0.
- A further 7,420 sit at exactly **0.0** — zones whose touches have not yet
  finalised, i.e. *young* zones. Those score 62.7 %, the highest of any C2
  bucket.

So C2's apparent signal is age leaking in through the "not yet measured" case,
not reaction strength. The saturation was pinned as a test
(`test_c2_saturates_at_one_atr_with_the_default`) before this measurement, so it
is a known property rather than a surprise — but its consequence is that the
highest-weighted component is close to a two-valued flag.

### 2.2 C3 does nothing within a timeframe — by construction

C3 is a constant lookup per timeframe, so within any one series it is the same
number for every zone and contributes exactly zero to ranking. The correlation
is `+0.000` for this reason, not from cancellation.

Its only possible effect is *across* timeframes, which §3 measures.

### 2.3 C4 and C5 pull against each other as designed — and neither wins

§4.1 deliberately set C4 (favours fresh) against C5 (favours old). The data says
C4's direction is right and C5's is wrong, but C4's effect is too small to use:
its buckets span 50.8 % to 55.6 % with no monotonic pattern.

---

## 3. The §4.2 timeframe weights: right direction, wrong magnitude

§4.2 assumed H4 levels matter 4× as much as M1 levels (weight 1.00 vs 0.25),
citing `ICC spec` MS-7's "higher timeframes have authority". It was labelled a
hypothesis. Measured:

| Timeframe | Assumed weight | Resolved | Hit rate | 95 % CI |
|---|---|---|---|---|
| H4 | 1.00 | 766 | 54.7 % | 51.2 – 58.2 % |
| H1 | 0.80 | 3,053 | 53.3 % | 51.5 – 55.1 % |
| M15 | 0.60 | 13,171 | 53.0 % | 52.1 – 53.8 % |
| M5 | 0.40 | 40,311 | 52.2 % | 51.8 – 52.7 % |

The ordering is **correct** — hit rate rises monotonically with the assumed
weight. That is the one part of §4 the data supports.

But the whole effect is **2.5 percentage points**, and the H4 interval
(51.2 – 58.2 %) overlaps the M5 interval (51.8 – 52.7 %). A 4× weight range
is not justified by a 2.5 pp difference whose intervals overlap. If a timeframe
term is kept at all, it should be close to flat.

Note the H4 sample is small (766 approaches) because there are only ~250–1,500
H4 bars per symbol. The H4 figure is the least reliable row in this report.

---

## 4. Methodology, and what the numbers do not mean

### 4.1 Causality

The measurement is two-pass and the split is the point:

1. Bars stream through `SupportResistanceEngine`; at each approach the zone's
   score **as of that bar** is recorded. The engine has not seen later bars.
2. Only then are later bars read, to classify the outcome.

`tests/unit/test_sr_validation.py::TestCausalSeparation` asserts this holds —
including that truncating the data at bar *N* produces byte-identical
approaches for every bar before *N*, and that resolving outcomes never alters a
recorded score. Without that separation the harness would score zones using the
very reactions it claims to predict.

### 4.2 The absolute hit rate is an artefact of the thresholds. Only the ordering means anything.

"Reacted" is a 1.0 ATR move away; "broke" is a close 0.5 ATR beyond. These are
different magnitudes, so **50 % is not a meaningful null** and the overall
~52 % must not be read as "levels hold slightly more often than not".

Changing the thresholds moves the level enormously — and leaves the ordering
intact. M15, all four symbols:

| Variant | 1 touch | 5+ touches | Gap |
|---|---|---|---|
| Baseline (react 1.0, break 0.5) | 70.0 % | 49.7 % | **+20.3 pp** |
| Symmetric (react 0.5, break 0.5) | 87.2 % | 61.2 % | **+26.0 pp** |
| Strict reaction (react 2.0) | 48.2 % | 36.3 % | **+11.9 pp** |
| Loose break (break 1.5) | 79.7 % | 63.7 % | **+16.0 pp** |
| Short horizon (30 bars) | 70.3 % | 49.4 % | **+21.0 pp** |
| Pivot strength 5 (not 3) | 69.5 % | 49.1 % | **+20.4 pp** |

The absolute rate ranges from 36 % to 87 % depending on thresholds. The
freshness gap is positive and large in **all six**, including when the pivot
definition itself changes. The finding is a property of the data, not of the
parameters.

### 4.3 Sample-size honesty (§7.4)

The single series where hit rate "rises with score" is **BTCUSDm H4: 20
approaches**, where the top populated bucket contains exactly **one** approach
that happened to react, reported as 100 % with a CI of 20.7 – 100 %. It is
listed as a rise by the summary logic and it means nothing. This is precisely
the case §7.4 required be flagged rather than quoted.

### 4.4 A spec conflict found by running it: §4.5 vs §7.2

§4.5 suppresses any zone scoring below `min_publish_score` = 0.30. §7.2's lowest
bucket is 0.0 – 0.3. **Against published zones that bucket is always empty**, so
the test can only discriminate inside a band that has already passed a score
filter.

The numbers above therefore use `--include-unpublished`, which measures the full
0 – 1 range. Both modes are available, because they answer different questions:

- `--include-unpublished`: *does the score rank zones at all?* → No (this report)
- default: *do the zones we would act on behave differently by score?* → Also no;
  published-only runs give a mean spread of −15.8 pp over 747 H4 approaches

Reporting only the second would have hidden that the publish filter — not the
score — is doing whatever selection happens.

### 4.5 Bounds and omissions

- **M1 excluded.** At M1 a 120-bar horizon is two hours; approaches resolve
  inside the noise rather than against the level. Available via `--timeframes`.
- **Zone pruning.** BROKEN zones untouched for 2,000 bars are dropped, and live
  zones are capped at 200. `pruned` counts appear per series in the output
  (1,504 for BTC M5, for instance) so coverage is never implied to be total.
- **Widened zones are not re-scanned.** When a new pivot widens a zone, history
  is not re-examined for bars that would now fall inside. Touch counts are
  as-observed, not as-reconstructed.
- **`reaction_window_bars = 20`** was not in the spec's §8 table; C2 needs a
  horizon to be finalisable at all. Added to the spec.
- **One approach per zone per horizon**, so a long stay inside a zone cannot
  inflate the sample.

---

## 5. What this means for the project — decision required

### 5.1 What is kept

The **mechanics** are sound and tested, and nothing about them depends on the
score:

- `core/structure.py` — pivots with the `confirmed_at_index = i + N` causality
  rule, HH/LH/HL/LL labels, trend, no-trade-zone band. Shared with the ICC
  engine (Phase 5), and it closes ICC gap **G-1** by parameterising pivot
  strength instead of guessing it. The §4.2 robustness row shows strength 5
  behaves like strength 3, which is useful calibration evidence for ICC.
- Zone construction — ATR-scaled clustering, boundaries, the
  INTACT → BROKEN → ROLE_REVERSED lifecycle, nearest-zone queries, confluence.
  Price levels are located correctly; the engine simply cannot rank them.
- **The freshness measurement itself**, which is a real, large, robust effect
  that the project did not previously know.

### 5.2 What is suspended

- The §4 composite score is **not** used for confirmation.
- The §6.3 confirmation rule is **not** enabled. It keys on `band is STRONG`,
  and STRONG selects the 49.7 % group.
- `StrengthBand` stays in the code but must be read as "what the §4 formula
  says", not as a claim about the market.

### 5.3 The options — **owner chose A**

> ✅ **Resolved 2026-12-10: option A.** Implemented and validated in
> [`14-SR-FRESHNESS-REPORT.md`](14-SR-FRESHNESS-REPORT.md). The amendments to
> SR-2/SR-4/SR-5/SR-6/SR-10 are listed there in §7.

| | Option | What it means |
|---|---|---|
| **A** | **Replace the score with a freshness measure** (recommended) | Score zones by how *untested* they are — the one effect that measured strongly and survived every robustness check. Requires amending SR-2/SR-5, whose premise this reverses. |
| **B** | Drop scoring entirely; publish zones unranked | Keeps S/R as location-only context for ICC and charting. Smallest change, forfeits the 19 pp effect. |
| **C** | Keep §4 as specified | Honest only if the engine is never used for confirmation, since the bands are inverted. |

Option A is the recommendation, with one caveat stated up front: a 69 % hold
rate on first retests is **not** a 69 % win rate. `docs/11-BACKTEST-REPORT.md`
§5 showed costs dominate at these targets, and "price moved 1 ATR away from a
level" is not a trade with an entry, a stop and a target. Turning this into
expectancy requires its own backtest, and that measurement has not been made.

### 5.4 Why this was not quietly fixed and re-run

Inverting C1 would have produced a positive-looking report in one line of code.
It would also have been a silent reversal of two approved requirements, and
`docs/11-BACKTEST-REPORT.md` set the standard that a negative result is reported
rather than re-parameterised until it passes.

---

## 6. Requirement coverage

| ID | Requirement | Status |
|---|---|---|
| SR-1 | Significant swing highs/lows | ✅ `core/structure.py`, causality-tested |
| SR-2 | Repeated price reactions | ⚠️ **Implemented and measured; premise contradicted** (§1) |
| SR-3 | Zones not lines | ✅ ATR-scaled clustering |
| SR-4 | Strong / moderate / weak | ⚠️ Computed, but bands are **inverted** against outcomes |
| SR-5 | Number and quality of reactions | ⚠️ Both measured; both inverted (§1, §2.1) |
| SR-6 | Timeframe importance | ⚠️ Direction confirmed, magnitude not (§3) |
| SR-7 | Broken levels, role reversal | ✅ Lifecycle implemented and tested |
| SR-8 | Nearest support/resistance | ✅ `nearest_zones`, distances in ATR |
| SR-9 | Breakout and rejection | ✅ |
| SR-10 | Suppress insignificant levels | ✅ — and §4.4 records its interaction with §7.2 |
| SR-11 | M1/M5/M15/H1/H4 | ✅ all five supported; M5–H4 validated, M1 opt-in |
| SR-12 | Boundaries, origin, score, history, state | ✅ plus stable `zone_id` |
| SR-13 | **Transparent, documented scoring** | ✅ — transparency is what made §2 possible at all |
| SR-14 | Scoring methodology outstanding | ✅ specified, implemented, **and falsified** |

SR-13 is worth noting: storing all five components individually, rather than a
single number, is the only reason this report can say *which* part is broken and
why re-weighting will not help.

---

## 7. Test coverage

| Area | Tests |
|---|---|
| `core/structure.py` | 40 — incl. pivot invisibility before confirmation, plateau handling, append-invariance |
| `analysis/support_resistance.py` | 105 — incl. ATR parity with `indicators.atr`, bar-by-bar causality replay, per-component isolation |
| `analysis/sr_validation.py` | 36 — incl. causal separation, break-beats-reaction tie-break, Wilson bounds |
| **Total suite** | **552 passing**, 6 skipped (need exported history), ruff + strict mypy clean |

Two engine bugs were found by these tests before any measurement was taken:

1. **Formation visits were double-counted.** Counting the pivot bar as a touch
   by hand split one continuous visit into two touches whenever price lingered —
   which would have let never-retested levels satisfy SR-10's `min_touches = 2`
   and publish as real zones. Fixed by replaying the pivot window through the
   same touch logic every later bar uses.
2. **`max_zones` was not enforced between prunes.** The periodic sweep left the
   cap unchecked for up to 256 bars. The count check is now O(1) per bar.

Both would have biased this report toward publishing weak zones — i.e. toward a
*more* negative result than the truth.

---

## 8. Phase 4 exit gate

`docs/04-ROADMAP.md` requires:

| Gate | Status |
|---|---|
| Scoring methodology documented and approved | Documented in the spec; **approval now moot** — §5.3 supersedes it |
| Zones validated against historical reactions with measured hit rates | ✅ 57,301 approaches, CIs, 6-way robustness |
| Higher-TF context demonstrably influencing lower-TF signals | ⚠️ **Partly.** Direction confirmed (§3), magnitude 2.5 pp with overlapping CIs. Not strong enough to drive lower-TF entries. |

The gate is met on measurement and **fails on usefulness**, which is the correct
outcome to report rather than to engineer around. §5.3 is the decision that
unblocks Phase 5.
