"""The candle type the vendored ICC engine reads (same fields as goldai.core.candles.Candle)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True, slots=True)
class Candle:
    open_time: datetime
    """Bar open, UTC."""
    available_at: datetime
    """open_time + the bar's length: the first moment the closed bar is known."""
    open: float
    high: float
    low: float
    close: float
    tick_volume: int = 0
    spread: int = 0
    real_volume: int = 0


def aggregate(bars: list[Candle], seconds: int) -> list[Candle]:
    """Group closed bars into UTC-aligned bars of ``seconds`` (as the studies did)."""
    out: list[Candle] = []
    cur: list | None = None
    for b in bars:
        ts = int(b.open_time.timestamp())
        start = ts - ts % seconds
        if cur is None or cur[0] != start:
            if cur is not None:
                out.append(_mk(cur, seconds))
            cur = [start, b.open, b.high, b.low, b.close]
        else:
            cur[2] = max(cur[2], b.high)
            cur[3] = min(cur[3], b.low)
            cur[4] = b.close
    if cur is not None:
        out.append(_mk(cur, seconds))
    return out


def _mk(cur: list, seconds: int) -> Candle:
    ot = datetime.fromtimestamp(cur[0], timezone.utc)
    return Candle(ot, ot + timedelta(seconds=seconds), cur[1], cur[2], cur[3], cur[4])
