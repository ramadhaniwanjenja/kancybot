# ICC 15-minute study scripts (docs/19-ICC-15M-STUDY.md)

Research scripts as they were run on 2026-12-15. They read:

- the Exness MT5 history export (`.../MQL5/Files/goldai_history`, gold / USTEC / USOIL);
- Binance BTCUSDT 15m monthly files from data.binance.vision, unzipped into `binance/`;
- optionally Dukascopy minute files (`duka.py`, very slow: the site throttles).

Set `ICC15_DATA` to the folder holding `binance/` (and `duka/`), and `GOLDAI_HISTORY` if the MT5 export
is elsewhere. Run from `python/` with the repo venv:

```
cd python && ../.venv/bin/python3 ../research/icc15/study15.py    # baseline + one twist at a time (train)
../.venv/bin/python3 ../research/icc15/combo15.py                 # combinations, train then test
../.venv/bin/python3 ../research/icc15/study41.py                 # 1-hour chart: stop at the end of the correction
../.venv/bin/python3 ../research/icc15/final15.py                 # per market / window, and the late-entry cost
../.venv/bin/python3 ../research/icc15/parity.py                  # the app's scanner reproduces the study
```
