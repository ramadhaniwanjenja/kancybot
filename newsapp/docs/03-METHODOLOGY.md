# How a signal is decided

## Timing

| When | What happens |
|---|---|
| Release − 6 h | Research starts (users get "AI research in progress" if that setting is on) |
| Release − 6 h + ~1 min | The signal is published: **BUY or SELL**, confidence %, expected move type |
| Release − 1 min | The trader enters (this is what the app is designed around) |
| Release + 2 h 15 min | The outcome is recorded: gold from **just before the release** to **2 h after** |

Every 5 minutes the scheduler checks for an event inside its 6-hour window with no successful run, and
retries a failed run up to 3 times.

## Step by step

| # | Step | What it does | Code |
|---|---|---|---|
| 1 | Collect | 21 free sources: gold daily and hourly, 15 confirming markets, BLS data, the consensus feed, the Cleveland Fed nowcast, official schedules. Each is timestamped and marked ok/failed | `pipeline.collect()` |
| 2 | Validate | Gold missing, or older than 72 h → research **FAILED**, nothing published. Any other source missing → its check is skipped and the report says so. Nothing is ever filled in | `analyse()` |
| 3 | Expectations | Consensus forecast vs previous print vs 6-month average | `frameworks.py` |
| 4 | Economics | What a hot or cool print means for the Fed, yields and the dollar | `frameworks.py` |
| 5 | Gold now | Trend vs the 50-day average, 20-day support and resistance, volatility regime | `analyse()` |
| 6 | **The 16 checks** | Each measured fact from the week before votes UP or DOWN (see below) | `features.reversal_votes()` |
| 7 | **Direction** | More UP votes → **BUY**, more DOWN → **SELL**, a tie → BUY (gold rose on 53% of release days) | `analyse()` |
| 8 | **Confidence** | The measured hit rate of *this* call (event type + direction) on past releases, adjusted toward 50% for sample size | `study.signal_rule()` |
| 9 | **Move type** | Sustained / wick / choppy, from past release days of the same type in the same volatility regime, plus the typical $ range and spike | `_move_outlook()` |
| 10 | Entry advice | Don't chase if gold already ran more than the usual first-hour move; the typical spike against you; when the signal stops applying | `analyse()` |
| 11 | Warnings | Weak agreement (≤ 2 votes apart), extreme volatility, stale data, already priced in, and **always** the record at the real entry | `analyse()` |
| 12 | Record | Outcome 2 h after the release, and whether BUY/SELL was right | `service.record_outcomes()` |

## The 16 checks, and why they are read "backwards"

| Group | Checks |
|---|---|
| Gold itself | 5-day return; distance from the 50-day average |
| Dollar | Dollar index, EUR/USD, USD/JPY (5 days) |
| Rates | 10-year yield (5 d), 3-month bill (20 d), Fed funds futures implied rate (20 d), 2-year note futures (5 d) |
| Inflation | TIP vs IEF breakeven proxy (5 d), the last print vs its 6-month trend, Cleveland Fed core-CPI nowcast vs last month |
| Related markets | Silver, gold miners (GDX), crude oil, S&P 500 (5 days) |

The textbook says, for example, "dollar up → gold down". On **release days** since 2010 that textbook
reading was right only **46%** of the time. The *opposite* reading was right **54%** (57.5% since 2018):
gold has tended to **undo the previous week's pressure when the news hits**. So each check votes the way
gold actually reacted. The report lists each fact in plain words, for example *"US dollar index rose 1.1%
this week"*, under "Checks pointing UP".

## The confidence number

```
confidence = (right calls + 10) / (all calls + 20)
```

Example: NFP BUY was right on 62 of 106 past NFP releases where the rule said BUY.
(62 + 10) / (106 + 20) = **57%**. The "+10 / +20" pulls small samples toward 50%, so a lucky streak in a
few cases cannot show as 80%. The % is shown as it is, **even below 50%**. For example PPI SELL shows
**46%**, and the app adds "this call has been wrong more often than right".

## What the % does NOT cover

It is measured on **release day close vs the previous close**. That is 16 years of daily data, which is
long enough to measure. Your trade is entry **1 minute before** the news. For that window only 2 years of free
hourly data exist (82 releases). There the rule was right **54% after 1 hour** and **50% after 4 hours**,
which is no better than a coin flip with this sample. The app states this on every signal.

## The statistical model (kept for research)

A walk-forward logistic regression (refit each January, tested 2015–2026) is still run and tracked. Out of
sample it scored **50.0%** with all 10 core inputs, **47.9%** with all 21 inputs, and **51.0%** as
gradient boosting. None beat a coin flip, so the model **does not decide** signals. Its probability is shown
under *Track record*, and each outcome records whether it was right (`shadow_correct`), so it is
re-tested as data accumulates.

## Keeping it honest over time

* Re-run `python -m gna.research.study` monthly. Every confidence % and move profile is recomputed from
  the latest data, and the app shows the new numbers from the next signal on.
* Every published signal gets an outcome. **History → Performance** in the app shows the live record.
* Nothing in a report is invented. A missing number is shown as "not available".
