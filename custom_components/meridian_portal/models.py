"""Data read from a Meridian portal."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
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


def account_key(origin: str, mbrsep: str) -> str:
    """Stable id for an account that does not reveal the account number."""
    return hashlib.sha256(f"{origin}|{mbrsep}".encode()).hexdigest()[:10]
