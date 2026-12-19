"""Portal response parsers. All data here is synthetic."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import json
from zoneinfo import ZoneInfo

import pytest

from custom_components.meridian_portal import parse
from custom_components.meridian_portal.models import AccountIds, DailyReading

TZ = ZoneInfo("America/New_York")


def _wrap(**d):
    d.setdefault("errorObject", {"errorid": "", "errortype": "", "errordesc": ""})
    return json.dumps({"d": d})


def _hour_rows(day: str, hours: list[str], kwh="0.402"):
    return [{"UsageHourDate": f"{day} {h}", "KWH": kwh, "Temp": "41"} for h in hours]


HOURS_24 = [f"{(h % 12) or 12:02d}:00 {'AM' if h < 12 else 'PM'}" for h in range(24)]

USAGE_PAGE = """<html><form id="Form">
<input type="hidden" id="dnn_ctr1_MeterUsage_hdnkeymbr" value="00012345">
<input type="hidden" id="dnn_ctr1_MeterUsage_hdnmbrsep" value="012345-001">
</form></html>"""


def test_account_ids_from_hidden_fields():
    assert parse.account_ids(USAGE_PAGE) == AccountIds("00012345", "012345-001")


def test_account_ids_missing_raises():
    with pytest.raises(parse.PortalDataError):
        parse.account_ids("<html><form id='Form'></form></html>")


def test_login_form_keeps_hidden_state():
    html = """<form id="Form" action="/onlineportal/Customer-Login">
    <input type="hidden" name="__VIEWSTATE" value="state-example">
    <input id="txtUsername" name="p$txtUsername">
    <input id="txtPassword" type="password" name="p$txtPassword">
    <input id="dnn_x_btnLogin" type="submit" name="p$btnLogin" value="Sign In">
    </form>"""
    action, fields = parse.login_form(html, "123456001", "secret")
    assert action == "/onlineportal/Customer-Login"
    assert dict(fields) == {
        "__VIEWSTATE": "state-example",
        "p$txtUsername": "123456001",
        "p$txtPassword": "secret",
        "p$btnLogin": "Sign In",
    }


def test_daily_maps_fields():
    body = _wrap(Items=[
        {"DAILYTIMESTAMPFORMAT": "12/16/2026", "TOTALENERGY": "42", "USEDFROMGRID": "42",
         "ENDREADING": "37689", "AVG_TEMP": "41", "MAX_TEMP": "50", "MIN_TEMP": "30",
         "H_DEGREE_DAY": "24", "C_DEGREE_DAY": "0", "AVERAGEUSAGE": "NaN"},
        {"DAILYTIMESTAMPFORMAT": "12/17/2026", "TOTALENERGY": ""},
    ])
    assert parse.daily(body) == [DailyReading(
        day=date(2026, 12, 16), kwh=Decimal("42"), meter_reading=Decimal("37689"),
        avg_temp=41.0, max_temp=50.0, min_temp=30.0,
        heating_degree_days=24.0, cooling_degree_days=0.0, average_usage=None,
    )]


def test_daily_rejects_net_metering():
    body = _wrap(Items=[{"DAILYTIMESTAMPFORMAT": "12/16/2026", "TOTALENERGY": "42", "USEDFROMGRID": "50"}])
    with pytest.raises(parse.PortalDataError):
        parse.daily(body)


def test_interval_24_rows():
    readings, complete = parse.interval(_wrap(Items=_hour_rows("12/16/2026", HOURS_24)), TZ)
    assert complete is True
    assert len(readings) == 24
    assert readings[0].start == datetime(2026, 12, 16, 5, 0, tzinfo=UTC)
    assert readings[0].kwh == Decimal("0.402")
    assert readings[0].temp == 41.0
    assert readings[-1].start == datetime(2026, 12, 17, 4, 0, tzinfo=UTC)


def test_interval_dst_fall_back():
    hours = HOURS_24[:2] + ["01:00 AM"] + HOURS_24[2:]  # 25 rows, 01:00 twice
    readings, complete = parse.interval(_wrap(Items=_hour_rows("11/01/2026", hours)), TZ)
    starts = [r.start for r in readings]
    assert complete is True
    assert len(set(starts)) == 25
    assert starts[2] - starts[1] == timedelta(hours=1)
    assert starts == sorted(starts)


def test_interval_partial_day():
    rows = _hour_rows("12/16/2026", HOURS_24[:18]) + _hour_rows("12/16/2026", HOURS_24[18:], kwh="NaN")
    readings, complete = parse.interval(_wrap(Items=rows), TZ)
    assert len(readings) == 18
    assert complete is False


def test_interval_empty_is_incomplete():
    assert parse.interval(_wrap(Items=[]), TZ) == ([], False)


def test_session_expired():
    body = json.dumps({"d": {"errorObject": {"errorid": "1", "errortype": "SessionExpired", "errordesc": "/x"}}})
    with pytest.raises(parse.SessionExpired):
        parse.daily(body)
    with pytest.raises(parse.SessionExpired):
        parse.interval(body, TZ)


def test_nodata_is_empty():
    body = json.dumps({"d": {"errorObject": {"errorid": "1", "errortype": "Nodata", "errordesc": ""}, "Items": []}})
    assert parse.daily(body) == []


def test_bills():
    body = json.dumps({"d": {"BillHistory": {"HistoryItems": [
        {"BillingDate": "12/07/26", "MeterReadDate": "12/03/26", "DueDate": "12/25/26",
         "TotalKwh": "683", "Balance": "96.92", "BillType": "NORMAL"},
        {"BillingDate": "11/06/26", "MeterReadDate": "11/04/26", "DueDate": "11/26/26",
         "TotalKwh": "461", "Balance": "76.93", "BillType": "NORMAL"},
        {"BillingDate": "10/07/26", "MeterReadDate": "10/05/26", "DueDate": "10/25/26",
         "TotalKwh": "", "Balance": "0.00", "BillType": "NORMAL"},
    ]}}})
    bills = parse.bills(body)
    assert bills[0].period_start == date(2026, 11, 4)
    assert bills[0].period_end == date(2026, 12, 3)
    assert bills[0].kwh == Decimal("683")
    assert bills[0].amount == Decimal("96.92")
    assert bills[0].due == date(2026, 12, 25)
    assert bills[1].period_start == date(2026, 10, 5)  # a bill without kWh still bounds the next period
    assert len(bills) == 2  # bill without kWh is skipped


@pytest.mark.parametrize(("given", "expected"), [
    ("123456001", "123456-001"),
    ("123456-001", "123456001"),
    ("a@b.com", None),
])
def test_alternate_username(given, expected):
    assert parse.alternate_username(given) == expected


@pytest.mark.parametrize("url", [
    "https://host", "https://host/", "https://host/onlineportal",
    "https://host/onlineportal/Customer-Login", " https://HOST/onlineportal/ ",
])
def test_normalize_origin(url):
    assert parse.normalize_origin(url) == "https://host"


def test_normalize_origin_rejects_http():
    with pytest.raises(ValueError):
        parse.normalize_origin("http://host")


def test_interval_missing_hour_is_incomplete():
    rows = _hour_rows("12/16/2026", HOURS_24[:5] + HOURS_24[6:])  # 23 rows on a 24-hour day
    readings, complete = parse.interval(_wrap(Items=rows), TZ)
    assert len(readings) == 23
    assert complete is False


def test_interval_dst_spring_forward():
    hours = HOURS_24[:2] + HOURS_24[3:]  # 2027-03-14 has no 02:00
    readings, complete = parse.interval(_wrap(Items=_hour_rows("03/14/2027", hours)), TZ)
    assert complete is True
    assert len({r.start for r in readings}) == 23


def test_interval_nonexistent_hour_is_dropped():
    readings, complete = parse.interval(_wrap(Items=_hour_rows("03/14/2027", HOURS_24)), TZ)
    starts = [r.start for r in readings]
    assert len(starts) == len(set(starts)) == 23
    assert complete is False


def test_interval_duplicate_hour_on_normal_day_is_incomplete():
    rows = _hour_rows("12/16/2026", HOURS_24[:2] + ["01:00 AM"] + HOURS_24[2:])
    readings, complete = parse.interval(_wrap(Items=rows), TZ)
    assert len({r.start for r in readings}) == len(readings) == 24
    assert complete is False


def test_bills_session_expired():
    body = json.dumps({"d": {"errorObject": {"errorid": "1", "errortype": "SessionExpired", "errordesc": "/x"}}})
    with pytest.raises(parse.SessionExpired):
        parse.bills(body)


def test_bills_read_trailing_minus_as_credit():
    """Meridian writes credits with the sign at the end, e.g. "3.98-"."""
    body = json.dumps({"d": {"BillHistory": {"HistoryItems": [
        {"MeterReadDate": "12/03/26", "TotalKwh": "683", "Balance": "3.98-", "DueDate": "12/25/26"}]}}})
    assert str(parse.bills(body)[0].amount) == "-3.98"


@pytest.mark.parametrize("text", ["No data", "NO DATA", " no data "])
def test_no_data_text_is_a_missing_value(text):
    from custom_components.meridian_portal.parse import _decimal
    assert _decimal(text) is None


def test_placeholder_day_is_marked_pending():
    """Owen lists a day before it is loaded: 0 kWh, no meter reading, "No data" weather."""
    body = _wrap(Items=[
        {"DAILYTIMESTAMPFORMAT": "12/17/2026", "TOTALENERGY": "44", "ENDREADING": "38127", "AVG_TEMP": "35"},
        {"DAILYTIMESTAMPFORMAT": "12/18/2026", "TOTALENERGY": "0", "AVG_TEMP": "No data", "MAX_TEMP": "No data"},
    ])
    real, placeholder = parse.daily(body)
    assert not real.pending
    assert placeholder.pending and placeholder.day == date(2026, 12, 18)


def test_zero_kwh_day_with_a_meter_reading_is_real():
    body = _wrap(Items=[{"DAILYTIMESTAMPFORMAT": "12/18/2026", "TOTALENERGY": "0", "ENDREADING": "38127"}])
    assert not parse.daily(body)[0].pending
