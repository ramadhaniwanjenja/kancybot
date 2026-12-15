"""Push notifications through Firebase Cloud Messaging (free), when configured.

Without FCM_SERVICE_ACCOUNT_FILE nothing is pushed, and that is a supported
mode: the phone app checks /api/signals/feed every 15 minutes in the background
and shows a local notification itself. Signals are stored before any push is
attempted, so a failed push never loses a signal (SRS §13).
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import httpx
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from gna.config import get_settings
from gna.models import DeviceToken, Status, User

log = logging.getLogger("gna.notify")
_token_cache: dict = {}


def _access_token(sa: dict) -> str:
    if _token_cache.get("exp", 0) > time.time() + 60:
        return _token_cache["token"]
    now = int(time.time())
    assertion = jwt.encode(
        {"iss": sa["client_email"], "scope": "https://www.googleapis.com/auth/firebase.messaging",
         "aud": sa["token_uri"], "iat": now, "exp": now + 3600},
        sa["private_key"], algorithm="RS256",
    )
    r = httpx.post(sa["token_uri"], data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                          "assertion": assertion}, timeout=20)
    r.raise_for_status()
    _token_cache.update(token=r.json()["access_token"], exp=now + 3500)
    return _token_cache["token"]


def broadcast(db: Session, title: str, body: str, data: dict | None = None) -> dict:
    """Send to every approved user with notifications on. Returns a delivery summary."""
    path = get_settings().fcm_service_account_file
    if not path:
        return {"mode": "polling", "sent": 0}
    try:
        sa = json.loads(Path(path).read_text())
        token = _access_token(sa)
    except Exception as exc:  # misconfiguration must not stop the engine
        log.error("FCM unavailable: %s", exc)
        return {"mode": "fcm", "sent": 0, "error": str(exc)}
    rows = db.execute(
        select(DeviceToken).join(User).where(User.status == Status.APPROVED, User.notifications_enabled.is_(True))
    ).scalars().all()
    url = f"https://fcm.googleapis.com/v1/projects/{sa['project_id']}/messages:send"
    sent, failed = 0, 0
    with httpx.Client(timeout=20, headers={"Authorization": f"Bearer {token}"}) as c:
        for dt_ in rows:
            msg = {"message": {"token": dt_.token, "notification": {"title": title, "body": body},
                               "data": {k: str(v) for k, v in (data or {}).items()},
                               "android": {"priority": "high"}}}
            r = c.post(url, json=msg)
            if r.status_code == 200:
                sent += 1
            else:
                failed += 1
                if r.status_code == 404:  # app uninstalled: forget the token
                    db.delete(dt_)
    db.commit()
    return {"mode": "fcm", "sent": sent, "failed": failed}
