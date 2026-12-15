"""The four covered events and their official release times.

All official times are America/New_York wall-clock and converted with zoneinfo,
so US daylight-saving changes are handled by the tz database, not by offsets
written in code. The app converts UTC to the user's own zone on the phone.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
UTC = dt.timezone.utc
DATA = Path(__file__).parent / "data"

# How far before the release the signal is produced (SRS §6).
LEAD_TIME = dt.timedelta(hours=6)  # signal published 6 hours before the release


class EventType(str, Enum):
    NFP = "NFP"
    CPI = "CPI"
    PPI = "PPI"
    FOMC = "FOMC"

    @property
    def title(self) -> str:
        return {
            "NFP": "US Non-Farm Payrolls",
            "CPI": "US Consumer Price Index",
            "PPI": "US Producer Price Index",
            "FOMC": "FOMC Rate Decision",
        }[self.value]


@dataclass(frozen=True)
class Event:
    type: EventType
    release_utc: dt.datetime
    reference_month: str | None = None  # "2026-11" for BLS data; None for FOMC
    press_conference: bool = False

    @property
    def analysis_utc(self) -> dt.datetime:
        return self.release_utc - LEAD_TIME

    @property
    def release_ny(self) -> dt.datetime:
        return self.release_utc.astimezone(NY)

    @property
    def key(self) -> str:
        return f"{self.type.value}-{self.release_utc:%Y%m%d}"


def ny_to_utc(day: dt.date, hour: int, minute: int) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=NY).astimezone(UTC)


def fomc_statement_time(day: dt.date, press_conference: bool) -> tuple[int, int]:
    """14:00 ET from 2013; 14:15 before; 12:30 on 2011-2012 press-conference days."""
    if day.year >= 2013:
        return 14, 0
    if press_conference and day.year >= 2011:
        return 12, 30
    return 14, 15


def load_all(data_dir: Path = DATA) -> list[Event]:
    events: list[Event] = []
    name = {"EMPSIT": EventType.NFP, "CPI": EventType.CPI, "PPI": EventType.PPI}
    seen = set()
    for fname in ("bls_release_dates.txt", "bls_schedule.txt"):
        for line in (data_dir / fname).read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            kind, ref, day = line.split("|")
            if (kind, ref) in seen:
                continue
            seen.add((kind, ref))
            events.append(Event(name[kind], ny_to_utc(dt.date.fromisoformat(day), 8, 30), ref))
    for line in (data_dir / "fomc_dates.txt").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        _, day, pc = line.split("|")
        d = dt.date.fromisoformat(day)
        h, m = fomc_statement_time(d, pc == "1")
        events.append(Event(EventType.FOMC, ny_to_utc(d, h, m), None, pc == "1"))
    return sorted(events, key=lambda e: e.release_utc)


def load_history(data_dir: Path = DATA, now: dt.datetime | None = None) -> list[Event]:
    """Events already released."""
    now = now or dt.datetime.now(UTC)
    return [e for e in load_all(data_dir) if e.release_utc <= now]


def load_upcoming(data_dir: Path = DATA, now: dt.datetime | None = None) -> list[Event]:
    now = now or dt.datetime.now(UTC)
    return [e for e in load_all(data_dir) if e.release_utc > now]
