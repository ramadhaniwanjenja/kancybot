"""Direction model, walk-forward evaluation and the publishing gate.

The model is deliberately small: a regularised logistic regression on ten
features plus the event type. With about 50 releases a year, anything larger
would fit noise. The probability it outputs is only shown to users as a
"confidence" if walk-forward testing shows that probabilities at that level
were right about that often out of sample (see `Gate`).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from gna.engine.features import MODEL_FEATURES

EVENTS = ["NFP", "CPI", "PPI", "FOMC"]


def make_model(c: float = 0.1, features: list[str] | None = None) -> Pipeline:
    features = features or MODEL_FEATURES
    num = Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())])
    cat = OneHotEncoder(categories=[EVENTS], handle_unknown="ignore")
    pre = ColumnTransformer([("num", num, features), ("cat", cat, ["event"])])
    return Pipeline([("pre", pre), ("lr", LogisticRegression(alpha=1.0 / c, max_iter=1000))])


def walk_forward(df: pd.DataFrame, first_test_year: int, min_train: int = 150,
                 features: list[str] | None = None) -> pd.DataFrame:
    """Refit each January on everything before it; predict that year only.

    Train, validation and test are separated by time, never shuffled, so no
    future release informs a past prediction.
    """
    df = df.dropna(subset=["up"]).copy()
    df["year"] = [d.year for d in df["date"]]
    out = []
    for year in sorted(y for y in df["year"].unique() if y >= first_test_year):
        train, test = df[df["year"] < year], df[df["year"] == year]
        if len(train) < min_train or test.empty:
            continue
        cols = (features or MODEL_FEATURES) + ["event"]
        model = make_model(features=features).fit(train[cols], train["up"].astype(int))
        t = test.copy()
        t["p_up"] = model.predict_proba(test[cols])[:, 1]
        t["base_rate"] = train["up"].mean()  # the no-skill forecast
        out.append(t)
    return pd.concat(out) if out else pd.DataFrame()


# ---------------------------------------------------------------- metrics

def _binom_sf(k: int, n: int, p: float = 0.5) -> float:
    """P(X >= k) for X ~ Binomial(n, p): the chance of doing this well by luck."""
    return float(sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k, n + 1)))


def _logloss(y, p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


@dataclass
class Scores:
    n: int
    accuracy: float
    base_accuracy: float  # always predicting the training period's majority direction
    brier: float
    brier_base: float
    logloss: float
    logloss_base: float
    p_value: float  # chance of >= this many hits by coin flip
    precision_up: float
    recall_up: float
    selective: dict = field(default_factory=dict)  # margin -> (coverage, accuracy, n, p_value)
    calibration: list = field(default_factory=list)  # (bin_mid, mean_p, hit_rate, n)

    @property
    def brier_skill(self) -> float:
        return 1 - self.brier / self.brier_base if self.brier_base else 0.0


def score(pred: pd.DataFrame, margins=(0.02, 0.05, 0.08, 0.10)) -> Scores:
    y = pred["up"].to_numpy(float)
    p = pred["p_up"].to_numpy(float)
    b = pred["base_rate"].to_numpy(float)
    call_up = p >= 0.5
    hits = int(((call_up) == (y == 1)).sum())
    n = len(y)
    tp = int((call_up & (y == 1)).sum())
    sel = {}
    for m in margins:
        mask = np.abs(p - 0.5) >= m
        k = int(mask.sum())
        if k:
            h = int(((p[mask] >= 0.5) == (y[mask] == 1)).sum())
            sel[m] = (k / n, h / k, k, _binom_sf(h, k))
    cal = []
    edges = [0, 0.4, 0.45, 0.5, 0.55, 0.6, 1.0]
    for lo, hi in zip(edges[:-1], edges[1:]):
        mask = (p >= lo) & (p < hi)
        if mask.sum():
            cal.append(((lo + hi) / 2, float(p[mask].mean()), float(y[mask].mean()), int(mask.sum())))
    return Scores(
        n=n,
        accuracy=hits / n if n else float("nan"),
        base_accuracy=float(((b >= 0.5) == (y == 1)).mean()) if n else float("nan"),
        brier=float(np.mean((p - y) ** 2)),
        brier_base=float(np.mean((b - y) ** 2)),
        logloss=_logloss(y, p),
        logloss_base=_logloss(y, b),
        p_value=_binom_sf(hits, n),
        precision_up=tp / call_up.sum() if call_up.sum() else float("nan"),
        recall_up=tp / (y == 1).sum() if (y == 1).sum() else float("nan"),
        selective=sel,
        calibration=cal,
    )


# ---------------------------------------------------------------- the gate

@dataclass
class Gate:
    """Decides, per event type, whether BUY/SELL may be published at all.

    An event type is 'validated' only if, out of sample, the model beat the
    no-skill forecast on Brier score AND its directional hit rate would happen
    by chance less than 5% of the time. Otherwise every signal for that event
    is NO TRADE, whatever the model says on the day.
    """

    validated: dict[str, bool]
    min_margin: dict[str, float]  # |p - 0.5| needed to publish, per event
    evidence: dict[str, Scores]

    @classmethod
    def from_walk_forward(cls, pred: pd.DataFrame, alpha: float = 0.05, min_n: int = 40) -> "Gate":
        validated, margin, evidence = {}, {}, {}
        for ev in EVENTS:
            sub = pred[pred["event"] == ev]
            if len(sub) < min_n:
                validated[ev] = False
                continue
            s = score(sub)
            evidence[ev] = s
            ok = s.brier < s.brier_base and s.p_value < alpha
            validated[ev] = bool(ok)
            # Smallest margin whose selected calls were still significant.
            margin[ev] = next(
                (m for m, (_, acc, k, pv) in sorted(s.selective.items()) if k >= 20 and pv < alpha and acc > 0.5),
                0.10,
            )
        return cls(validated, margin, evidence)


# ---------------------------------------------------------------- calibration

@dataclass
class Calibration:
    """Platt scaling fitted on OUT-OF-SAMPLE walk-forward predictions.

    Turns the model's raw probability into "how often were calls like this right".
    With a weak model this pulls every probability towards ~50%, which is the honest
    answer: the confidence the app shows is never more certain than the record.
    """

    a: float = 1.0
    b: float = 0.0

    def __call__(self, p: float) -> float:
        p = min(max(p, 1e-6), 1 - 1e-6)
        z = self.a * math.log(p / (1 - p)) + self.b
        return 1 / (1 + math.exp(-z))

    @classmethod
    def fit(cls, pred: pd.DataFrame) -> "Calibration":
        p = np.clip(pred["p_up"].to_numpy(float), 1e-6, 1 - 1e-6)
        x = np.log(p / (1 - p)).reshape(-1, 1)
        lr = LogisticRegression(max_iter=1000).fit(x, pred["up"].astype(int))
        return cls(float(lr.coef_[0][0]), float(lr.intercept_[0]))
