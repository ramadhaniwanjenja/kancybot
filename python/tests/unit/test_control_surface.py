"""Control-surface tests.

Organised around the Phase 7 exit gate, because that is what the design is for:

- ``TestEmergencyStopWithBackendDown`` — the local path works with no server,
  no database and no network. This is conflict C-11's whole resolution.
- ``TestEveryChangeIsAudited`` — a config value cannot change without its
  audit row, because they are the same write (LN-3).
- ``TestNoCredentialsReachTheClient`` — no response carries a secret, and the
  database holds no plaintext token.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from goldai.api import killswitch, security
from goldai.api.app import create_app
from goldai.cli import emergency_stop as stop_cli
from goldai.db import schema, store


@pytest.fixture
def connection(tmp_path: Path) -> sqlite3.Connection:
    conn = schema.connect(tmp_path / "test.sqlite3")
    schema.apply_migrations(conn)
    return conn


@pytest.fixture
def files_dir(tmp_path: Path) -> Path:
    target = tmp_path / "MQL5" / "Files"
    target.mkdir(parents=True)
    return target


@pytest.fixture
def client(tmp_path: Path, files_dir: Path) -> TestClient:
    app = create_app(tmp_path / "api.sqlite3", mt5_files_dir=files_dir)
    return TestClient(app)


@pytest.fixture
def auth(client: TestClient) -> dict[str, str]:
    """A real token, minted the way the app does it."""
    state = client.app.state.goldai  # type: ignore[attr-defined]
    token, _ = security.mint_token(state.connection, "test")
    return {"Authorization": f"Bearer {token}"}


# ------------------------------------------------------------------- schema


class TestMigrations:
    def test_fresh_database_applies_everything(self, tmp_path: Path) -> None:
        conn = schema.connect(tmp_path / "fresh.sqlite3")
        applied = schema.apply_migrations(conn)
        assert applied == [m.version for m in schema.MIGRATIONS]
        assert schema.current_version(conn) == max(
            m.version for m in schema.MIGRATIONS
        )

    def test_migrations_are_idempotent(self, connection: sqlite3.Connection) -> None:
        assert schema.apply_migrations(connection) == []

    def test_foreign_keys_are_enforced(self, connection: sqlite3.Connection) -> None:
        """Off by default in SQLite, which would make the reference decorative."""
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO news_scenarios (news_event_id, condition, "
                "direction, sign_confidence, calibration_status, explanation, "
                "recorded_at) VALUES (999, 'x', 'bullish', 'high', "
                "'uncalibrated', 'y', '2026-01-01T00:00:00+00:00')"
            )

    def test_probability_is_nullable(self, connection: sqlite3.Connection) -> None:
        """NW-5 forbids an uncalibrated number, so the column must hold none."""
        connection.execute(
            "INSERT INTO news_events (kind, name, event_time, available_at, "
            "importance, currency, recorded_at) VALUES "
            "('cpi','US CPI','2026-01-01T13:30:00+00:00',"
            "'2026-01-01T13:30:00+00:00','high','USD','2026-01-01T00:00:00+00:00')"
        )
        connection.execute(
            "INSERT INTO news_scenarios (news_event_id, condition, direction, "
            "sign_confidence, probability, calibration_status, explanation, "
            "recorded_at) VALUES (1,'above','bearish','high',NULL,"
            "'uncalibrated','because','2026-01-01T00:00:00+00:00')"
        )
        row = connection.execute(
            "SELECT probability FROM news_scenarios"
        ).fetchone()
        assert row["probability"] is None


# ---------------------------------------------- exit gate clause 2: auditing


class TestEveryChangeIsAudited:
    """LN-3: no silent change of trading rules."""

    def test_a_change_writes_exactly_one_history_row(
        self, connection: sqlite3.Connection
    ) -> None:
        store.set_config(
            connection, "risk_percent_per_trade", "2.0",
            changed_by="tester", reason="ADR-016",
        )
        assert len(store.config_history(connection)) == 1

    def test_history_length_equals_change_count(
        self, connection: sqlite3.Connection
    ) -> None:
        """The structural guarantee, over an arbitrary sequence."""
        changes = [
            ("risk_percent_per_trade", "5.0"),
            ("risk_percent_per_trade", "2.0"),
            ("max_positions", "3"),
            ("risk_percent_per_trade", "1.0"),
            ("trading_mode", "demo"),
        ]
        for key, value in changes:
            store.set_config(
                connection, key, value, changed_by="tester", reason="test"
            )
        assert len(store.config_history(connection)) == len(changes)

    def test_the_newest_row_is_the_current_value(
        self, connection: sqlite3.Connection
    ) -> None:
        for value in ("5.0", "2.0", "1.0"):
            store.set_config(
                connection, "risk_percent_per_trade", value,
                changed_by="t", reason="r",
            )
        assert store.effective_config(connection)["risk_percent_per_trade"] == "1.0"

    def test_the_old_value_is_recorded(
        self, connection: sqlite3.Connection
    ) -> None:
        """Otherwise the trail says what it became, never what it was."""
        store.set_config(
            connection, "max_positions", "3", changed_by="t", reason="r"
        )
        store.set_config(
            connection, "max_positions", "2", changed_by="t", reason="r"
        )
        latest = store.config_history(connection)[0]
        assert latest.old_value == "3"
        assert latest.new_value == "2"

    def test_the_first_change_records_the_default_as_old(
        self, connection: sqlite3.Connection
    ) -> None:
        store.set_config(
            connection, "max_positions", "2", changed_by="t", reason="r"
        )
        assert store.config_history(connection)[0].old_value == "5"

    def test_a_blank_reason_is_allowed_and_still_recorded(
        self, connection: sqlite3.Connection
    ) -> None:
        """LN-3 asks that the change not be SILENT, not that it be justified.

        Demanding a typed reason for every click made the three switches this
        app exists to operate tiresome without making the trail more complete.
        Who, what, from what and when is the record; a blank reason becomes
        "(no reason given)" so the row stays unambiguous.
        """
        for blank in ("", "   "):
            store.set_config(
                connection, "max_positions", "2", changed_by="t", reason=blank
            )
        rows = store.config_history(connection)
        assert len(rows) == 2
        assert all(r.reason == "(no reason given)" for r in rows)
        assert all(r.changed_by == "t" for r in rows)
        assert all(r.old_value is not None for r in rows)

    def test_a_supplied_reason_is_kept_verbatim(
        self, connection: sqlite3.Connection
    ) -> None:
        store.set_config(
            connection, "max_positions", "2",
            changed_by="t", reason="ADR-016 recommendation",
        )
        assert store.config_history(connection)[0].reason == (
            "ADR-016 recommendation"
        )

    def test_a_change_also_writes_a_system_event(
        self, connection: sqlite3.Connection
    ) -> None:
        store.set_config(
            connection, "max_positions", "2", changed_by="t", reason="r"
        )
        kinds = [e.kind for e in store.recent_events(connection)]
        assert "config_changed" in kinds

    def test_module_switches_are_audited_too(
        self, connection: sqlite3.Connection
    ) -> None:
        store.set_module(
            connection, store.Module.SCALPING, True,
            changed_by="t", reason="testing",
        )
        kinds = [e.kind for e in store.recent_events(connection)]
        assert "module_switched" in kinds

    def test_a_module_switch_needs_no_reason_but_is_still_audited(
        self, connection: sqlite3.Connection
    ) -> None:
        """One click to switch a module; the record is written regardless."""
        store.set_module(
            connection, store.Module.ICC, True, changed_by="t", reason=""
        )
        assert store.module_states(connection)[store.Module.ICC] is True
        events = [e for e in store.recent_events(connection)
                  if e.kind == "module_switched"]
        assert len(events) == 1
        assert "icc -> ON" in events[0].detail
        assert events[0].actor == "t"

    def test_defaults_need_no_rows(self, connection: sqlite3.Connection) -> None:
        """First boot must read sensibly without seeding the audit trail."""
        config = store.effective_config(connection)
        assert config == store.DEFAULT_CONFIG
        assert store.config_history(connection) == []

    def test_defaults_are_conservative(self) -> None:
        """A control surface whose first boot trades is a design error."""
        assert store.DEFAULT_CONFIG["trading_mode"] == "demo"
        assert store.DEFAULT_CONFIG["automatic_trading"] == "false"
        assert store.DEFAULT_CONFIG["news_blackout_enabled"] == "false"

    def test_modules_default_to_off(self, connection: sqlite3.Connection) -> None:
        assert all(not on for on in store.module_states(connection).values())


# --------------------------------- exit gate clause 1: the stop, backend down


class TestEmergencyStopWithBackendDown:
    """Conflict C-11: "accessible at all times" needs a non-backend path."""

    def test_the_cli_engages_with_no_server_and_no_database(
        self, files_dir: Path
    ) -> None:
        """No app, no connection, no network — just a file."""
        assert stop_cli.main([str(files_dir), "--engage"]) == 0
        assert (files_dir / killswitch.SENTINEL_FILENAME).exists()

    def test_the_bare_command_does_NOT_engage(self, files_dir: Path) -> None:
        """Regression: the first version engaged by default.

        The owner ran it once to see what it did and halted their own system
        for an hour without realising. A destructive default on a command
        somebody might run out of curiosity is the wrong trade — in a real
        panic the fastest stop is MetaTrader's AutoTrading button anyway.
        """
        assert stop_cli.main([str(files_dir)]) == 0
        assert not (files_dir / killswitch.SENTINEL_FILENAME).exists()

    def test_the_status_output_names_the_command_that_engages(
        self, files_dir: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """So someone exploring learns the right flag without consequence."""
        stop_cli.main([str(files_dir)])
        assert "--engage" in capsys.readouterr().out

    def test_the_engaged_status_names_how_to_resume(
        self, files_dir: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """What was missing: a refusal that never said how to undo itself."""
        stop_cli.main([str(files_dir), "--engage"])
        capsys.readouterr()
        stop_cli.main([str(files_dir)])
        out = capsys.readouterr().out
        assert "--clear" in out
        assert killswitch.CLEAR_CONFIRMATION in out

    def test_the_sentinel_filename_matches_the_EA_input(self) -> None:
        """If these diverge, the local path silently stops working.

        The EA halts on the existence of whatever ``InpKillSwitchFile`` names,
        so a mismatch means the backend writes a file nothing reads.
        """
        config_mqh = (
            Path(__file__).resolve().parents[3]
            / "mql5" / "Include" / "GoldAiTrader" / "Config.mqh"
        )
        text = config_mqh.read_text()
        assert f'"{killswitch.SENTINEL_FILENAME}"' in text, (
            f"{killswitch.SENTINEL_FILENAME} is not the EA's "
            "InpKillSwitchFile default"
        )

    def test_the_sentinel_explains_how_to_undo_it(
        self, files_dir: Path
    ) -> None:
        """Whoever finds this file may not be whoever created it."""
        stop_cli.main([str(files_dir), "--engage"])
        body = (files_dir / killswitch.SENTINEL_FILENAME).read_text()
        assert "Delete this file" in body
        assert "emergency stop" in body.lower()

    def test_engaging_twice_is_harmless(self, files_dir: Path) -> None:
        assert stop_cli.main([str(files_dir), "--engage"]) == 0
        assert stop_cli.main([str(files_dir), "--engage"]) == 0

    def test_clearing_requires_the_confirmation_phrase(
        self, files_dir: Path
    ) -> None:
        stop_cli.main([str(files_dir), "--engage"])
        sentinel = files_dir / killswitch.SENTINEL_FILENAME

        assert stop_cli.main([str(files_dir), "--clear"]) == 2
        assert sentinel.exists(), "a missing phrase must not clear the stop"

        assert stop_cli.main(
            [str(files_dir), "--clear", "--confirm", "wrong"]
        ) == 2
        assert sentinel.exists()

        assert stop_cli.main([
            str(files_dir), "--clear",
            "--confirm", killswitch.CLEAR_CONFIRMATION,
        ]) == 0
        assert not sentinel.exists()

    def test_status_changes_nothing(self, files_dir: Path) -> None:
        sentinel = files_dir / killswitch.SENTINEL_FILENAME
        assert stop_cli.main([str(files_dir), "--status"]) == 0
        assert not sentinel.exists()

        stop_cli.main([str(files_dir), "--engage"])
        assert stop_cli.main([str(files_dir), "--status"]) == 0
        assert sentinel.exists()

    def test_a_file_created_by_hand_is_recognised(
        self, connection: sqlite3.Connection, files_dir: Path
    ) -> None:
        """An operator with only a file manager must still be able to stop it."""
        (files_dir / killswitch.SENTINEL_FILENAME).write_text("stop")
        config = killswitch.KillSwitchConfig(mt5_files_dir=files_dir)
        status = killswitch.halt_status(connection, config)
        assert status.halt
        assert status.source == "local_file"

    def test_split_deployment_reports_the_local_path_as_unavailable(
        self, connection: sqlite3.Connection
    ) -> None:
        """ADR-001: the backend cannot write a file on another machine.

        Reporting both paths as live would imply a protection that is absent.
        """
        config = killswitch.KillSwitchConfig(mt5_files_dir=None)
        assert not config.can_write_sentinel
        status = killswitch.halt_status(connection, config)
        assert status.paths_live == ("remote",)

    def test_engaging_in_split_deployment_still_records_the_stop(
        self, connection: sqlite3.Connection
    ) -> None:
        """Path A must work even when path B cannot."""
        config = killswitch.KillSwitchConfig(mt5_files_dir=None)
        status = killswitch.engage(
            connection, config, reason="remote only", engaged_by="t"
        )
        assert status.halt
        record = store.open_emergency_stop(connection)
        assert record is not None
        assert record.sentinel_written is False

    def test_a_failed_sentinel_removal_does_not_report_success(
        self, connection: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Reporting a clear while the EA stays halted is a lie acted upon."""
        import os

        if os.geteuid() == 0:
            pytest.skip("root bypasses directory permissions")

        locked = tmp_path / "locked"
        locked.mkdir()
        config = killswitch.KillSwitchConfig(mt5_files_dir=locked)
        killswitch.engage(
            connection, config, reason="x", engaged_by="t"
        )
        locked.chmod(0o500)  # readable and executable, not writable
        try:
            ok, message = killswitch.clear(
                connection, config,
                confirmation=killswitch.CLEAR_CONFIRMATION, cleared_by="t",
            )
            assert not ok
            assert "NOT been cleared" in message
            assert store.open_emergency_stop(connection) is not None
        finally:
            locked.chmod(0o700)


class TestEmergencyStopRecords:
    def test_engaging_is_idempotent(self, connection: sqlite3.Connection) -> None:
        """One emergency is one record, however many times it is pressed."""
        first = store.engage_emergency_stop(
            connection, engaged_by="a", reason="r1", source="api"
        )
        second = store.engage_emergency_stop(
            connection, engaged_by="b", reason="r2", source="api"
        )
        assert first.id == second.id
        assert second.reason == "r1"

    def test_a_cleared_stop_keeps_its_record(
        self, connection: sqlite3.Connection
    ) -> None:
        store.engage_emergency_stop(
            connection, engaged_by="a", reason="r", source="api"
        )
        cleared = store.clear_emergency_stop(connection, cleared_by="b")
        assert cleared is not None
        assert cleared.cleared_by == "b"
        rows = connection.execute(
            "SELECT COUNT(*) AS n FROM emergency_stops"
        ).fetchone()
        assert rows["n"] == 1

    def test_clearing_nothing_returns_none(
        self, connection: sqlite3.Connection
    ) -> None:
        assert store.clear_emergency_stop(connection, cleared_by="b") is None

    def test_a_stop_requires_a_reason(
        self, connection: sqlite3.Connection, files_dir: Path
    ) -> None:
        config = killswitch.KillSwitchConfig(mt5_files_dir=files_dir)
        with pytest.raises(ValueError, match="must carry a reason"):
            killswitch.engage(connection, config, reason="  ", engaged_by="t")


# ------------------------------- exit gate clause 3: no credentials to client


class TestNoCredentialsReachTheClient:
    def test_the_database_holds_no_plaintext_token(
        self, connection: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """A database dump must not yield a working credential."""
        token, _ = security.mint_token(connection, "laptop")
        rows = connection.execute("SELECT * FROM api_tokens").fetchall()
        dumped = " ".join(str(v) for r in rows for v in tuple(r))
        assert token not in dumped

    def test_listing_tokens_never_includes_a_secret(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        minted = client.post(
            "/tokens", json={"label": "second"}, headers=auth
        ).json()
        secret = minted["token"]

        listing = client.get("/tokens", headers=auth)
        assert listing.status_code == 200
        assert secret not in listing.text
        assert all("token" not in row for row in listing.json())

    def test_minting_warns_that_it_is_shown_once(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        body = client.post(
            "/tokens", json={"label": "x"}, headers=auth
        ).json()
        assert "only time" in body["warning"]

    def test_no_endpoint_leaks_a_secret(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        """Swept across every GET route, not just the obvious one."""
        minted = client.post(
            "/tokens", json={"label": "sweep"}, headers=auth
        ).json()
        secret = minted["token"]

        for path in (
            "/health", "/halt", "/modules", "/config",
            "/config/history", "/events", "/tokens",
        ):
            response = client.get(path, headers=auth)
            assert secret not in response.text, path

    def test_health_is_unauthenticated_but_carries_no_data(
        self, client: TestClient
    ) -> None:
        response = client.get("/health")
        assert response.status_code == 200
        assert set(response.json()) == {
            "status", "started_at", "schema_version"
        }

    def test_every_other_endpoint_requires_a_token(
        self, client: TestClient
    ) -> None:
        for path in ("/halt", "/modules", "/config", "/events", "/tokens"):
            assert client.get(path).status_code == 401, path
        assert client.post(
            "/emergency-stop", json={"reason": "x"}
        ).status_code == 401

    def test_a_revoked_token_stops_working(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        minted = client.post(
            "/tokens", json={"label": "doomed"}, headers=auth
        ).json()
        doomed = {"Authorization": f"Bearer {minted['token']}"}
        assert client.get("/halt", headers=doomed).status_code == 200

        client.delete(f"/tokens/{minted['id']}", headers=auth)
        assert client.get("/halt", headers=doomed).status_code == 401

    @pytest.mark.parametrize(
        "header",
        ["", "Bearer", "Basic abc", "Bearer wrong", "token abc", "Bearer "],
    )
    def test_malformed_authorisation_is_rejected(
        self, client: TestClient, header: str
    ) -> None:
        response = client.get("/halt", headers={"Authorization": header})
        assert response.status_code == 401

    def test_the_401_does_not_say_which_half_was_wrong(
        self, client: TestClient
    ) -> None:
        """"No token" vs "bad token" tells an attacker where to work."""
        missing = client.get("/halt").json()["detail"]
        wrong = client.get(
            "/halt", headers={"Authorization": "Bearer nope"}
        ).json()["detail"]
        assert missing == wrong


class TestTokenHashing:
    def test_the_same_token_hashes_differently_per_salt(
        self, connection: sqlite3.Connection
    ) -> None:
        a = security.hash_token("same", "00" * 16)
        b = security.hash_token("same", "11" * 16)
        assert a != b

    def test_verification_accepts_the_right_token(
        self, connection: sqlite3.Connection
    ) -> None:
        token, record = security.mint_token(connection, "x")
        found = security.verify_token(connection, token)
        assert found is not None
        assert found.id == record.id

    def test_verification_rejects_a_wrong_token(
        self, connection: sqlite3.Connection
    ) -> None:
        security.mint_token(connection, "x")
        assert security.verify_token(connection, "not-it") is None
        assert security.verify_token(connection, "") is None

    def test_use_is_timestamped(self, connection: sqlite3.Connection) -> None:
        token, _ = security.mint_token(connection, "x")
        assert security.verify_token(connection, token) is not None
        row = connection.execute(
            "SELECT last_used_at FROM api_tokens"
        ).fetchone()
        assert row["last_used_at"] is not None

    def test_a_label_is_required(self, connection: sqlite3.Connection) -> None:
        with pytest.raises(ValueError, match="label"):
            security.mint_token(connection, "  ")

    def test_revoking_twice_reports_no_change(
        self, connection: sqlite3.Connection
    ) -> None:
        _, record = security.mint_token(connection, "x")
        assert security.revoke_token(connection, record.id) is True
        assert security.revoke_token(connection, record.id) is False


# ------------------------------------------------------------------ the API


class TestApi:
    def test_halt_is_false_on_a_clean_system(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        body = client.get("/halt", headers=auth).json()
        assert body["halt"] is False
        assert "local_file" in body["paths_live"]

    def test_engage_then_clear_through_the_api(
        self, client: TestClient, auth: dict[str, str], files_dir: Path
    ) -> None:
        engaged = client.post(
            "/emergency-stop", json={"reason": "spread blew out"}, headers=auth
        ).json()
        assert engaged["halt"] is True
        assert (files_dir / killswitch.SENTINEL_FILENAME).exists(), (
            "the API must engage the LOCAL path too when co-located"
        )

        bad = client.post(
            "/emergency-stop/clear", json={"confirmation": "yes"}, headers=auth
        )
        assert bad.status_code == 400
        assert client.get("/halt", headers=auth).json()["halt"] is True

        good = client.post(
            "/emergency-stop/clear",
            json={"confirmation": killswitch.CLEAR_CONFIRMATION},
            headers=auth,
        )
        assert good.status_code == 200
        assert client.get("/halt", headers=auth).json()["halt"] is False
        assert not (files_dir / killswitch.SENTINEL_FILENAME).exists()

    def test_a_stop_needs_a_reason(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        assert client.post(
            "/emergency-stop", json={"reason": ""}, headers=auth
        ).status_code == 422

    def test_modules_round_trip(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        before = client.get("/modules", headers=auth).json()
        assert {m["module"] for m in before} == {"scalping", "icc", "news"}
        assert all(not m["enabled"] for m in before)

        client.post(
            "/modules/scalping",
            json={"enabled": True, "reason": "demo testing"},
            headers=auth,
        )
        after = client.get("/modules", headers=auth).json()
        assert next(m for m in after if m["module"] == "scalping")["enabled"]

    def test_an_unknown_module_is_404(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        response = client.post(
            "/modules/nonsense",
            json={"enabled": True, "reason": "r"},
            headers=auth,
        )
        assert response.status_code == 404
        assert "scalping" in response.json()["detail"]

    def test_a_module_switch_works_with_no_reason(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        """The three switches are one click — that is the whole point of them."""
        response = client.post(
            "/modules/icc", json={"enabled": True}, headers=auth
        )
        assert response.status_code == 200
        assert response.json()["enabled"] is True

        events = client.get("/events", headers=auth).json()
        assert any(e["kind"] == "module_switched" for e in events)

    def test_config_flags_pending_decisions(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        """The 10 %-risk conflict must not read as a settled setting."""
        rows = client.get("/config", headers=auth).json()
        risk = next(r for r in rows if r["key"] == "risk_percent_per_trade")
        assert risk["pending_decision"]
        assert "incompatible" in risk["pending_decision"]

    def test_config_change_works_with_no_reason(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        response = client.post(
            "/config",
            json={"key": "max_positions", "value": "3"},
            headers=auth,
        )
        assert response.status_code == 200
        assert response.json()["reason"] == "(no reason given)"

    def test_an_unknown_config_key_is_refused(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        """A key with no consumer is a setting that silently does nothing."""
        response = client.post(
            "/config",
            json={"key": "invented", "value": "1", "reason": "why not"},
            headers=auth,
        )
        assert response.status_code == 404

    def test_a_config_change_appears_in_the_history(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        client.post(
            "/config",
            json={
                "key": "risk_percent_per_trade",
                "value": "2.0",
                "reason": "ADR-016 recommendation",
            },
            headers=auth,
        )
        history = client.get("/config/history", headers=auth).json()
        assert history[0]["key"] == "risk_percent_per_trade"
        assert history[0]["new_value"] == "2.0"
        assert history[0]["reason"] == "ADR-016 recommendation"
        assert history[0]["changed_by"] == "test"

    def test_events_record_the_backend_start(
        self, client: TestClient, auth: dict[str, str]
    ) -> None:
        kinds = [e["kind"] for e in client.get("/events", headers=auth).json()]
        assert "backend_started" in kinds

    def test_the_dashboard_is_served(self, client: TestClient) -> None:
        response = client.get("/")
        assert response.status_code == 200
        assert "EMERGENCY STOP" in response.text

    def test_the_dashboard_has_no_external_dependencies(
        self, client: TestClient
    ) -> None:
        """No CDN, no npm — nothing between the operator and the stop button."""
        body = client.get("/").text
        for marker in ("http://", "https://", "cdn.", "<script src"):
            assert marker not in body, marker

    def test_the_api_cannot_place_an_order(self, client: TestClient) -> None:
        """Spec §1: not "not permitted" — there is no such route at all."""
        paths = set(client.app.openapi()["paths"])  # type: ignore[attr-defined]
        for path in paths:
            for word in ("order", "trade", "buy", "sell", "position"):
                assert word not in path.lower(), path


class TestDashboardStopControls:
    """Regression tests for a real bug found in use.

    The 5-second ``/halt`` poller called ``renderStop()``, which rebuilt the
    panel's innerHTML — destroying and recreating the ``#confirm`` input and
    wiping whatever the operator had typed. So "RESUME TRADING" was submitted
    as an empty string unless they typed and clicked inside the gap, and the
    emergency stop could not be cleared from the dashboard at all.

    Reported by the owner on 2026-12-10. The irony is recorded in the source:
    the poller's own comment said it polled "the halt state only" to avoid
    fighting the operator — and then did exactly that, in the one panel where
    it mattered most.
    """

    def _page(self, client: TestClient) -> str:
        return str(client.get("/").text)

    def test_toggling_a_module_does_not_prompt(
        self, client: TestClient
    ) -> None:
        """Reported as "WHY DO I NEED TO WRITE SOMETHING" — fairly.

        LN-3 needs the change recorded, not justified.
        """
        page = self._page(client)
        _, _, after = page.partition("async function toggleModule")
        body = after[: after.index("\n}")]
        assert "prompt(" not in body, "switching a module must be one click"

    def test_controls_are_rebuilt_only_on_a_state_change(
        self, client: TestClient
    ) -> None:
        page = self._page(client)
        assert "stopControlsFor" in page
        assert "const rebuild = stopControlsFor !== halt.halt" in page
        # Both branches must be guarded, or one of them still clobbers input.
        assert page.count("if (rebuild) {") == 2

    def test_the_confirm_input_is_not_inside_an_unguarded_write(
        self, client: TestClient
    ) -> None:
        """The specific element whose destruction caused the bug."""
        page = self._page(client)
        before, _, after = page.partition('id="confirm"')
        assert after, "the confirmation input must exist"
        # The nearest preceding innerHTML write must be inside the guard.
        assert "if (rebuild) {" in before.rsplit("actions.innerHTML", 1)[0][-400:]

    def test_errors_are_shown_in_the_panel_not_only_an_alert(
        self, client: TestClient
    ) -> None:
        """An alert() can be dismissed, after which a failure looks like
        nothing happening — which is how this bug was experienced."""
        page = self._page(client)
        assert 'id="stop-err"' in page
        assert "showStopError" in page

    def test_an_empty_confirmation_is_caught_client_side(
        self, client: TestClient
    ) -> None:
        page = self._page(client)
        assert "Type RESUME TRADING in the box first." in page


class TestConfirmationPhrase:
    def test_surrounding_whitespace_is_tolerated(
        self, connection: sqlite3.Connection, files_dir: Path
    ) -> None:
        """A trailing newline from a heredoc is the same intent.

        The phrase guards against a stray click, which whitespace cannot be.
        """
        config = killswitch.KillSwitchConfig(mt5_files_dir=files_dir)
        for padded in (
            f"  {killswitch.CLEAR_CONFIRMATION}",
            f"{killswitch.CLEAR_CONFIRMATION}  ",
            f"\n{killswitch.CLEAR_CONFIRMATION}\n",
        ):
            killswitch.engage(connection, config, reason="x", engaged_by="t")
            ok, _ = killswitch.clear(
                connection, config, confirmation=padded, cleared_by="t"
            )
            assert ok, repr(padded)

    def test_a_different_phrase_is_still_refused(
        self, connection: sqlite3.Connection, files_dir: Path
    ) -> None:
        config = killswitch.KillSwitchConfig(mt5_files_dir=files_dir)
        killswitch.engage(connection, config, reason="x", engaged_by="t")
        for wrong in ("resume trading", "RESUME  TRADING", "RESUME", "yes", ""):
            ok, _ = killswitch.clear(
                connection, config, confirmation=wrong, cleared_by="t"
            )
            assert not ok, repr(wrong)
        assert store.open_emergency_stop(connection) is not None


class TestErrorLog:
    def test_errors_are_recorded_with_context(
        self, connection: sqlite3.Connection
    ) -> None:
        store.log_error(
            connection, "error", "gateway", "requote", {"retcode": 10004}
        )
        row = connection.execute("SELECT * FROM error_log").fetchone()
        assert row["severity"] == "error"
        assert "10004" in row["context"]

    def test_context_is_optional(self, connection: sqlite3.Connection) -> None:
        store.log_error(connection, "warning", "api", "slow query")
        row = connection.execute("SELECT * FROM error_log").fetchone()
        assert row["context"] is None
