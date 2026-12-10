"""The dual-path emergency stop.

Implements ``docs/specs/control-surface-spec.md`` §2, which resolves conflict
**C-11**: SRS §7 requires the emergency stop be "accessible at all times", and
a single backend-dependent path is not accessible when the backend is down.

So there are two, and they are independent by construction:

| Path | Mechanism | Works when |
|---|---|---|
| **A — remote** | the EA polls ``GET /halt`` | the backend is up |
| **B — local** | the sentinel FILE exists | always; no network, no backend,
  no database, not even Python |

Path B is deliberately the dumbest mechanism available. The EA engages on the
**mere existence** of ``goldai_emergency_stop.txt`` in MQL5's ``Files``
directory — content is informational. An operator can trigger it from a file
manager. Anything cleverer would have more ways to fail at exactly the moment
it must not.

**The limitation, stated rather than hidden.** Under ADR-001's split deployment
the backend runs on Linux and MT5 on a Windows VPS, and the backend cannot
write a file on another machine. There, path A covers the network case and
path B requires VPS access. The case neither covers — backend down *and* no VPS
access — is why the EA's own ``RiskGate`` holds the hard limits independently
(EX-18). This module reports which paths are actually live rather than
implying both always are.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from goldai.db import store

__all__ = [
    "CLEAR_CONFIRMATION",
    "SENTINEL_FILENAME",
    "HaltStatus",
    "KillSwitchConfig",
    "clear",
    "engage",
    "halt_status",
    "write_sentinel",
]

#: Must match ``InpKillSwitchFile`` in ``mql5/Include/GoldAiTrader/Config.mqh``.
#: If these diverge the backend writes a file nothing reads, and the local path
#: silently stops working — so the parity is asserted by a test.
SENTINEL_FILENAME = "goldai_emergency_stop.txt"

#: Clearing requires this exact phrase, mirroring the EA's ``Clear()``.
#: A stop that a stray request can clear is not a stop.
CLEAR_CONFIRMATION = "RESUME TRADING"


@dataclass(frozen=True, slots=True)
class KillSwitchConfig:
    """Where the sentinel lives, if the backend can reach it at all."""

    mt5_files_dir: Path | None = None
    """MQL5 ``Files`` directory, or ``None`` under split deployment.

    ``None`` is not a misconfiguration — it is the honest state when MT5 runs
    on another host. The backend then serves only path A.
    """

    @property
    def sentinel_path(self) -> Path | None:
        if self.mt5_files_dir is None:
            return None
        return self.mt5_files_dir / SENTINEL_FILENAME

    @property
    def can_write_sentinel(self) -> bool:
        return self.mt5_files_dir is not None


@dataclass(frozen=True, slots=True)
class HaltStatus:
    """What ``GET /halt`` returns. Deliberately small — the EA polls it often."""

    halt: bool
    reason: str
    engaged_at: str | None = None
    source: str | None = None
    sentinel_present: bool = False
    sentinel_path: str | None = None

    @property
    def paths_live(self) -> tuple[str, ...]:
        """Which stop paths are actually available right now.

        Reported so the UI can say "local path unavailable — MT5 is on another
        host" rather than implying a protection that is not there.
        """
        live = ["remote"]
        if self.sentinel_path is not None:
            live.append("local_file")
        return tuple(live)


def write_sentinel(
    config: KillSwitchConfig, reason: str, engaged_by: str
) -> bool:
    """Create the sentinel file. Returns whether it now exists.

    Written in the same human-readable shape as the EA's own
    ``WriteSentinel()``, including the line telling the reader how to undo it —
    whoever finds this file may not be whoever created it.

    Never raises. A failure to write path B must not prevent path A from being
    recorded; the caller stores the outcome so the UI can show that only one
    path engaged.
    """
    path = config.sentinel_path
    if path is None:
        return False
    if path.exists():
        return True

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "GOLD AI TRADER emergency stop\r\n"
            f"engaged_at_utc: {datetime.now(UTC).isoformat()}\r\n"
            "reason: KILL_REMOTE_COMMAND\r\n"
            f"detail: {reason}\r\n"
            f"engaged_by: {engaged_by}\r\n"
            "\r\n"
            "Delete this file to allow trading to resume.\r\n"
        )
    except OSError:
        return False
    return path.exists()


def remove_sentinel(config: KillSwitchConfig) -> bool:
    """Delete the sentinel. Returns whether it is now absent."""
    path = config.sentinel_path
    if path is None:
        return True
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return False
    return not path.exists()


def halt_status(
    connection: sqlite3.Connection, config: KillSwitchConfig
) -> HaltStatus:
    """Current halt state, from **both** paths.

    The file is checked as well as the database, because an operator may have
    created it directly — that is the whole point of path B. A status that only
    read the database would report "trading" while the EA was halted.
    """
    sentinel = config.sentinel_path
    present = bool(sentinel and sentinel.exists())
    record = store.open_emergency_stop(connection)

    if record is not None:
        return HaltStatus(
            halt=True,
            reason=record.reason,
            engaged_at=record.engaged_at,
            source=record.source,
            sentinel_present=present,
            sentinel_path=str(sentinel) if sentinel else None,
        )

    if present:
        return HaltStatus(
            halt=True,
            reason=(
                "sentinel file present — engaged locally, outside the backend"
            ),
            source="local_file",
            sentinel_present=True,
            sentinel_path=str(sentinel),
        )

    return HaltStatus(
        halt=False,
        reason="no emergency stop engaged",
        sentinel_present=False,
        sentinel_path=str(sentinel) if sentinel else None,
    )


def engage(
    connection: sqlite3.Connection,
    config: KillSwitchConfig,
    *,
    reason: str,
    engaged_by: str,
    source: str = "api",
) -> HaltStatus:
    """Engage both paths as far as each is available.

    The sentinel is written FIRST. If the process dies between the two writes,
    the outcome that matters — the EA actually halting — has already happened.
    Recording first and dying would leave a database saying "stopped" and a
    terminal still trading, which is the worse failure.
    """
    if not reason.strip():
        raise ValueError("an emergency stop must carry a reason")

    written = write_sentinel(config, reason, engaged_by)
    store.engage_emergency_stop(
        connection,
        engaged_by=engaged_by,
        reason=reason,
        source=source,
        sentinel_path=str(config.sentinel_path) if config.sentinel_path else None,
        sentinel_written=written,
    )
    return halt_status(connection, config)


def clear(
    connection: sqlite3.Connection,
    config: KillSwitchConfig,
    *,
    confirmation: str,
    cleared_by: str,
) -> tuple[bool, str]:
    """Clear both paths. Returns ``(cleared, message)``.

    Requires the exact confirmation phrase, mirroring the EA. If the sentinel
    cannot be removed the clear **fails** and the database record stays open —
    reporting success while the EA remains halted would be a lie the operator
    acts on.
    """
    # Trimmed before comparing. A trailing newline from a shell heredoc or a
    # space from copy-paste carries the same intent, and the phrase exists to
    # stop a STRAY CLICK — whitespace does not enable one.
    if confirmation.strip() != CLEAR_CONFIRMATION:
        return False, (
            f"confirmation phrase required: type exactly "
            f"{CLEAR_CONFIRMATION!r}"
        )

    if not remove_sentinel(config):
        return False, (
            "could not remove the sentinel file, so the EA would stay halted; "
            "the stop has NOT been cleared"
        )

    record = store.clear_emergency_stop(connection, cleared_by=cleared_by)
    if record is None:
        status = halt_status(connection, config)
        if status.halt:
            return False, status.reason
        return True, "no emergency stop was engaged"

    return True, f"emergency stop #{record.id} cleared"
