"""Ingest a SpecDump and print the Phase 1 broker/feasibility report.

Usage::

    goldai-ingest-specs path/to/goldai_specs.json [--equity 10] [--risk 10]

This is the step that replaces every estimated number in the documentation with
the broker's real figures (requirement EX-13, SRS §2). Run it on the JSON that
``mql5/Scripts/GoldAiTrader/SpecDump.mq5`` writes to ``MQL5\\Files``.

The feasibility table it prints is the deliverable that decides the risk
thresholds in ``docs/07-RISK-POLICY.md``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from goldai.core.sizing import assess_feasibility
from goldai.core.symbols import SpecDump, load_spec_dump

_RULE = "=" * 100


def _fmt(value: float, digits: int = 2) -> str:
    """Format a float, collapsing infinities to something readable."""
    if value != value:  # NaN
        return "n/a"
    if value == float("inf"):
        return "n/a"
    return f"{value:,.{digits}f}"


def report(dump: SpecDump, equity: float, risk_pct: float) -> int:
    """Print the report. Returns a process exit code."""
    print(_RULE)
    print("GOLD AI TRADER — Broker Specification & Risk Feasibility Report")
    print(_RULE)

    stamp = dump.generated_at_gmt.isoformat() if dump.generated_at_gmt else "unknown"
    offset_h = dump.server_gmt_offset_sec / 3600.0
    print(f"Dump taken         : {stamp} GMT")
    print(f"Broker server time : GMT{offset_h:+.1f}  (all session and daily boundaries use this)")
    print(f"Account            : {dump.account_currency}, leverage 1:{dump.account_leverage}")
    print(f"Demo               : {dump.is_demo}        Hedging: {dump.is_hedging}")
    print(f"Testing at         : equity ${equity:,.2f}, risk {risk_pct:.1f}% per trade")

    warnings = dump.warnings()
    if warnings:
        print()
        print("WARNINGS")
        for w in warnings:
            print(f"  !  {w}")

    if not dump.specs:
        print("\nNo symbols resolved. Check the symbol patterns and your Market Watch.")
        return 1

    # ---------------------------------------------------------------- contracts
    print()
    print("CONTRACT SPECIFICATIONS (as reported by the broker)")
    print("-" * 100)
    header = (
        f"{'symbol':<14}{'class':<9}{'min lot':>9}{'step':>9}"
        f"{'contract':>11}{'stops lvl':>11}{'$/price unit':>14}{'filling':>12}"
    )
    print(header)
    print("-" * 100)
    for spec in dump.specs.values():
        per_unit = spec.value_per_price_unit(spec.volume_min)
        print(
            f"{spec.symbol:<14}{spec.asset_class:<9}"
            f"{spec.volume_min:>9.2f}{spec.volume_step:>9.2f}"
            f"{spec.contract_size:>11,.0f}{spec.stops_level:>11d}"
            f"{per_unit:>14.4f}{'/'.join(spec.filling_modes) or 'RETURN':>12}"
        )
    print("  '$/price unit' = account-currency P/L for a 1.0 move in price, at the MINIMUM lot.")

    # -------------------------------------------------------------- feasibility
    print()
    print(f"RISK FEASIBILITY at ${equity:,.2f} / {risk_pct:.1f}%")
    print("-" * 100)
    print(
        f"{'symbol':<14}{'budget':>9}{'broker min':>12}{'spread':>10}"
        f"{'usable stop':>13}{'costs':>9}{'implied risk':>14}{'min equity':>12}   verdict"
    )
    print("-" * 100)

    infeasible: list[str] = []
    required_equity = 0.0

    for spec in dump.specs.values():
        r = assess_feasibility(spec, equity, risk_pct)
        verdict = "OK" if r.feasible else f"REFUSE ({r.reason.value})"
        if not r.feasible:
            infeasible.append(spec.symbol)
            if r.min_equity_for_target_risk != float("inf"):
                required_equity = max(required_equity, r.min_equity_for_target_risk)
        print(
            f"{spec.symbol:<14}{_fmt(r.risk_budget):>9}"
            f"{_fmt(r.broker_min_stop_price, 4):>12}{_fmt(r.spread_price, 4):>10}"
            f"{_fmt(r.effective_min_stop_price, 4):>13}"
            f"{_fmt(r.effective_min_stop_cost):>9}"
            f"{_fmt(r.implied_risk_pct_at_min_stop, 1) + '%':>14}"
            f"{_fmt(r.min_equity_for_target_risk):>12}   {verdict}"
        )

    print()
    print("  'usable stop'   = max(broker minimum, 2 x spread). A stop inside the spread is")
    print("                    hit by the spread itself at entry, so the broker's floor alone")
    print("                    understates the real constraint on crypto and indices.")
    print("  'implied risk'  = the risk % actually taken if forced to trade at the usable stop.")
    print("                    Where it exceeds your configured risk, that setting is")
    print("                    unachievable at this equity and the system refuses the trade")
    print("                    rather than quietly trading at the higher figure.")
    print()
    print("  NOTE: 'OK' here means the stop is technically placeable, not that it is a")
    print("  sensible stop. A $80 stop on BTC clears the spread but sits far inside normal")
    print("  BTC movement. Feasibility against REALISTIC, volatility-based stops needs")
    print("  measured ATR per symbol, which is the other half of the Phase 1 deliverable.")

    # ------------------------------------------------------------------ summary
    print()
    print(_RULE)
    if infeasible:
        print(f"NOT TRADEABLE at ${equity:,.2f} / {risk_pct:.1f}%: {', '.join(infeasible)}")
        print(
            f"To trade every configured symbol at {risk_pct:.1f}% risk, "
            f"equity must be at least ${required_equity:,.2f}."
        )
        print("Options: deposit more, or accept the higher implied risk shown above.")
    else:
        print(f"All {len(dump.specs)} symbols are tradeable at ${equity:,.2f} / {risk_pct:.1f}%.")
    print(_RULE)

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="goldai-ingest-specs",
        description="Ingest a SpecDump.mq5 JSON file and print the broker/feasibility report.",
    )
    parser.add_argument("path", type=Path, help="Path to goldai_specs.json")
    parser.add_argument(
        "--equity", type=float, default=10.0, help="Equity to test against (default: 10)"
    )
    parser.add_argument(
        "--risk", type=float, default=10.0, help="Risk %% per trade to test (default: 10)"
    )
    args = parser.parse_args(argv)

    if not args.path.exists():
        print(f"error: {args.path} does not exist", file=sys.stderr)
        print(
            "Run mql5/Scripts/GoldAiTrader/SpecDump.mq5 in MetaTrader 5 first; it writes\n"
            "goldai_specs.json into the terminal's MQL5\\Files directory.",
            file=sys.stderr,
        )
        return 2

    try:
        dump = load_spec_dump(args.path)
    except (ValueError, KeyError) as exc:
        print(f"error: {args.path} is not a valid SpecDump document: {exc}", file=sys.stderr)
        return 2

    return report(dump, args.equity, args.risk)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
