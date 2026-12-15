"""Password hashing, login tokens, role checks and rate limiting."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from gna.config import get_settings
from gna.db import get_db
from gna.models import Role, Status, User

# scrypt (memory-hard, in the standard library). n=2^15, r=8, p=1 ~ 32 MiB per hash.
_N, _R, _P = 2**15, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=64 * 1024 * 1024)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        calc = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                              maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except (ValueError, TypeError):
        return False


# A real hash to compare against when the email is unknown, so a failed login
# takes the same time whether or not the account exists.
_DUMMY = None


def dummy_verify(password: str) -> None:
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = hash_password(secrets.token_hex(8))
    verify_password(password, _DUMMY)


def password_problems(password: str) -> str | None:
    if len(password) < 10:
        return "Password must be at least 10 characters."
    if password.isdigit():
        return "Password cannot be only digits."
    if len(set(password)) < 5:
        return "Password is too repetitive."
    return None


def _secret() -> str:
    s = get_settings().jwt_secret
    if len(s) < 32:
        raise RuntimeError("JWT_SECRET must be set to at least 32 random characters (see .env.example)")
    return s


def issue_token(user: User) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    payload = {"sub": str(user.id), "ver": user.token_version, "iat": now,
               "exp": now + dt.timedelta(hours=get_settings().token_hours)}
    return jwt.encode(payload, _secret(), algorithm="HS256")


_bearer = HTTPBearer(auto_error=False)


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db)) -> User:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in", {"WWW-Authenticate": "Bearer"})
    if creds is None:
        raise unauthorized
    try:
        payload = jwt.decode(creds.credentials, _secret(), algorithms=["HS256"])
        user = db.get(User, int(payload["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauthorized
    if user is None or payload.get("ver") != user.token_version or user.status == Status.DEACTIVATED:
        raise unauthorized
    return user


def approved_user(user: User = Depends(current_user)) -> User:
    """Signals and calendar: APPROVED users and admins only."""
    if user.role == Role.ADMIN or user.status == Status.APPROVED:
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, f"Account is {user.status.value}")


def admin_user(user: User = Depends(current_user)) -> User:
    if user.role != Role.ADMIN or user.status != Status.APPROVED:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrators only")
    return user


class RateLimiter:
    """Sliding-window limit per client IP. In-process: right for one server."""

    def __init__(self, limit: int, window_s: float):
        self.limit, self.window = limit, window_s
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def __call__(self, request: Request) -> None:
        ip = request.client.host if request.client else "?"
        now = time.monotonic()
        with self.lock:
            q = self.hits[ip]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again later.")
            q.append(now)


auth_limit = RateLimiter(limit=10, window_s=300)   # login/register: 10 per 5 min per IP
api_limit = RateLimiter(limit=120, window_s=60)
