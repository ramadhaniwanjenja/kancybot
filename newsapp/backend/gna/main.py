"""FastAPI application: API, admin dashboard (static), and the 2-hour scheduler."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from gna import admin, api, service, sessions_api
from gna.icc import service as sessions
from gna.config import get_settings
from gna.db import SessionLocal
from gna.security import _secret

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("gna")
ADMIN_DIST = Path(__file__).resolve().parents[2] / "admin" / "dist"


def scheduled_tick() -> None:
    db = SessionLocal()
    try:
        res = service.tick(db)
        if res["ran"] or res["outcomes"]:
            log.info("tick: %s", res)
    except Exception as exc:  # the scheduler must survive anything
        log.exception("tick failed")
        service.log_error(db, "scheduler", repr(exc))
    finally:
        db.close()


def sessions_tick() -> None:
    """London / New York ICC scan: every 5 minutes around the windows (cheap outside them: skipped)."""
    import datetime as dt
    now = dt.datetime.now(dt.timezone.utc)
    if not sessions.scan_due(now):
        return
    db = SessionLocal()
    try:
        if service.get_setting(db, "sessions_enabled"):
            res = sessions.scan(db, service.cache_dir(), now)
            if res["new"]:
                log.info("sessions: %s", res)
    except Exception as exc:
        log.exception("sessions scan failed")
        service.log_error(db, "sessions", repr(exc))
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _secret()  # refuse to start without a proper JWT secret
    sched = None
    if get_settings().scheduler_enabled:
        sched = BackgroundScheduler(timezone="UTC")
        # Every 5 minutes: analysis windows open at T-2h, so a run starts within 5 min of it.
        sched.add_job(scheduled_tick, "cron", minute="*/5", max_instances=1, coalesce=True)
        # 2 min past each 5: the 15m candle has closed and (for delayed feeds) is about to be published.
        sched.add_job(sessions_tick, "cron", minute="2-59/5", max_instances=1, coalesce=True)
        sched.start()
        log.info("scheduler started")
    yield
    if sched:
        sched.shutdown(wait=False)


app = FastAPI(title="Gold News AI", version="1.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
if get_settings().cors_list:
    app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_list, allow_methods=["*"],
                       allow_headers=["Authorization", "Content-Type"])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if request.url.scheme == "https":
        resp.headers["Strict-Transport-Security"] = "max-age=31536000"
    return resp


app.include_router(api.router)
app.include_router(admin.router)
app.include_router(sessions_api.router)

if ADMIN_DIST.exists():
    app.mount("/admin/assets", StaticFiles(directory=ADMIN_DIST / "assets"), name="admin-assets")

    @app.get("/admin{rest:path}", include_in_schema=False)
    def admin_spa(rest: str):
        return FileResponse(ADMIN_DIST / "index.html")
