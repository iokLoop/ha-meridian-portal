"""Portal client against a scripted fake HTTP session (synthetic data)."""

from datetime import date
import json
from zoneinfo import ZoneInfo

import pytest
from yarl import URL

from custom_components.meridian_portal import portal
from custom_components.meridian_portal.models import AccountIds

ORIGIN = "https://portal.example"
TZ = ZoneInfo("America/New_York")
LOGIN = "/onlineportal/Customer-Login"
USAGE = "/onlineportal/My-Account/Usage-History"
LOGIN_HTML = """<form id="Form" action="/onlineportal/Customer-Login">
<input type="hidden" name="__VIEWSTATE" value="v">
<input id="txtUsername" name="p$txtUsername"><input id="txtPassword" name="p$txtPassword">
<input id="dnn_x_btnLogin" type="submit" name="p$btnLogin" value="Sign In"></form>"""
USAGE_HTML = """<input id="dnn_1_MeterUsage_hdnkeymbr" value="00012345">
<input id="dnn_1_MeterUsage_hdnmbrsep" value="012345-001">"""
OK = {"errorid": "", "errortype": "", "errordesc": ""}
EXPIRED = json.dumps({"d": {"errorObject": {"errorid": "1", "errortype": "SessionExpired", "errordesc": "/x"}}})


def daily_body():
    return json.dumps({"d": {"errorObject": OK, "Items": [
        {"DAILYTIMESTAMPFORMAT": "12/16/2026", "TOTALENERGY": "42", "USEDFROMGRID": "42"}]}})


def interval_body(day="12/16/2026"):
    return json.dumps({"d": {"errorObject": OK, "Items": [
        {"UsageHourDate": f"{day} {h % 12 or 12:02d}:00 {'AM' if h < 12 else 'PM'}", "KWH": "1"} for h in range(24)]}})


class Response:
    def __init__(self, url, status=200, body="", location=None):
        self.url, self.status, self._body = URL(url), status, body
        self.headers = {"Location": location} if location else {}

    async def text(self):
        return self._body

    def raise_for_status(self):
        if self.status >= 400:
            raise RuntimeError(self.status)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class CookieJar:
    def __init__(self):
        self.cleared = 0

    def clear(self):
        self.cleared += 1


class FakeSession:
    """Answers requests in order; each entry is (method, path, status, body, location)."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.cookie_jar = CookieJar()

    def request(self, method, url, allow_redirects=True, **kwargs):
        assert allow_redirects is False
        self.calls.append((method, URL(url).path, kwargs.get("json")))
        exp_method, exp_path, status, body, location = self.script.pop(0)
        assert (method, URL(url).path) == (exp_method, exp_path), self.calls
        return Response(url, status, body, location)


def login_script():
    return [
        ("GET", USAGE, 302, "", LOGIN),
        ("GET", LOGIN, 200, LOGIN_HTML, None),
        ("POST", LOGIN, 302, "", USAGE),
        ("GET", USAGE, 200, USAGE_HTML, None),
    ]


async def no_sleep(_):
    return None


def client(session, sleep=no_sleep):
    return portal.MeridianPortal(session, ORIGIN, "123456001", "secret", TZ, sleep=sleep)


async def test_login_then_reads_ids():
    session = FakeSession(login_script())
    assert await client(session).account() == AccountIds("00012345", "012345-001")
    assert [(m, p) for m, p, _ in session.calls] == [
        ("GET", USAGE), ("GET", LOGIN), ("POST", LOGIN), ("GET", USAGE)]


async def test_still_on_login_after_post_is_auth_error():
    session = FakeSession(login_script()[:2] + [("POST", LOGIN, 200, LOGIN_HTML, None)])
    with pytest.raises(portal.PortalAuthError):
        await client(session).account()
    assert sum(1 for m, _, _ in session.calls if m == "POST") == 1


async def test_cross_origin_redirect_rejected():
    session = FakeSession([("GET", USAGE, 302, "", "https://evil.example/steal")])
    with pytest.raises(portal.PortalAuthError):
        await client(session).account()


async def test_forbidden_is_auth_error():
    session = FakeSession([("GET", USAGE, 403, "", None)])
    with pytest.raises(portal.PortalAuthError):
        await client(session).account()


async def test_daily_payload_and_result():
    session = FakeSession(login_script() + [("POST", portal.API + "GetDailyUsageData", 200, daily_body(), None)])
    readings = await client(session).daily(date(2026, 9, 18), date(2026, 12, 16))
    assert readings[0].day == date(2026, 12, 16)
    assert session.calls[-1][2] == {
        "keymbr": "00012345", "MemberSep": "012345-001", "StartDate": "09/18/2026", "EndDate": "12/16/2026",
        "IsEnergy": "false", "IsPPM": "false", "IsCostEnable": "3"}


async def test_session_expired_relogs_once():
    session = FakeSession(login_script() + [
        ("POST", portal.API + "GetDailyUsageData", 200, EXPIRED, None),
        ("GET", USAGE, 302, "", LOGIN),
        ("GET", LOGIN, 200, LOGIN_HTML, None),
        ("POST", LOGIN, 302, "", USAGE),
        ("GET", USAGE, 200, USAGE_HTML, None),
        ("POST", portal.API + "GetDailyUsageData", 200, daily_body(), None),
    ])
    assert len(await client(session).daily(date(2026, 12, 16), date(2026, 12, 16))) == 1
    assert session.script == []


async def test_session_expired_twice_is_data_error():
    session = FakeSession(login_script() + [
        ("POST", portal.API + "GetDailyUsageData", 200, EXPIRED, None),
        ("GET", USAGE, 302, "", LOGIN),
        ("GET", LOGIN, 200, LOGIN_HTML, None),
        ("POST", LOGIN, 302, "", USAGE),
        ("GET", USAGE, 200, USAGE_HTML, None),
        ("POST", portal.API + "GetDailyUsageData", 200, EXPIRED, None),
    ])
    with pytest.raises(portal.parse.PortalDataError):
        await client(session).daily(date(2026, 12, 16), date(2026, 12, 16))


async def test_session_expired_with_valid_login_skips_sign_in():
    session = FakeSession(login_script() + [
        ("POST", portal.API + "GetDailyUsageData", 200, EXPIRED, None),
        ("GET", USAGE, 200, USAGE_HTML, None),
        ("POST", portal.API + "GetDailyUsageData", 200, daily_body(), None),
    ])
    assert len(await client(session).daily(date(2026, 12, 16), date(2026, 12, 16))) == 1
    assert sum(1 for m, p, _ in session.calls if p == LOGIN) == 2  # only the first sign-in


async def test_api_redirected_to_login_counts_as_expired():
    session = FakeSession(login_script() + [
        ("POST", portal.API + "GetDailyUsageData", 302, "", LOGIN),
        ("GET", LOGIN, 200, LOGIN_HTML, None),
        ("POST", LOGIN, 302, "", USAGE),
        ("GET", USAGE, 200, USAGE_HTML, None),
        ("POST", portal.API + "GetDailyUsageData", 200, daily_body(), None),
    ])
    assert len(await client(session).daily(date(2026, 12, 16), date(2026, 12, 16))) == 1


async def test_requests_are_spaced():
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    session = FakeSession(login_script())
    await client(session, sleep=sleep).account()
    assert len(waits) == 3  # before each request after the first
    assert all(w >= 1.9 for w in waits)


async def test_interval_splits_ranges():
    session = FakeSession(login_script() + [
        ("POST", portal.API + "GetIntervalData", 200, interval_body(d), None)
        for d in ("12/14/2026", "12/15/2026", "12/16/2026")])
    days = await client(session).interval(date(2026, 12, 14), date(2026, 12, 16))
    assert [d for d, _, _ in days] == [date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16)]
    assert all(complete for _, _, complete in days)
    posts = [body for m, _, body in session.calls if m == "POST" and body and "IntervalType" in body]
    assert len(posts) == 3
    assert all(b["StartDate"] == b["EndDate"] and b["IntervalType"] == "60" for b in posts)


async def test_bills_payload():
    body = json.dumps({"d": {"BillHistory": {"HistoryItems": [
        {"MeterReadDate": "12/03/26", "TotalKwh": "683", "Balance": "96.92", "DueDate": "12/25/26"}]}}})
    session = FakeSession(login_script() + [
        ("GET", portal.HISTORY_PATH, 200, "<html></html>", None),
        ("POST", portal.BILLS_PATH, 200, body, None)])
    bills = await client(session).bills()
    assert str(bills[0].amount) == "96.92"
    assert session.calls[-1][2] == {
        "key": "00012345", "mbrSep": "012345-001", "date": "", "from": "pageLoad", "param422": "2", "isPPM": "0"}


async def test_bills_open_history_page_again_after_relogin():
    """The portal only fills BillHistory after the Account-History page was opened in this session."""
    expired = json.dumps({"d": {"errorObject": {"errortype": "SessionExpired"}}})
    body = json.dumps({"d": {"BillHistory": {"HistoryItems": []}}})
    session = FakeSession(login_script() + [
        ("GET", portal.HISTORY_PATH, 200, "<html></html>", None),
        ("POST", portal.BILLS_PATH, 200, expired, None),
    ] + login_script() + [
        ("GET", portal.HISTORY_PATH, 200, "<html></html>", None),
        ("POST", portal.BILLS_PATH, 200, body, None),
    ])
    assert await client(session).bills() == []
    assert session.script == []


async def test_server_error_starts_a_fresh_session_once():
    """A stale portal session can answer 500 for a day; a fresh sign-in fixes it."""
    session = FakeSession(login_script() + [
        ("POST", portal.API + "GetDailyUsageData", 500, "", None),
        *login_script(),
        ("POST", portal.API + "GetDailyUsageData", 200, daily_body(), None),
    ])
    assert len(await client(session).daily(date(2026, 12, 16), date(2026, 12, 16))) == 1
    assert session.cookie_jar.cleared == 1
    assert session.script == []


async def test_server_error_twice_is_data_error():
    session = FakeSession(login_script() + [
        ("POST", portal.API + "GetDailyUsageData", 500, "", None),
        *login_script(),
        ("POST", portal.API + "GetDailyUsageData", 500, "", None),
    ])
    with pytest.raises(portal.parse.PortalDataError):
        await client(session).daily(date(2026, 12, 16), date(2026, 12, 16))
