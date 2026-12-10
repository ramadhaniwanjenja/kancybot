"""M1 momentum scalping — **VERSION 1, FROZEN BASELINE**.

⚠️ **This strategy LOSES MONEY and must not be deployed.** It is retained
deliberately, at the owner's instruction, as the baseline every redesign is
measured against. A v2 that cannot beat a known-losing baseline on identical
data is not an improvement, and keeping v1 runnable makes that comparison
impossible to skip.

Measured result (``docs/11-BACKTEST-REPORT.md``): six runs across three symbols
and both in-sample and out-of-sample periods, six net losses, profit factors
0.72-0.93. Cause: trading costs exceed the gross edge by 1.1x to 8.3x. Two
symbols were gross-POSITIVE and still lost after costs.

**Do not modify this file.** Fix nothing, tune nothing. Its value is that it
reproduces exactly the numbers in the report. The redesign lives in
``scalper_v2.py``; the reasoning is in ``docs/12-MODULE-ARCHITECTURE.md`` §6.

---

Implements ``docs/specs/momentum-spec.md`` §3 exactly. Each of the six BUY
predicates (B1-B6) and six SELL predicates (S1-S6) is evaluated separately and
reported separately, so a rejected bar says *which* predicate failed.

That reporting is not a nicety. SRS §6.2.9 requires rejected signals to be
recorded, and when the signal rate comes out wrong — far too many trades or
none at all — the per-predicate counts are the only thing that says why.

**Nothing here asserts these rules work.** SRS §3.2 calls the indicators
"initial candidates" whose effectiveness "must be established through historical
testing". This module makes them precise enough to be measured; the backtest
decides whether they are worth anything.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from goldai.core.indicators import (
    Candlestick,
    atr,
    body_ratio,
    donchian_high,
    donchian_low,
    ema,
    rsi,
)

__all__ = [
    "MomentumParams",
    "MomentumSignal",
    "Predicate",
    "Side",
    "SignalSeries",
    "evaluate_series",
]

STRATEGY_NAME = "momentum_m1"  # v1; v2 registers separately
"""Must match ``RiskConfig.executable_strategies``. The gate is an allow-list."""


class Side(StrEnum):
    NONE = "none"
    BUY = "buy"
    SELL = "sell"


class Predicate(StrEnum):
    """Which rule rejected a bar. Named per the spec's B1-B6 / S1-S6."""

    WARMUP = "warmup"  # not enough closed bars yet
    EMA_ALIGNMENT = "ema_alignment"  # B1 / S1
    EMA_SLOPE = "ema_slope"  # B2 / S2
    BREAKOUT = "breakout"  # B3 / S3
    RSI_BAND = "rsi_band"  # B4 / S4
    CANDLE_BODY = "candle_body"  # B5 / S5
    VOLATILITY = "volatility"  # B6 / S6

    @property
    def spec_reference(self) -> str:
        return {
            Predicate.WARMUP: "spec §5.1",
            Predicate.EMA_ALIGNMENT: "B1/S1",
            Predicate.EMA_SLOPE: "B2/S2",
            Predicate.BREAKOUT: "B3/S3",
            Predicate.RSI_BAND: "B4/S4",
            Predicate.CANDLE_BODY: "B5/S5",
            Predicate.VOLATILITY: "B6/S6",
        }[self]


@dataclass(frozen=True, slots=True)
class MomentumParams:
    """Strategy parameters.

    **None of these values is a finding.** They are the starting points from
    spec §5, chosen to be reasonable and then measured. The RSI bands and the
    body-ratio floor are the first things a parameter sweep should attack.
    """

    ema_fast_period: int = 9  # SRS §3.2
    ema_slow_period: int = 21  # SRS §3.2
    rsi_period: int = 14  # SRS §3.2
    atr_period: int = 14  # SRS §3.2
    donchian_period: int = 20  # proposed

    rsi_buy_min: float = 55.0
    rsi_buy_max: float = 78.0
    """Two-sided on purpose. Entering a long at RSI 85 buys the end of the move,
    which is also where an ATR-scaled stop is furthest away (spec §3.3)."""

    rsi_sell_min: float = 22.0
    rsi_sell_max: float = 45.0

    min_body_ratio: float = 0.50
    atr_min_pct: float = 0.02
    atr_max_pct: float = 0.30
    """ATR as a percentage of price, bounded BOTH sides: too quiet and the
    spread dominates; too wild and the ATR-scaled stop buys sub-minimum size
    (spec §3.4)."""

    stop_atr_multiple: float = 1.5  # approved, 10-DATA-REPORT §5.4
    warmup_bars: int = 50

    def validate(self) -> list[str]:
        problems: list[str] = []
        if self.ema_fast_period >= self.ema_slow_period:
            problems.append("ema_fast_period must be shorter than ema_slow_period")
        if self.rsi_buy_min >= self.rsi_buy_max:
            problems.append("rsi_buy_min must be below rsi_buy_max")
        if self.rsi_sell_min >= self.rsi_sell_max:
            problems.append("rsi_sell_min must be below rsi_sell_max")
        if not 0.0 <= self.min_body_ratio <= 1.0:
            problems.append("min_body_ratio must be within [0, 1]")
        if self.atr_min_pct >= self.atr_max_pct:
            problems.append("atr_min_pct must be below atr_max_pct")
        if self.stop_atr_multiple <= 0.0:
            problems.append("stop_atr_multiple must be positive")
        if self.warmup_bars < max(
            self.ema_slow_period, self.rsi_period, self.atr_period, self.donchian_period
        ):
            problems.append("warmup_bars must exceed the longest indicator period")
        for period in (
            self.ema_fast_period,
            self.ema_slow_period,
            self.rsi_period,
            self.atr_period,
            self.donchian_period,
        ):
            if period < 1:
                problems.append("all periods must be at least 1")
                break
        return problems


@dataclass(frozen=True, slots=True)
class MomentumSignal:
    """The decision for one bar, with everything needed to audit it."""

    index: int
    side: Side
    rejected_by: Predicate | None
    """``None`` when a signal fired. Otherwise the FIRST predicate that failed,
    evaluated in spec order so the reason is stable and comparable."""

    entry_price: float
    stop_loss: float
    stop_distance: float

    # Indicator readings at the decision, recorded for the signals table so a
    # trade can be reconstructed from its inputs (SRS §6).
    ema_fast: float | None = None
    ema_slow: float | None = None
    rsi: float | None = None
    atr: float | None = None
    body: float | None = None
    prior_high: float | None = None
    prior_low: float | None = None

    @property
    def fired(self) -> bool:
        return self.side is not Side.NONE

    def explanation(self) -> str:
        """Plain-language reason, for the signals feed (SRS §4.4)."""
        if self.fired:
            direction = "BUY" if self.side is Side.BUY else "SELL"
            return (
                f"{direction}: EMA aligned and rising, broke the "
                f"{'high' if self.side is Side.BUY else 'low'} of the prior range, "
                f"RSI {self.rsi:.1f} inside the band, body "
                f"{self.body:.2f} decisive, ATR {self.atr:.4f} in range"
            )
        if self.rejected_by is None:  # pragma: no cover - defensive
            return "no signal"
        return f"no signal: {self.rejected_by.value} failed ({self.rejected_by.spec_reference})"


@dataclass(slots=True)
class SignalSeries:
    """Signals for a whole series, plus why the rest were rejected."""

    symbol: str
    signals: list[MomentumSignal] = field(default_factory=list)
    rejection_counts: dict[Predicate, int] = field(default_factory=dict)

    @property
    def fired(self) -> list[MomentumSignal]:
        return [s for s in self.signals if s.fired]

    @property
    def signal_rate(self) -> float:
        """Fraction of evaluated bars that produced a signal.

        Worth watching on its own: a rate near zero means the filters are too
        tight to measure anything, and a rate near one means they are not
        filtering at all. Either way the backtest result is uninformative.
        """
        if not self.signals:
            return 0.0
        return len(self.fired) / len(self.signals)

    def rejection_summary(self) -> str:
        if not self.rejection_counts:
            return "no rejections recorded"
        ordered = sorted(self.rejection_counts.items(), key=lambda kv: kv[1], reverse=True)
        return ", ".join(f"{p.value}={n}" for p, n in ordered)


def evaluate_series(
    bars: list[Candlestick],
    params: MomentumParams,
    *,
    symbol: str = "",
) -> SignalSeries:
    """Evaluate every bar in ``bars`` and return the signals.

    Indicators are computed once over the whole series rather than per bar. That
    is safe **only because every indicator in this project is causal** — index
    *i* depends on inputs at indices ≤ *i* — which is property-tested in
    ``test_indicators.py``. Without that guarantee this would be look-ahead bias
    hiding behind vectorisation (risk S-2).

    ``test_momentum.py`` additionally replays bar by bar and asserts the results
    are identical, so the optimisation cannot silently introduce leakage.
    """
    problems = params.validate()
    if problems:
        raise ValueError("invalid momentum parameters: " + "; ".join(problems))

    series = SignalSeries(symbol=symbol)
    if len(bars) <= params.warmup_bars:
        return series

    closes = [b.close for b in bars]
    ema_fast = ema(closes, params.ema_fast_period)
    ema_slow = ema(closes, params.ema_slow_period)
    rsi_values = rsi(closes, params.rsi_period)
    atr_values = atr(bars, params.atr_period)
    highs = donchian_high(bars, params.donchian_period)
    lows = donchian_low(bars, params.donchian_period)

    for i in range(params.warmup_bars, len(bars)):
        signal = _evaluate_bar(
            i, bars, ema_fast, ema_slow, rsi_values, atr_values, highs, lows, params
        )
        series.signals.append(signal)
        if signal.rejected_by is not None:
            series.rejection_counts[signal.rejected_by] = (
                series.rejection_counts.get(signal.rejected_by, 0) + 1
            )
    return series


def _evaluate_bar(
    i: int,
    bars: list[Candlestick],
    ema_fast: list[float | None],
    ema_slow: list[float | None],
    rsi_values: list[float | None],
    atr_values: list[float | None],
    highs: list[float | None],
    lows: list[float | None],
    params: MomentumParams,
) -> MomentumSignal:
    bar = bars[i]
    fast = ema_fast[i]
    slow = ema_slow[i]
    fast_prev = ema_fast[i - 1]
    rsi_now = rsi_values[i]
    atr_now = atr_values[i]
    prior_high = highs[i]
    prior_low = lows[i]

    def result(
        side: Side, rejected: Predicate | None, stop_distance: float = 0.0
    ) -> MomentumSignal:
        if side is Side.BUY:
            stop = bar.close - stop_distance
        elif side is Side.SELL:
            stop = bar.close + stop_distance
        else:
            stop = 0.0
        return MomentumSignal(
            index=i,
            side=side,
            rejected_by=rejected,
            entry_price=bar.close,
            stop_loss=stop,
            stop_distance=stop_distance,
            ema_fast=fast,
            ema_slow=slow,
            rsi=rsi_now,
            atr=atr_now,
            body=body_ratio(bar),
            prior_high=prior_high,
            prior_low=prior_low,
        )

    # Any indicator still warming up means the bar cannot be judged. `None` is
    # used rather than 0.0 precisely so this is impossible to miss.
    if (
        fast is None
        or slow is None
        or fast_prev is None
        or rsi_now is None
        or atr_now is None
        or prior_high is None
        or prior_low is None
    ):
        return result(Side.NONE, Predicate.WARMUP)

    body = body_ratio(bar)
    atr_pct = 100.0 * atr_now / bar.close if bar.close > 0.0 else 0.0
    stop_distance = atr_now * params.stop_atr_multiple

    # --- volatility gate: applies to both directions, checked once ----------
    if not (params.atr_min_pct <= atr_pct <= params.atr_max_pct):
        return result(Side.NONE, Predicate.VOLATILITY)

    bullish_alignment = fast > slow
    bearish_alignment = fast < slow

    # --- BUY: B1..B6 in spec order -----------------------------------------
    if bullish_alignment:
        if not fast > fast_prev:
            return result(Side.NONE, Predicate.EMA_SLOPE)  # B2
        if not bar.close > prior_high:
            return result(Side.NONE, Predicate.BREAKOUT)  # B3
        if not params.rsi_buy_min <= rsi_now <= params.rsi_buy_max:
            return result(Side.NONE, Predicate.RSI_BAND)  # B4
        if not (body >= params.min_body_ratio and bar.close > bar.open):
            return result(Side.NONE, Predicate.CANDLE_BODY)  # B5
        return result(Side.BUY, None, stop_distance)

    # --- SELL: S1..S6 ------------------------------------------------------
    if bearish_alignment:
        if not fast < fast_prev:
            return result(Side.NONE, Predicate.EMA_SLOPE)  # S2
        if not bar.close < prior_low:
            return result(Side.NONE, Predicate.BREAKOUT)  # S3
        if not params.rsi_sell_min <= rsi_now <= params.rsi_sell_max:
            return result(Side.NONE, Predicate.RSI_BAND)  # S4
        if not (body >= params.min_body_ratio and bar.close < bar.open):
            return result(Side.NONE, Predicate.CANDLE_BODY)  # S5
        return result(Side.SELL, None, stop_distance)

    # EMAs exactly equal: no alignment either way.
    return result(Side.NONE, Predicate.EMA_ALIGNMENT)
