"""The v1 baseline must keep reproducing the published report, exactly.

``docs/11-BACKTEST-REPORT.md`` states specific trade counts and net results. The
whole value of freezing v1 is that every redesign is measured against those
numbers on identical data — so if v1 ever drifts, the comparison silently stops
meaning anything and a v2 could look better simply because the baseline moved.

This test pins the published figures. It needs the exported history, which is
deliberately not committed (it is large and regenerable), so it **skips** when
the data is absent rather than failing. Set ``GOLDAI_HISTORY_DIR`` to run it.

If this test FAILS, do not update the expected numbers to match. Find out what
changed in v1 — the file carries a "do not modify" notice for this reason.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from goldai.backtest.engine import run_backtest, split_in_out_of_sample
from goldai.core.candles import load_manifest, load_series
from goldai.core.risk import RiskConfig
from goldai.core.symbols import load_spec_dump
from goldai.strategies.momentum_v1 import MomentumParams

#: Published in docs/11-BACKTEST-REPORT.md §3: (closed trades, net P/L).
PUBLISHED_RESULTS: dict[tuple[str, str], tuple[int, float]] = {
    ("XAUUSDm", "in-sample"): (113, -88.34),
    ("XAUUSDm", "out-of-sample"): (148, -87.72),
    ("BTCUSDm", "in-sample"): (112, -96.68),
    ("BTCUSDm", "out-of-sample"): (164, -77.26),
    ("USTECm", "in-sample"): (307, -95.73),
    ("USTECm", "out-of-sample"): (345, -94.00),
}

FIXTURE = Path(__file__).parent.parent / "fixtures" / "specdump_exness_real.json"


def history_dir() -> Path | None:
    raw = os.environ.get("GOLDAI_HISTORY_DIR")
    if not raw:
        return None
    path = Path(raw)
    return path if (path / "manifest.json").exists() else None


pytestmark = pytest.mark.integration


@pytest.mark.parametrize(("symbol", "label"), sorted(PUBLISHED_RESULTS))
def test_v1_reproduces_the_published_report(symbol: str, label: str) -> None:
    folder = history_dir()
    if folder is None:
        pytest.skip(
            "exported history not available; set GOLDAI_HISTORY_DIR to the "
            "HistoryExport output folder to run the baseline check"
        )

    manifest = load_manifest(folder / "manifest.json")
    dump = load_spec_dump(FIXTURE)

    entry = next(
        s for s in manifest.symbols[symbol]["series"] if s["timeframe"] == "M1"
    )
    series = load_series(
        folder / entry["file"], symbol, "M1", manifest.server_gmt_offset_sec
    )
    in_sample, out_of_sample = split_in_out_of_sample(list(series.candles), 0.3)
    data = in_sample if label == "in-sample" else out_of_sample

    result = run_backtest(
        data, dump[symbol], MomentumParams(), RiskConfig(), label=label
    )

    expected_trades, expected_net = PUBLISHED_RESULTS[(symbol, label)]
    assert len(result.closed_trades) == expected_trades, (
        f"v1 baseline DRIFTED: {symbol} {label} now closes "
        f"{len(result.closed_trades)} trades, the report says {expected_trades}. "
        "Do not update the expected value — find out what changed."
    )
    assert result.net_pnl == pytest.approx(expected_net, abs=0.02), (
        f"v1 baseline DRIFTED: {symbol} {label} net is now {result.net_pnl:.2f}, "
        f"the report says {expected_net:.2f}."
    )


def test_v1_remains_net_negative_everywhere() -> None:
    """The baseline's defining property: it loses on every run.

    Stated as its own test because it is the reason v1 must never be deployed,
    and a change that made v1 profitable would mean something else broke.
    """
    for _, net in PUBLISHED_RESULTS.values():
        assert net < 0.0
