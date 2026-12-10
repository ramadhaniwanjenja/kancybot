"""Higher-timeframe S/R context for lower-timeframe entries (SR-11, spec §6.3).

SRS §4.3 asks for "higher-timeframe levels providing context for lower-timeframe
entries", and roadmap Phase 4's exit gate asks for that influence to be
*demonstrable*. This is the piece that makes it testable: M5 zones gating M1
entries, with the timeframes kept honestly separate.

**Why this exists rather than scoring M1 zones directly.** The freshness
calibration in :mod:`goldai.analysis.sr_scoring` was measured on M5/M15/H1/H4.
Applying it to M1 would be extrapolating a fitted number onto data it was never
checked against. Running the zones on M5 and the entries on M1 uses the
calibration exactly where it was validated — and is what the requirement
actually asked for anyway.

**The alignment rule.** A decision at time *t* may only use an M5 bar whose
``available_at <= t``. An M5 bar covering 10:00-10:05 is not knowable at 10:02,
and using it would hand the strategy two minutes of foresight — the single
easiest way to make a cross-timeframe filter look brilliant (risk S-2).
:meth:`HigherTimeframeContext.advance_to` enforces that, and
``test_sr_context.py`` asserts it bar by bar.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from goldai.analysis.support_resistance import (
    SRParams,
    StrengthBand,
    SupportResistanceEngine,
    Zone,
    ZoneKind,
    ZoneState,
)
from goldai.core.candles import Candle
from goldai.core.indicators import Candlestick

__all__ = ["ContextVerdict", "HigherTimeframeContext"]


@dataclass(frozen=True, slots=True)
class ContextVerdict:
    """Whether higher-timeframe structure permits an entry, and why."""

    confirmed: bool
    reason: str
    blocking_zone: Zone | None = None
    distance_atr: float | None = None

    @property
    def blocked(self) -> bool:
        return not self.confirmed


class HigherTimeframeContext:
    """Streams higher-timeframe bars alongside a lower-timeframe backtest.

    Usage is strictly time-ordered: call :meth:`advance_to` with the decision
    time, then :meth:`confirms`. The context never looks past the timestamp it
    was advanced to.
    """

    def __init__(
        self,
        candles: list[Candle],
        timeframe: str,
        params: SRParams | None = None,
    ) -> None:
        self.timeframe = timeframe
        self.params = params or SRParams()
        self._candles = candles
        self._next = 0
        self._engine = SupportResistanceEngine(timeframe, self.params)

        self.bars_consumed = 0
        self.blocked_count = 0
        self.confirmed_count = 0

    def advance_to(self, moment: datetime) -> None:
        """Feed every higher-timeframe bar that had closed by ``moment``.

        Uses ``available_at`` (bar close), never ``open_time``. A bar is not
        knowable while it is still forming.
        """
        while (
            self._next < len(self._candles)
            and self._candles[self._next].available_at <= moment
        ):
            candle = self._candles[self._next]
            self._engine.update(
                Candlestick(
                    open=candle.open,
                    high=candle.high,
                    low=candle.low,
                    close=candle.close,
                )
            )
            self._next += 1
            self.bars_consumed += 1

    def confirms(self, side: str, entry_price: float) -> ContextVerdict:
        """Spec §6.3 — "do not buy into a wall", now with a meaningful wall.

        Under the V1 composite this rule was unusable: it keyed on
        ``band is STRONG``, and STRONG selected the zones that held *least*
        often (``docs/13-SR-REPORT.md``). Under the freshness scorer STRONG
        means the 1-touch population, measured at a 68-69 % hold rate
        out-of-sample, so blocking entries that run into one is finally
        blocking something real.

        Whether it improves net expectancy is a separate question, answered by
        measurement in ``docs/14-SR-FRESHNESS-REPORT.md`` §5 — not by this
        docstring.
        """
        normalised = side.strip().upper()
        if normalised not in {"BUY", "SELL"}:
            raise ValueError(f"side must be BUY or SELL, got {side!r}")

        atr = self._engine.atr
        if atr is None or atr <= 0:
            # No ATR yet means no usable context. Confirming is the right
            # default: the filter's job is to veto, and a filter that cannot
            # see anything must not block every trade during warmup.
            self.confirmed_count += 1
            return ContextVerdict(True, "higher-timeframe ATR not yet available")

        limit = self.params.confirm_atr_distance
        blocking = (
            ZoneKind.RESISTANCE if normalised == "BUY" else ZoneKind.SUPPORT
        )

        for zone in self._engine.zones_near(entry_price, limit):
            if zone.score.band is not StrengthBand.STRONG:
                continue
            if zone.state is ZoneState.BROKEN:
                continue
            if zone.effective_kind is not blocking:
                continue

            in_the_way = (
                zone.lower >= entry_price
                if normalised == "BUY"
                else zone.upper <= entry_price
            )
            if not in_the_way:
                continue

            distance = zone.distance_in_atr(entry_price)
            if distance <= limit:
                self.blocked_count += 1
                return ContextVerdict(
                    False,
                    (
                        f"{self.timeframe} strong {blocking.value} "
                        f"{zone.lower:.5f}-{zone.upper:.5f} is {distance:.2f} "
                        f"ATR away (limit {limit:.2f}, "
                        f"hold estimate {zone.score.total:.0%})"
                    ),
                    blocking_zone=zone,
                    distance_atr=distance,
                )

        self.confirmed_count += 1
        return ContextVerdict(
            True, f"no strong opposing {self.timeframe} zone within {limit:.2f} ATR"
        )

    @property
    def zones_known(self) -> int:
        return len(self._engine.zones(published_only=False))
