"""History store and statistics points (synthetic data)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import json
from zoneinfo import ZoneInfo

from custom_components.meridian_portal.history import History
from custom_components.meridian_portal.models import DailyReading, HourlyReading

TZ = ZoneInfo("America/New_York")
A, B = date(2026, 12, 15), date(2026, 12, 16)


def daily(day, kwh):
    return DailyReading(day, Decimal(kwh), Decimal("100"), 40.0, 50.0, 30.0, 25.0, 0.0, None)


def hours(day, kwh="1", temp=40.0):
    start = datetime(day.year, day.month, day.day, tzinfo=TZ).astimezone(UTC)
    return [HourlyReading(start + timedelta(hours=h), Decimal(kwh), temp) for h in range(24)]


def test_energy_uses_hourly_when_available():
    h = History()
    h.merge_daily([daily(A, "24"), daily(B, "30")])
    h.merge_hourly(A, hours(A), True)
    points = h.energy_points(TZ)
    # zero baseline, 24 hourly points for A, one 23:00 lump for B
    assert len(points) == 1 + 24 + 1
    assert points[0]["sum"] == 0
    assert points[1]["start"] == hours(A)[0].start
    assert points[24]["sum"] == 24
    assert points[-1]["start"] == datetime(2026, 12, 16, 23, tzinfo=TZ)
    assert points[-1]["sum"] == 54
    sums = [p["sum"] for p in points]
    assert sums == sorted(sums)


def test_hourly_replaces_daily_lump():
    h = History()
    h.merge_daily([daily(B, "30")])
    assert h.merge_hourly(B, hours(B, "1.25"), True) is True
    points = h.energy_points(TZ)
    assert len(points) == 1 + 24
    assert points[-1]["sum"] == 30


def test_partial_hourly_day_falls_back_to_daily():
    h = History()
    h.merge_daily([daily(B, "30")])
    h.merge_hourly(B, hours(B)[:10], False)
    points = h.energy_points(TZ)
    assert len(points) == 2 and points[-1]["sum"] == 30


def test_incomplete_day_refetched():
    h = History()
    today = date(2026, 12, 17)
    h.merge_hourly(A, hours(A), True)
    h.merge_hourly(B, hours(B)[:10], False)
    missing = h.missing_hourly_days(today, 3)
    assert missing == [date(2026, 12, 14), B]


def test_missing_days_respect_backfill():
    assert History().missing_hourly_days(date(2026, 12, 17), 0) == []
    assert len(History().missing_hourly_days(date(2026, 12, 17), 30)) == 30


def test_merge_reports_changes():
    h = History()
    assert h.merge_daily([daily(A, "24")]) is True
    assert h.merge_daily([daily(A, "24")]) is False
    assert h.merge_daily([daily(A, "25")]) is True


def test_round_trip_dict():
    h = History()
    h.merge_daily([daily(A, "24")])
    h.merge_hourly(A, hours(A), True)
    h.merge_hourly(B, hours(B)[:3], False)
    restored = History.from_dict(json.loads(json.dumps(h.to_dict())))
    assert restored.daily == h.daily
    assert restored.hourly == h.hourly
    assert restored.complete == h.complete


def test_temperature_points_hourly_mean():
    h = History()
    readings = hours(A)
    readings[5] = HourlyReading(readings[5].start, readings[5].kwh, None)
    h.merge_hourly(A, readings, True)
    points = h.temperature_points()
    assert len(points) == 23
    assert points[0] == {"start": readings[0].start, "mean": 40.0, "min": 40.0, "max": 40.0}


def test_latest_daily():
    h = History()
    assert h.latest_daily() is None
    h.merge_daily([daily(A, "24"), daily(B, "30")])
    assert h.latest_daily().day == B


def test_gives_up_on_old_days_after_three_tries():
    h = History()
    today = date(2026, 12, 17)
    old, recent = date(2026, 12, 10), date(2026, 12, 16)
    for _ in range(3):
        h.record_attempt(old)
        h.record_attempt(recent)
    missing = h.missing_hourly_days(today, 10)
    assert old not in missing
    assert recent in missing  # recent days keep being retried


def test_attempts_round_trip():
    h = History()
    h.record_attempt(A)
    assert History.from_dict(json.loads(json.dumps(h.to_dict()))).attempts == {A: 1}
