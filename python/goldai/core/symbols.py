"""Broker symbol specifications.

Every number here comes from the broker via ``mql5/Scripts/GoldAiTrader/SpecDump.mq5``.
Nothing is hardcoded or assumed — SRS §2 requires that contract specifications,
minimum stop distance, commissions, spread and execution conditions "must be
obtained from MT5 rather than assumed" (requirement EX-13).

The specs are *versioned* rather than overwritten: a backtest must be evaluated
against the specs of its own era, because brokers change contract sizes, stop
levels and margin requirements over time.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

__all__ = [
    "AssetClass",
    "SpecDump",
    "SymbolSpec",
    "load_spec_dump",
    "normalize_gmt_offset",
]


class AssetClass:
    """Asset-class tags.

    These are *ours*, not the broker's. They exist because the four instruments
    behave differently in ways that affect trading logic — not just pricing:

    * ``METAL``  gold: 24/5, London + New York drive it
    * ``ENERGY`` oil: 24/5 with a daily break, driven by EIA/OPEC rather than
      the USD macro events in SRS §5.1
    * ``CRYPTO`` bitcoin: 24/7, no session structure, no swap-free weekend
    * ``INDEX``  nasdaq: cash-session driven, gaps over the close
    """

    METAL = "metal"
    ENERGY = "energy"
    CRYPTO = "crypto"
    INDEX = "index"
    FX = "fx"
    UNKNOWN = "unknown"


# Pattern -> asset class. Matched against the *resolved* broker symbol name,
# uppercased, so suffixed names (XAUUSDm, BTCUSD.r) still classify correctly.
_CLASS_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("XAU", "GOLD", "XAG", "SILVER", "XPT", "XPD"), AssetClass.METAL),
    (("OIL", "WTI", "BRENT", "UKOIL", "USOIL", "XTI", "XBR"), AssetClass.ENERGY),
    (("BTC", "ETH", "XRP", "SOL", "LTC", "DOGE", "ADA"), AssetClass.CRYPTO),
    (("USTEC", "NAS", "NDX", "US100", "US30", "US500", "SPX", "DAX", "GER"), AssetClass.INDEX),
)


def classify(symbol: str) -> str:
    """Best-effort asset class for a broker symbol name."""
    upper = symbol.upper()
    for needles, cls in _CLASS_HINTS:
        if any(n in upper for n in needles):
            return cls
    return AssetClass.UNKNOWN


@dataclass(frozen=True, slots=True)
class SymbolSpec:
    """One symbol's broker-reported contract specification.

    Immutable on purpose: a spec is an observation made at a point in time, not
    mutable configuration. To reflect a broker change, ingest a new dump.
    """

    symbol: str
    asset_class: str

    # Price precision
    digits: int
    point: float
    tick_size: float
    tick_value_loss: float
    contract_size: float

    # Volume constraints
    volume_min: float
    volume_max: float
    volume_step: float

    # Distance constraints, in POINTS. The reason small accounts fail (F-6, F-11).
    stops_level: int
    freeze_level: int

    # Execution
    trade_mode: str
    calc_mode: str
    filling_modes: tuple[str, ...]

    # Cost of carry — must be included in basket P/L (EX-9, EX-10)
    swap_long: float
    swap_short: float

    # Margin. The broker publishes 0.0 on this account, meaning margin derives
    # from leverage rather than a per-symbol override; the EA asks the server via
    # OrderCalcMargin, which is authoritative (F-4).
    margin_initial: float = 0.0
    margin_maintenance: float = 0.0

    swap_mode: str = "POINTS"
    swap_rollover_3days: int = 3
    """Weekday carrying triple swap. 0 = Sunday ... 3 = Wednesday, 5 = Friday."""

    # Live snapshot at dump time (indicative only; never used for decisions)
    bid: float | None = None
    ask: float | None = None
    spread_points_now: float | None = None

    currency_profit: str = "USD"
    description: str = ""

    # ------------------------------------------------------------------ derived

    @property
    def min_stop_price(self) -> float:
        """Broker minimum stop distance, in price units.

        ``0.0`` means the broker imposes no fixed minimum, in which case the
        binding constraint is spread and freeze level instead.
        """
        return self.stops_level * self.point

    def value_per_price_unit(self, lots: float) -> float:
        """Account-currency P/L for a 1.0 move in price, at ``lots``.

        Derived from the broker's own tick value rather than from
        ``contract_size``, because for indices and crypto the two can disagree —
        ``USTEC`` reports ``contract_size == 1`` with a pip size of 0.1, and
        ``USTEC_x100`` reports 100. Trusting ``contract_size`` alone would
        misprice risk by 100x on exactly the instruments the user asked for.
        """
        if self.tick_size > 0.0 and self.tick_value_loss > 0.0:
            return (self.tick_value_loss / self.tick_size) * lots
        # Fallback for an incomplete dump: assumes profit currency == account
        # currency, which holds for all four configured symbols on a USD account.
        return self.contract_size * lots

    def swap_cost_per_night(self, lots: float, *, is_long: bool) -> float:
        """Overnight carry in account currency. Negative = a cost to us.

        Only ``swap_mode == "POINTS"`` is computed, which is what all four
        configured symbols use on the live Exness demo. Any other mode returns
        ``0.0`` and is surfaced by :meth:`SpecDump.warnings`, because silently
        returning zero for a mode we have not implemented would understate
        holding cost — the exact error this method exists to prevent.

        Why this matters more than it looks: on the real account, gold's long
        swap is **-627.4 points**, which at 0.01 lot is **-$0.63 per night**.
        Against a $10 risk budget that is 6.3 % of the trade's entire risk
        allowance, every night. Over three nights it reaches 19 %. A strategy
        that holds positions — which ICC does by design — can be turned from
        profitable to unprofitable by carry alone, so it is charged explicitly
        in the backtest rather than ignored.
        """
        if self.swap_mode != "POINTS":
            return 0.0
        swap_points = self.swap_long if is_long else self.swap_short
        # One point is worth `point * value_per_price_unit(lots)`.
        return swap_points * self.point * self.value_per_price_unit(lots)

    def swap_cost_over_nights(self, lots: float, *, is_long: bool, nights: int) -> float:
        """Carry over ``nights``, ignoring which weekday the hold starts on.

        A deliberate simplification: one night in the week is charged triple
        (``swap_rollover_3days``), so the true cost depends on the calendar. This
        returns the straight-line figure and the backtest applies the weekday
        rule against real timestamps. Flagged here so the difference is not
        mistaken for precision it does not have.
        """
        return self.swap_cost_per_night(lots, is_long=is_long) * nights

    def normalize_volume(self, lots: float) -> float:
        """Snap ``lots`` DOWN to a tradeable volume, or 0.0 if below minimum.

        Always rounds **down**. Rounding up silently exceeds the risk budget,
        which is risk F-13 — the whole point of computing a size at all.
        """
        if self.volume_step <= 0.0:
            return 0.0
        steps = int((lots + 1e-9) / self.volume_step)  # epsilon absorbs float noise
        snapped = steps * self.volume_step
        snapped = round(snapped, 8)
        if snapped < self.volume_min:
            return 0.0
        return min(snapped, self.volume_max)

    # ------------------------------------------------------------------ parsing

    @classmethod
    def from_dump(cls, raw: dict[str, Any]) -> SymbolSpec:
        """Build from one entry of the SpecDump ``symbols`` array."""
        symbol = str(raw["symbol"])
        filling = str(raw.get("filling_modes", ""))
        return cls(
            symbol=symbol,
            asset_class=classify(symbol),
            digits=int(raw["digits"]),
            point=float(raw["point"]),
            tick_size=float(raw["tick_size"]),
            tick_value_loss=float(raw["tick_value_loss"]),
            contract_size=float(raw["contract_size"]),
            volume_min=float(raw["volume_min"]),
            volume_max=float(raw["volume_max"]),
            volume_step=float(raw["volume_step"]),
            stops_level=int(raw["stops_level"]),
            freeze_level=int(raw["freeze_level"]),
            trade_mode=str(raw["trade_mode"]),
            calc_mode=str(raw["calc_mode"]),
            filling_modes=tuple(m for m in filling.split(",") if m),
            margin_initial=float(raw.get("margin_initial", 0.0)),
            margin_maintenance=float(raw.get("margin_maintenance", 0.0)),
            swap_long=float(raw.get("swap_long", 0.0)),
            swap_short=float(raw.get("swap_short", 0.0)),
            swap_mode=str(raw.get("swap_mode", "POINTS")),
            swap_rollover_3days=int(raw.get("swap_rollover_3days", 3)),
            bid=_opt_float(raw.get("bid")),
            ask=_opt_float(raw.get("ask")),
            spread_points_now=_opt_float(raw.get("spread_points_now")),
            currency_profit=str(raw.get("currency_profit", "USD")),
            description=str(raw.get("description", "")),
        )


@dataclass(frozen=True, slots=True)
class SpecDump:
    """A full SpecDump document: account context plus every resolved symbol."""

    generated_at_gmt: datetime | None
    server_gmt_offset_sec: int
    account_currency: str
    account_leverage: int
    is_demo: bool
    is_hedging: bool
    specs: dict[str, SymbolSpec]
    unresolved: tuple[str, ...]

    def __getitem__(self, symbol: str) -> SymbolSpec:
        return self.specs[symbol]

    def by_class(self, asset_class: str) -> list[SymbolSpec]:
        return [s for s in self.specs.values() if s.asset_class == asset_class]

    def warnings(self) -> list[str]:
        """Conditions that should stop development, surfaced loudly.

        These map to named requirements rather than taste: EX-17 (account and
        symbol compatibility) and F-9 (no accidental live trading).
        """
        out: list[str] = []
        if not self.is_demo:
            out.append(
                "Account is NOT a demo account. Development and testing must use demo "
                "only until live trading is explicitly authorised (F-9)."
            )
        if not self.is_hedging:
            out.append(
                "Account is NOT in Hedging mode, which SRS §2 requires for basket "
                "management (EX-17)."
            )
        for pattern in self.unresolved:
            out.append(f"Symbol pattern {pattern!r} matched no broker symbol (P-8).")
        for spec in self.specs.values():
            if spec.trade_mode != "FULL":
                out.append(
                    f"{spec.symbol}: trade_mode is {spec.trade_mode}, not FULL — "
                    "the broker restricts trading on this symbol."
                )
            if not spec.filling_modes:
                out.append(
                    f"{spec.symbol}: broker reports no FOK/IOC/BOC filling mode; "
                    "order requests must use ORDER_FILLING_RETURN."
                )
            if spec.swap_mode not in {"POINTS", "DISABLED"}:
                out.append(
                    f"{spec.symbol}: swap_mode is {spec.swap_mode}, which the carry "
                    "calculation does not implement — holding cost would be "
                    "understated as zero. Implement it before holding positions "
                    "overnight on this symbol."
                )
        return out


def _opt_float(value: Any) -> float | None:
    return None if value is None else float(value)


def normalize_gmt_offset(raw_seconds: int) -> int:
    """Round a raw server-minus-GMT difference to a real timezone offset.

    The exporter reads ``TimeCurrent()`` and ``TimeGMT()`` a moment apart, so the
    raw difference carries a second or two of noise — a real dump from a GMT+0
    server reported ``-1``. Left uncorrected that shifts every converted
    timestamp by a second, which silently misaligns bars against session and
    news boundaries (risk P-5).

    Real offsets are whole multiples of 15 minutes, so rounding to the nearest
    900 seconds recovers the intended value. Applied on load as well as in the
    exporter, so dumps already taken are handled correctly.
    """
    step = 900
    return round(raw_seconds / step) * step


def _parse_dt(value: Any) -> datetime | None:
    """Parse the SpecDump's ``YYYY.MM.DD HH:MM:SS`` timestamps."""
    if not value:
        return None
    try:
        return datetime.strptime(str(value), "%Y.%m.%d %H:%M:%S")
    except ValueError:
        return None


def load_spec_dump(path: str | Path) -> SpecDump:
    """Load and validate a ``goldai_specs.json`` produced by SpecDump.mq5."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))

    account = raw.get("account", {})
    specs: dict[str, SymbolSpec] = {}
    unresolved: list[str] = []

    for entry in raw.get("symbols", []):
        if not entry.get("resolved"):
            unresolved.append(str(entry.get("pattern", "?")))
            continue
        spec = SymbolSpec.from_dump(entry)
        specs[spec.symbol] = spec

    return SpecDump(
        generated_at_gmt=_parse_dt(raw.get("generated_at_gmt")),
        server_gmt_offset_sec=normalize_gmt_offset(int(raw.get("server_gmt_offset_sec", 0))),
        account_currency=str(account.get("currency", "USD")),
        account_leverage=int(account.get("leverage", 0)),
        is_demo=bool(account.get("is_demo", False)),
        is_hedging=bool(account.get("is_hedging", False)),
        specs=specs,
        unresolved=tuple(unresolved),
    )
