"""Database tables. Migrations live in migrations/ (Alembic)."""
from __future__ import annotations

import datetime as dt
import enum

from sqlalchemy import JSON, Boolean, DateTime, Enum, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class UTCDateTime(TypeDecorator):
    """Always aware UTC in Python. SQLite drops tz info; Postgres keeps it."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is None:
            raise ValueError("naive datetime: use UTC-aware datetimes")
        return value.astimezone(dt.timezone.utc) if value is not None else None

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=dt.timezone.utc)
        return value


class Base(DeclarativeBase):
    type_annotation_map = {dt.datetime: UTCDateTime, dict: JSON, list: JSON}


class Role(str, enum.Enum):
    ADMIN = "ADMIN"
    USER = "USER"


class Status(str, enum.Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    SUSPENDED = "SUSPENDED"
    DEACTIVATED = "DEACTIVATED"


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(Enum(Role, native_enum=False), default=Role.USER)
    status: Mapped[Status] = mapped_column(Enum(Status, native_enum=False), default=Status.PENDING, index=True)
    # Bumped on suspend / password reset: every token issued before stops working.
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    status_changed_at: Mapped[dt.datetime | None]
    last_login_at: Mapped[dt.datetime | None]


class LoginEvent(Base):
    __tablename__ = "login_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(254))
    success: Mapped[bool]
    ip: Mapped[str | None] = mapped_column(String(64))
    at: Mapped[dt.datetime] = mapped_column(default=utcnow, index=True)


class DeviceToken(Base):
    __tablename__ = "device_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token: Mapped[str] = mapped_column(String(512), unique=True)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


class CalendarEvent(Base):
    __tablename__ = "calendar_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(32), unique=True)  # e.g. CPI-20270113
    type: Mapped[str] = mapped_column(String(8), index=True)
    release_utc: Mapped[dt.datetime] = mapped_column(index=True)
    reference_month: Mapped[str | None] = mapped_column(String(7))
    press_conference: Mapped[bool] = mapped_column(Boolean, default=False)
    forecast: Mapped[dict | None]  # consensus figures when a source provides them
    previous: Mapped[dict | None]
    source: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[dt.datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class SignalState(str, enum.Enum):
    RUNNING = "RUNNING"
    PUBLISHED = "PUBLISHED"
    WITHHELD = "WITHHELD"  # admin chose not to publish, or validation failed
    FAILED = "FAILED"      # research could not complete: nothing is shown to users


class Decision(str, enum.Enum):
    BUY = "BUY"
    SELL = "SELL"
    NO_TRADE = "NO_TRADE"


class Signal(Base):
    __tablename__ = "signals"
    __table_args__ = (UniqueConstraint("event_id", "run_no"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("calendar_events.id", ondelete="CASCADE"), index=True)
    run_no: Mapped[int] = mapped_column(Integer, default=1)
    state: Mapped[SignalState] = mapped_column(Enum(SignalState, native_enum=False), index=True)
    decision: Mapped[Decision | None] = mapped_column(Enum(Decision, native_enum=False))
    # Only set when the event type passed validation; otherwise NULL, never a made-up number.
    confidence: Mapped[float | None] = mapped_column(Float)
    confidence_status: Mapped[str] = mapped_column(String(16), default="UNVALIDATED")
    model_p_up: Mapped[float | None] = mapped_column(Float)  # shadow record, shown as research only
    headline: Mapped[str | None] = mapped_column(String(300))
    report: Mapped[dict | None]
    trigger: Mapped[str] = mapped_column(String(16), default="schedule")  # schedule | manual
    started_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[dt.datetime | None]
    published_at: Mapped[dt.datetime | None] = mapped_column(index=True)
    error: Mapped[str | None] = mapped_column(Text)
    event: Mapped[CalendarEvent] = relationship(lazy="joined")
    outcome: Mapped["Outcome | None"] = relationship(back_populates="signal", uselist=False, lazy="joined")


class Outcome(Base):
    """What happened after the release, recorded ~3h later for the history screen."""

    __tablename__ = "outcomes"
    id: Mapped[int] = mapped_column(primary_key=True)
    signal_id: Mapped[int] = mapped_column(ForeignKey("signals.id", ondelete="CASCADE"), unique=True)
    gold_at_signal: Mapped[float | None] = mapped_column(Float)
    gold_after: Mapped[float | None] = mapped_column(Float)  # 2h after release
    gold_return: Mapped[float | None] = mapped_column(Float)
    actual: Mapped[dict | None]
    decision_correct: Mapped[bool | None]  # NULL for NO TRADE
    shadow_correct: Mapped[bool | None]   # was the model's unpublished lean right?
    recorded_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    signal: Mapped[Signal] = relationship(back_populates="outcome")


class EngineError(Base):
    __tablename__ = "engine_errors"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(default=utcnow, index=True)
    where: Mapped[str] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(Text)
    signal_id: Mapped[int | None] = mapped_column(ForeignKey("signals.id", ondelete="SET NULL"))


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(default=utcnow, index=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str | None] = mapped_column(String(128))
    detail: Mapped[dict | None]


class SessionSignal(Base):
    """A London / New York ICC signal (1H analysis, 15m entry). See gna/icc/scanner.py."""

    __tablename__ = "session_signals"
    __table_args__ = (UniqueConstraint("market", "signal_time", "direction"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    market: Mapped[str] = mapped_column(String(12), index=True)
    direction: Mapped[str] = mapped_column(String(4))
    session: Mapped[str] = mapped_column(String(4))          # LON | NY
    signal_time: Mapped[dt.datetime] = mapped_column(index=True)
    entry_time: Mapped[dt.datetime]
    entry: Mapped[float] = mapped_column(Float)
    estimate: Mapped[bool] = mapped_column(Boolean, default=False)
    sl: Mapped[float] = mapped_column(Float)
    tp: Mapped[float] = mapped_column(Float)
    r_planned: Mapped[float] = mapped_column(Float)
    key_level: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(8), default="OPEN")  # OPEN | WIN | LOSS | TIME
    result_r: Mapped[float | None] = mapped_column(Float)
    closed_at: Mapped[dt.datetime | None]
    # True when the scanner saw it as it happened (users were told); False = found in past data.
    live: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict]


DEFAULT_SETTINGS = {
    "auto_publish": {"value": True},
    "notify_research_started": {"value": True},
    "notify_new_signal": {"value": True},
    "sessions_enabled": {"value": True},
    "notify_session_signal": {"value": True},
}
