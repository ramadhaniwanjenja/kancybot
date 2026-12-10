"""The MQL5 scalper must use the same parameters as the Python one.

Two implementations of one strategy drift silently. The Python side is what
``docs/15-SCALPER-V2-REPORT.md`` measured; the MQL5 side is what actually
trades on demo. If they disagree, the demo run tests something the report
never measured — and nothing would say so.

This parses ``Config.mqh`` textually rather than importing anything, the same
mechanical-parity trick ``test_config_parity.py`` already uses for the risk
config. It is deliberately crude: a test that cannot be fooled by a comment is
worth more here than an elegant one.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from goldai.strategies.scalper_v2 import ScalperV2Params

CONFIG_MQH = (
    Path(__file__).resolve().parents[3]
    / "mql5" / "Include" / "GoldAiTrader" / "Config.mqh"
)

#: MQL5 input name -> Python ScalperV2Params attribute.
PAIRS: dict[str, str] = {
    "InpScalpSessionStartUtc": "session_start_utc",
    "InpScalpSessionEndUtc": "session_end_utc",
    "InpScalpRolloverStartUtc": "rollover_start_utc",
    "InpScalpRolloverEndUtc": "rollover_end_utc",
    "InpScalpEmaFast": "ema_fast_period",
    "InpScalpEmaSlow": "ema_slow_period",
    "InpScalpRsiPeriod": "rsi_period",
    "InpScalpAtrPeriod": "atr_period",
    "InpScalpDonchian": "donchian_period",
    "InpScalpRsiBuyMin": "rsi_buy_min",
    "InpScalpRsiBuyMax": "rsi_buy_max",
    "InpScalpRsiSellMin": "rsi_sell_min",
    "InpScalpRsiSellMax": "rsi_sell_max",
    "InpScalpMinBody": "min_body_ratio",
    "InpScalpAtrMinPct": "atr_min_pct",
    "InpScalpAtrMaxPct": "atr_max_pct",
    "InpScalpStopAtr": "stop_atr_multiple",
    "InpScalpTargetAtr": "target_atr_multiple",
    "InpScalpCostFloor": "cost_floor_multiple",
}


def mql5_inputs() -> dict[str, str]:
    """Every ``input`` default in Config.mqh, by name."""
    text = CONFIG_MQH.read_text()
    pattern = re.compile(
        r"^input\s+\w+\s+(\w+)\s*=\s*([^;]+);", re.MULTILINE
    )
    return {m.group(1): m.group(2).strip() for m in pattern.finditer(text)}


@pytest.fixture(scope="module")
def inputs() -> dict[str, str]:
    assert CONFIG_MQH.exists(), f"missing {CONFIG_MQH}"
    return mql5_inputs()


class TestScalperParity:
    @pytest.mark.parametrize(("mql5_name", "python_attr"), sorted(PAIRS.items()))
    def test_defaults_match(
        self, inputs: dict[str, str], mql5_name: str, python_attr: str
    ) -> None:
        assert mql5_name in inputs, f"{mql5_name} is not an input in Config.mqh"
        mql5_value = float(inputs[mql5_name])
        python_value = float(getattr(ScalperV2Params(), python_attr))
        assert mql5_value == pytest.approx(python_value), (
            f"{mql5_name}={mql5_value} but ScalperV2Params.{python_attr}"
            f"={python_value}. The demo run would test different rules from "
            "the ones 15-SCALPER-V2-REPORT.md measured."
        )

    def test_every_python_default_is_covered(self) -> None:
        """A new Python parameter with no MQL5 counterpart is a silent gap."""
        measured = {
            "session_start_utc", "session_end_utc", "rollover_start_utc",
            "rollover_end_utc", "ema_fast_period", "ema_slow_period",
            "rsi_period", "atr_period", "donchian_period", "rsi_buy_min",
            "rsi_buy_max", "rsi_sell_min", "rsi_sell_max", "min_body_ratio",
            "atr_min_pct", "atr_max_pct", "stop_atr_multiple",
            "target_atr_multiple", "cost_floor_multiple",
        }
        assert set(PAIRS.values()) == measured

    def test_scalping_is_off_by_default(self, inputs: dict[str, str]) -> None:
        """Measured expectancy is negative; it must not start by itself."""
        assert inputs["InpScalpingEnabled"] == "false"

    def test_the_alert_is_off_by_default(self, inputs: dict[str, str]) -> None:
        """Alert() is modal and blocks the whole terminal UI under Wine."""
        assert inputs["InpAlertOnEmergencyStop"] == "false"

    def test_the_local_strategy_tag_is_whitelisted(
        self, inputs: dict[str, str]
    ) -> None:
        """Otherwise RiskGate refuses every signal by tag and nothing trades.

        A silent failure: the EA would run, log refusals, and never explain
        why to anyone not reading the JSONL.
        """
        assert "scalp_v2_local" in inputs["InpExecutableStrategies"]

    def test_the_session_window_is_the_measured_one(
        self, inputs: dict[str, str]
    ) -> None:
        """13:00-17:00 UTC — measured at a 27-37 % better cost ratio."""
        assert inputs["InpScalpSessionStartUtc"] == "13"
        assert inputs["InpScalpSessionEndUtc"] == "17"


def strip_comments(source: str) -> str:
    """Drop ``//`` comments.

    Needed because the first version of the test below matched its target
    inside a comment that *explained* the rule — exactly the failure this
    file's own docstring warns about.
    """
    return "\n".join(line.split("//", 1)[0] for line in source.splitlines())


class TestScalperSourceUsesUtc:
    """The window is defined in UTC; the server runs GMT+2/+3."""

    def test_the_session_check_uses_timegmt_not_timecurrent(self) -> None:
        source = strip_comments(
            (CONFIG_MQH.parent / "ScalperV2.mqh").read_text()
        )
        # The session gate must read TimeGMT(); TimeCurrent() would shift the
        # whole window two or three hours onto the wrong part of the day.
        assert "TimeGMT()" in source
        block = source[source.index("SignalFetch Evaluate"):]
        head = block[: block.index("double ema_fast")]
        assert "TimeCurrent()" not in head, (
            "the session gate must not use server time"
        )

    def test_signals_are_evaluated_on_the_closed_bar(self) -> None:
        """Bar 0 is still forming: its close, high and low all change."""
        source = (CONFIG_MQH.parent / "ScalperV2.mqh").read_text()
        assert "iTime(symbol, PERIOD_M1, 1)" in source
        assert "iClose(symbol, PERIOD_M1, 1)" in source

    def test_one_signal_per_closed_bar(self) -> None:
        source = (CONFIG_MQH.parent / "ScalperV2.mqh").read_text()
        assert "m_last_bar[index]" in source


class TestEaExplainsAnActiveStop:
    """An engaged stop means NOTHING trades, so the EA must say so plainly.

    The owner lost an hour to this: every signal was refused with
    "emergency_stop" as one JSON line among hundreds, and nothing said where
    the sentinel file was or how to remove it.
    """

    def _ea(self) -> str:
        path = (
            CONFIG_MQH.resolve().parents[3]
            / "mql5" / "Experts" / "GoldAiTrader" / "GoldAiTrader.mq5"
        )
        assert path.exists(), f"missing {path}"
        return path.read_text()

    def test_startup_announces_an_active_stop_in_plain_words(self) -> None:
        source = self._ea()
        assert "EMERGENCY STOP IS ACTIVE" in source
        assert "NOTHING WILL TRADE" in source

    def test_startup_says_where_the_file_is_and_how_to_resume(self) -> None:
        source = self._ea()
        assert "TO RESUME" in source
        assert "Open Data Folder" in source
