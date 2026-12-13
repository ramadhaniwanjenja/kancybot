"""ICC analyzer rules (docs/02-ICC-RESEARCH-SPEC.md, approved v0.3).

Synthetic paths make each rule visible: a 4H swing low, a swing high, a pullback
that creates the "creator" low, a break of the high (indication), a short 1H
correction with a lower high, then the continuation through it.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path

import pytest

from goldai.analysis.icc import Direction, ICCParams, SwingTracker, run_icc
from goldai.core.candles import Candle

START = datetime(2026, 3, 2, 0, tzinfo=UTC)  # a Monday
FAST = ICCParams(pivot_strength_h4=1, pivot_strength_h1=1,
                 session_start_hour_utc=0, session_end_hour_utc=24)

#: 4H: low 90 -> high 110 -> creator 100 -> indication to 118;
#: 1H: correction to 114, lower high 116.5, dip to 113, continuation to 125.
BUY_PATH = ([100, 90, 110, 100, 118, 114, 116.5, 113, 125], [12, 12, 12, 12, 3, 2, 2, 6])


def h1_path(waypoints: list[float], steps: list[int], *, mirror: bool = False) -> list[Candle]:
    closes = [waypoints[0]]
    for (a, b), n in zip(pairwise(waypoints), steps, strict=True):
        closes.extend(a + (b - a) * k / n for k in range(1, n + 1))
    if mirror:
        closes = [200.0 - c for c in closes]
    bars: list[Candle] = []
    prev = closes[0]
    for i, c in enumerate(closes):
        # A small gap in the direction of travel keeps turning points strict
        # pivots instead of two bars sharing one extreme.
        o = prev + (0.1 if c >= prev else -0.1) if i else c
        t = START + timedelta(hours=i)
        bars.append(Candle(open_time=t, available_at=t + timedelta(hours=1), open=o,
                           high=max(o, c) + 0.3, low=min(o, c) - 0.3, close=c,
                           tick_volume=1, spread=200))
        prev = c
    return bars


def h4_from(h1: list[Candle]) -> list[Candle]:
    out = []
    for k in range(0, len(h1) - 3, 4):
        g = h1[k : k + 4]
        t = g[0].open_time
        out.append(Candle(open_time=t, available_at=t + timedelta(hours=4),
                          open=g[0].open, high=max(b.high for b in g), low=min(b.low for b in g),
                          close=g[-1].close, tick_volume=4, spread=200))
    return out


def run(waypoints, steps, params=FAST, *, mirror=False):
    h1 = h1_path(waypoints, steps, mirror=mirror)
    return h1, run_icc(h1, h4_from(h1), None, params)


class TestFullSetup:
    def test_buy_signal_levels(self):
        _, r = run(*BUY_PATH)
        assert len(r.signals) == 1
        s = r.signals[0]
        assert s.direction is Direction.BUY
        assert s.key_level == pytest.approx(108.433, abs=1e-3)  # body of the 110.3 swing
        assert s.creator == pytest.approx(89.7)                 # INV-1: low that made the high
        assert s.lower_high_level == pytest.approx(116.5)       # C-1: the correction's lower high
        assert 112.0 < s.sl_tight < 112.7                       # E-10: under the correction low
        assert 99.0 < s.sl_wide < 99.7                          # under the 4H higher low
        assert s.tp1 == pytest.approx(118.3)                    # E-13: where the indication stopped

    def test_sell_is_the_mirror(self):
        _, r = run(*BUY_PATH, mirror=True)
        assert len(r.signals) == 1
        s = r.signals[0]
        assert s.direction is Direction.SELL
        assert s.lower_high_level == pytest.approx(200 - 116.5)
        assert s.tp1 == pytest.approx(200 - 118.3)
        assert s.sl_tight > s.lower_high_level


class TestHardRules:
    def test_indication_alone_never_signals(self):
        # I-5 / E-4: break the high and keep going, no correction structure.
        _, r = run([100, 90, 110, 100, 130], [12, 12, 12, 24])
        assert r.setups_started >= 1
        assert r.signals == []

    def test_creator_break_invalidates(self):
        # INV-1: after the indication, price closes below the creator (89.7).
        _, r = run([100, 90, 110, 100, 118, 85, 125], [12, 12, 12, 12, 10, 20])
        assert r.setup_ends.get("invalidated", 0) >= 1
        assert not any(s.direction is Direction.BUY for s in r.signals)

    def test_session_filter_blocks_entries(self):
        closed = ICCParams(pivot_strength_h4=1, pivot_strength_h1=1,
                           session_start_hour_utc=0, session_end_hour_utc=1)
        _, r = run(*BUY_PATH, params=closed)
        assert r.signals == []
        assert r.filtered.get("outside_session", 0) >= 1

    def test_causal(self):
        # Signals known at bar k must not change when later bars arrive.
        h1, full = run(*BUY_PATH)
        cut = full.signals[0].entry_index_h1 + 1
        part = run_icc(h1[:cut], h4_from(h1[:cut]), None, FAST)
        assert part.signals == full.signals


class TestSwings:
    def test_labels(self):
        t = SwingTracker(1)
        for c in h1_path([100, 90, 110, 95, 120, 105, 115, 100, 110], [4] * 8):
            t.add(c)
        labels = [s.label for s in t.swings]
        assert labels[:2] == ["", ""]
        assert "HH" in labels and "HL" in labels and "LH" in labels
        assert t.swings[0].level >= t.swings[0].price  # low: body sits above the wick

    def test_trend(self):
        t = SwingTracker(1)
        for c in h1_path([100, 90, 110, 95, 120, 105, 130], [4] * 6):
            t.add(c)
        assert t.trend() == "up"


# ------------------------------------------------------------- MQL5 parity

ICC_MQ5 = (Path(__file__).resolve().parents[3]
           / "mql5" / "Indicators" / "GoldAiTrader" / "GoldAiICC.mq5")


def _defines() -> dict[str, str]:
    text = ICC_MQ5.read_text()
    out = {m.group(1): m.group(2) for m in re.finditer(r"^#define\s+(\w+)\s+([\d.]+)", text, re.M)}
    out.update({m.group(1): m.group(2) for m in
                re.finditer(r"^input\s+\w+\s+(\w+)\s*=\s*([\d.]+);", text, re.M)})
    return out


@pytest.mark.parametrize(("mql", "attr", "scale"), [
    ("SL_BUFFER_ATR", "sl_buffer_atr", 1),
    ("ATR_PERIOD", "atr_period", 1),
    ("MAX_SETUP_H4_BARS", "max_setup_h4_bars", 1),
    ("SESSION_START_UTC", "session_start_hour_utc", 1),
    ("SESSION_END_UTC", "session_end_hour_utc", 1),
    ("GAP_SECONDS", "gap_hours", 3600),
    ("SKIP_BARS_AFTER_GAP", "skip_bars_after_gap", 1),
    ("InpPivotH4", "pivot_strength_h4", 1),
    ("InpPivotH1", "pivot_strength_h1", 1),
    ("InpPivotD1", "pivot_strength_d1", 1),
])
def test_mql5_constants_match_python(mql: str, attr: str, scale: int):
    """The indicator must run the rules the backtest measured."""
    assert float(_defines()[mql]) == pytest.approx(getattr(ICCParams(), attr) * scale)


class TestFixedRRTargets:
    """1:2 / 1:3 targets are measured from the fill and the chosen stop."""

    def _trade(self, tp: str, last: float = 140.0, **kw):
        from goldai.cli.icc_report import simulate
        h1, r = run([*BUY_PATH[0][:-1], last], [*BUY_PATH[1][:-1], 30])
        assert len(r.signals) == 1
        return simulate(r.signals[0], h1, 0.001, sl="tight", tp=tp, **kw)

    @pytest.mark.parametrize(("tp", "k"), [("r2", 2.0), ("r3", 3.0)])
    def test_target_is_k_times_risk(self, tp: str, k: float):
        t = self._trade(tp)
        assert t is not None
        assert t.target - t.entry == pytest.approx(k * (t.entry - t.stop))
        assert t.r == pytest.approx(k)

    def test_time_exit_closes_at_market(self):
        t = self._trade("r3", max_hours=2)
        assert t is not None and t.r is not None
        assert 0 < t.r < 3
