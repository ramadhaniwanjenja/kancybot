"""ICC analyzer: Indication -> Correction -> Continuation, made mechanical.

VENDORED COPY of python/goldai/analysis/icc.py (the engine the studies measured).
Only change: ``ICCResult.current`` reports the live setup for the session screen.
Keep the rules identical; change them in goldai first.

Implements ``docs/02-ICC-RESEARCH-SPEC.md`` (approved 2026-12-13, v0.3) with
the owner's choices: **4H markup, 1H entry**, Daily trend reported but not
required, and **both stop placements** produced so they can be measured.

**Analysis only (ADR-007).** This module produces setups and signals. It has no
path to an order. The backtest in ``cli/icc_report.py`` measures what the
signals would have done; nothing here trades.

The rules, and where each comes from
------------------------------------

==========  ============================================================  ==========
Step        Mechanical rule                                               Spec
==========  ============================================================  ==========
Swings      Fractal pivot, strength N, strict. Labelled HH/HL/LH/LL        MS-2, MS-9
            against the previous pivot of the same kind (wick prices).
Levels      A swing's *level* is its candle **body** extreme               MS-10/11
            (max(open, close) for highs, min for lows).
Indication  A closed 4H candle beyond the latest unbroken 4H swing          I-1, I-2,
            level. Each swing can indicate once. **Never a signal.**        I-5, I-7
Key level   The broken swing level.                                       I-6
Creator     The latest 4H swing low confirmed before the broken high       INV-1
            (mirror for sells). A 1H close beyond it kills the setup.
Correction  On 1H, a swing high *lower than the indication peak* forms     C-1, C-9,
            after the indication (a lower high; mirror for sells).          E-4
Entry       A 1H close crossing back over that lower high's level, with    E-1, C-8,
            the close also on the right side of the key level.             C-9
SL1 tight   Beyond the correction's extreme on 1H, + buffer.               E-9/E-10
SL2 wide    Beyond the latest confirmed 4H swing on the stop side, + buf.  E-9/E-11
TP1         Where the indication stopped: the peak before the entry.       E-13
TP2         The nearest 4H swing level beyond TP1 (next opposing level). E-12
Filters     No entries outside 07:00-21:00 UTC or in the first 4 hours     E-7, E-8
            after the weekly open. Setups expire after 30 4H bars.         G-3
==========  ============================================================  ==========

Everything in the "Filters" row, the buffer, and the exact correction test are
**our** engineering substitutions for SCI's discretion (spec §7), not his
methodology.

Causality: a pivot of strength N at bar *i* is only used from bar *i+N*; a
4H bar is only used once its close time has passed on the 1H clock; signals
fill at the **next** 1H open. Same guarantees as ``core.structure``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

from gna.icc.candles import Candle

__all__ = [
    "Direction",
    "ICCParams",
    "SetupEnd",
    "Signal",
    "Swing",
    "SwingTracker",
    "run_icc",
]


class Direction(StrEnum):
    BUY = "buy"
    SELL = "sell"


class SetupEnd(StrEnum):
    SIGNALLED = "signalled"
    INVALIDATED = "invalidated"   # creator broken (INV-1)
    REPLACED = "replaced"         # a newer indication superseded it (I-8)
    EXPIRED = "expired"           # G-3


@dataclass(frozen=True, slots=True)
class ICCParams:
    pivot_strength_h4: int = 3
    pivot_strength_h1: int = 3
    pivot_strength_d1: int = 3
    sl_buffer_atr: float = 0.10
    """Stop buffer in 1H ATR(14). E-11: stops get room, never sit on the level."""
    atr_period: int = 14
    max_setup_h4_bars: int = 30
    session_start_hour_utc: int = 7
    session_end_hour_utc: int = 21
    gap_hours: float = 6.0
    """A gap longer than this between 1H bars is a market close (weekend)."""
    skip_bars_after_gap: int = 4

    def __post_init__(self) -> None:
        for name in ("pivot_strength_h4", "pivot_strength_h1", "pivot_strength_d1"):
            if getattr(self, name) < 1:
                raise ValueError(f"{name} must be at least 1")
        if self.max_setup_h4_bars < 1:
            raise ValueError("max_setup_h4_bars must be at least 1")


# --------------------------------------------------------------------- swings


@dataclass(slots=True)
class Swing:
    index: int
    time: datetime
    is_high: bool
    price: float
    """Wick extreme. Used for labels and stops."""
    level: float
    """Body extreme (MS-10). Used for key levels and breaks."""
    label: str
    """HH / LH / HL / LL / EQ, or '' for the first of its kind."""
    confirmed_at: int
    broken: bool = False


class SwingTracker:
    """Streaming fractal pivots for one timeframe.

    Same rule as ``core.structure.find_pivots`` (strict on both sides), fed one
    closed bar at a time so a pivot appears exactly when it became knowable.
    """

    def __init__(self, strength: int) -> None:
        self.strength = strength
        self.bars: list[Candle] = []
        self.swings: list[Swing] = []
        self._last_high: float | None = None
        self._last_low: float | None = None

    def add(self, bar: Candle) -> list[Swing]:
        self.bars.append(bar)
        now = len(self.bars) - 1
        c = now - self.strength
        if c < self.strength:
            return []
        window = range(c - self.strength, c + self.strength + 1)
        b = self.bars[c]
        new: list[Swing] = []
        if all(b.high > self.bars[j].high for j in window if j != c):
            label = _label(b.high, self._last_high, is_high=True)
            self._last_high = b.high
            new.append(Swing(c, b.open_time, True, b.high, max(b.open, b.close), label, now))
        if all(b.low < self.bars[j].low for j in window if j != c):
            label = _label(b.low, self._last_low, is_high=False)
            self._last_low = b.low
            new.append(Swing(c, b.open_time, False, b.low, min(b.open, b.close), label, now))
        self.swings.extend(new)
        return new

    def latest(self, *, is_high: bool, before_index: int | None = None) -> Swing | None:
        for s in reversed(self.swings):
            if s.is_high is is_high and (before_index is None or s.index < before_index):
                return s
        return None

    def trend(self) -> str:
        """MS-2: 'up' needs HH and HL; 'down' needs LH and LL."""
        highs = [s for s in self.swings if s.is_high][-2:]
        lows = [s for s in self.swings if not s.is_high][-2:]
        if len(highs) < 2 or len(lows) < 2:
            return "unknown"
        hr = highs[1].price > highs[0].price
        lr = lows[1].price > lows[0].price
        if hr and lr:
            return "up"
        if not hr and not lr:
            return "down"
        return "ranging"


def _label(price: float, previous: float | None, *, is_high: bool) -> str:
    if previous is None:
        return ""
    if price == previous:
        return "EQ"
    if is_high:
        return "HH" if price > previous else "LH"
    return "HL" if price > previous else "LL"


# --------------------------------------------------------------------- output


@dataclass(frozen=True, slots=True)
class Signal:
    direction: Direction
    signal_time: datetime
    """Close time of the 1H bar that triggered."""
    entry_index_h1: int
    """Index of the 1H bar whose OPEN is the fill."""
    key_level: float
    creator: float
    indication_time: datetime
    lower_high_level: float
    """The correction swing whose break triggered (a lower high for buys)."""
    sl_tight: float
    sl_wide: float
    tp1: float | None
    tp2: float | None
    d1_trend: str
    h4_trend: str


@dataclass(slots=True)
class _Setup:
    direction: Direction
    key_level: float
    creator: float
    indication_time: datetime
    start_h1: int
    """First 1H bar inside the indication 4H candle."""
    h4_bars: int = 0


@dataclass(slots=True)
class ICCResult:
    signals: list[Signal] = field(default_factory=list)
    setups_started: int = 0
    setup_ends: dict[str, int] = field(default_factory=dict)
    filtered: dict[str, int] = field(default_factory=dict)
    h4_swings: list[Swing] = field(default_factory=list)
    current: dict | None = None
    """The setup still open after the last bar (None if none): direction, key level,
    creator, indication time, and the correction level to break if one has formed."""


def _count(d: dict[str, int], key: str) -> None:
    d[key] = d.get(key, 0) + 1


# ------------------------------------------------------------------- engine


def run_icc(
    h1: list[Candle],
    h4: list[Candle],
    d1: list[Candle] | None = None,
    params: ICCParams | None = None,
) -> ICCResult:
    """Walk the 1H series, feeding 4H/D1 bars as they close. Causal throughout."""
    p = params or ICCParams()
    out = ICCResult()

    t4 = SwingTracker(p.pivot_strength_h4)
    t1 = SwingTracker(p.pivot_strength_h1)
    td = SwingTracker(p.pivot_strength_d1)
    i4 = 0
    id1 = 0
    setup: _Setup | None = None

    atr: float | None = None
    seed: list[float] = []
    bars_since_gap = 10**9

    def end(reason: SetupEnd) -> None:
        nonlocal setup
        _count(out.setup_ends, reason.value)
        setup = None

    for j, bar in enumerate(h1):
        # ---- weekly-open bookkeeping (E-8)
        if j > 0 and (bar.open_time - h1[j - 1].open_time) > timedelta(hours=p.gap_hours):
            bars_since_gap = 0
        else:
            bars_since_gap += 1

        # ---- 1H ATR, Wilder, same seeding as the S/R engine
        if j > 0:
            pc = h1[j - 1].close
            tr = max(bar.high - bar.low, abs(bar.high - pc), abs(bar.low - pc))
            if atr is None:
                seed.append(tr)
                if len(seed) == p.atr_period:
                    atr = sum(seed) / p.atr_period
            else:
                atr = (atr * (p.atr_period - 1) + tr) / p.atr_period

        # ---- feed every higher-timeframe bar that has closed by now
        while d1 is not None and id1 < len(d1) and d1[id1].available_at <= bar.available_at:
            td.add(d1[id1])
            id1 += 1
        while i4 < len(h4) and h4[i4].available_at <= bar.available_at:
            b4 = h4[i4]
            t4.add(b4)
            if setup is not None:
                setup.h4_bars += 1
                if setup.h4_bars > p.max_setup_h4_bars:
                    end(SetupEnd.EXPIRED)
            new = _indication(t4, b4, i4)
            if new is not None:
                direction, key, creator = new
                if setup is not None:
                    end(SetupEnd.REPLACED)
                # first 1H bar inside this 4H candle
                start = j
                while start > 0 and h1[start - 1].open_time >= b4.open_time:
                    start -= 1
                setup = _Setup(direction, key, creator, b4.open_time, start)
                out.setups_started += 1
            i4 += 1

        t1.add(bar)

        if setup is None or atr is None:
            continue

        buy = setup.direction is Direction.BUY

        # ---- INV-1: the creator is broken on a close
        if (buy and bar.close < setup.creator) or (not buy and bar.close > setup.creator):
            end(SetupEnd.INVALIDATED)
            continue

        # ---- correction: the latest 1H swing after the indication that is a
        #      lower high (buys) / higher low (sells) than the peak before it
        lh = _correction_swing(t1, h1, setup, j)
        if lh is None:
            continue
        prev = h1[j - 1].close
        crossed = (bar.close > lh.level >= prev) if buy else (bar.close < lh.level <= prev)
        if not crossed:
            continue
        key_ok = bar.close > setup.key_level if buy else bar.close < setup.key_level
        if not key_ok:
            _count(out.filtered, "wrong_side_of_key_level")
            continue
        if j + 1 >= len(h1):
            continue  # no next bar to fill on
        close_time = bar.available_at
        hour = close_time.hour
        if not (p.session_start_hour_utc <= hour < p.session_end_hour_utc):
            _count(out.filtered, "outside_session")
            continue
        if bars_since_gap < p.skip_bars_after_gap:
            _count(out.filtered, "weekly_open_gap")
            continue

        out.signals.append(_build_signal(setup, h1, t4, td, t1, j, atr, p))
        end(SetupEnd.SIGNALLED)

    out.h4_swings = t4.swings
    if setup is not None:
        lh = _correction_swing(t1, h1, setup, len(h1) - 1) if h1 else None
        out.current = {
            "direction": setup.direction.value,
            "key_level": setup.key_level,
            "creator": setup.creator,
            "indication_time": setup.indication_time,
            "correction_level": lh.level if lh is not None else None,
        }
    return out


def _indication(t4: SwingTracker, bar: Candle, i4: int) -> tuple[Direction, float, float] | None:
    """I-1/I-2/I-7: a 4H close beyond the latest unbroken swing level."""
    hi = t4.latest(is_high=True)
    lo = t4.latest(is_high=False)
    if hi is not None and not hi.broken and bar.close > hi.level:
        hi.broken = True
        creator = t4.latest(is_high=False, before_index=hi.index)
        if creator is not None:
            return Direction.BUY, hi.level, creator.price
    if lo is not None and not lo.broken and bar.close < lo.level:
        lo.broken = True
        creator = t4.latest(is_high=True, before_index=lo.index)
        if creator is not None:
            return Direction.SELL, lo.level, creator.price
    return None


def _correction_swing(t1: SwingTracker, h1: list[Candle], s: _Setup, j: int) -> Swing | None:
    """The newest confirmed 1H swing that proves a correction happened.

    For a buy: a swing HIGH after the indication began whose price is below the
    highest high between the indication and that swing (C-1: a lower high).
    That is what makes this ICC and not "break and retest" (E-4).
    """
    buy = s.direction is Direction.BUY
    for sw in reversed(t1.swings):
        if sw.index < s.start_h1:
            break
        if sw.is_high is not buy:
            continue
        seg = h1[s.start_h1 : sw.index]
        if not seg:
            continue
        if buy and sw.price < max(b.high for b in seg):
            return sw
        if not buy and sw.price > min(b.low for b in seg):
            return sw
    return None


def _build_signal(
    s: _Setup,
    h1: list[Candle],
    t4: SwingTracker,
    td: SwingTracker,
    t1: SwingTracker,
    j: int,
    atr: float,
    p: ICCParams,
) -> Signal:
    buy = s.direction is Direction.BUY
    seg = h1[s.start_h1 : j + 1]
    buf = p.sl_buffer_atr * atr
    entry_ref = h1[j + 1].open

    if buy:
        peak = max(b.high for b in seg)
        peak_idx = s.start_h1 + max(range(len(seg)), key=lambda k: seg[k].high)
        corr_low = min(b.low for b in h1[peak_idx : j + 1])
        sl_tight = corr_low - buf
        h4_low = next((sw.price for sw in reversed(t4.swings)
                       if not sw.is_high and sw.price < entry_ref), None)
        sl_wide = min(sl_tight, (h4_low if h4_low is not None else s.creator) - buf)
        tp1: float | None = peak if peak > entry_ref else None
        floor = max(entry_ref, peak)
        tp2 = min((sw.level for sw in t4.swings
                   if sw.is_high and sw.level > floor), default=None)
    else:
        peak = min(b.low for b in seg)
        peak_idx = s.start_h1 + min(range(len(seg)), key=lambda k: seg[k].low)
        corr_high = max(b.high for b in h1[peak_idx : j + 1])
        sl_tight = corr_high + buf
        h4_high = next((sw.price for sw in reversed(t4.swings)
                        if sw.is_high and sw.price > entry_ref), None)
        sl_wide = max(sl_tight, (h4_high if h4_high is not None else s.creator) + buf)
        tp1 = peak if peak < entry_ref else None
        floor = min(entry_ref, peak)
        tp2 = max((sw.level for sw in t4.swings
                   if not sw.is_high and sw.level < floor), default=None)

    lh = _correction_swing(t1, h1, s, j)
    return Signal(
        direction=s.direction,
        signal_time=h1[j].available_at,
        entry_index_h1=j + 1,
        key_level=s.key_level,
        creator=s.creator,
        indication_time=s.indication_time,
        lower_high_level=lh.level if lh else float("nan"),
        sl_tight=sl_tight,
        sl_wide=sl_wide,
        tp1=tp1,
        tp2=tp2,
        d1_trend=td.trend(),
        h4_trend=t4.trend(),
    )
