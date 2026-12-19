"""Data read from a Meridian portal."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
import hashlib


@dataclass(frozen=True)
class AccountIds:
    """Identifiers the usage API expects, taken from the portal page."""

    keymbr: str
    mbrsep: str


@dataclass(frozen=True)
class DailyReading:
    day: date
    kwh: Decimal
    meter_reading: Decimal | None
    avg_temp: float | None
    max_temp: float | None
    min_temp: float | None
    heating_degree_days: float | None
    cooling_degree_days: float | None
    average_usage: Decimal | None
    pending: bool = False  # listed by the portal but not loaded yet (no meter reading, 0 kWh)


@dataclass(frozen=True)
class HourlyReading:
    start: datetime  # timezone-aware, UTC
    kwh: Decimal
    temp: float | None


@dataclass(frozen=True)
class Bill:
    period_start: date | None
    period_end: date
    kwh: Decimal
    amount: Decimal
    due: date | None


@lru_cache(maxsize=16)
def account_key(origin: str, mbrsep: str) -> str:
    """Stable id to recognise an account; slow and salted so the number cannot be brute-forced."""
    digest = hashlib.pbkdf2_hmac("sha256", f"{origin}|{mbrsep}".encode(), b"meridian_portal.account", 200_000)
    return digest.hex()[:16]
