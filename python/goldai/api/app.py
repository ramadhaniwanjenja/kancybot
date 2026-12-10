"""FastAPI control-surface backend.

Implements ``docs/specs/control-surface-spec.md`` §6. SRS §7's control surface:
start/stop, configuration, live monitoring, history, and an always-accessible
emergency stop.

**There is no order-placing code in this application.** Not "it is not
permitted to trade" — there is no code path that could. MQL5 owns execution and
`RiskGate` validates every signal regardless (principle P6, SRS §8), so a
compromised backend cannot place a trade. That is a stronger guarantee than an
authorisation check, and it is why this module imports nothing from
``goldai.backtest`` or the strategies.

Responses are explicit Pydantic models rather than raw rows, so a column added
to a table later cannot silently appear in an API response (spec §4).
"""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from goldai.api import killswitch, security
from goldai.db import schema, store

__all__ = ["AppState", "create_app"]

_STATIC = Path(__file__).parent / "static"


# ---------------------------------------------------------------- app state


@dataclass(slots=True)
class AppState:
    """Everything the app needs, injected rather than global.

    A module-level connection would make the app untestable in-process and
    would share one SQLite handle across threads. This is constructed per app.
    """

    connection: sqlite3.Connection
    kill: killswitch.KillSwitchConfig
    started_at: str


# ------------------------------------------------------------------- models


class HealthResponse(BaseModel):
    """Liveness only. **No authentication and therefore no data.**"""

    status: str
    started_at: str
    schema_version: int


class HaltResponse(BaseModel):
    """What the EA polls. Small by design — it is called frequently."""

    halt: bool
    reason: str
    engaged_at: str | None = None
    source: str | None = None
    sentinel_present: bool = False
    paths_live: list[str] = Field(default_factory=list)


class EngageRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class ClearRequest(BaseModel):
    confirmation: str = Field(min_length=1)
    """Must equal ``killswitch.CLEAR_CONFIRMATION`` exactly."""


class ActionResponse(BaseModel):
    ok: bool
    message: str


class ModuleResponse(BaseModel):
    module: str
    enabled: bool


class ModuleRequest(BaseModel):
    enabled: bool
    reason: str = Field(default="", max_length=500)
    """Optional. The change is recorded either way (LN-3 needs the record, not
    a justification), so flipping a switch stays one click."""


class ConfigValue(BaseModel):
    key: str
    value: str
    is_default: bool
    pending_decision: str | None = None
    """Set when this value is a live, undecided question (store.PENDING_DECISIONS).

    Surfaced so the dashboard shows it flagged rather than as a settled
    setting — ``risk_percent_per_trade`` is the current example.
    """


class ConfigChangeRequest(BaseModel):
    key: str = Field(min_length=1, max_length=100)
    value: str = Field(max_length=500)
    reason: str = Field(default="", max_length=500)
    """Optional. Stored as "(no reason given)" when blank — the row stays
    unambiguous, and LN-3 is satisfied by recording what changed, by whom and
    when."""


class ConfigChangeResponse(BaseModel):
    id: int
    key: str
    old_value: str | None
    new_value: str
    changed_by: str
    changed_at: str
    reason: str


class EventResponse(BaseModel):
    id: int
    occurred_at: str
    kind: str
    detail: str
    actor: str | None = None


class TokenMintRequest(BaseModel):
    label: str = Field(min_length=1, max_length=100)


class TokenMintResponse(BaseModel):
    """The **only** response that ever carries a secret, and only once."""

    id: int
    label: str
    token: str
    warning: str = (
        "This is the only time this token is shown. It is stored as a scrypt "
        "hash and cannot be recovered. Save it now."
    )


class TokenResponse(BaseModel):
    """A token WITHOUT its secret — labels and timestamps only."""

    id: int
    label: str
    created_at: str
    last_used_at: str | None = None
    revoked_at: str | None = None


# -------------------------------------------------------------- dependency
#
# Defined at MODULE level, not inside create_app, and that is load-bearing.
# ``from __future__ import annotations`` turns every annotation into a string,
# and FastAPI resolves those against the module globals. An alias defined
# inside the factory is invisible there, so FastAPI treats the parameter as a
# query field and every authenticated route answers 422 instead of 401.


def _require_token(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> security.TokenRecord:
    state: AppState = request.app.state.goldai
    record = security.authenticate(state.connection, authorization)
    if record is None:
        # One message for both "no token" and "wrong token": distinguishing
        # them tells an attacker which half to work on.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="a valid bearer token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return record


Authed = Annotated[security.TokenRecord, Depends(_require_token)]


# ------------------------------------------------------------------ the app


def create_app(
    database: Path | str,
    *,
    mt5_files_dir: Path | None = None,
    bootstrap_token_label: str | None = None,
) -> FastAPI:
    """Build the application.

    ``mt5_files_dir`` is ``None`` under ADR-001's split deployment, where MT5
    runs on another host. That is an honest state, not a misconfiguration: the
    backend then serves only the remote stop path and says so.
    """
    connection = schema.connect(database)
    schema.apply_migrations(connection)

    state = AppState(
        connection=connection,
        kill=killswitch.KillSwitchConfig(mt5_files_dir=mt5_files_dir),
        started_at=datetime.now(UTC).isoformat(),
    )
    store.record_event(
        connection, "backend_started",
        f"control surface up; local stop path "
        f"{'available' if state.kill.can_write_sentinel else 'UNAVAILABLE'}",
    )

    if bootstrap_token_label:
        token, record = security.mint_token(connection, bootstrap_token_label)
        # flush=True matters: this is shown exactly once and cannot be
        # recovered, so it must not sit in a buffer behind uvicorn's output.
        print(f"\n  API token ({record.label}): {token}", flush=True)
        print("  This is shown once and cannot be recovered.\n", flush=True)

    app = FastAPI(
        title="GOLD AI TRADER — Control Surface",
        version="0.1.0",
        description=(
            "Configuration, monitoring and emergency stop. This service "
            "cannot place, modify or close an order — MQL5 owns execution."
        ),
    )
    app.state.goldai = state

    def db() -> sqlite3.Connection:
        return state.connection

    # ------------------------------------------------------------- health

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        """Unauthenticated liveness. Returns no operational data."""
        return HealthResponse(
            status="ok",
            started_at=state.started_at,
            schema_version=schema.current_version(db()),
        )

    # ------------------------------------------------------ emergency stop

    @app.get("/halt", response_model=HaltResponse)
    def halt(_: Authed) -> HaltResponse:
        """**The EA polls this.** Checks the database AND the sentinel file.

        Reading only the database would report "trading" while an operator had
        halted the EA locally — which is exactly what path B is for.
        """
        current = killswitch.halt_status(db(), state.kill)
        return HaltResponse(
            halt=current.halt,
            reason=current.reason,
            engaged_at=current.engaged_at,
            source=current.source,
            sentinel_present=current.sentinel_present,
            paths_live=list(current.paths_live),
        )

    @app.post("/emergency-stop", response_model=HaltResponse)
    def engage_stop(request: EngageRequest, token: Authed) -> HaltResponse:
        current = killswitch.engage(
            db(), state.kill, reason=request.reason,
            engaged_by=token.label, source="api",
        )
        return HaltResponse(
            halt=current.halt, reason=current.reason,
            engaged_at=current.engaged_at, source=current.source,
            sentinel_present=current.sentinel_present,
            paths_live=list(current.paths_live),
        )

    @app.post("/emergency-stop/clear", response_model=ActionResponse)
    def clear_stop(request: ClearRequest, token: Authed) -> ActionResponse:
        ok, message = killswitch.clear(
            db(), state.kill,
            confirmation=request.confirmation, cleared_by=token.label,
        )
        if not ok:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=message
            )
        return ActionResponse(ok=True, message=message)

    # ------------------------------------------------------------- modules

    @app.get("/modules", response_model=list[ModuleResponse])
    def get_modules(_: Authed) -> list[ModuleResponse]:
        states = store.module_states(db())
        return [
            ModuleResponse(module=m.value, enabled=on) for m, on in states.items()
        ]

    @app.post("/modules/{module}", response_model=ModuleResponse)
    def set_module_state(
        module: str, request: ModuleRequest, token: Authed
    ) -> ModuleResponse:
        try:
            target = store.Module(module)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    f"unknown module {module!r}; expected one of "
                    f"{[m.value for m in store.Module]}"
                ),
            ) from None

        store.set_module(
            db(), target, request.enabled,
            changed_by=token.label, reason=request.reason,
        )
        return ModuleResponse(module=target.value, enabled=request.enabled)

    # -------------------------------------------------------------- config

    @app.get("/config", response_model=list[ConfigValue])
    def get_config(_: Authed) -> list[ConfigValue]:
        values = store.effective_config(db())
        changed = {c.key for c in store.config_history(db(), limit=10_000)}
        return [
            ConfigValue(
                key=key,
                value=value,
                is_default=key not in changed,
                pending_decision=store.PENDING_DECISIONS.get(key),
            )
            for key, value in sorted(values.items())
        ]

    @app.post("/config", response_model=ConfigChangeResponse)
    def change_config(
        request: ConfigChangeRequest, token: Authed
    ) -> ConfigChangeResponse:
        """Change one value. The audit row IS the change (LN-3)."""
        known = store.effective_config(db())
        if request.key not in known:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    f"unknown config key {request.key!r}. Adding keys through "
                    "the API is not supported — a key with no consumer is a "
                    "setting that silently does nothing."
                ),
            )
        change = store.set_config(
            db(), request.key, request.value,
            changed_by=token.label, reason=request.reason,
        )
        return ConfigChangeResponse(**asdict(change))

    @app.get("/config/history", response_model=list[ConfigChangeResponse])
    def get_config_history(
        _: Authed, key: str | None = None, limit: int = 200
    ) -> list[ConfigChangeResponse]:
        """The audit trail (LN-3), newest first."""
        return [
            ConfigChangeResponse(**asdict(c))
            for c in store.config_history(db(), key, min(limit, 1000))
        ]

    # -------------------------------------------------------------- events

    @app.get("/events", response_model=list[EventResponse])
    def get_events(_: Authed, limit: int = 100) -> list[EventResponse]:
        return [
            EventResponse(**asdict(e))
            for e in store.recent_events(db(), min(limit, 1000))
        ]

    # -------------------------------------------------------------- tokens

    @app.post("/tokens", response_model=TokenMintResponse)
    def create_token(request: TokenMintRequest, _: Authed) -> TokenMintResponse:
        token, record = security.mint_token(db(), request.label)
        store.record_event(
            db(), "token_minted", f"token {record.label!r} created"
        )
        return TokenMintResponse(id=record.id, label=record.label, token=token)

    @app.get("/tokens", response_model=list[TokenResponse])
    def get_tokens(_: Authed) -> list[TokenResponse]:
        """Tokens without their secrets. There is no way to read one back."""
        return [TokenResponse(**asdict(t)) for t in security.list_tokens(db())]

    @app.delete("/tokens/{token_id}", response_model=ActionResponse)
    def delete_token(token_id: int, _: Authed) -> ActionResponse:
        if not security.revoke_token(db(), token_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="no active token with that id",
            )
        store.record_event(db(), "token_revoked", f"token #{token_id} revoked")
        return ActionResponse(ok=True, message=f"token #{token_id} revoked")

    # ----------------------------------------------------------- dashboard

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def dashboard() -> HTMLResponse:
        """The single-page dashboard (spec §7).

        Served by the backend with no build step. An npm toolchain would add a
        lockfile, a dependency tree to audit, and one more thing that can break
        between the operator and the emergency stop.
        """
        page = _STATIC / "dashboard.html"
        if not page.exists():  # pragma: no cover - packaging failure
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="dashboard.html is missing from the installation",
            )
        return HTMLResponse(page.read_text())

    return app


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - entry point
    """Run the backend with uvicorn."""
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(
        prog="goldai-api",
        description="Run the GOLD AI TRADER control surface.",
    )
    parser.add_argument("--db", type=Path, default=Path("goldai.sqlite3"))
    parser.add_argument(
        "--mt5-files",
        type=Path,
        default=None,
        help=(
            "MQL5 Files directory, enabling the LOCAL emergency-stop path. "
            "Omit when MT5 runs on another host (ADR-001 split deployment)."
        ),
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--bootstrap-token",
        default=None,
        metavar="LABEL",
        help="mint a token on startup and print it once",
    )
    args = parser.parse_args(argv)

    app = create_app(
        args.db,
        mt5_files_dir=args.mt5_files,
        bootstrap_token_label=args.bootstrap_token,
    )
    if args.mt5_files is None:
        print(
            "  NOTE: --mt5-files not set, so the LOCAL emergency-stop path is "
            "unavailable\n"
            "        from this host. The remote path (EA polls /halt) still "
            "works.\n"
        )
    uvicorn.run(app, host=args.host, port=args.port)
    return 0
