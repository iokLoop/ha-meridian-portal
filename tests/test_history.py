"""History store and statistics points (synthetic data)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import json

import pytest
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
    # zero baseline, 24 hourly points for A; B is lumped at 23:00 but still writes every hour
    assert len(points) == 1 + 24 + 24
    assert [p["sum"] for p in points[25:48]] == [24] * 23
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
    assert len(points) == 1 + 24 and points[-1]["sum"] == 30
    assert {p["sum"] for p in points[:-1]} == {0}


def test_incomplete_day_refetched():
    h = History()
    today = date(2026, 12, 17)
    h.merge_daily([daily(A, "24")])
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
    h.merge_daily([daily(A, "24")])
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


def test_hours_padded_with_zeros_are_not_complete():
    """Owen returns all 24 rows while the day is still loading, the missing hours as 0."""
    day = date(2026, 12, 16)
    h = History()
    h.merge_daily([daily(day, "42")])
    loaded = hours(day, "0")
    loaded[:7] = hours(day, "1.25")[:7]  # 8.75 kWh of 42
    h.merge_hourly(day, loaded, True)
    assert day not in h.complete
    assert h.energy_points(TZ)[-1]["sum"] == 42.0  # the daily lump, not 8.75
    assert day in h.missing_hourly_days(day + timedelta(days=1), 30)


def test_hours_matching_the_rounded_daily_total_are_complete():
    day = date(2026, 12, 15)
    h = History()
    h.merge_daily([daily(day, "51")])
    h.merge_hourly(day, hours(day, "2.1146"), True)  # 50.75 kWh; Owen rounds the day to 51
    assert day in h.complete


def test_stored_day_that_no_longer_matches_is_reopened():
    day = date(2026, 12, 16)
    h = History()
    h.merge_daily([daily(day, "42")])
    h.hourly[day] = hours(day, "0")
    h.complete.add(day)  # saved by a version without the check
    assert day not in History.from_dict(h.to_dict()).complete


from custom_components.meridian_portal.history import bill_rate, cost_points  # noqa: E402
from custom_components.meridian_portal.models import Bill  # noqa: E402

NOV = Bill(date(2026, 10, 5), date(2026, 11, 4), Decimal("461"), Decimal("76.93"), None)   # 0.1669 $/kWh
DEC = Bill(date(2026, 11, 4), date(2026, 12, 3), Decimal("683"), Decimal("96.92"), None)   # 0.1419 $/kWh
CREDIT = Bill(date(2026, 9, 3), date(2026, 10, 5), Decimal("701"), Decimal("-4.24"), None)  # a credit, not a price


def _history(*days_kwh):
    h = History()
    h.merge_daily([daily(d, k) for d, k in days_kwh])
    return h


def test_cost_uses_the_rate_of_the_bill_period():
    h = _history((date(2026, 11, 20), "30"), (date(2026, 11, 1), "10"))
    points = cost_points(h, TZ, [DEC, NOV])
    assert points[-1]["sum"] == pytest.approx(10 * 76.93 / 461 + 30 * 96.92 / 683)
    assert [p["start"] for p in points] == [p["start"] for p in h.energy_points(TZ)]


def test_cost_after_the_last_bill_uses_the_latest_rate():
    points = cost_points(_history((date(2026, 12, 16), "42")), TZ, [NOV, DEC])
    assert points[-1]["sum"] == pytest.approx(42 * 96.92 / 683)


def test_cost_skips_a_bill_whose_rate_is_not_a_price():
    points = cost_points(_history((date(2026, 9, 20), "20")), TZ, [CREDIT, NOV, DEC])
    assert points[-1]["sum"] == pytest.approx(20 * 76.93 / 461)  # the next valid bill


def test_no_cost_without_bills():
    assert cost_points(_history((date(2026, 12, 16), "42")), TZ, []) == []


def test_bill_rate_for_a_day():
    assert bill_rate([NOV, DEC], date(2026, 11, 20)) == Decimal("96.92") / Decimal("683")
    assert bill_rate([NOV, DEC], date(2026, 12, 16)) == Decimal("96.92") / Decimal("683")
    assert bill_rate([CREDIT, NOV], date(2026, 9, 20)) == Decimal("76.93") / Decimal("461")
    assert bill_rate([CREDIT], date(2026, 9, 20)) is None


from custom_components.meridian_portal.history import billing_cycle  # noqa: E402


def test_billing_cycle_since_the_last_meter_read():
    h = _history(*[(date(2026, 12, d), "30") for d in range(1, 17)])  # 12/01..12/16, 30 kWh a day
    c = billing_cycle(h, [NOV, DEC])
    assert (c.start, c.through, c.days, c.length) == (date(2026, 12, 4), date(2026, 12, 16), 13, 29)
    assert c.kwh == Decimal(13 * 30)
    assert float(c.cost) == pytest.approx(13 * 30 * 96.92 / 683)
    assert float(c.projected) == pytest.approx(13 * 30 * 96.92 / 683 / 13 * 29)


def test_no_billing_cycle_without_bills_or_days():
    assert billing_cycle(_history((date(2026, 12, 16), "42")), []) is None
    assert billing_cycle(_history(), [DEC]) is None


def test_lumped_day_writes_every_local_hour_across_dst():
    spring, fall = date(2026, 3, 8), date(2026, 11, 1)
    h = History()
    h.merge_daily([daily(spring, "23"), daily(fall, "25")])
    points = h.energy_points(TZ)[1:]
    assert len(points) == 23 + 25
    assert points[22]["start"] == datetime(2026, 3, 8, 23, tzinfo=TZ) and points[22]["sum"] == 23
    assert points[-1]["start"] == datetime(2026, 11, 1, 23, tzinfo=TZ) and points[-1]["sum"] == 48
    assert {p["sum"] for p in points[:22]} == {0}


def test_reopened_day_overwrites_its_old_hourly_sums():
    h = History()
    h.merge_daily([daily(A, "24"), daily(B, "42")])
    h.merge_hourly(A, hours(A), True)
    h.merge_hourly(B, hours(B, "1.75"), True)  # 42: complete
    stored = h.to_dict()
    stored["hourly"][B.isoformat()] = [[s, "0.5", t] for s, _, t in stored["hourly"][B.isoformat()]]
    reopened = History.from_dict(stored)  # hours now add up to 12, daily says 42
    starts = {p["start"] for p in reopened.energy_points(TZ)}
    assert {r.start for r in hours(B)} <= {s.astimezone(UTC) for s in starts}


def test_billing_cycle_right_after_a_meter_read_is_zero():
    c = billing_cycle(_history((date(2026, 12, 2), "42"), (date(2026, 12, 3), "42")), [NOV, DEC])
    assert (c.start, c.days, c.kwh, c.cost, c.projected) == (date(2026, 12, 4), 0, 0, 0, 0)


def test_billing_cycle_projects_from_days_with_data():
    h = _history((date(2026, 12, 4), "30"), (date(2026, 12, 6), "30"))  # 12/05 missing
    c = billing_cycle(h, [NOV, DEC])
    assert c.days == 3
    assert float(c.projected) == pytest.approx(60 * 96.92 / 683 / 2 * 29)


def test_daily_total_is_rounded_to_whole_kwh():
    h = History()
    h.merge_daily([daily(A, "42"), daily(B, "42")])
    h.merge_hourly(A, hours(A, "1.7708"), True)  # 42.4992: rounds to 42
    h.merge_hourly(B, hours(B, "1.725"), True)   # 41.4: missing 0.6 kWh, still loading
    assert h.matches_daily(A) is True
    assert h.matches_daily(B) is False


def _placeholder(day):
    return DailyReading(day, Decimal("0"), None, None, None, None, None, None, None, pending=True)


def test_pending_day_is_not_merged():
    h = History()
    assert h.merge_daily([_placeholder(date(2026, 12, 18))]) is False
    assert date(2026, 12, 18) not in h.daily


def test_stored_placeholder_is_dropped_on_load():
    stored = {"daily": [{"day": "2026-12-18", "kwh": "0", "meter_reading": None, "avg_temp": None,
                         "max_temp": None, "min_temp": None, "heating_degree_days": None,
                         "cooling_degree_days": None, "average_usage": None}],
              "hourly": {}, "complete": ["2026-12-18"], "attempts": {}}
    h = History.from_dict(stored)
    assert date(2026, 12, 18) not in h.daily
    assert date(2026, 12, 18) not in h.complete
