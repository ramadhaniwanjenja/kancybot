# Feasibility study: can gold's direction be predicted 2 hours before NFP, CPI, PPI and FOMC?

Run 2026-12-15 · reproduce with `python -m gna.research.study` and `python -m gna.research.robustness`
(from `newsapp/backend`). Results file: `backend/gna/data/study_results.json`.

## Answer

**No, not with any method tested here, on free data.** Out of sample (2015 to 2026, 517 releases), the model
picked gold's direction **50.1%** of the time. Always guessing "up" would have scored **54.2%**. Its most
confident calls did worst (47%). No event type passed validation.

So the app's engine is set to say **NO TRADE** for every event, and it explains why. It still does the full
research for every release: expectations, scenarios, gold context, factors each way, risks and sources.
It also keeps a private ("shadow") record of the model's lean, so the gate can open later **if** forward
results prove skill. Nothing in the app shows a percentage that hasn't been measured.

This is the answer SRS §5.2 asks for: *"insufficient historical validation → NO TRADE"* and *"never force
a BUY or SELL signal."*

## Data

| What | Source | Span |
|---|---|---|
| Release dates | BLS archives (NFP, CPI, PPI), Federal Reserve calendars (FOMC) | 2010-01 → 2026-12, **740 events** |
| Gold | COMEX gold futures `GC=F` (Yahoo, free) daily; hourly for the last ~2 years | 2009 → today |
| Dollar, yields, stress | DXY, 10-year (^TNX), 3-month T-bill (^IRX), VIX (Yahoo) | 2009 → today |
| Economic prints | BLS public API v1 (core CPI, PPI final demand, payrolls) | 2008 → today |

732 events had a gold outcome. Gold closed up on 53.4% of release days.

## Method

* **Outcome:** gold's close on the release day vs the previous close (the daily study). Also checked on the
  window the app actually signals, **T−2h → T+2h**, from hourly bars (last 82 releases).
* **Features (10), all known before the release.** Gold 5- and 20-day return, distance from the 50-day
  average, 20-day volatility, DXY 5-day return, 10-year yield 5-day change, 3-month yield 20-day change,
  VIX level, how hot the last print of that event's data ran vs its 6-month trend, and gold's reaction to
  the previous release of the same event. Plus the event type.
  * Leakage test: `tests/test_events_and_features.py::test_features_never_see_release_day_or_later`
    multiplies every price on and after the release day by 50 and asserts no feature changes.
* **Model:** L2-regularised logistic regression (deliberately small: about 45 releases a year).
* **Walk-forward:** refit every January on all earlier years, predict that year only. Test years 2015–2026.
  Chronological; nothing is shuffled.
* **Validation gate (per event type):** the model must beat the no-skill forecast on Brier score
  **and** its hit rate must have under a 1.25% chance of arising by luck (5% split four ways, Bonferroni,
  because four event types are tested).

## Results (out of sample, 2015–2026)

| Event | n | Accuracy | Always-majority | Brier | Brier (no skill) | Log loss | Log loss (no skill) | p (luck) | Validated |
|---|---|---|---|---|---|---|---|---|---|
| NFP  | 139 | 55.4% | 51.8% | 0.2382 | 0.2498 | 0.666 | 0.693 | 0.117 | no |
| CPI  | 141 | 51.8% | 59.6% | 0.2639 | 0.2471 | 0.724 | 0.687 | 0.368 | no |
| PPI  | 142 | 42.3% | 49.3% | 0.2792 | 0.2502 | 0.755 | 0.694 | 0.973 | no |
| FOMC |  95 | 51.6% | 56.8% | 0.2601 | 0.2468 | 0.714 | 0.687 | 0.419 | no |
| **All** | **517** | **50.1%** | **54.2%** | 0.2605 | 0.2486 | 0.715 | 0.690 | 0.500 | — |

Precision for "up" calls 53.3%, recall 63.2% (all events).

NFP is the only event where the model beat no-skill on Brier (+4.7% skill). At 55.4% on 139 releases, that
would happen by luck 12% of the time, so it does not pass. It is the one to watch in forward tracking.

**Confidence calibration: inverted.**

| Model said P(up) | Times | Gold actually rose |
|---|---|---|
| ~0.33 | 39 | 56% |
| ~0.43 | 63 | 60% |
| ~0.48 | 83 | 52% |
| ~0.53 | 105 | 57% |
| ~0.58 | 112 | 55% |
| ~0.67 | 115 | 49% |

When the model was most sure gold would rise, it rose least often. **Any confidence percentage built on
this model would be misleading.** That is why the app shows none.

**Selective calls:** keeping only calls where the model was ≥10 points from 50% (30% of events) gave 47.4%
accuracy. Being pickier makes it worse.

**On the window the app actually uses (T−2h → T+2h, 82 releases):** 48.8%.

**Year by year:** 2015 51% · 2016 57% · 2017 42% · 2018 52% · 2019 50% · 2020 52% · 2021 56% · 2022 52% ·
2023 47% · 2024 43% · 2025 53% · 2026 47%.

**Do release days even move gold more?** Average absolute daily move on release days was 0.77% vs 0.78% on
other days. In daily data, these four events are not unusually big days for gold. The action is mostly in
the first minutes, which daily bars average away.

## Robustness: other models (declared before seeing their results)

| Approach | Accuracy | n | p (luck) |
|---|---|---|---|
| Always "up" | 54.3% | 516 | 0.029 |
| Gold 5-day momentum | 49.0% | 516 | 0.69 |
| Gold 5-day reversal | 50.6% | 516 | 0.41 |
| Gold 20-day momentum | 48.4% | 516 | 0.77 |
| Dollar fell → gold up | 41.1% | 516 | 1.00 |
| 10-year yield fell → gold up | 50.0% | 516 | 0.52 |
| Previous same-event reaction repeats | 50.2% | 516 | 0.48 |
| Hot data trend → gold down | 47.7% | 516 | 0.86 |
| Logistic, stronger regularisation (C=0.01) | 50.8% | 516 | 0.38 |
| Logistic, weaker (C=1) | 49.4% | 516 | 0.62 |
| Logistic, one model per event | 48.1% | 516 | 0.82 |
| Gradient boosting (depth 2) | 52.3% | 516 | 0.16 |

Nothing beats "always up", which simply reflects gold's 2015–2026 bull market and is not a news signal.

### One anomaly, reported as a hypothesis, not a finding

"Dollar fell → gold up" scored 41%, so its reverse ("dollar **rose** over the past week → gold up on the
release day") scored **58.7%**. That held in 10 of 12 years, and on ordinary days the same rule scores
50.6%. I checked it because it looked odd:

* It was found **after** looking at about 11 rules, so its true significance is weaker than it looks.
* On the window the app would actually signal (**T−2h → T+2h**), it scored **48.1%** on 82 releases.
  Much of the daily effect seems to happen before the signal time (overnight), when you could not act on it.

So it is **not** used for signals. A possible explanation: the dollar rallies into the release, then
positioning unwinds ("buy the rumour, sell the fact"). It is written down here so it can be tested on
**future** releases only. That is the only honest test left.

## Known limitations

1. **No historical consensus forecasts.** Free sources only give consensus for the current week. So the
   study cannot measure surprises (actual − forecast), which is what really moves gold. But the signal is
   made *before* the actual is known, so a surprise is unknowable at signal time anyway. Predicting its
   sign is what this study tested and could not do.
2. **Revised economic data.** BLS's API serves today's revised history, not what was known on each date.
   This *helps* the model (mild look-ahead), and it still showed no skill.
3. **Futures, not spot.** `GC=F` has a small premium over spot XAUUSD, which does not change direction.
4. **Daily resolution.** Only about 2 years of free hourly data exist, so the T−2h window was checked on 82
   releases only.
5. **One model family.** More complex models were not tried on purpose: with about 45 events a year they
   would overfit, and a search over many models makes a lucky result likely.

## What happens next (built in)

* Every release gets a full research report and a **shadow** model lean. ~3 hours later the actual gold
  move is recorded against both.
* After enough **forward** releases (aim: 40+ per event type, about a year), re-run the study including them.
  An event type only becomes "validated" if it passes the same gate. Then, and only then, BUY/SELL can
  appear, with a confidence equal to the hit rate **measured** at that confidence level.
* The admin dashboard shows the forward tally under Signals and Overview.
