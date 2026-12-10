"""Parity between the MQL5 and Python risk configurations.

The risk model exists twice: in ``goldai.core.risk`` (testable here, and used by
the backtester) and in ``mql5/Include/GoldAiTrader/`` (what actually guards the
account). If the two drift, the backtest measures a different system than the
one trading — and the drift would be invisible until a live surprise.

So this test **parses the real .mqh file** and asserts every default matches.
It is deliberately a text parse rather than a shared config file: MQL5 cannot
read a Python module, and a JSON intermediate would need a loader in MQL5 that
is itself untested code in the money path.

If this test fails, one of the two was changed without the other. Fix the
mismatch; do not relax the test.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from goldai.core.risk import RiskConfig

CONFIG_MQH = (
    Path(__file__).parent.parent.parent.parent
    / "mql5"
    / "Include"
    / "GoldAiTrader"
    / "Config.mqh"
)


def parse_inputs(source: str) -> dict[str, str]:
    """Extract ``input <type> <Name> = <value>;`` declarations."""
    pattern = re.compile(
        r"^\s*input\s+(?:bool|int|double|string|ulong|long)\s+"
        r"(\w+)\s*=\s*([^;]+);",
        re.MULTILINE,
    )
    return {m.group(1): m.group(2).strip() for m in pattern.finditer(source)}


@pytest.fixture(scope="module")
def mql_inputs() -> dict[str, str]:
    assert CONFIG_MQH.exists(), f"Config.mqh not found at {CONFIG_MQH}"
    return parse_inputs(CONFIG_MQH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def config() -> RiskConfig:
    return RiskConfig()


def as_float(raw: str) -> float:
    return float(raw)


def as_int(raw: str) -> int:
    return int(raw)


def as_bool(raw: str) -> bool:
    return raw.strip() == "true"


def as_str(raw: str) -> str:
    return raw.strip().strip('"')


class TestFileIsParseable:
    def test_inputs_were_found(self, mql_inputs: dict[str, str]) -> None:
        """Guards against the regex silently matching nothing after a reformat."""
        assert len(mql_inputs) > 20, f"only parsed {len(mql_inputs)} inputs"

    def test_config_version_is_declared(self) -> None:
        source = CONFIG_MQH.read_text(encoding="utf-8")
        assert re.search(r'#define\s+GOLDAI_CONFIG_VERSION\s+"[\d.]+"', source)


class TestNumericParity:
    """Each risk limit must be identical in both implementations."""

    @pytest.mark.parametrize(
        ("mql_name", "python_attr"),
        [
            ("InpRiskPercentPerTrade", "risk_percent_per_trade"),
            ("InpRiskPercentHardCap", "risk_percent_hard_cap"),
            ("InpStopAtrMultiple", "stop_atr_multiple"),
            ("InpMaxCombinedVolume", "max_combined_volume"),
            ("InpMaxBasketRiskPercent", "max_basket_risk_percent"),
            ("InpMaxSymbolRiskPercent", "max_symbol_risk_percent"),
            ("InpMaxPortfolioRiskPct", "max_portfolio_risk_percent"),
            ("InpBasketTargetCostMult", "basket_target_cost_multiple"),
            ("InpMaxBasketLossPercent", "max_basket_loss_percent"),
            ("InpDailyMaxLossPercent", "daily_max_loss_percent"),
        ],
    )
    def test_double_matches(
        self, mql_inputs: dict[str, str], config: RiskConfig, mql_name: str, python_attr: str
    ) -> None:
        assert mql_name in mql_inputs, f"{mql_name} missing from Config.mqh"
        expected = getattr(config, python_attr)
        assert as_float(mql_inputs[mql_name]) == pytest.approx(expected), (
            f"{mql_name}={mql_inputs[mql_name]} in Config.mqh but "
            f"RiskConfig.{python_attr}={expected}"
        )

    @pytest.mark.parametrize(
        ("mql_name", "python_attr"),
        [
            ("InpMaxPositions", "max_positions"),
            ("InpMaxConsecLosingBaskets", "max_consecutive_losing_baskets"),
            ("InpMaxDailyTrades", "max_daily_trades"),
            ("InpEntryCooldownSeconds", "entry_cooldown_seconds"),
            ("InpPostNewsWaitSeconds", "post_news_wait_seconds"),
            ("InpNewsBlackoutBeforeSec", "news_blackout_before_seconds"),
        ],
    )
    def test_int_matches(
        self, mql_inputs: dict[str, str], config: RiskConfig, mql_name: str, python_attr: str
    ) -> None:
        assert mql_name in mql_inputs, f"{mql_name} missing from Config.mqh"
        expected = getattr(config, python_attr)
        assert as_int(mql_inputs[mql_name]) == expected, (
            f"{mql_name}={mql_inputs[mql_name]} in Config.mqh but "
            f"RiskConfig.{python_attr}={expected}"
        )

    @pytest.mark.parametrize(
        ("mql_name", "python_attr"),
        [
            ("InpAllowLiveTrading", "allow_live_trading"),
            ("InpAllowStopWidening", "allow_stop_widening"),
            ("InpAllowOpposingBaskets", "allow_opposing_baskets"),
        ],
    )
    def test_bool_matches(
        self, mql_inputs: dict[str, str], config: RiskConfig, mql_name: str, python_attr: str
    ) -> None:
        assert mql_name in mql_inputs, f"{mql_name} missing from Config.mqh"
        expected = getattr(config, python_attr)
        assert as_bool(mql_inputs[mql_name]) is expected, (
            f"{mql_name}={mql_inputs[mql_name]} in Config.mqh but "
            f"RiskConfig.{python_attr}={expected}"
        )


class TestSpreadLimitParity:
    @pytest.mark.parametrize(
        ("mql_name", "symbol"),
        [
            ("InpMaxSpreadXauusd", "XAUUSDm"),
            ("InpMaxSpreadUsoil", "USOILm"),
            ("InpMaxSpreadBtcusd", "BTCUSDm"),
            ("InpMaxSpreadUstec", "USTECm"),
        ],
    )
    def test_per_symbol_spread_limit_matches(
        self, mql_inputs: dict[str, str], config: RiskConfig, mql_name: str, symbol: str
    ) -> None:
        assert symbol in config.max_spread_price, f"{symbol} missing from RiskConfig"
        assert as_float(mql_inputs[mql_name]) == pytest.approx(
            config.max_spread_price[symbol]
        ), f"{mql_name} disagrees with RiskConfig.max_spread_price[{symbol!r}]"

    def test_every_python_symbol_has_an_mql_limit(
        self, mql_inputs: dict[str, str], config: RiskConfig
    ) -> None:
        """A symbol with no MQL5 spread limit would trade unguarded."""
        declared = {
            k.replace("InpMaxSpread", "").upper()
            for k in mql_inputs
            if k.startswith("InpMaxSpread")
        }
        for symbol in config.max_spread_price:
            stem = symbol.rstrip("m").upper()
            assert any(stem.startswith(d) or d.startswith(stem[:5]) for d in declared), (
                f"{symbol} has a Python spread limit but no InpMaxSpread* input"
            )


class TestSymbolAndStrategyParity:
    def test_oil_is_excluded_from_scalping_in_both(
        self, mql_inputs: dict[str, str], config: RiskConfig
    ) -> None:
        """The measured spread/TR of 0.294 must keep oil out of BOTH gates."""
        assert not any("USOIL" in s for s in config.enabled_symbols)
        assert "USOIL" not in as_str(mql_inputs["InpScalpSymbols"])

    def test_scalp_symbols_agree(
        self, mql_inputs: dict[str, str], config: RiskConfig
    ) -> None:
        mql_patterns = {p.strip() for p in as_str(mql_inputs["InpScalpSymbols"]).split(",")}
        for symbol in config.enabled_symbols:
            assert any(symbol.startswith(p) for p in mql_patterns), (
                f"{symbol} is enabled in Python but matches no pattern in InpScalpSymbols"
            )
        assert len(mql_patterns) == len(config.enabled_symbols)

    def test_icc_cannot_execute_in_either(
        self, mql_inputs: dict[str, str], config: RiskConfig
    ) -> None:
        """ADR-007, enforced identically on both sides."""
        assert not any("icc" in s.lower() for s in config.executable_strategies)
        assert "icc" not in as_str(mql_inputs["InpExecutableStrategies"]).lower()

    def test_executable_strategies_agree(
        self, mql_inputs: dict[str, str], config: RiskConfig
    ) -> None:
        mql_strategies = {
            s.strip() for s in as_str(mql_inputs["InpExecutableStrategies"]).split(",") if s.strip()
        }
        assert mql_strategies == set(config.executable_strategies)

    def test_analysis_list_is_a_superset_of_the_scalp_list(
        self, mql_inputs: dict[str, str]
    ) -> None:
        """Anything tradeable must also be analysed; oil is analysed but not traded."""
        scalp = {p.strip() for p in as_str(mql_inputs["InpScalpSymbols"]).split(",")}
        analysis = {p.strip() for p in as_str(mql_inputs["InpAnalysisSymbols"]).split(",")}
        assert scalp < analysis
        assert "USOIL" in analysis


class TestSafetyDefaults:
    """Defaults that must never ship permissive."""

    def test_live_trading_is_off_by_default(self, mql_inputs: dict[str, str]) -> None:
        assert as_bool(mql_inputs["InpAllowLiveTrading"]) is False

    def test_no_live_auth_token_is_baked_in(self, mql_inputs: dict[str, str]) -> None:
        assert as_str(mql_inputs["InpLiveAuthToken"]) == ""

    def test_no_hmac_secret_is_baked_in(self, mql_inputs: dict[str, str]) -> None:
        """A committed secret is a leaked secret — this repository is public."""
        assert as_str(mql_inputs["InpSignalHmacKey"]) == ""

    def test_stop_widening_is_off_by_default(self, mql_inputs: dict[str, str]) -> None:
        assert as_bool(mql_inputs["InpAllowStopWidening"]) is False

    def test_opposing_baskets_are_off_by_default(self, mql_inputs: dict[str, str]) -> None:
        assert as_bool(mql_inputs["InpAllowOpposingBaskets"]) is False

    def test_signals_expire(self, mql_inputs: dict[str, str]) -> None:
        """EX-19: a signal with no TTL could be acted on long after Python died."""
        assert as_int(mql_inputs["InpSignalTtlSeconds"]) > 0

    def test_kill_switch_file_is_configured(self, mql_inputs: dict[str, str]) -> None:
        """C-11: the local path is what works when the network does not."""
        assert as_str(mql_inputs["InpKillSwitchFile"]) != ""

    def test_magic_number_is_nonzero(self, mql_inputs: dict[str, str]) -> None:
        """Reconciliation identifies our positions by magic number (EX-15/16)."""
        assert as_int(mql_inputs["InpMagicNumber"]) != 0


class TestValidationLogicParity:
    """The MQL5 validator must reject everything the Python one rejects."""

    def test_mql_validator_covers_each_python_rule(self) -> None:
        source = CONFIG_MQH.read_text(encoding="utf-8")
        validator = source[source.index("string ConfigValidate") :]
        for fragment in (
            "risk_percent_per_trade <= 0.0",
            "risk_percent_per_trade > cfg.risk_percent_hard_cap",
            "max_basket_risk_percent > cfg.max_portfolio_risk_percent",
            "risk_percent_per_trade > cfg.max_basket_risk_percent",
            "max_positions < 1",
            "max_combined_volume <= 0.0",
            "stop_atr_multiple <= 0.0",
            "basket_target_cost_multiple <= 1.0",
        ):
            assert fragment in validator, (
                f"ConfigValidate() is missing the check {fragment!r}, which "
                "RiskConfig.validate() performs"
            )
