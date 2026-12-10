"""The LOCAL emergency stop — path B (spec §2.2).

Usage::

    goldai-emergency-stop <MQL5/Files>                   # SHOW status (safe)
    goldai-emergency-stop <MQL5/Files> --engage          # STOP TRADING
    goldai-emergency-stop <MQL5/Files> --clear --confirm 'RESUME TRADING'

**The bare command only reports.** Engaging requires ``--engage``.

The first version engaged by default, on the reasoning that the shortest
command should work in a panic. The owner then ran it once to see what it did
and halted their own system for an hour without realising — the refusals were
logged, but nothing told them *why* trading had stopped. A destructive default
on a command somebody might run out of curiosity is the wrong trade: in a real
panic the fastest stop is MetaTrader's own AutoTrading button, one click, and
``--engage`` is nine more characters.

**This works with the backend down.** It needs no network, no database and no
running server — it writes (or removes) one file whose *existence* the EA treats
as an emergency stop.

That is the whole mechanism, deliberately. Conflict C-11 observed that SRS §7's
"accessible at all times" cannot be satisfied by a path that depends on a
backend being up. The dumbest possible mechanism is the one most likely to work
at the moment it is needed.

If even this is unavailable, an operator can create
``goldai_emergency_stop.txt`` in MQL5's ``Files`` folder by hand, from any file
manager. This command is a convenience over that fact, not a dependency of it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from goldai.api.killswitch import (
    CLEAR_CONFIRMATION,
    SENTINEL_FILENAME,
    KillSwitchConfig,
    remove_sentinel,
    write_sentinel,
)

__all__ = ["main"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="goldai-emergency-stop",
        description=(
            "Show, engage or clear the LOCAL emergency stop. Works with the "
            "backend down — it only writes a file the EA checks for. With no "
            "flags it only REPORTS; use --engage to actually stop trading."
        ),
        epilog=(
            f"The EA halts whenever {SENTINEL_FILENAME} exists in MQL5's "
            "Files folder. You can also create or delete it by hand."
        ),
    )
    parser.add_argument(
        "mt5_files",
        type=Path,
        help="MQL5 Files directory (MT5: File > Open Data Folder > MQL5 > Files)",
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--engage",
        action="store_true",
        help="STOP TRADING — writes the sentinel the EA halts on",
    )
    action.add_argument(
        "--clear",
        action="store_true",
        help=f"clear the stop; requires --confirm {CLEAR_CONFIRMATION!r}",
    )
    action.add_argument(
        "--status",
        action="store_true",
        help="report without changing anything (this is also the default)",
    )
    parser.add_argument(
        "--reason",
        default="engaged locally by the operator",
        help="recorded in the sentinel file for whoever finds it",
    )
    parser.add_argument("--by", default="operator", help="who engaged it")
    parser.add_argument(
        "--confirm",
        default=None,
        help=f"required with --clear; must be exactly {CLEAR_CONFIRMATION!r}",
    )
    args = parser.parse_args(argv)

    config = KillSwitchConfig(mt5_files_dir=args.mt5_files)
    path = config.sentinel_path
    assert path is not None  # a directory was supplied, so this cannot be None

    # Status is the DEFAULT action: reporting is safe, halting is not.
    if args.status or not (args.engage or args.clear):
        if path.exists():
            print("EMERGENCY STOP IS ENGAGED — trading is halted.")
            print(f"  sentinel: {path}")
            print()
            print(path.read_text().rstrip())
            print()
            print("  To resume:")
            print(f"    goldai-emergency-stop '{args.mt5_files}' --clear "
                  f"--confirm '{CLEAR_CONFIRMATION}'")
            return 0
        print("No emergency stop engaged — trading is permitted by this gate.")
        print(f"  sentinel would be: {path}")
        print()
        print("  To stop trading:")
        print(f"    goldai-emergency-stop '{args.mt5_files}' --engage")
        return 0

    if args.clear:
        # The confirmation phrase mirrors the EA's own Clear(). A stop that a
        # mistyped command can lift is not a stop.
        if args.confirm != CLEAR_CONFIRMATION:
            print(
                f"error: --clear requires --confirm {CLEAR_CONFIRMATION!r}",
                file=sys.stderr,
            )
            print(
                "       The stop has NOT been cleared.",
                file=sys.stderr,
            )
            return 2
        if not path.exists():
            print("No emergency stop was engaged; nothing to clear")
            return 0
        if not remove_sentinel(config):
            print(
                f"error: could not remove {path}; the stop is STILL ENGAGED",
                file=sys.stderr,
            )
            return 1
        print(f"Emergency stop cleared — {path} removed")
        print("The EA will resume on its next check. Verify in the Experts tab.")
        return 0

    # --engage: the only action that halts trading.
    if path.exists():
        print(f"Emergency stop was ALREADY engaged — {path} exists")
        return 0

    if not write_sentinel(config, args.reason, args.by):
        print(
            f"error: could not create {path}\n"
            "       Check the directory exists and is writable. If this host "
            "cannot reach\n"
            "       MT5's Files folder, create the file on the MT5 machine "
            "instead.",
            file=sys.stderr,
        )
        return 1

    print(f"EMERGENCY STOP ENGAGED — wrote {path}")
    print()
    print("  The EA halts on its next check (default: within 1 second).")
    print("  Open positions are still managed and protected; only NEW entries")
    print("  are blocked. Verify in MetaTrader's Experts tab.")
    print()
    print(f"  To resume: goldai-emergency-stop '{args.mt5_files}' --clear "
          f"--confirm '{CLEAR_CONFIRMATION}'")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
