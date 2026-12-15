import datetime as dt

import numpy as np
import pandas as pd
import pytest

from conftest import hourly
from gna.engine.model import Gate, score, walk_forward
from gna.engine.pipeline import Inputs, Record, ResearchFailed, _move_outlook, analyse
from gna.events import Event, EventType, ny_to_utc

UTC = dt.timezone.utc
EV = Event(EventType.CPI, ny_to_utc(dt.date(2026, 6, 10), 8, 30), "2026-05")
NOW = EV.release_utc - dt.timedelta(hours=6)
PROFILE = {"all": {"n": 100, "trend_up": 0.1, "trend_down": 0.1, "wick": 0.55, "mixed": 0.25, "median_range_pct": 0.013},
           "intraday": {"n": 20, "held_4h": 0.6, "reversed_4h": 0.1, "median_abs_1h_pct": 0.003,
                        "median_abs_4h_pct": 0.006, "median_max_up_pct": 0.007, "median_max_down_pct": -0.008}}
REC = Record("x", {"BUY": {"n": 100, "hits": 60, "confidence": 0.583}, "SELL": {"n": 80, "hits": 34, "confidence": 0.44}},
             {"n": 700, "hit_rate": 0.536}, {"1h": {"n": 80, "hit_rate": 0.51}}, PROFILE, 0.5, 140)
FELL = {"gold_ret_5d": -0.02, "gold_ret_20d": -0.03, "gold_vs_ma50": -0.02, "gold_vol_20d": 0.15,
        "dxy_ret_5d": 0.01, "us10y_chg_5d": 0.1, "us3m_chg_20d": 0.1, "vix_level": 15.0,
        "silver_ret_5d": -0.03, "miners_ret_5d": -0.04, "breakeven_5d": -0.002, "oil_ret_5d": -0.02,
        "spx_ret_5d": 0.01, "eurusd_ret_5d": -0.01, "usdjpy_ret_5d": 0.01, "fedfut_chg_20d": 10.0,
        "us2y_fut_5d": -0.001, "gsr_chg_20d": 0.0, "gld_volume_ratio": 1.0}


class FixedModel:
    def __init__(self, p):
        self.p = p

    def predict_proba(self, X):
        return np.array([[1 - self.p, self.p]] * len(X))


def inputs(panel, **kw):
    base = dict(event=EV, now=NOW, panel=panel, gold_hourly=hourly(NOW))
    base.update(kw)
    return Inputs(**base)


def _features(monkeypatch, f):
    from gna.engine import pipeline
    monkeypatch.setattr(pipeline, "market_features", lambda p, d: dict(f))


def test_signal_is_always_buy_or_sell_with_the_measured_rate(panel):
    a = analyse(inputs(panel), REC, FixedModel(0.9))
    assert a.decision in ("BUY", "SELL")
    assert a.confidence == REC.rule[a.decision]["confidence"]  # the record, never the raw model output
    assert a.confidence_status == "MEASURED"
    assert a.model_p_up == pytest.approx(0.9)  # kept as a research record only
    assert a.report["no_trade_reasons"] == []


def test_a_week_of_pressure_reads_as_reversal_up(panel, monkeypatch):
    _features(monkeypatch, FELL)
    a = analyse(inputs(panel), REC, None)  # works without the research model
    assert a.decision == "BUY"
    assert a.report["votes"]["up"] > a.report["votes"]["down"]
    assert "Gold fell 2.0% over the last 5 days" in a.report["sections"][2]["lines"]


def test_confidence_below_half_is_shown_as_it_is(panel, monkeypatch):
    rose = {k: (-v if k not in ("gold_vol_20d", "vix_level") else v) for k, v in FELL.items()}
    _features(monkeypatch, rose)
    a = analyse(inputs(panel), REC, None)
    assert a.decision == "SELL" and a.confidence == 0.44
    assert a.headline == "SELL GOLD: 44% confidence"


def test_tie_follows_long_run_drift(panel, monkeypatch):
    _features(monkeypatch, {k: (0.0 if k not in ("gold_vol_20d", "vix_level") else v) for k, v in FELL.items()})
    a = analyse(inputs(panel), REC, None)
    assert a.decision == "BUY" and "evenly split" in a.report["summary"]


def test_no_study_on_file_is_labelled(panel):
    a = analyse(inputs(panel), Record(), None)
    assert a.confidence_status == "UNMEASURED" and a.confidence == 0.5


def test_late_stale_and_abnormal_become_warnings(panel):
    a = analyse(inputs(panel, now=EV.release_utc + dt.timedelta(minutes=1), gold_hourly=hourly(EV.release_utc)), REC)
    assert any("already been released" in w for w in a.report["warnings"])
    b = analyse(inputs(panel, gold_hourly=hourly(NOW - dt.timedelta(hours=6))), REC)
    assert any("h old" in w for w in b.report["warnings"])
    vix = panel.vix.copy()
    vix.iloc[:] = 55.0
    panel.vix = vix
    c = analyse(inputs(panel), REC)
    assert any("extreme-volatility" in w for w in c.report["warnings"])
    assert any("coin flip" in w for w in c.report["warnings"])  # the trader-window record is always stated


def test_missing_or_dead_gold_fails_research(panel):
    with pytest.raises(ResearchFailed):
        analyse(inputs(panel, gold_hourly=None), REC)
    with pytest.raises(ResearchFailed):
        analyse(inputs(None), REC)
    with pytest.raises(ResearchFailed):
        analyse(inputs(panel, gold_hourly=hourly(NOW - dt.timedelta(days=5))), REC)


def test_missing_consensus_is_reported_not_invented(panel):
    a = analyse(inputs(panel, feed=None), REC, FixedModel(0.5))
    assert all(c["forecast"] is None for c in a.report["components"])
    text = " ".join(next(s for s in a.report["sections"] if s["id"] == "expectations")["lines"])
    assert "No consensus forecast" in text and "not available" in text


def test_move_outlook():
    m = _move_outlook(PROFILE, "high", 4000.0)  # no "high" profile -> falls back to "all"
    assert m["kind"] == "wick" and m["typical_range_usd"] == 52.0
    assert m["typical_1h_usd"] == 12.0 and m["typical_adverse_usd"] == 32.0
    assert _move_outlook({}, "low", 4000.0)["kind"] == "unknown"


def _synthetic(n=900, signal=True, seed=0):
    rng = np.random.default_rng(seed)
    from gna.engine.features import FEATURES
    df = pd.DataFrame(rng.standard_normal((n, len(FEATURES))), columns=FEATURES)
    df["event"] = rng.choice(["NFP", "CPI", "PPI", "FOMC"], n)
    df["date"] = [dt.date(2010, 1, 1) + dt.timedelta(days=int(i * 6.5)) for i in range(n)]
    logit = 2.5 * df["gold_ret_5d"] if signal else 0
    df["up"] = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(float)
    return df


def test_walk_forward_never_trains_on_the_test_year():
    df = _synthetic()
    pred = walk_forward(df, 2014)
    assert pred["year"].min() == 2014
    # base_rate for year Y must equal the up-rate of years < Y only
    for y, g in pred.groupby("year"):
        assert g["base_rate"].iloc[0] == pytest.approx(df[[d.year < y for d in df["date"]]]["up"].mean())


def test_gate_rejects_noise_and_accepts_real_signal():
    noise = Gate.from_walk_forward(walk_forward(_synthetic(signal=False, seed=1), 2014), alpha=0.0125)
    assert not any(noise.validated.values())
    real = Gate.from_walk_forward(walk_forward(_synthetic(signal=True, seed=2), 2014), alpha=0.0125)
    assert sum(real.validated.values()) >= 3


def test_scores_brier_and_selective():
    pred = pd.DataFrame({"up": [1, 0, 1, 0], "p_up": [0.9, 0.1, 0.55, 0.45], "base_rate": [0.5] * 4})
    s = score(pred)
    assert s.accuracy == 1.0 and s.brier < s.brier_base and s.brier_skill > 0
    assert s.selective[0.1][2] == 2   # only the 0.9 / 0.1 calls are >= 0.10 from 50%
    assert s.selective[0.02][2] == 4  # all four are >= 0.02 away
