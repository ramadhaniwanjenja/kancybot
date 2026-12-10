# Economic News Engine — Technical Specification

Version 0.1 · 2026-12-10 · **Written before implementation** (dev rule §11.3)

Module 3 of three. Covers **NW-1 … NW-10** from `docs/01-SRS-ANALYSIS.md` §3.6
and SRS §5.

**This module never places a trade.** Your clarification is explicit: it "may
inform them; may never execute on its own". It has its own ON/OFF and runs even
when both trading modules are off (NW-10).

---

## 0. The split this module has to make, and why

The SRS asks for two very different things, and they have very different
evidence requirements:

| | What it needs | Buildable now? |
|---|---|---|
| **Blackout enforcement** (NW-6…NW-10) | Event *times* only | ✅ **Yes, fully** |
| **Calibrated scenario probabilities** (NW-2…NW-5) | Years of forecast-vs-actual history | ❌ **No — we have none** |

So the module ships in two clearly separated halves, and the second one
**refuses to emit a probability it cannot justify**.

That refusal is not a shortcut. It is what NW-5 and conflict **C-10** already
require:

> "Probabilities calibrated against historical data where possible; **never
> presented as guaranteed**." (NW-5)
>
> "Without a defined, calibrated basis these become decorative numbers — which
> §5.3 itself forbids. I will not emit a number I cannot justify; I will
> instead emit component sub-scores plus an explicit calibration status."
> (C-10, resolved 2026-12-09)

A scenario engine that prints "68 % bullish" from no data is worse than one that
prints "UNCALIBRATED — direction only", because the first invites you to size a
position on it.

---

## 1. Scope

| | |
|---|---|
| Events | **Exactly** CPI, PPI, NFP, FOMC (NW-1). Nothing else is monitored |
| Currency | USD events only — the four instruments are all USD-quoted |
| Data source | MT5's own economic calendar, exported by a script (ADR-009), with BLS/FRED as a later cross-check |
| Trades | **None, ever.** No order path exists in this module |
| ON/OFF | Independent; runs while scalping and ICC are off (NW-10) |

---

## 2. The event model

### 2.1 ⚠️ `available_at` is not the event time

The same causality rule as everywhere else in this project (risk S-2), and it
bites harder here because news data is **revised**:

| Field | Meaning |
|---|---|
| `event_time` | When the release happens |
| `available_at` | When *this version of the record* became knowable |

A CPI print revised three weeks later must not be visible to a decision made on
release day. The MT5 calendar carries a `revision` counter precisely because
earlier values get superseded, and a backtest that reads the revised figure is
reading the future.

So every stored value carries its revision, and queries are
**as-of** queries. `test_news_calendar.py` asserts that a later revision is
invisible to an earlier timestamp.

### 2.2 Sentinel handling

MT5 reports unset numeric fields as `LONG_MIN`, and all values are scaled by
10⁶. Treating `LONG_MIN` as a number yields −9.2 × 10¹² as a "forecast", which
would sail through any range check and corrupt every surprise calculation. The
loader therefore maps the sentinel to `None` and the spec names it here because
it is the single most likely silent bug in this module.

---

## 3. Blackout enforcement — the half that protects money

### 3.1 Windows

| Rule | Default | Requirement |
|---|---|---|
| Stop opening new positions before an event | **30 minutes** | NW-6 |
| Keep managing and protecting open positions | always | **NW-7** |
| Wait after release before resuming | **15 minutes** | NW-8 |
| Re-check spread and volatility before resuming | required | NW-8 |
| FOMC **statement** window | 30 min before / 60 min after | NW-9 |
| FOMC **press conference** window | separate, 30 / 90 min | **NW-9** |

NW-9 exists because the statement and the press conference are different events
30 minutes apart, and the conference routinely moves gold more than the
statement did. One combined window either under-covers the conference or
over-blocks the whole afternoon.

### 3.2 The state machine

```
  CLEAR ──── within 30 min of an event ────▶ BLACKOUT_PRE
                                                  │
                                            event fires
                                                  ▼
                                            BLACKOUT_POST
                                                  │
                             post-wait elapsed AND spread/volatility normal
                                                  ▼
                                               CLEAR
```

**`BLACKOUT_*` blocks entries only.** It never blocks an exit, a stop, a
drawdown halt or the kill switch. Same asymmetry as the scalper's minimum hold
(`scalper-v2-spec.md` §5), and for the same reason: a risk control that can
delay limiting a loss is not a risk control.

### 3.3 What happens if the calendar is missing or stale

**Fail closed on data age, open on absence.** Stated explicitly because the two
cases need opposite answers:

| Situation | Behaviour | Why |
|---|---|---|
| No calendar loaded at all | Entries **allowed**, status reported as `NO_DATA` | A module that is off must not silently halt trading |
| Calendar loaded but older than `max_calendar_age_hours` (default 48) | Entries **blocked**, status `STALE` | A stale calendar looks clear precisely because it has no upcoming events in it |

The second row is the dangerous case and the one a naive implementation gets
wrong: an empty "upcoming events" list reads identically whether there are no
events or the data simply ends.

---

## 4. Scenarios — the half that cannot be calibrated yet

### 4.1 What is emitted

Per NW-4, for each monitored event:

| Field | Source |
|---|---|
| Event, datetime, previous, forecast | Calendar |
| Bullish / bearish / neutral **gold** scenarios | Direction from the USD relationship (§4.2) |
| Scenario **probabilities** | **`None` until calibrated** (§4.3) |
| `calibration_status` | `UNCALIBRATED` / `CALIBRATED` / `INSUFFICIENT_DATA` |
| `data_quality` | Field completeness and calendar age |
| Explanation | The reasoning, in plain words |

### 4.2 Direction is a documented relationship, not a prediction

The sign is a stated economic relationship, which is a different kind of claim
from a probability:

| Surprise | USD | Gold | Confidence in the *sign* |
|---|---|---|---|
| CPI above forecast | stronger | **bearish** | High — rate-expectation channel |
| CPI below forecast | weaker | bullish | High |
| NFP above forecast | stronger | bearish | Moderate — wage/participation detail often dominates |
| PPI above forecast | stronger | bearish | Moderate — weaker transmission than CPI |
| FOMC more hawkish | stronger | bearish | High |

These are directions, labelled with how much the direction itself is trusted.
**No magnitude and no probability is attached**, because neither can be
justified from zero historical samples.

### 4.3 Calibration, and the bar it has to clear

Probabilities stay `None` until **all** of these hold:

1. ≥ 30 historical releases per event type with forecast *and* actual recorded
2. A measured reliability curve — when the engine says 60 %, roughly 60 % happen
3. The curve measured **out-of-sample**, as in `11-BACKTEST-REPORT.md` and
   `14-SR-FRESHNESS-REPORT.md`

Until then `calibration_status` is `UNCALIBRATED` and any UI must render the
scenario **without a percentage**. The engine refuses at the type level rather
than relying on the caller: there is no field to put an uncalibrated number in.

Note the precedent this follows. The S/R score tried the opposite order —
invent a number first, validate later — and it was falsified
(`13-SR-REPORT.md`). The replacement works *because* its number is a measured
rate (`14-SR-FRESHNESS-REPORT.md`). News probabilities get the same treatment
from the start.

---

## 5. Parameters

| Parameter | Default | Status |
|---|---|---|
| `pre_event_minutes` | 30 | **SRS §5.4** |
| `post_event_minutes` | 15 | Proposed |
| `fomc_statement_pre` / `post` | 30 / 60 | Proposed |
| `fomc_conference_pre` / `post` | 30 / 90 | Proposed (NW-9) |
| `max_calendar_age_hours` | 48 | Proposed (§3.3) |
| `resume_requires_spread_check` | true | NW-8 |
| `min_calibration_samples` | 30 | Proposed (§4.3) |
| `monitored_events` | CPI, PPI, NFP, FOMC | **NW-1, exactly these** |

---

## 6. Validation

| Check | How |
|---|---|
| Blackout windows fire at the right minute | Property test over synthetic event times |
| Entries blocked, exits never | Explicit asymmetry test (§3.2) |
| FOMC statement and conference tracked separately | Both windows asserted independently |
| Stale calendar blocks; absent calendar does not | Both rows of §3.3 asserted |
| Revisions are invisible before `available_at` | As-of query test (§2.1) |
| `LONG_MIN` becomes `None` | Loader test (§2.2) |
| Probabilities are absent while uncalibrated | Type-level — there is no field to set |
| Module runs with trading off | NW-10 test |

**Exit gate (roadmap):** blackout behaviour verified against historical event
times; probability calibration measured *or honestly reported as uncalibrated*;
news engine proven to stay up while scalping is paused.

The middle clause will be satisfied by the **honest** branch. That is the
roadmap's own wording, not a concession.

---

## 7. Approval

- [ ] §0's split — blackout now, probabilities only when calibrated
- [ ] §3.3's asymmetry — stale calendar blocks, absent calendar does not
- [ ] §4.3's bar for emitting any probability at all
- [ ] That the delivered scenarios will show **no percentage** until real
      calendar history is exported and measured
