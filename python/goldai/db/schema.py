"""Database schema and migration runner.

Implements ``docs/specs/control-surface-spec.md`` §5. SQLite is what is built
and tested; the DDL stays inside a portable subset so the PostgreSQL migration
(ADR-004) is a translation rather than a rewrite — but that path is
**unverified**, because Postgres is not installed here and claiming otherwise
would be untested.

**The one design decision that matters: config is append-only.**

LN-3 forbids "silent change of trading rules during live operation". The usual
shape — a mutable settings row plus an audit log written alongside — can
diverge: any code path that forgets the log silently defeats the requirement.

So there is no settings row. ``config_history`` *is* the config, and the current
value of a key is simply its newest row. There is no UPDATE statement to
bypass, which makes the audit trail structural rather than disciplined.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "MIGRATIONS",
    "Migration",
    "apply_migrations",
    "connect",
    "current_version",
]


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    name: str
    statements: tuple[str, ...]


#: Timestamps are ISO-8601 UTC text in SQLite. Stored as text rather than as a
#: Unix integer so a human reading the file with any tool sees a readable time —
#: this database is a forensic record, and an integer there costs nothing to
#: write and a lot to read during an incident. The Postgres variant uses
#: ``timestamptz``.
MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version=1,
        name="control_surface_core",
        statements=(
            # --- auth -------------------------------------------------------
            # Only the HASH is stored (spec §4). A database dump must not yield
            # a working credential, so there is nowhere to put the plaintext.
            """
            CREATE TABLE IF NOT EXISTS api_tokens (
                id            INTEGER PRIMARY KEY,
                label         TEXT    NOT NULL,
                token_hash    TEXT    NOT NULL UNIQUE,
                salt          TEXT    NOT NULL,
                created_at    TEXT    NOT NULL,
                last_used_at  TEXT,
                revoked_at    TEXT
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_api_tokens_hash "
            "ON api_tokens(token_hash)",

            # --- config: APPEND ONLY (LN-3) ---------------------------------
            # There is deliberately no UNIQUE on `key`: many rows per key is
            # the point. The newest row wins.
            """
            CREATE TABLE IF NOT EXISTS config_history (
                id          INTEGER PRIMARY KEY,
                key         TEXT    NOT NULL,
                old_value   TEXT,
                new_value   TEXT    NOT NULL,
                changed_by  TEXT    NOT NULL,
                changed_at  TEXT    NOT NULL,
                reason      TEXT    NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_config_history_key "
            "ON config_history(key, id DESC)",

            # --- the three module switches ----------------------------------
            """
            CREATE TABLE IF NOT EXISTS module_state (
                id          INTEGER PRIMARY KEY,
                module      TEXT    NOT NULL,
                enabled     INTEGER NOT NULL CHECK (enabled IN (0, 1)),
                changed_by  TEXT    NOT NULL,
                changed_at  TEXT    NOT NULL,
                reason      TEXT    NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_module_state_module "
            "ON module_state(module, id DESC)",

            # --- emergency stop latch ---------------------------------------
            # Append-only as well: a cleared stop leaves its record behind.
            # "It was stopped and then cleared" is exactly what an incident
            # review needs to see.
            """
            CREATE TABLE IF NOT EXISTS emergency_stops (
                id             INTEGER PRIMARY KEY,
                engaged_at     TEXT    NOT NULL,
                engaged_by     TEXT    NOT NULL,
                reason         TEXT    NOT NULL,
                source         TEXT    NOT NULL,
                sentinel_path  TEXT,
                sentinel_written INTEGER NOT NULL DEFAULT 0
                               CHECK (sentinel_written IN (0, 1)),
                cleared_at     TEXT,
                cleared_by     TEXT
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_emergency_stops_open "
            "ON emergency_stops(cleared_at, id DESC)",

            # --- system events ----------------------------------------------
            """
            CREATE TABLE IF NOT EXISTS system_events (
                id          INTEGER PRIMARY KEY,
                occurred_at TEXT    NOT NULL,
                kind        TEXT    NOT NULL,
                detail      TEXT    NOT NULL,
                actor       TEXT
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_system_events_time "
            "ON system_events(id DESC)",

            # --- error log ---------------------------------------------------
            """
            CREATE TABLE IF NOT EXISTS error_log (
                id          INTEGER PRIMARY KEY,
                occurred_at TEXT    NOT NULL,
                severity    TEXT    NOT NULL,
                component   TEXT    NOT NULL,
                message     TEXT    NOT NULL,
                context     TEXT
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_error_log_time "
            "ON error_log(id DESC)",
        ),
    ),
    Migration(
        version=2,
        name="analysis_outputs",
        statements=(
            # --- S/R zones (SR-12, SR-13) -----------------------------------
            # `score_components` is JSON text, not five columns: SR-13 requires
            # the breakdown be reportable, and the component SET changed once
            # already (V1's five became V2's one measured rate). A JSON column
            # survives that; five named columns would need a migration each
            # time the model changes.
            """
            CREATE TABLE IF NOT EXISTS sr_zones (
                id               INTEGER PRIMARY KEY,
                symbol           TEXT    NOT NULL,
                timeframe        TEXT    NOT NULL,
                kind             TEXT    NOT NULL,
                lower_bound      REAL    NOT NULL,
                upper_bound      REAL    NOT NULL,
                state            TEXT    NOT NULL,
                score            REAL    NOT NULL,
                band             TEXT    NOT NULL,
                scoring_model    TEXT    NOT NULL,
                score_components TEXT    NOT NULL,
                touch_count      INTEGER NOT NULL,
                formed_at_index  INTEGER NOT NULL,
                as_of_index      INTEGER NOT NULL,
                recorded_at      TEXT    NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_sr_zones_symbol "
            "ON sr_zones(symbol, timeframe, id DESC)",

            # --- news (NW-4) -------------------------------------------------
            # `available_at` is carried here for the same reason candles carry
            # it: news actuals are revised, and a query that filters on the
            # scheduled time reads the future (LN-5).
            """
            CREATE TABLE IF NOT EXISTS news_events (
                id           INTEGER PRIMARY KEY,
                kind         TEXT    NOT NULL,
                name         TEXT    NOT NULL,
                event_time   TEXT    NOT NULL,
                available_at TEXT    NOT NULL,
                revision     INTEGER NOT NULL DEFAULT 0,
                importance   TEXT    NOT NULL,
                currency     TEXT    NOT NULL,
                previous     REAL,
                forecast     REAL,
                actual       REAL,
                recorded_at  TEXT    NOT NULL,
                UNIQUE (kind, event_time, revision)
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_news_events_time "
            "ON news_events(event_time, revision)",

            # `probability` is NULLABLE and that is the requirement, not an
            # oversight: NW-5 forbids an uncalibrated number, so the column
            # must be able to hold "no answer" (see 16-NEWS-ENGINE-REPORT §1).
            """
            CREATE TABLE IF NOT EXISTS news_scenarios (
                id                 INTEGER PRIMARY KEY,
                news_event_id      INTEGER NOT NULL REFERENCES news_events(id),
                condition          TEXT    NOT NULL,
                direction          TEXT    NOT NULL,
                sign_confidence    TEXT    NOT NULL,
                probability        REAL,
                calibration_status TEXT    NOT NULL,
                sample_size        INTEGER NOT NULL DEFAULT 0,
                explanation        TEXT    NOT NULL,
                recorded_at        TEXT    NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_news_scenarios_event "
            "ON news_scenarios(news_event_id)",
        ),
    ),
)


def connect(path: Path | str) -> sqlite3.Connection:
    """Open a connection with the settings this schema assumes.

    ``foreign_keys`` is OFF by default in SQLite, which would make the
    ``news_scenarios`` reference decorative. WAL mode lets the UI read while a
    writer is active, which is the normal state of this application.
    """
    connection = sqlite3.connect(
        str(path), isolation_level=None, check_same_thread=False
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = FULL")
    return connection


def current_version(connection: sqlite3.Connection) -> int:
    """Highest applied migration version, or 0 on a fresh database."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version    INTEGER PRIMARY KEY,
            name       TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )
    row = connection.execute(
        "SELECT MAX(version) AS v FROM schema_migrations"
    ).fetchone()
    return int(row["v"]) if row and row["v"] is not None else 0


def apply_migrations(
    connection: sqlite3.Connection,
    migrations: Sequence[Migration] = MIGRATIONS,
    *,
    now: str | None = None,
) -> list[int]:
    """Apply any unapplied migrations in order. Returns the versions applied.

    Each migration runs inside its own transaction together with the row that
    records it, so a half-applied migration cannot be marked as done.
    """
    from datetime import UTC, datetime

    applied: list[int] = []
    version = current_version(connection)
    stamp = now or datetime.now(UTC).isoformat()

    for migration in sorted(migrations, key=lambda m: m.version):
        if migration.version <= version:
            continue
        connection.execute("BEGIN")
        try:
            for statement in migration.statements:
                connection.execute(statement)
            connection.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) "
                "VALUES (?, ?, ?)",
                (migration.version, migration.name, stamp),
            )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        applied.append(migration.version)

    return applied
