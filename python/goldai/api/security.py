"""API token authentication.

Implements ``docs/specs/control-surface-spec.md`` §4. Three properties:

1. **Only a hash is stored.** A database dump must not yield a working
   credential, so there is nowhere in the schema to put the plaintext.
2. **The token is returned exactly once**, at creation. It cannot be read back.
3. **Comparison is constant-time.** A timing-variable comparison leaks the
   token one byte at a time to anyone who can measure response latency.

``hashlib.scrypt`` from the standard library does the hashing — no passlib, no
bcrypt wheel, nothing to audit or keep patched. scrypt is memory-hard, which is
the property that matters against offline cracking.

**Broker credentials never appear here.** They live only in the MT5 terminal;
the backend has never had them and so cannot leak them (spec §4).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

__all__ = [
    "TokenRecord",
    "authenticate",
    "hash_token",
    "mint_token",
    "revoke_token",
    "verify_token",
]

#: scrypt parameters. n=2**14 keeps a single verification near a millisecond on
#: a modest VPS while costing an attacker 16 MB per guess. Raising n further
#: would slow the EA's `/halt` polling, which must stay cheap.
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_KEY_LENGTH = 32

#: 32 bytes of entropy, URL-safe. Long enough that guessing is irrelevant.
_TOKEN_BYTES = 32


@dataclass(frozen=True, slots=True)
class TokenRecord:
    """A token as stored. **Never** carries the plaintext."""

    id: int
    label: str
    created_at: str
    last_used_at: str | None
    revoked_at: str | None

    @property
    def active(self) -> bool:
        return self.revoked_at is None


def hash_token(token: str, salt: str) -> str:
    """Hash a token with its salt. Hex-encoded."""
    derived = hashlib.scrypt(
        token.encode("utf-8"),
        salt=bytes.fromhex(salt),
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_KEY_LENGTH,
    )
    return derived.hex()


def mint_token(
    connection: sqlite3.Connection, label: str
) -> tuple[str, TokenRecord]:
    """Create a token. Returns ``(plaintext, record)``.

    **This is the only time the plaintext exists.** The caller must show it to
    the operator and then forget it; there is no recovery path, because a
    recovery path means the secret was stored.
    """
    if not label.strip():
        raise ValueError("a token needs a label so it can be identified later")

    token = secrets.token_urlsafe(_TOKEN_BYTES)
    salt = secrets.token_bytes(16).hex()
    digest = hash_token(token, salt)
    stamp = datetime.now(UTC).isoformat()

    cursor = connection.execute(
        "INSERT INTO api_tokens (label, token_hash, salt, created_at) "
        "VALUES (?, ?, ?, ?)",
        (label, digest, salt, stamp),
    )
    return token, TokenRecord(
        id=int(cursor.lastrowid or 0),
        label=label,
        created_at=stamp,
        last_used_at=None,
        revoked_at=None,
    )


def verify_token(connection: sqlite3.Connection, token: str) -> TokenRecord | None:
    """Check a token, returning its record or ``None``.

    Every candidate row is hashed and compared with :func:`hmac.compare_digest`
    even after a match is found, so the work done — and therefore the time
    taken — does not depend on *which* token was supplied or whether any
    matched. A short-circuit here would leak which prefix is correct.
    """
    if not token:
        return None

    rows = connection.execute(
        "SELECT * FROM api_tokens WHERE revoked_at IS NULL"
    ).fetchall()

    found: sqlite3.Row | None = None
    for row in rows:
        candidate = hash_token(token, row["salt"])
        if hmac.compare_digest(candidate, row["token_hash"]):
            found = row

    if found is None:
        return None

    stamp = datetime.now(UTC).isoformat()
    connection.execute(
        "UPDATE api_tokens SET last_used_at = ? WHERE id = ?",
        (stamp, found["id"]),
    )
    return TokenRecord(
        id=found["id"],
        label=found["label"],
        created_at=found["created_at"],
        last_used_at=stamp,
        revoked_at=found["revoked_at"],
    )


def authenticate(
    connection: sqlite3.Connection, authorization: str | None
) -> TokenRecord | None:
    """Verify an ``Authorization: Bearer <token>`` header."""
    if not authorization:
        return None
    parts = authorization.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return verify_token(connection, parts[1].strip())


def revoke_token(connection: sqlite3.Connection, token_id: int) -> bool:
    """Revoke by id. Returns whether a row changed.

    Revoked rows are kept rather than deleted, so "this token existed and was
    revoked on this date" stays answerable.
    """
    stamp = datetime.now(UTC).isoformat()
    cursor = connection.execute(
        "UPDATE api_tokens SET revoked_at = ? "
        "WHERE id = ? AND revoked_at IS NULL",
        (stamp, token_id),
    )
    return (cursor.rowcount or 0) > 0


def list_tokens(connection: sqlite3.Connection) -> list[TokenRecord]:
    """All tokens, without secrets — labels and timestamps only."""
    rows = connection.execute(
        "SELECT * FROM api_tokens ORDER BY id DESC"
    ).fetchall()
    return [
        TokenRecord(
            id=r["id"], label=r["label"], created_at=r["created_at"],
            last_used_at=r["last_used_at"], revoked_at=r["revoked_at"],
        )
        for r in rows
    ]
