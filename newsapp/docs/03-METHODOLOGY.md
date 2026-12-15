# Forecasting methodology

## What is being predicted

*Will gold be higher 2 hours after the release than at the signal time (2 hours before)?* A yes/no question
per release. The daily study uses the release-day close vs the previous close as a 16-year proxy, because
only ~2 years of free hourly gold data exist.

## Why this is hard (and what the evidence says)

At T−2h the actual number is unknown. Gold reacts to the **surprise** (actual minus consensus), and the
consensus is by definition the market's best guess. So predicting direction before the release means
predicting the surprise's sign, plus how gold will interpret it. Markets are built to make that a coin flip.
The study (`05-STUDY-REPORT.md`) confirms it with this data: 50.1% out of sample.

## Pipeline (SRS §11)

| # | Step | Implementation |
|---|---|---|
| 1 | Data collection | `pipeline.collect()`: every source timestamped and status-tagged |
| 2 | Data validation | freshness checks; FAILED if gold is missing; "not available" if anything else is |
| 3 | Economic analysis | `frameworks.py`: per-event components and transmission to rates and the dollar |
| 4 | Event-specific forecasting | features include that event's own data trend; one model with event effects (per-event models were tested and were worse) |
| 5 | Gold market analysis | trend, 20-day support/resistance, volatility regime, DXY, yields, VIX |
| 6 | Historical patterns | the previous same-event reaction, and the walk-forward record per event type |
| 7 | Scenarios | bullish / bearish / mixed, tied to the consensus figure |
| 8 | Contradiction check | factors split into up vs down; validation record; "priced in?"; what could make it wrong |
| 9 | Probability calibration | only via the measured out-of-sample hit rate (`Gate`) |
| 10 | Final decision | rule list in `01-ARCHITECTURE.md` §Stage F |
| 11 | Report generation | structured JSON shown by the app in expandable sections |
| 12 | Performance recording | `Outcome` rows ~2 h after each release: decision correctness and shadow-model correctness |

## Validation rules

* Chronological walk-forward only: refit each January, test that year. Training, validation and test never
  overlap in time.
* Per event type: NFP, CPI, PPI and FOMC are scored separately.
* Metrics: directional accuracy, precision/recall, Brier score and log loss vs a no-skill forecast
  (training-period base rate), a calibration table, selective accuracy at several confidence margins, a
  binomial p-value, and year-by-year (regime) accuracy.
* Gate: Brier better than no-skill **and** p < 0.05/4. The 4 is a Bonferroni correction for four event types.
* Confidence shown to users = measured hit rate at the publishing margin. The admin minimum can only raise
  the bar.

## How it improves over time

Each published report stores the model's lean (`signals.model_p_up`), and each outcome stores whether that
lean was right (`outcomes.shadow_correct`). Re-running `python -m gna.research.study` adds the new year
to the walk-forward. The gate opens for an event type only when the full out-of-sample record passes.
Upgrading the data (historical consensus, spot XAUUSD minute bars, ALFRED vintages) slots into
`features.py` without touching the app.
