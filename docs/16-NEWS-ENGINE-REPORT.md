# Economic News Engine — Implementation Report

Version 1.0 · 2026-12-10 · **Partially blocked on data, and says so**

Implements `docs/specs/news-engine-spec.md`. Module 3 of three. Covers
**NW-1 … NW-10**.

**This module places no trades.** Your clarification is explicit: it may inform
the trading modules and may never execute on its own. There is no order path in
it.

---

## 0. Status in one table

| Half | Requirement | Status |
|---|---|---|
| **Blackout enforcement** | NW-6 … NW-10 | ✅ **Built, tested, and switched OFF** pending real data |
| **Scenario directions** | NW-2, NW-3, NW-4 | ✅ **Built** — direction and confidence-in-the-sign |
| **Scenario probabilities** | NW-5 | ⛔ **Deliberately absent.** No historical releases have been measured |
| Calendar ingestion | ADR-009 | ✅ Built; **needs you to run one script** |

**What you need to do:** run `CalendarExport.mq5` and send me the file —
[`operations/running-calendarexport.md`](operations/running-calendarexport.md),
about 5 minutes. Without it the module has no event times and the blackout stays
off.

---

## 1. The scenario engine emits no percentages, on purpose

NW-5 requires probabilities *"calibrated against historical data where
possible; never presented as guaranteed"*. Conflict **C-10** resolved in advance
what to do when calibration is not possible:

> "I will not emit a number I cannot justify; I will instead emit component
> sub-scores plus an explicit calibration status."

There is no forecast-vs-actual history in this project yet. So every scenario
reports:

```
calibration_status = UNCALIBRATED
probability        = None
display_warning    = "Direction only — no historical releases have been
                      measured, so no probability is given. This is an
                      estimate of which way gold tends to move, not a
                      forecast of whether it will."
```

### 1.1 The refusal is structural, not a convention

A caller cannot produce a percentage from no data even by accident. The only way
to populate `Scenario.probability` is to pass a `SurpriseCalibration`, and
`calibrate_from_history` returns **`None`** — not a caveated object — when
there are fewer than 30 matched releases.

Returning `None` rather than "0.58 (low confidence)" is the deliberate choice:
a caveat is easy to drop on the way to a user interface, whereas a missing
object cannot be rendered.

### 1.2 Why this order, this time

This project has already run the experiment the other way round. The S/R
strength score invented five components and five weights first and validated
later; it was **falsified** ([`13-SR-REPORT.md`](13-SR-REPORT.md)) — it
predicted reactions *backwards*. Its replacement works precisely because the
score *is* a measured rate ([`14-SR-FRESHNESS-REPORT.md`](14-SR-FRESHNESS-REPORT.md)).

News probabilities get that treatment from the start rather than after being
caught.

### 1.3 What *is* emitted

Direction is a different kind of claim from probability, and it is stated as
such — a documented economic relationship with a confidence in the **sign
only**, no magnitude:

| Event | Hot print → gold | Confidence in the sign | Why |
|---|---|---|---|
| CPI | **bearish** | **High** | Clearest rate-expectation channel |
| FOMC statement | **bearish** | **High** | Raises expected rates directly |
| PPI | bearish | Moderate | Feeds CPI with a lag; often discounted |
| NFP | bearish | Moderate | Wage/participation detail frequently dominates the headline |
| FOMC press conference | bearish | Moderate | Can reverse the statement's read entirely |

Plus, per NW-4: event, datetime, previous, forecast, a neutral branch, a
data-quality indicator, and a plain-words explanation for each branch.

The neutral branch says something useful rather than shrugging: an in-line print
usually resolves positioning rather than repricing policy, **but spread still
widens** — which is what the blackout protects against regardless of direction.

---

## 2. The blackout, which is the half that protects money

### 2.1 Windows

| Rule | Default | Requirement |
|---|---|---|
| No new entries before an event | **30 min** | NW-6 (SRS §5.4 states it) |
| Keep managing open positions | always | **NW-7** |
| Wait after release | 15 min | NW-8 |
| Re-check spread/volatility before resuming | yes | NW-8 |
| FOMC **statement** | 30 before / 60 after | NW-9 |
| FOMC **press conference** | 30 before / **90 after** | **NW-9** |

NW-9's separate windows matter in practice: the statement and the conference are
distinct events about 30 minutes apart, and the conference routinely moves gold
more than the statement did. A single combined window either under-covers the
conference or blocks the whole afternoon. Tested independently —
`test_both_are_tracked_independently` asserts the two windows together cover the
afternoon continuously.

### 2.2 ⚠️ Blackouts block entries and never block exits

NW-7 requires open positions to keep being managed and protected throughout. So
`may_open()` and `may_close()` are **separate functions**, and `may_close()`
returns `True` unconditionally — including when the calendar is stale, absent,
or mid-release.

The asymmetry is the same one the scalper's minimum hold needed
(`scalper-v2-spec.md` §5), for the same reason: **a risk control that can delay
limiting a loss is not a risk control.** A single combined gate is how an exit
ends up blocked by news, so there isn't one.

### 2.3 ⚠️ Stale data blocks; absent data does not

The subtle case, and the one a naive implementation gets backwards:

| Situation | Entries | Why |
|---|---|---|
| No calendar loaded | **allowed** (`NO_DATA`) | A module that is off must not silently halt trading |
| Calendar older than 48 h | **blocked** (`STALE`) | A stale calendar has no upcoming events in it, so it **looks clear** |

Both look identical to code that just asks "any events coming up?" — both
return an empty list — and they need opposite answers. Hence an explicit age
check, ordered *before* the event scan, because scanning a stale calendar
returns "nothing upcoming" and would report `CLEAR`.

### 2.4 The post-window starts on schedule, not on data arrival

The post-release window runs from the **scheduled** event time, not from when
the actual value reaches our records. Waiting for the value would leave the
account exposed through exactly the spike the window exists to avoid.

### 2.5 It is switched OFF by default

`BlackoutParams.enabled = False`.

The logic is correct and covered by 70 tests, but it has never run against a
real exported calendar — no window has been checked against an actual CPI
release time. Enabling an unverified gate by default would block your trades for
reasons nobody has confirmed. It turns on after §0's export.

---

## 3. Two bugs this module was built to avoid, and one found while building it

### 3.1 `LONG_MIN` — the sentinel that looks like a number

MT5 reports an unset calendar numeric as `LONG_MIN`, with all values scaled by
10⁶. Divided and stored as a float, that becomes **−9,223,372,036,854.775**
masquerading as a forecast: it passes any range check and silently corrupts
every surprise calculation downstream.

Handled in both places — the MQL5 exporter writes JSON `null`, and the Python
loader maps the sentinel to `None`. The exporter deliberately writes the **raw**
scaled integer rather than a pre-divided float, so the scaling lives in exactly
one place and no rounding step can reintroduce the sentinel.

### 3.2 Revisions are a look-ahead trap

News data is **revised**. A CPI print corrected three weeks later must be
invisible to a decision made on release day — and the revised row looks like a
*better version of the same fact*, which is what makes this easy to get wrong.

Every record carries its `revision` and an `available_at`, and every query is an
as-of query. `latest_known()` on release day returns revision 0; the same call
a month later returns revision 1.

`history()` deliberately does the opposite and uses the final revision, because
calibration is research over completed history where the final figure is
correct. The docstring states that the result must not be fed back into a live
decision.

### 3.3 Found while writing the tests: abbreviations matched inside other words

The event classifier matches published names rather than MT5 event ids, because
ids are not stable across terminal versions or brokers — and an unmatched event
fails *silently*, simply never triggering its blackout.

Brokers publish both `"Consumer Price Index"` and plain `"US CPI YoY"`, so
abbreviations have to match. But a bare substring test is unsafe:

> **"Shi·ppi·ng Index" contains "ppi"** — and would have become a PPI blackout.

That is a gate blocking trades for a reason nobody could find in the logs. Fixed
with word-boundary matching in both the Python classifier and the MQL5 exporter,
and pinned by `test_abbreviations_do_not_match_inside_other_words`.

A second one caught the same way: `JsonTime` emits MT5's `2026.01.13 13:30:00`
format, which uses dots and is **not** ISO-8601 —
`datetime.fromisoformat` cannot read it. A loader that only tried ISO would have
rejected every real export. Now handled, with an explicit test, and an
unparseable timestamp raises rather than silently dating the calendar to 1970.

---

## 4. Test coverage

| Area | Tests |
|---|---|
| `core/calendar.py` + `analysis/news_blackout.py` | **70** |
| `analysis/news_scenarios.py` | **32** |
| **Total suite** | **813 passing**, 6 skipped, ruff + strict mypy clean |

The ones that matter:

| Test | Guards |
|---|---|
| `test_exits_are_never_blocked` | NW-7 — across eight offsets including mid-release |
| `test_exits_are_allowed_even_with_a_stale_calendar` | The asymmetry survives the failure case |
| `test_stale_calendar_blocks_entries` | §2.3's dangerous half |
| `test_absent_calendar_allows_entries` | §2.3's other half |
| `test_a_later_revision_is_not_visible_earlier` | §3.2's look-ahead trap |
| `test_long_min_becomes_none` | §3.1 |
| `test_probabilities_are_absent_without_calibration` | NW-5 |
| `test_too_little_history_returns_none` | `None`, not a caveated number |
| `test_abbreviations_do_not_match_inside_other_words` | §3.3 |

---

## 5. Requirement coverage

| ID | Requirement | Status |
|---|---|---|
| NW-1 | Monitor **exactly** CPI, PPI, NFP, FOMC | ✅ `MONITORED_EVENTS`; everything else is `OTHER` and never triggers a blackout |
| NW-2 | Previous, forecast, actual, surprises, implications | ✅ structure built; **surprise history needs the export** |
| NW-3 | Pre-release output is scenarios, not predicted actuals | ✅ three branches, no predicted actual anywhere |
| NW-4 | Full output contract | ✅ all fields, with `probability = None` |
| NW-5 | **Calibrated probabilities, never guaranteed** | ✅ by **refusal** — see §1 |
| NW-6 | Stop new positions 30 min before | ✅ |
| NW-7 | Keep protecting open positions | ✅ §2.2 |
| NW-8 | Post-release wait, then spread/volatility check | ✅ wait implemented; the re-check is a flag the EA consumes |
| NW-9 | Separate FOMC statement vs press-conference windows | ✅ independently tested |
| NW-10 | News engine runs while scalping is paused | ✅ no coupling to any trading module; `DISABLED` and `NO_DATA` are distinct states |

---

## 6. Phase 6 exit gate

`04-ROADMAP.md` requires:

| Clause | Status |
|---|---|
| Blackout behaviour verified against historical event times | ⏳ **Blocked on the export.** Verified against synthetic times |
| Probability calibration measured **or honestly reported as uncalibrated** | ✅ **Honestly reported as uncalibrated** — the gate's own wording |
| News engine proven to stay up while scalping is paused | ✅ No coupling; tested |

Two of three. The first clause needs five minutes of your time in MetaTrader 5
and nothing else.

Note the middle clause was written with both branches allowed. Taking the honest
branch is compliance, not a concession — and given §1.2's history in this
project, it is the branch that has actually worked.

---

## 7. What is deliberately not built

| Not built | Why |
|---|---|
| BLS / FRED ingestion | ADR-009 lists them as a cross-check on MT5's calendar. Pointless before there is an MT5 calendar to cross-check |
| Automatic trade execution on news | Your clarification forbids it. No order path exists in this module |
| A magnitude estimate ("gold moves $12 on a hot CPI") | Needs the same history the probabilities need. Omitted rather than guessed |
| Sentiment or text analysis of the statement | Not in the SRS. Not inventing scope |
