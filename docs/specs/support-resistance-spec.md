# Support & Resistance Engine — Technical Specification

Version 0.3 · 2026-12-10 · **Written before implementation** (roadmap Phase 4, dev rule §11.3)

Covers requirements **SR-1 … SR-14** from `docs/01-SRS-ANALYSIS.md` §3.4 and SRS §4.3.

> ## ⚠️ OUTCOME: the §4 score was implemented, measured, and FALSIFIED
>
> `docs/13-SR-REPORT.md` reports the §7 validation over **57,301 resolved
> approaches**. The score does not predict reactions — it predicts them
> *backwards*. STRONG zones hold 49.7 % of the time; WEAK zones hold 62.8 %.
>
> The cause is that **C1's premise is inverted**: a fresh, untested level holds
> 69.0 % of the time, a level with 5+ touches 49.9 %, consistently on every
> timeframe and under every robustness variant tried.
>
> Per §0, the score is therefore **not used for signal confirmation** and the
> §6.3 rule is **not enabled**. §4 and §6.3 below are kept unchanged as the
> record of what was specified and tested — read them as history, not as current
> behaviour. The decision on what replaces the score is
> `docs/13-SR-REPORT.md` §5.3.
>
> Version 0.2 added only what implementation and measurement discovered: §2.4,
> §4.6, §7.5, and two §8 rows. No rule was altered after seeing results.
>
> ## ✅ Version 0.3: the score was REPLACED, with the owner's approval
>
> The owner chose **option A**. §4's composite is superseded by a **calibrated
> freshness scorer**: the score is now a measured hold probability keyed on
> touch count, validated out-of-sample at 0.4 % calibration error
> ([`docs/14-SR-FRESHNESS-REPORT.md`](../14-SR-FRESHNESS-REPORT.md)).
>
> | | V1 (§4, frozen) | V2 (current) |
> |---|---|---|
> | Score | weighted sum of 5 invented components | **measured hold probability** |
> | Features | 5 | **1** — the other four measured inert or redundant |
> | Bands | positions on an index | **"STRONG = holds ~69 %"** |
> | Publish rule | >= 2 touches, score >= 0.30 | **>= 1 touch, score >= 0.53** |
> | §6.3 filter | unusable (STRONG meant weakest) | **available, off by default** |
>
> §4, §4.2 and §4.5 below describe V1 and are kept **only** because the frozen
> model must stay reproducible. For current behaviour read
> `goldai/analysis/sr_scoring.py` and report 14.

---

## 0. The one requirement that shapes everything

SRS §4.3 and your brief §5 both insist on it:

> "Develop a **transparent** scoring system for zone strength. Explain how each zone
> receives its strength score. **Avoid arbitrary scoring without a documented
> methodology.**" (SR-13)

So this engine is built around a claim that can be **falsified**:

> **A zone's strength score must predict how often price actually reacts there.**

If high-scoring zones do not produce more reactions than low-scoring zones when
measured on real data, the scoring is decoration and will be reported as such.
§7 defines that test, and it is the Phase 4 exit gate.

A score that cannot be validated is worse than no score, because downstream
modules would trust it.

---

## 1. Scope

| | |
|---|---|
| Timeframes | **M1, M5, M15, H1, H4** (SR-11) |
| Symbols | All four, including `USOILm` — this is analysis, not scalping |
| Output | Zones with boundaries, origin, score, reaction history, state (SR-12) |
| Consumers | Momentum scalper (entry confirmation), ICC analyzer, signals feed |
| Shared with ICC | `core/structure.py` — swing detection is common to both |

**This module places no trades.** It produces confirmation and context.

---

## 2. Swing detection — the foundation (SR-1)

Shared with the ICC analyzer, which is why it lives in `core/structure.py` rather
than inside this engine. Getting it wrong corrupts both modules, so it is
specified once.

### 2.1 Fractal pivot of strength N

```
pivot_high(i, N)  ⟺  high[i] > high[j] for all j in [i-N, i+N], j ≠ i
pivot_low(i, N)   ⟺  low[i]  < low[j]  for all j in [i-N, i+N], j ≠ i
```

`N = pivot_strength`, default **3**. This is the same computation as the
TradingView "Pivot Highs and Lows" study that both SCI and Koddz use as a
learning aid (`ICC spec` MS-9).

### 2.2 ⚠️ Confirmation lag — the causality rule

A pivot at bar `i` requires `N` bars **after** it. Therefore:

```
confirmed_at_index = i + N
```

**A pivot is not knowable at bar `i`.** It becomes knowable `N` bars later. Any
code that treats a pivot as available at its own index is reading the future, and
would make every backtest that uses S/R meaningless.

This closes knowledge gap **G-1** from the ICC spec in the only way that is
honest: rather than guess what pivot strength SCI uses, the strength is a
parameter and the *confirmation lag it implies* is modelled explicitly.

Equal values are handled with strict inequality, so a plateau produces no pivot.
A flat top is not a swing high.

### 2.3 Market structure labels (shared with ICC)

From consecutive confirmed pivots:

| Label | Condition |
|---|---|
| Higher high (HH) | pivot high > previous pivot high |
| Lower high (LH) | pivot high < previous pivot high |
| Higher low (HL) | pivot low > previous pivot low |
| Lower low (LL) | pivot low < previous pivot low |
| Uptrend | most recent are HH **and** HL |
| Downtrend | most recent are LH **and** LL |
| Ranging | neither |

These are `ICC spec` MS-2 and MS-5 made computable, and the ICC analyzer will
consume them directly in Phase 5.

### 2.4 One visit is one touch, including the formation visit — added in 0.2

The pivot window sits *before* the zone exists, so those bars never pass through
the live touch logic. The implementation therefore **replays bars
`pivot_index … current` through the same touch code path** when a zone is
created.

The obvious shortcut — counting the pivot bar as a touch directly — was tried
first and is wrong: it splits one continuous visit into two touches whenever
price lingers in the zone, which lets a never-retested level satisfy §4.5's
`min_touches = 2` and publish as a real level. The replay is causal (every bar
involved is in the past) and bounded by `pivot_strength` bars.

---

## 3. Zones, not lines (SR-3)

SRS §4.3 requires zones with upper and lower boundaries. A single price line is
wrong in practice: price reacts to an *area*, and two pivots four cents apart on
gold are the same level.

### 3.1 Clustering

Pivots are grouped into one zone when they sit within a tolerance:

```
tolerance = cluster_atr_multiple × ATR(atr_period)       default 0.5 × ATR
```

**Expressed in ATR, never in price.** A fixed price tolerance cannot work across
instruments whose prices span 81 to 50,283 — the same four-cent gap is noise on
bitcoin and a significant level on oil. This is the same scale-free discipline
ADR-012 imposed on every other threshold.

### 3.2 Zone boundaries

```
lower = min(pivot prices in the cluster) − edge_atr_multiple × ATR
upper = max(pivot prices in the cluster) + edge_atr_multiple × ATR
```

`edge_atr_multiple` default **0.15**. The padding exists because price rarely
turns at the exact tick of a prior pivot; a zone with zero width would almost
never register a touch.

### 3.3 Zone kind

| Kind | From |
|---|---|
| `RESISTANCE` | clustered pivot **highs** |
| `SUPPORT` | clustered pivot **lows** |

A zone that has been broken and is now acting in the opposite role is tracked
separately (§5, role reversal, SR-7).

---

## 4. The strength score (SR-4, SR-5, SR-6, SR-13)

**Five named components, each normalised to 0–1, combined by documented weights.
Every component is stored alongside the final score** so any number can be taken
apart and explained. This is what SR-13 demands.

### 4.1 Components

| # | Component | Measures | Formula |
|---|---|---|---|
| **C1** | **Touch count** | How often price reached the zone (SR-2) | `min(touches / touch_saturation, 1.0)`, saturation = 5 |
| **C2** | **Reaction quality** | How hard price left after touching (SR-5) | mean of `min(move_away / (reaction_atr_mult × ATR), 1.0)` per touch |
| **C3** | **Timeframe weight** | Higher timeframes matter more (SR-6) | lookup, §4.2 |
| **C4** | **Recency** | A recently-tested zone is more live | `exp(−bars_since_last_touch / recency_halflife)` |
| **C5** | **Maturity** | A zone that has survived a long span has proven itself | `min(span_bars / maturity_saturation, 1.0)` |

**Why C2 exists separately from C1.** Touch count alone rewards a zone that price
drifted through five times without reacting. Counting *how far price moved away*
distinguishes a wall from a line on a chart. Without C2 the score would mostly
measure how long the zone has been on screen.

**Why C4 and C5 pull in opposite directions, deliberately.** C4 favours fresh
zones; C5 favours old ones. A zone touched yesterday that only formed yesterday
scores high on recency and low on maturity. Both are real and the weights decide
the trade-off — rather than one being silently ignored.

### 4.2 Timeframe weights (C3)

| Timeframe | Weight |
|---|---|
| H4 | 1.00 |
| H1 | 0.80 |
| M15 | 0.60 |
| M5 | 0.40 |
| M1 | 0.25 |

Rationale: higher-timeframe levels are watched by more participants and bound
more price action. This encodes SRS §4.3's "higher-timeframe levels providing
context for lower-timeframe entries" and `ICC spec` MS-7's "higher timeframes
have authority".

**These weights are a starting hypothesis, not a measurement.** §7.3 tests
whether H4 zones genuinely produce more reactions than M1 zones. If they do not,
the weights are wrong and the report will say so.

### 4.3 Combination

```
score = (w1·C1 + w2·C2 + w3·C3 + w4·C4 + w5·C5) / (w1+w2+w3+w4+w5)
```

Default weights:

| Weight | Value | Why |
|---|---|---|
| `w1` touch count | 0.25 | Direct evidence the level matters |
| `w2` reaction quality | **0.30** | Highest: a strong rejection is the best single evidence |
| `w3` timeframe | 0.20 | Structural importance |
| `w4` recency | 0.15 | Liveness |
| `w5` maturity | 0.10 | Lowest: survival is weak evidence on its own |

Normalised by the weight sum, so the score is always 0–1 and the weights can be
changed without rescaling anything.

### 4.4 Strength bands (SR-4)

| Band | Score |
|---|---|
| **STRONG** | ≥ 0.70 |
| **MODERATE** | 0.45 – 0.70 |
| **WEAK** | < 0.45 |

### 4.5 Suppressing insignificant levels (SR-10)

A zone is **not published** unless it has:

- at least `min_touches` touches (default **2**) — one touch is not a level, it is
  a turning point
- a score ≥ `min_publish_score` (default **0.30**)

SRS §4.3 explicitly requires avoiding "presenting insignificant levels as major
market zones". Publishing every pivot would do exactly that.

### 4.6 C2 saturates at one ATR — found in implementation, added in 0.2

With `reaction_atr_mult = 1.0`, C2 reaches its ceiling for **any** move away of
one ATR or more — which is most real reactions. The highest-weighted component
(0.30) is therefore close to a two-valued flag rather than a graded measure.

This was pinned as a test before any measurement
(`test_c2_saturates_at_one_atr_with_the_default`), so it is a known property of
the defaults rather than a surprise. §7.3's per-component check is what
determines whether it makes C2 useless — and `docs/13-SR-REPORT.md` §2.1
concludes that it does: C2's apparent signal turns out to be zone *age* leaking
in through the not-yet-finalised case.

---

## 5. Zone state and lifecycle (SR-7, SR-9, SR-12)

### 5.1 Touch

A touch is recorded when a bar's range enters the zone:

```
touch ⟺ bar.low ≤ zone.upper AND bar.high ≥ zone.lower
```

Consecutive bars inside the zone count as **one** touch, not one per bar —
otherwise a slow drift through a zone would register twenty touches and score as
a wall.

### 5.2 State machine

```
                    ┌──────────┐
                    │  INTACT  │  never closed beyond it
                    └────┬─────┘
            close beyond │ by > break_atr_multiple × ATR
                         ▼
                    ┌──────────┐
                    │  BROKEN  │  SR-7
                    └────┬─────┘
       price returns to  │ the zone from the other side
                         ▼
                 ┌────────────────┐
                 │ ROLE_REVERSED  │  old resistance now support
                 └────────────────┘
```

`break_atr_multiple` default **0.5**. A close marginally past a zone is noise;
requiring a *close* beyond it by a fraction of ATR matches the body-close
convention the ICC research established (`ICC spec` MS-10).

### 5.3 Breakout and rejection detection (SR-9)

| Event | Condition |
|---|---|
| **Breakout** | A close beyond the zone by > `break_atr_multiple × ATR`, from inside or at it |
| **Rejection** | A bar touches the zone and closes back on its original side, having moved away by > `reaction_atr_mult × ATR` |
| **Retest** | A touch on a zone already marked BROKEN |

---

## 6. Multi-timeframe context (SR-6, SR-8, SR-11)

### 6.1 Nearest zones (SR-8)

For a given price, the engine reports the nearest support **below** and nearest
resistance **above**, per timeframe and overall, with distance expressed in **ATR
units** so it is comparable across instruments.

### 6.2 Confluence

When zones from different timeframes overlap, that is stronger than any one of
them. Confluence is reported as a **separate field**, not folded into the score:

```
confluence_count = number of distinct timeframes with a zone overlapping this one
```

Kept separate on purpose. Folding it into the score would double-count the
timeframe weight (C3) and make the score harder to take apart — the opposite of
SR-13.

### 6.3 How the scalper will use it (SRS §6B.2 Step 3)

A momentum signal is **confirmed** when:

| Direction | Requirement |
|---|---|
| BUY | No STRONG resistance within `confirm_atr_distance × ATR` above entry |
| SELL | No STRONG support within `confirm_atr_distance × ATR` below entry |

Default `confirm_atr_distance` = **1.5**, i.e. roughly the stop distance. The
logic is simply: do not buy directly into a wall.

This is the lever Phase 3 identified. At a 1.5R target, breakeven is a 40 % win
rate and the v1 strategy sat at 33–44 %; avoiding entries that run straight into
strong opposing zones is the most plausible way to move that by a few points.
**Whether it actually does is an empirical question**, measured in Phase 4's
report, not assumed here.

---

## 7. Validation — how the scoring gets tested

This is the part that makes the engine honest rather than decorative.

### 7.1 The reaction hit-rate test

For every published zone, over data **after** the zone was formed:

1. Find each approach — price coming within `approach_atr × ATR` of the zone.
2. Classify the outcome:
   - **REACTED** — price turned away by > `reaction_atr_mult × ATR` without closing through
   - **BROKE** — price closed beyond the zone by > `break_atr_multiple × ATR`
3. `hit_rate = reacted / (reacted + broke)`

### 7.2 The falsifiable claim

**Hit rate must increase with score.** Zones are bucketed by score and the hit
rate reported per bucket:

| Score bucket | Expected hit rate if scoring works |
|---|---|
| 0.0 – 0.3 | lowest |
| 0.3 – 0.5 | ↑ |
| 0.5 – 0.7 | ↑ |
| 0.7 – 1.0 | **highest** |

If the hit rate is flat across buckets, **the score does not predict anything**
and will be reported as such. The weights in §4.3 would then be unjustified and
the engine should not be used for confirmation.

> **This is what happened.** The rate did not come out flat — it came out
> *falling*. See `docs/13-SR-REPORT.md` §0.

#### ⚠️ §4.5 conflicts with this test — found by running it, added in 0.2

§4.5 suppresses any zone scoring below 0.30, which is **exactly** the bottom
bucket above. Against published zones that bucket is always empty, so the test
can only discriminate within a band that already passed a score filter.

The validation therefore runs in two modes, and the report gives both:

| Mode | Question it answers |
|---|---|
| `--include-unpublished` | Does the score rank zones **at all**? |
| default (published only) | Do the zones we would **act on** differ by score? |

Reporting only the second would hide that the publish filter, not the score, is
doing whatever selection happens.

### 7.3 Secondary checks

| Check | Why |
|---|---|
| **Per-timeframe hit rate** | Tests the §4.2 weights. Do H4 zones really react more than M1? |
| **Per-component correlation** | Which of C1–C5 actually carries the signal? A component with no correlation should be dropped, not kept for tidiness. |
| **Causality** | Replay bar by bar; a zone's score at bar *i* must not change when later bars arrive (risk S-2) |
| **Role-reversal rate** | How often does broken resistance actually become support? |

### 7.4 Honest reporting

Same standard as `11-BACKTEST-REPORT.md`:

- Zone counts and approach counts stated prominently — a hit rate from 5
  approaches is not a measurement
- Confidence intervals, or an explicit note that the sample is too small
- **If the scoring does not predict reactions, that is the finding and it gets
  reported**

### 7.5 The absolute hit rate is not interpretable — added in 0.2

"Reacted" (1.0 × ATR away) and "broke" (close 0.5 × ATR beyond) are different
magnitudes, so **50 % is not a null hypothesis**. Varying the thresholds moves
the measured rate between 36 % and 87 % on the same data.

Only *relative* comparisons — between score buckets, touch counts or timeframes,
all computed under identical thresholds — carry meaning. The report states this
before quoting any rate, and backs it with a six-way robustness table
(`docs/13-SR-REPORT.md` §4.2).

---

## 8. Parameters

| Parameter | Default | Status |
|---|---|---|
| `pivot_strength` | 3 | Proposed; drives the confirmation lag |
| `cluster_atr_multiple` | 0.50 | Proposed |
| `edge_atr_multiple` | 0.15 | Proposed |
| `atr_period` | 14 | SRS §3.2 |
| `touch_saturation` | 5 | Proposed |
| `reaction_atr_mult` | 1.00 | Proposed |
| `recency_halflife_bars` | 200 | Proposed |
| `maturity_saturation_bars` | 500 | Proposed |
| `break_atr_multiple` | 0.50 | Proposed |
| `approach_atr` | 0.50 | Proposed |
| `min_touches` | 2 | Proposed (SR-10) |
| `min_publish_score` | 0.30 | Proposed (SR-10) |
| `confirm_atr_distance` | 1.50 | Proposed (§6.3) |
| `reaction_window_bars` | 20 | **Added in 0.2** — C2 needs a horizon to be finalisable at all; it was missing from 0.1 |
| `max_zones` / `prune_broken_after_bars` | 200 / 2000 | **Added in 0.2** — bookkeeping bounds, not analysis; only BROKEN untouched zones age out, and drops are counted and reported |
| Weights `w1…w5` | 0.25 / 0.30 / 0.20 / 0.15 / 0.10 | Proposed (§4.3) — **measured useless or inverted**, `13-SR-REPORT.md` §2 |
| Timeframe weights | §4.2 | **Hypothesis, tested in §7.3** — direction confirmed, magnitude ~2.5 pp not 4× (`13-SR-REPORT.md` §3) |

Every one is a starting point. None is a finding.

Measured in 0.2: `pivot_strength` 3 versus 5 changes the freshness effect by
0.1 pp, so the engine is insensitive to it in the range tried. That is useful
calibration evidence for the ICC analyzer, whose gap **G-1** is exactly this
parameter.

---

## 9. Requirement coverage

| ID | Requirement | Where |
|---|---|---|
| SR-1 | Significant swing highs/lows | §2 |
| SR-2 | Repeated price reactions | §4.1 C1, §5.1 |
| SR-3 | Zones not lines | §3 |
| SR-4 | Strong / moderate / weak | §4.4 |
| SR-5 | Number **and quality** of reactions | §4.1 C1 + C2 |
| SR-6 | Timeframe importance | §4.2, §6 |
| SR-7 | Broken levels, role reversal | §5.2 |
| SR-8 | Nearest support/resistance | §6.1 |
| SR-9 | Breakout and rejection | §5.3 |
| SR-10 | Suppress insignificant levels | §4.5 |
| SR-11 | M1/M5/M15/H1/H4, higher gives context | §1, §6 |
| SR-12 | Boundaries, origin, score, history, last test, state | §3, §5 |
| SR-13 | **Transparent, documented scoring** | §4 — components stored individually |
| SR-14 | Scoring methodology was outstanding | **Closed by this document** |

---

## 10. Approval

The 0.1 approval list is kept below as written. The last box is the one the data
ticked, so the first three are now moot — there is no point approving weights
for a score that will not be used.

- [ ] The five scoring components (§4.1) measure what you would expect "zone strength" to mean
- [ ] The weights (§4.3) are acceptable as a starting point
- [ ] The §6.3 confirmation rule — "do not buy into a wall" — is the right way to feed the scalper
- [x] You accept that the honest outcome may be **"the score does not predict reactions"**, in which case the engine will not be used for confirmation
      — **this is the outcome.** `docs/13-SR-REPORT.md` §0.

**The decision that now needs your approval** is `docs/13-SR-REPORT.md` §5.3:
whether to replace the score with a freshness measure (option A, recommended),
drop scoring entirely (option B), or keep §4 unused (option C).

Option A reverses the premise of **SR-2 and SR-5**, which are approved
requirements, so it is not being applied unilaterally (rule §11.18).
