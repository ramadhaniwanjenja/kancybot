import datetime as dt

from sqlalchemy import select

from gna.db import SessionLocal
from gna.models import CalendarEvent, Role, Signal, SignalState, Status, User
from gna.security import auth_limit, hash_password, verify_password

PW = "correct horse battery"


def make_admin():
    db = SessionLocal()
    db.add(User(email="admin@example.com", name="Admin", password_hash=hash_password("admin-pass-123"),
                role=Role.ADMIN, status=Status.APPROVED))
    db.commit()


def login(client, email, pw):
    r = client.post("/api/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def register(client, email="user@example.com"):
    return client.post("/api/auth/register", json={"email": email, "name": "U", "password": PW})


def add_signal(state=SignalState.PUBLISHED):
    db = SessionLocal()
    ev = CalendarEvent(key="CPI-20270113", type="CPI", release_utc=dt.datetime(2027, 1, 13, 13, 30, tzinfo=dt.timezone.utc),
                       reference_month="2026-12", source="test")
    db.add(ev)
    db.flush()
    s = Signal(event_id=ev.id, state=state, decision="NO_TRADE", headline="NO TRADE: test", report={"bias": "Neutral"},
               published_at=dt.datetime.now(dt.timezone.utc) if state == SignalState.PUBLISHED else None)
    db.add(s)
    db.commit()
    return s.id


def test_password_hashing():
    h = hash_password("secret-password")
    assert h.startswith("scrypt$") and "secret-password" not in h
    assert verify_password("secret-password", h) and not verify_password("wrong", h)
    assert hash_password("x" * 12) != hash_password("x" * 12)  # salted


def test_registration_starts_pending_and_cannot_see_signals(client):
    sid = add_signal()
    assert register(client).json()["status"] == "PENDING"
    h = login(client, "user@example.com", PW)
    assert client.get("/api/me", headers=h).json()["status"] == "PENDING"
    for url in ("/api/signals", "/api/signals/latest", f"/api/signals/{sid}", "/api/events", "/api/performance"):
        assert client.get(url, headers=h).status_code == 403, url


def test_weak_password_and_duplicate_rejected(client):
    r = client.post("/api/auth/register", json={"email": "a@example.com", "name": "A", "password": "1234567890"})
    assert r.status_code == 422
    assert register(client).status_code == 201
    assert register(client).status_code == 409


def test_bad_login_is_generic(client):
    register(client)
    a = client.post("/api/auth/login", json={"email": "user@example.com", "password": "nope"})
    b = client.post("/api/auth/login", json={"email": "ghost@example.com", "password": "nope"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_admin_approval_flow_and_immediate_suspension(client):
    make_admin()
    sid = add_signal()
    register(client)
    user_h = login(client, "user@example.com", PW)
    admin_h = login(client, "admin@example.com", "admin-pass-123")
    uid = client.get("/api/admin/users?q=user@", headers=admin_h).json()[0]["id"]

    assert client.post(f"/api/admin/users/{uid}/approve", headers=admin_h).json()["user"]["status"] == "APPROVED"
    assert client.get(f"/api/signals/{sid}", headers=user_h).status_code == 200
    assert client.get("/api/signals/latest", headers=user_h).json()["id"] == sid

    client.post(f"/api/admin/users/{uid}/suspend", headers=admin_h)
    assert client.get("/api/signals/latest", headers=user_h).status_code == 401  # old token dead immediately
    h2 = login(client, "user@example.com", PW)
    assert client.get("/api/me", headers=h2).json()["status"] == "SUSPENDED"
    assert client.get("/api/signals/latest", headers=h2).status_code == 403

    assert client.post(f"/api/admin/users/{uid}/reject", headers=admin_h).status_code == 409  # invalid transition
    client.post(f"/api/admin/users/{uid}/reactivate", headers=admin_h)
    r = client.post(f"/api/admin/users/{uid}/reset-access", headers=admin_h).json()
    login(client, "user@example.com", r["temporary_password"])
    actions = [a["action"] for a in client.get("/api/admin/audit", headers=admin_h).json()]
    assert {"user_approve", "user_suspend", "user_reactivate", "user_reset_access"} <= set(actions)


def test_non_admin_cannot_use_admin_routes(client):
    make_admin()
    register(client)
    db = SessionLocal()
    u = db.execute(select(User).where(User.email == "user@example.com")).scalar_one()
    u.status = Status.APPROVED
    db.commit()
    h = login(client, "user@example.com", PW)
    for url in ("/api/admin/users", "/api/admin/status", "/api/admin/errors", "/api/admin/settings"):
        assert client.get(url, headers=h).status_code == 403
    assert client.get("/api/admin/users").status_code == 401


def test_withheld_signals_are_invisible_and_publish_works(client):
    make_admin()
    sid = add_signal(SignalState.WITHHELD)
    admin_h = login(client, "admin@example.com", "admin-pass-123")
    assert client.get(f"/api/signals/{sid}", headers=admin_h).status_code == 404
    assert client.post(f"/api/admin/signals/{sid}/publish", headers=admin_h).json()["state"] == "PUBLISHED"
    assert client.get(f"/api/signals/{sid}", headers=admin_h).status_code == 200
    client.post(f"/api/admin/signals/{sid}/withhold", headers=admin_h)
    assert client.get("/api/signals", headers=admin_h).json() == []


def test_settings_bounds(client):
    make_admin()
    h = login(client, "admin@example.com", "admin-pass-123")
    assert client.put("/api/admin/settings", json={"auto_publish": "maybe"}, headers=h).status_code == 422
    assert client.put("/api/admin/settings", json={"auto_publish": False}, headers=h).json()["auto_publish"] is False


def test_login_rate_limit(client):
    auth_limit.hits.clear()
    codes = [client.post("/api/auth/login", json={"email": "x@example.com", "password": "y"}).status_code for _ in range(12)]
    assert codes[-1] == 429 and 401 in codes
    auth_limit.hits.clear()


def test_invalid_input_rejected(client):
    assert client.post("/api/auth/register", json={"email": "not-an-email", "name": "x", "password": PW}).status_code == 422
    assert client.get("/api/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
