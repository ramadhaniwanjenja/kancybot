import datetime as dt
import os

import numpy as np
import pandas as pd
import pytest

os.environ.setdefault("JWT_SECRET", "test-secret-" + "x" * 40)
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["FCM_SERVICE_ACCOUNT_FILE"] = ""

from gna.engine.features import MarketPanel  # noqa: E402

UTC = dt.timezone.utc


def series(days, start=100.0, drift=0.0, seed=0, vol=0.01):
    rng = np.random.default_rng(seed)
    vals = start * np.exp(np.cumsum(drift + vol * rng.standard_normal(len(days))))
    return pd.Series(vals, index=days)


@pytest.fixture
def panel():
    days = [d.date() for d in pd.bdate_range("2024-01-01", "2026-12-31")]
    return MarketPanel(
        gold=series(days, 2000, 0.0005, 1), dxy=series(days, 100, 0, 2, 0.003),
        us10y=series(days, 4, 0, 3, 0.01), us3m=series(days, 4, 0, 4, 0.005), vix=series(days, 18, 0, 5, 0.02),
    )


def hourly(end: dt.datetime, price=2500.0, n=48):
    idx = pd.date_range(end=end - dt.timedelta(hours=1), periods=n, freq="1h", tz="UTC")
    return pd.DataFrame({"open": price, "high": price, "low": price, "close": price, "volume": 1.0}, index=idx)


@pytest.fixture
def client(tmp_path, monkeypatch):
    from gna import db as dbmod
    from gna.config import get_settings
    from gna.models import Base

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/t.sqlite3")
    get_settings.cache_clear()
    dbmod.reset_for_tests(f"sqlite:///{tmp_path}/t.sqlite3")
    get_settings().cache_dir = str(tmp_path / "cache")
    Base.metadata.create_all(dbmod.engine())
    from gna.security import auth_limit
    auth_limit.hits.clear()

    from fastapi.testclient import TestClient
    from gna.main import app
    with TestClient(app) as c:
        yield c
