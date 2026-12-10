# Running the Support & Resistance report — step by step

**Time: about 8 minutes.** Nothing to install, nothing to run in MetaTrader 5, and
**no trading of any kind** — this reads the history you already exported and
prints numbers.

This is the command behind [`docs/14-SR-FRESHNESS-REPORT.md`](../14-SR-FRESHNESS-REPORT.md)
(and, with `MODEL=composite_v1`, behind [`13-SR-REPORT.md`](../13-SR-REPORT.md)).
Run it to check those numbers yourself, or after any change to the S/R code.

---

## What you need

Just the history folder you exported in Phase 1 — the one with `manifest.json`
and the 24 CSV files in it:

```
goldai_history/
├── manifest.json
├── XAUUSDm_M1.csv
├── XAUUSDm_M5.csv
└── ... (24 files total)
```

If you do not have it, or deleted it, re-export it first:
[`running-historyexport.md`](running-historyexport.md).

---

## Step 1 — open a terminal in the project folder

```bash
cd ~/projects/KancyGold
```

## Step 2 — run the report

Replace the path with wherever your `goldai_history` folder actually is:

```bash
make sr-report HIST=~/Downloads/goldai_history
```

**It will look frozen for several minutes.** That is normal — it is replaying
about 180,000 bars one at a time, four symbols across four timeframes. Output
appears per symbol as each finishes, so you will see progress.

If you want a quick 20-second check that it runs at all before committing to the
full pass, do one timeframe:

```bash
make sr-report HIST=~/Downloads/goldai_history TF=H4
```

---

## Step 3 — read the output

You will get one block per symbol and timeframe, then two summaries. The block
looks like this:

```
XAUUSDm  M15
--------------------------------------------------------------------
  bars   22,270   zones  1,040   pruned  2,877   approaches  4,438
  score range 0.310 to 0.920   zones measured: all, incl. unpublished
  resolved  4,438   unresolved      0 (0%)   overall hit rate   54.0%

  score bucket     reacted    broke  unresolved   hit rate   95% CI
  0.0-0.3             ...
```

(That is the real gold M15 block from the run behind the report, so your numbers
should match it exactly.)

What each thing means:

| Term | Meaning |
|---|---|
| **zone** | A price area built from clustered swing highs or lows |
| **approach** | Price came close to a zone — one "test" of that level |
| **reacted** | Price turned away from the zone |
| **broke** | Price closed straight through it |
| **unresolved** | Neither happened before the time limit ran out |
| **hit rate** | `reacted / (reacted + broke)` — how often the level held |
| **95 % CI** | The range the true rate is probably in. **A wide range means a small sample. Do not trust a hit rate with a wide CI.** |

At the bottom you get the verdict block, which answers the one question the whole
exercise exists for: *does a higher score mean the level holds more often?*

Since 2026-12-10 the default scorer is **V2 freshness**, so you should see a
**positive** correlation of roughly `+0.14` and bands that behave as named:

```
  STRONG >=0.65   predicted 69.2%   actual ~68.9%
  MODERATE        predicted 55.6%   actual ~55.7%
  WEAK            predicted 50.0%   actual ~49.9%
```

To see the **old, falsified** model instead — the one
[`13-SR-REPORT.md`](../13-SR-REPORT.md) is about — add `MODEL=composite_v1`:

```bash
make sr-report HIST=~/Downloads/goldai_history MODEL=composite_v1
```

That one gives a **negative** correlation of about `-0.107`, which is the
correct expected output for it: high-scoring zones held *less* often. It is kept
only so that report stays reproducible.

If you see something very different from either, something changed in the code —
that is worth telling me about.

## Checking the calibration yourself

The V2 score is a fitted number, so the honest test is whether it holds up on
data it was never fitted to:

```bash
make sr-calibrate HIST=~/Downloads/goldai_history
```

This fits on the first 70 % of the history and tests on the last 30 %. Look at
the **OUT-OF-SAMPLE** block: predicted and actual should agree to about a
percentage point. It ends by printing the calibration as code and telling you
whether what is shipped still matches what it just measured.

---

## Why one number looks odd on purpose

Near the top you will see:

```
Zone set      : ALL zones including §4.5-suppressed ones
```

The engine normally hides weak zones so it does not clutter a chart with
meaningless levels. But the test needs weak zones to compare against — hiding
them would be like testing whether tall people are taller by measuring only
tall people. So the report deliberately includes them.

Drop `--include-unpublished` (run the CLI directly rather than via `make`) to see
only the zones the system would actually act on. The conclusion is the same.

---

## Optional: save the raw records

To get a CSV with one row per approach, for your own poking around in a
spreadsheet:

```bash
make sr-report HIST=~/Downloads/goldai_history DUMP=approaches.csv
```

That writes ~95,000 rows with the score, the raw touch count, each of the five
diagnostic components, the zone bounds and the outcome. This is how the tables
in both reports were produced, so you can check any of them yourself.

---

## Troubleshooting

**`usage: make sr-report HIST=...`**
You left out `HIST=`, or the path has a typo. Use the full path.

**`error: no manifest.json in ...`**
You pointed at the wrong folder. Point at the folder *containing*
`manifest.json`, not at the zip file and not at its parent.

**`../.venv/bin/goldai-sr-report: not found`**
The package needs reinstalling after a code change:

```bash
cd ~/projects/KancyGold/python && ../.venv/bin/pip install -e .
```

**It is taking much longer than 8 minutes**
Add `TF=M15,H1,H4` to skip M5, which is about 70 % of the work. Or cap the data
with the CLI's `--max-bars`.

---

## Safety note

This command only reads files and prints text. It does not connect to MetaTrader
5, it does not connect to your broker, and it cannot place an order. The S/R
engine contains no order-placing code at all.
