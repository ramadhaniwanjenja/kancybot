import datetime as dt

import numpy as np
import pandas as pd
import pytest

from conftest import hourly
from gna.engine.model import Gate, score, walk_forward
from gna.engine.pipeline import GateInfo, Inputs, ResearchFailed, analyse
from gna.events import Event, EventType, ny_to_utc

UTC = dt.timezone.utc
EV = Event(EventType.CPI, ny_to_utc(dt.date(2026, 6, 10), 8, 30), "2026-05")
NOW = EV.release_utc - dt.timedelta(hours=2)
UNVALIDATED = GateInfo(False, 0.1, 140, 0.51, 0.6, -0.07, 0.4, None, "x")
VALIDATED = GateInfo(True, 0.05, 140, 0.62, 0.5, 0.05, 0.001, 0.66, "x")


class FixedModel:
    def __init__(self, p):
        self.p = p

    def predict_proba(self, X):
        return np.array([[1 - self.p, self.p]] * len(X))


def inputs(panel, **kw):
    base = dict(event=EV, now=NOW, panel=panel, gold_hourly=hourly(NOW))
    base.update(kw)
    return Inputs(**base)


def test_unvalidated_event_is_always_no_trade_without_a_percentage(panel):
    a = analyse(inputs(panel), UNVALIDATED, 0.6, FixedModel(0.9))
    assert a.decision == "NO_TRADE"
    assert a.confidence is None
    assert a.confidence_status == "UNVALIDATED"
    assert "validation" in a.report["no_trade_reasons"][-1].lower()
    assert a.model_p_up == pytest.approx(0.9)  # kept as a shadow record only


def test_validated_strong_lean_gives_measured_confidence(panel, monkeypatch):
    # make every evidence line agree with "up" so the conflict rule does not fire
    from gna.engine import pipeline
    monkeypatch.setattr(pipeline, "market_features", lambda p, d: {
        "gold_ret_5d": 0.01, "gold_ret_20d": 0.02, "gold_vs_ma50": 0.02, "gold_vol_20d": 0.15,
        "dxy_ret_5d": -0.01, "us10y_chg_5d": -0.1, "us3m_chg_20d": -0.1, "vix_level": 15.0})
    a = analyse(inputs(panel), VALIDATED, 0.6, FixedModel(0.7))
    assert a.decision == "BUY"
    assert a.confidence == 0.66  # the measured hit rate, never the raw model output
    b = analyse(inputs(panel), VALIDATED, 0.7, FixedModel(0.7))
    assert b.decision == "NO_TRADE"  # admin threshold above the measured rate


def test_validated_but_weak_lean_is_no_trade(panel):
    a = analyse(inputs(panel), VALIDATED, 0.6, FixedModel(0.52))
    assert a.decision == "NO_TRADE"


def test_released_event_is_no_trade(panel):
    a = analyse(inputs(panel, now=EV.release_utc + dt.timedelta(minutes=1),
                       gold_hourly=hourly(EV.release_utc)), VALIDATED, 0.6, FixedModel(0.9))
    assert a.decision == "NO_TRADE"
    assert any("already been released" in r for r in a.report["no_trade_reasons"])


def test_stale_gold_is_no_trade(panel):
    a = analyse(inputs(panel, gold_hourly=hourly(NOW - dt.timedelta(hours=6))), VALIDATED, 0.6, FixedModel(0.9))
    assert any("stale" in r for r in a.report["no_trade_reasons"])


def test_missing_gold_fails_research(panel):
    with pytest.raises(ResearchFailed):
        analyse(inputs(panel, gold_hourly=None), VALIDATED, 0.6, FixedModel(0.9))
    with pytest.raises(ResearchFailed):
        analyse(inputs(None), VALIDATED, 0.6, FixedModel(0.9))


def test_abnormal_volatility_is_no_trade(panel):
    vix = panel.vix.copy()
    vix.iloc[:] = 55.0
    panel.vix = vix
    a = analyse(inputs(panel), VALIDATED, 0.6, FixedModel(0.9))
    assert any("abnormal" in r for r in a.report["no_trade_reasons"])


def test_missing_consensus_is_reported_not_invented(panel):
    a = analyse(inputs(panel, feed=None), UNVALIDATED, 0.6, FixedModel(0.5))
    comps = a.report["components"]
    assert all(c["forecast"] is None for c in comps)
    text = " ".join(a.report["sections"][0]["lines"])
    assert "No consensus forecast" in text and "not available" in text


def test_no_model_is_no_trade(panel):
    a = analyse(inputs(panel), VALIDATED, 0.6, None)
    assert a.decision == "NO_TRADE"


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
