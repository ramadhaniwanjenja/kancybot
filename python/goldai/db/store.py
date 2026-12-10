"""Repository over the control-surface schema.

Implements ``docs/specs/control-surface-spec.md`` §3 and §5.

**The guarantee this module exists to provide:** a config value cannot change
without its audit row, because they are the *same write*. ``config_history`` is
append-only and the current value of a key is its newest row — so there is no
UPDATE path that could skip the audit, and "write the value, then log it" (two
statements that can diverge) is not expressible here.

The same shape applies to module switches and emergency stops. A cleared stop
keeps its record: "it was stopped and then cleared" is precisely what an
incident review needs to see.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

__all__ = [
    "DEFAULT_CONFIG",
    "ConfigChange",
    "EmergencyStopRecord",
    "Module",
    "SystemEvent",
    "clear_emergency_stop",
    "config_history",
    "effective_config",
    "engage_emergency_stop",
    "log_error",
    "module_states",
    "open_emergency_stop",
    "record_event",
    "set_config",
    "set_module",
]


class Module(StrEnum):
    """The three independently switchable modules."""

    SCALPING = "scalping"
    ICC = "icc"
    NEWS = "news"


#: Defaults, used when a key has no history yet (first boot).
#:
#: Every one of these is OFF or conservative on purpose. A control surface whose
#: first boot enables trading is a control surface that trades before anyone has
#: looked at it. The three modules default to OFF for the same reason.
#:
#: Values marked "pending" below are live decisions recorded in DECISIONS.md;
#: they are NOT settled, and the UI shows them flagged.
DEFAULT_CONFIG: dict[str, str] = {
    # --- trading mode
    "trading_mode": "demo",              # never "live" by default
    "automatic_trading": "false",
    # --- risk (ADR-010; the 10 % vs 35 % conflict is ADR-016, undecided)
    "risk_percent_per_trade": "10.0",    # pending: ADR-016 recommends 1-2
    "daily_max_loss_percent": "20.0",
    "total_drawdown_halt_percent": "35.0",
    "max_positions": "5",
    # --- scalper lifecycle
    "min_hold_seconds": "60",
    "max_hold_minutes": "60",
    "session_start_utc": "13",
    "session_end_utc": "17",
    # --- news
    "news_blackout_enabled": "false",    # unverified gate; see ADR-017
    "news_pre_event_minutes": "30",
    "news_post_event_minutes": "15",
    # --- S/R
    "sr_scoring_model": "freshness_v2",  # ADR-015
    "sr_confirmation_enabled": "false",  # measured small; see 15-SCALPER-V2 §5.4
}

#: Keys whose current value is a live, undecided question. Surfaced by the API
#: so the dashboard can show them flagged rather than as settled settings.
PENDING_DECISIONS: dict[str, str] = {
    "risk_percent_per_trade": (
        "10 % and the 35 % drawdown halt are mutually incompatible — five "
        "consecutive losses is a 41 % drawdown. See 15-SCALPER-V2-REPORT.md "
        "§5.1; recommendation is 1-2 %."
    ),
    "total_drawdown_halt_percent": (
        "Conflicts with risk_percent_per_trade at 10 %. Same decision."
    ),
    "news_blackout_enabled": (
        "Correct and tested, but never run against a real exported calendar. "
        "Run CalendarExport.mq5 first."
    ),
}


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class ConfigChange:
    id: int
    key: str
    old_value: str | None
    new_value: str
    changed_by: str
    changed_at: str
    reason: str


@dataclass(frozen=True, slots=True)
class EmergencyStopRecord:
    id: int
    engaged_at: str
    engaged_by: str
    reason: str
    source: str
    sentinel_path: str | None
    sentinel_written: bool
    cleared_at: str | None
    cleared_by: str | None

    @property
    def active(self) -> bool:
        return self.cleared_at is None


@dataclass(frozen=True, slots=True)
class SystemEvent:
    id: int
    occurred_at: str
    kind: str
    detail: str
    actor: str | None


# --------------------------------------------------------------------- config


def effective_config(connection: sqlite3.Connection) -> dict[str, str]:
    """Current config: the newest row per key, over the defaults.

    Defaults are applied as a base layer rather than seeded as rows, so an
    unset key reads as its default and the history shows only *actual* changes.
    Seeding would fill the audit trail with writes nobody made.
    """
    values = dict(DEFAULT_CONFIG)
    rows = connection.execute(
        """
        SELECT key, new_value FROM config_history
        WHERE id IN (SELECT MAX(id) FROM config_history GROUP BY key)
        """
    ).fetchall()
    for row in rows:
        values[row["key"]] = row["new_value"]
    return values


def set_config(
    connection: sqlite3.Connection,
    key: str,
    value: str,
    *,
    changed_by: str,
    reason: str = "",
) -> ConfigChange:
    """Change one config value. The audit row IS the change (LN-3).

    ``reason`` is OPTIONAL. LN-3 requires that no rule change be *silent* —
    it is satisfied by recording what changed, from what, by whom and when.
    Demanding a typed justification for every click was my addition, and for a
    single-operator app it made the three main switches tiresome to use without
    making the trail more complete. A blank reason is stored as
    ``"(no reason given)"`` so the row is still unambiguous.
    """
    if not key.strip():
        raise ValueError("config key cannot be empty")
    note = reason.strip() or "(no reason given)"

    previous = effective_config(connection).get(key)
    stamp = _now()

    connection.execute("BEGIN")
    try:
        cursor = connection.execute(
            """
            INSERT INTO config_history
                (key, old_value, new_value, changed_by, changed_at, reason)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (key, previous, value, changed_by, stamp, note),
        )
        row_id = int(cursor.lastrowid or 0)
        connection.execute(
            """
            INSERT INTO system_events (occurred_at, kind, detail, actor)
            VALUES (?, 'config_changed', ?, ?)
            """,
            (stamp, f"{key}: {previous!r} -> {value!r} ({note})", changed_by),
        )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise

    return ConfigChange(
        id=row_id,
        key=key,
        old_value=previous,
        new_value=value,
        changed_by=changed_by,
        changed_at=stamp,
        reason=note,
    )


def config_history(
    connection: sqlite3.Connection, key: str | None = None, limit: int = 200
) -> list[ConfigChange]:
    """The audit trail, newest first (LN-3)."""
    if key is None:
        rows = connection.execute(
            "SELECT * FROM config_history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    else:
        rows = connection.execute(
            "SELECT * FROM config_history WHERE key = ? "
            "ORDER BY id DESC LIMIT ?",
            (key, limit),
        ).fetchall()
    return [
        ConfigChange(
            id=r["id"], key=r["key"], old_value=r["old_value"],
            new_value=r["new_value"], changed_by=r["changed_by"],
            changed_at=r["changed_at"], reason=r["reason"],
        )
        for r in rows
    ]


# -------------------------------------------------------------------- modules


def module_states(connection: sqlite3.Connection) -> dict[Module, bool]:
    """Each module's current state. Default OFF."""
    states = dict.fromkeys(Module, False)
    rows = connection.execute(
        """
        SELECT module, enabled FROM module_state
        WHERE id IN (SELECT MAX(id) FROM module_state GROUP BY module)
        """
    ).fetchall()
    for row in rows:
        try:
            states[Module(row["module"])] = bool(row["enabled"])
        except ValueError:
            continue  # an unknown module name in the DB is ignored, not fatal
    return states


def set_module(
    connection: sqlite3.Connection,
    module: Module,
    enabled: bool,
    *,
    changed_by: str,
    reason: str = "",
) -> None:
    """Switch one module. Append-only and audited, same as config.

    ``reason`` is optional for the same reason as :func:`set_config`: LN-3 asks
    that the change not be silent, and who/what/when already achieves that.
    """
    note = reason.strip() or "(no reason given)"
    stamp = _now()
    connection.execute("BEGIN")
    try:
        connection.execute(
            """
            INSERT INTO module_state
                (module, enabled, changed_by, changed_at, reason)
            VALUES (?, ?, ?, ?, ?)
            """,
            (module.value, 1 if enabled else 0, changed_by, stamp, note),
        )
        connection.execute(
            """
            INSERT INTO system_events (occurred_at, kind, detail, actor)
            VALUES (?, 'module_switched', ?, ?)
            """,
            (
                stamp,
                f"{module.value} -> {'ON' if enabled else 'OFF'} ({note})",
                changed_by,
            ),
        )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise


# ------------------------------------------------------------ emergency stop


def open_emergency_stop(
    connection: sqlite3.Connection,
) -> EmergencyStopRecord | None:
    """The active stop, or ``None``. One at a time by construction."""
    row = connection.execute(
        "SELECT * FROM emergency_stops WHERE cleared_at IS NULL "
        "ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return _stop(row) if row else None


def _stop(row: sqlite3.Row) -> EmergencyStopRecord:
    return EmergencyStopRecord(
        id=row["id"],
        engaged_at=row["engaged_at"],
        engaged_by=row["engaged_by"],
        reason=row["reason"],
        source=row["source"],
        sentinel_path=row["sentinel_path"],
        sentinel_written=bool(row["sentinel_written"]),
        cleared_at=row["cleared_at"],
        cleared_by=row["cleared_by"],
    )


def engage_emergency_stop(
    connection: sqlite3.Connection,
    *,
    engaged_by: str,
    reason: str,
    source: str,
    sentinel_path: str | None = None,
    sentinel_written: bool = False,
) -> EmergencyStopRecord:
    """Engage the stop, or return the existing one unchanged.

    Idempotent: engaging while already engaged returns the active record rather
    than stacking a second one. An emergency stop pressed twice is still one
    emergency, and a second row would make "when did this start?" ambiguous.
    """
    existing = open_emergency_stop(connection)
    if existing is not None:
        return existing

    stamp = _now()
    connection.execute("BEGIN")
    try:
        cursor = connection.execute(
            """
            INSERT INTO emergency_stops
                (engaged_at, engaged_by, reason, source,
                 sentinel_path, sentinel_written)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                stamp, engaged_by, reason, source,
                sentinel_path, 1 if sentinel_written else 0,
            ),
        )
        row_id = int(cursor.lastrowid or 0)
        connection.execute(
            """
            INSERT INTO system_events (occurred_at, kind, detail, actor)
            VALUES (?, 'emergency_stop_engaged', ?, ?)
            """,
            (stamp, f"{source}: {reason}", engaged_by),
        )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise

    return EmergencyStopRecord(
        id=row_id, engaged_at=stamp, engaged_by=engaged_by, reason=reason,
        source=source, sentinel_path=sentinel_path,
        sentinel_written=sentinel_written, cleared_at=None, cleared_by=None,
    )


def clear_emergency_stop(
    connection: sqlite3.Connection, *, cleared_by: str
) -> EmergencyStopRecord | None:
    """Clear the active stop. Returns the cleared record, or ``None``.

    The row is kept and marked, never deleted — "it was stopped and then
    cleared" is what an incident review needs to see.
    """
    existing = open_emergency_stop(connection)
    if existing is None:
        return None

    stamp = _now()
    connection.execute("BEGIN")
    try:
        connection.execute(
            "UPDATE emergency_stops SET cleared_at = ?, cleared_by = ? "
            "WHERE id = ?",
            (stamp, cleared_by, existing.id),
        )
        connection.execute(
            """
            INSERT INTO system_events (occurred_at, kind, detail, actor)
            VALUES (?, 'emergency_stop_cleared', ?, ?)
            """,
            (stamp, f"cleared stop #{existing.id}", cleared_by),
        )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise

    return EmergencyStopRecord(
        id=existing.id, engaged_at=existing.engaged_at,
        engaged_by=existing.engaged_by, reason=existing.reason,
        source=existing.source, sentinel_path=existing.sentinel_path,
        sentinel_written=existing.sentinel_written,
        cleared_at=stamp, cleared_by=cleared_by,
    )


# --------------------------------------------------------------------- events


def record_event(
    connection: sqlite3.Connection,
    kind: str,
    detail: str,
    *,
    actor: str | None = None,
) -> None:
    connection.execute(
        "INSERT INTO system_events (occurred_at, kind, detail, actor) "
        "VALUES (?, ?, ?, ?)",
        (_now(), kind, detail, actor),
    )


def recent_events(
    connection: sqlite3.Connection, limit: int = 100
) -> list[SystemEvent]:
    rows = connection.execute(
        "SELECT * FROM system_events ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [
        SystemEvent(
            id=r["id"], occurred_at=r["occurred_at"], kind=r["kind"],
            detail=r["detail"], actor=r["actor"],
        )
        for r in rows
    ]


def log_error(
    connection: sqlite3.Connection,
    severity: str,
    component: str,
    message: str,
    context: dict[str, object] | None = None,
) -> None:
    connection.execute(
        "INSERT INTO error_log (occurred_at, severity, component, message, "
        "context) VALUES (?, ?, ?, ?, ?)",
        (
            _now(), severity, component, message,
            json.dumps(context) if context else None,
        ),
    )
