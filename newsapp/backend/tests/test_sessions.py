import datetime as dt
import random

from gna.db import SessionLocal
from gna.icc import feed, scanner
from gna.icc import service as sessions
from gna.icc.candles import Candle, aggregate
from gna.models import SessionSignal
from test_api import login, make_admin

UTC = dt.timezone.utc


def walk(n=5760, seed=7, start=dt.datetime(2026, 9, 1, tzinfo=UTC), price=2500.0):
    rng = random.Random(seed)
    out, p = [], price
    for i in range(n):
        t = start + dt.timedelta(minutes=15 * i)
        o = p
        moves = [rng.gauss(0, 1.2) for _ in range(3)]
        path = [o]
        for mv in moves:
            path.append(path[-1] + mv)
        p = path[-1]
        out.append(Candle(t, t + scanner.BAR, o, max(path), min(path), p))
    return out


def test_windows_follow_local_time_through_dst():
    assert scanner.window(dt.datetime(2026, 1, 5, 8, 30, tzinfo=UTC)) == "LON"    # 08:30 London (GMT)
    assert scanner.window(dt.datetime(2026, 7, 1, 7, 30, tzinfo=UTC)) == "LON"    # 08:30 London (BST)
    assert scanner.window(dt.datetime(2026, 7, 1, 6, 30, tzinfo=UTC)) is None
    assert scanner.window(dt.datetime(2026, 1, 5, 13, 30, tzinfo=UTC)) == "NY"    # 08:30 New York (EST)
    assert scanner.window(dt.datetime(2026, 7, 1, 12, 30, tzinfo=UTC)) == "NY"    # 08:30 New York (EDT)
    assert scanner.window(dt.datetime(2026, 1, 5, 17, 0, tzinfo=UTC)) is None     # 12:00 NY: window closed


def test_aggregate_is_utc_aligned():
    bars = walk(8)
    h1 = aggregate(bars, 3600)
    assert [b.open_time.minute for b in h1] == [0, 0]
    assert h1[0].high == max(b.high for b in bars[:4]) and h1[0].close == bars[3].close


def test_every_trade_follows_the_rule():
    bars = walk()
    trades, state = scanner.analyse(bars, 0.2)
    assert trades, "the walk should produce some setups"
    for t in trades:
        d = 1 if t.direction == "BUY" else -1
        assert t.session in ("LON", "NY") and scanner.window(t.signal_time) == t.session
        assert (t.entry - t.sl) * d > 0 and (t.tp - t.entry) * d > 0
        assert scanner.MIN_R - 1e-9 <= t.r_planned <= scanner.MAX_R + 1e-9
        if t.status != "OPEN":
            assert t.closed_at - t.entry_time <= scanner.HOLD + scanner.BAR
            assert t.result_r == -1.0 if t.status == "LOSS" else t.result_r is not None
    assert state["stage"] in ("WAITING_INDICATION", "WEAK_INDICATION", "WAITING_CORRECTION", "WAITING_ENTRY")


def test_settle_stop_first_and_time_exit():
    t0 = dt.datetime(2026, 9, 1, 9, tzinfo=UTC)
    tr = scanner.Trade("BUY", "LON", t0, t0, 100.0, False, 99.0, 102.0, 2.0, 99.5, 99.0)
    both = [Candle(t0, t0 + scanner.BAR, 100, 102.5, 98.5, 101)]  # touches both: the stop wins
    scanner._settle(tr, both, 0)
    assert tr.status == "LOSS" and tr.result_r == -1.0
    tr = scanner.Trade("BUY", "LON", t0, t0, 100.0, False, 99.0, 102.0, 2.0, 99.5, 99.0)
    flat = [Candle(t0 + scanner.BAR * i, t0 + scanner.BAR * (i + 1), 100, 100.5, 99.6, 100.5) for i in range(40)]
    scanner._settle(tr, flat, 0)
    assert tr.status == "TIME" and abs(tr.result_r - 0.5) < 1e-9


def test_scan_stores_state_and_api_serves_it(client, tmp_path):
    bars = walk()
    now = bars[-1].available_at + dt.timedelta(minutes=12)

    def fake_fetch(m, cache_dir, now_):
        if m.code == "OIL":
            raise feed.FeedError("down")
        return bars

    db = SessionLocal()
    res = sessions.scan(db, tmp_path, now, fetch=fake_fetch)
    assert res["markets"] == 5
    rows = db.query(SessionSignal).all()
    assert rows and all(not r.live for r in rows[:-3])  # old ones were found in past data, not live
    again = sessions.scan(db, tmp_path, now, fetch=fake_fetch)
    assert again["new"] == 0 and db.query(SessionSignal).count() == len(rows)  # idempotent
    db.close()

    make_admin()
    h = login(client, "admin@example.com", "admin-pass-123")
    body = client.get("/api/sessions", headers=h).json()
    codes = {m["code"]: m for m in body["markets"]}
    assert set(codes) == {"GOLD", "SILVER", "NAS100", "OIL", "BTC"}
    assert codes["OIL"]["stage"] == "ERROR"
    assert codes["GOLD"]["decision"] in ("BUY", "SELL", "NO_TRADE")
    assert set(body["windows"]) == {"LON", "NY"}
    assert client.get("/api/sessions/feed?after_id=0", headers=h).status_code == 200


def test_sessions_need_approval(client):
    from test_api import register, PW
    register(client)
    h = login(client, "user@example.com", PW)
    assert client.get("/api/sessions", headers=h).status_code == 403
