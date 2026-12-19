"""Readings kept between updates, and the statistics built from them."""

from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from .models import Bill, DailyReading, HourlyReading


MAX_ATTEMPTS = 3
RECENT_DAYS = 3
# Daily totals are whole kWh; allow for that rounding when checking the hourly sum.
DAILY_ROUNDING = Decimal("0.5")  # the portal rounds daily totals to whole kWh
# A bill's amount is the balance due, which can carry credits or arrears. Only rates in this range are prices.
MIN_RATE, MAX_RATE = Decimal("0.05"), Decimal("0.30")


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
            if reading.pending:
                continue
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

    def increments(self, tz: ZoneInfo) -> list[tuple[date, datetime, Decimal]]:
        """(day, start, kWh): hourly for complete days; otherwise the daily total at 23:00.

        A lumped day still yields every local hour (zero until 23:00), so re-importing overwrites any
        hourly sums the recorder kept from when the day was complete.
        """
        result: list[tuple[date, datetime, Decimal]] = []
        for day in sorted(set(self.daily) | self.complete):
            if day in self.complete:
                result += [(day, r.start, r.kwh) for r in self.hourly[day]]
                continue
            start = datetime.combine(day, time(0), tzinfo=tz).astimezone(UTC)
            end = datetime.combine(day + timedelta(days=1), time(0), tzinfo=tz).astimezone(UTC)
            hours = int((end - start) / timedelta(hours=1))
            result += [(day, start + timedelta(hours=h), Decimal(0)) for h in range(hours - 1)]
            result.append((day, datetime.combine(day, time(23), tzinfo=tz), self.daily[day].kwh))
        return result

    def energy_points(self, tz: ZoneInfo) -> list[dict[str, Any]]:
        """Cumulative kWh: hourly for complete days, else one 23:00 point per day."""
        increments = [(start, kwh) for _, start, kwh in self.increments(tz)]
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
            if dec["kwh"] == 0 and dec["meter_reading"] is None:
                continue  # a placeholder stored by an earlier version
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


def _rate(bill: Bill) -> Decimal | None:
    if bill.kwh <= 0:
        return None
    rate = bill.amount / bill.kwh
    return rate if MIN_RATE <= rate <= MAX_RATE else None


def _rated(bills: list[Bill]) -> list[tuple[date, Decimal]]:
    return sorted((b.period_end, r) for b in bills if (r := _rate(b)) is not None)


def _rate_for(rated: list[tuple[date, Decimal]], day: date) -> Decimal | None:
    if not rated:
        return None
    return next((r for end, r in rated if end >= day), rated[-1][1])


def bill_rate(bills: list[Bill], day: date) -> Decimal | None:
    """Price per kWh for a day: its bill period's rate, the next valid bill's if that is not a price,
    and the latest rate for days after the last bill. None when no bill has a plausible rate."""
    return _rate_for(_rated(bills), day)


def cost_points(history: History, tz: ZoneInfo, bills: list[Bill]) -> list[dict[str, Any]]:
    """Cumulative cost on the same hours as energy_points, at bill_rate for each day."""
    increments = history.increments(tz)
    rated = _rated(bills)
    if not increments or not rated:
        return []
    rates: dict[date, Decimal] = {}
    total = Decimal(0)
    points = [{"start": increments[0][1] - timedelta(hours=1), "state": 0.0, "sum": 0.0}]
    for day, start, kwh in increments:
        if day not in rates:
            rates[day] = _rate_for(rated, day)
        total += kwh * rates[day]
        points.append({"start": start, "state": float(total), "sum": float(total)})
    return points


@dataclass(frozen=True)
class BillingCycle:
    """Usage since the last meter read, through the latest day the portal has published."""
    start: date
    through: date
    days: int
    kwh: Decimal
    cost: Decimal
    length: int  # days in the last bill's period, used to project this one
    data_days: int = 0  # days in the cycle the portal has published

    @property
    def projected(self) -> Decimal:
        return self.cost / self.data_days * self.length if self.data_days else Decimal(0)


def billing_cycle(history: History, bills: list[Bill]) -> BillingCycle | None:
    if not bills or (latest := history.latest_daily()) is None:
        return None
    last = max(bills, key=lambda b: b.period_end)
    days = [r for d, r in sorted(history.daily.items()) if last.period_end < d <= latest.day]
    if bill_rate(bills, latest.day) is None:
        return None
    kwh = sum((r.kwh for r in days), Decimal(0))
    rated = _rated(bills)
    cost = sum((r.kwh * _rate_for(rated, r.day) for r in days), Decimal(0))
    length = (last.period_end - last.period_start).days if last.period_start else 30
    start = last.period_end + timedelta(days=1)
    through = max(latest.day, last.period_end)
    return BillingCycle(start, through, (through - last.period_end).days, kwh, cost, length, len(days))
