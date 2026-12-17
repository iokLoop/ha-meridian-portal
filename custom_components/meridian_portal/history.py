"""Readings kept between updates, and the statistics built from them."""

from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from .models import DailyReading, HourlyReading


MAX_ATTEMPTS = 3
RECENT_DAYS = 3
# Daily totals are whole kWh; allow for that rounding when checking the hourly sum.
DAILY_ROUNDING = Decimal(1)


class History:
    """Daily and hourly readings by day; hourly days are marked complete or not."""

    def __init__(self) -> None:
        self.daily: dict[date, DailyReading] = {}
        self.hourly: dict[date, list[HourlyReading]] = {}
        self.complete: set[date] = set()
        self.attempts: dict[date, int] = {}

    def merge_daily(self, readings: list[DailyReading]) -> bool:
        changed = False
        for reading in readings:
            if self.daily.get(reading.day) != reading:
                self.daily[reading.day] = reading
                changed = True
        return changed

    def matches_daily(self, day: date) -> bool:
        """Hourly rows add up to the day's total. The portal pads a day still loading with 0 kWh hours."""
        reading = self.daily.get(day)
        if reading is None or day not in self.hourly:
            return False
        return abs(sum((r.kwh for r in self.hourly[day]), Decimal(0)) - reading.kwh) <= DAILY_ROUNDING

    def merge_hourly(self, day: date, readings: list[HourlyReading], complete: bool) -> bool:
        if not readings:
            return False
        before = (self.hourly.get(day), day in self.complete)
        self.hourly[day] = sorted(readings, key=lambda r: r.start)
        complete = complete and self.matches_daily(day)
        if complete:
            self.complete.add(day)
        else:
            self.complete.discard(day)
        return before != (self.hourly[day], complete)

    def record_attempt(self, day: date) -> None:
        self.attempts[day] = self.attempts.get(day, 0) + 1

    def missing_hourly_days(self, today: date, backfill_days: int) -> list[date]:
        """Days in the backfill window still lacking complete hourly data, oldest first.

        Days older than RECENT_DAYS are given up after MAX_ATTEMPTS tries (no interval data,
        or a permanent gap); they keep their daily total.
        """
        days = (today - timedelta(days=n) for n in range(backfill_days, 0, -1))
        return [
            day for day in days
            if day not in self.complete
            and (day >= today - timedelta(days=RECENT_DAYS) or self.attempts.get(day, 0) < MAX_ATTEMPTS)
        ]

    def latest_daily(self) -> DailyReading | None:
        return self.daily[max(self.daily)] if self.daily else None

    def energy_points(self, tz: ZoneInfo) -> list[dict[str, Any]]:
        """Cumulative kWh: hourly for complete days, else one 23:00 point per day."""
        increments: list[tuple[datetime, Decimal]] = []
        for day in sorted(set(self.daily) | self.complete):
            if day in self.complete:
                increments += [(r.start, r.kwh) for r in self.hourly[day]]
            else:
                increments.append((datetime.combine(day, time(23), tzinfo=tz), self.daily[day].kwh))
        if not increments:
            return []
        total = Decimal(0)
        points = [{"start": increments[0][0] - timedelta(hours=1), "state": 0.0, "sum": 0.0}]
        for start, kwh in increments:
            total += kwh
            points.append({"start": start, "state": float(total), "sum": float(total)})
        return points

    def temperature_points(self) -> list[dict[str, Any]]:
        """Hourly co-op temperature for complete days."""
        return [
            {"start": r.start, "mean": r.temp, "min": r.temp, "max": r.temp}
            for day in sorted(self.complete)
            for r in self.hourly[day]
            if r.temp is not None
        ]

    def to_dict(self) -> dict[str, Any]:
        def daily_json(r: DailyReading) -> dict[str, Any]:
            data = asdict(r)
            data["day"] = r.day.isoformat()
            for key in ("kwh", "meter_reading", "average_usage"):
                data[key] = None if data[key] is None else str(data[key])
            return data

        return {
            "daily": [daily_json(r) for r in self.daily.values()],
            "hourly": {
                day.isoformat(): [[r.start.isoformat(), str(r.kwh), r.temp] for r in readings]
                for day, readings in self.hourly.items()
            },
            "complete": sorted(day.isoformat() for day in self.complete),
            "attempts": {day.isoformat(): n for day, n in self.attempts.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "History":
        history = cls()
        for row in data.get("daily", []):
            dec = {k: None if row[k] is None else Decimal(row[k]) for k in ("kwh", "meter_reading", "average_usage")}
            history.daily[date.fromisoformat(row["day"])] = DailyReading(
                **{**row, **dec, "day": date.fromisoformat(row["day"])}
            )
        for day, rows in data.get("hourly", {}).items():
            history.hourly[date.fromisoformat(day)] = [
                HourlyReading(datetime.fromisoformat(start), Decimal(kwh), temp) for start, kwh, temp in rows
            ]
        history.complete = {
            day for day in (date.fromisoformat(d) for d in data.get("complete", [])) if history.matches_daily(day)
        }
        history.attempts = {date.fromisoformat(day): n for day, n in data.get("attempts", {}).items()}
        return history
