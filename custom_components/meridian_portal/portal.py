"""Client for a Meridian Cooperative member portal.

The sign-in flow and same-origin redirect handling are derived from
"Meridian Utility Usage" (https://github.com/ajmeese7/ha-meridian-utility-usage),
Apache-2.0; modified (account ids from hidden fields, request spacing, session
recovery, hourly data and bills).
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
import time
from typing import Any
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from aiohttp import ClientSession, FormData
from yarl import URL

from . import parse
from .const import INTERVAL_MAX_DAYS_PER_REQUEST, INTERVAL_TYPE, REQUEST_SPACING
from .models import AccountIds, Bill, DailyReading, HourlyReading

LOGIN_PATH = parse.LOGIN_PATH
USAGE_PATH = "/onlineportal/My-Account/Usage-History"
API = "/onlineportal/DesktopModules/MeterUsage/API/MeterData.aspx/"
# The bill API answers with an empty BillHistory until this page has been opened in the session.
HISTORY_PATH = "/onlineportal/My-Account/Account-History"
BILLS_PATH = "/onlineportal/DesktopModules/PortalApi/Api/AccountHistoryController.aspx/GetAccountHistory"
_REDIRECTS = {301, 302, 303, 307, 308}
_MAX_REDIRECTS = 6


class PortalAuthError(Exception):
    """Sign-in failed, was declined, or needs interactive verification (MFA/captcha)."""


class PortalServerError(parse.PortalDataError):
    """The portal answered with a server error (5xx)."""


class PortalAccountMismatch(PortalAuthError):
    """The portal signed in to a different account than the one configured."""


def _fmt(day: date) -> str:
    return day.strftime("%m/%d/%Y")


def _same_path(url: URL, path: str) -> bool:
    return url.path.rstrip("/").lower() == path.lower()


class MeridianPortal:
    """One signed-in session to one portal; requests are spaced out."""

    def __init__(
        self,
        session: ClientSession,
        origin: str,
        username: str,
        password: str,
        tz: ZoneInfo,
        spacing: float = REQUEST_SPACING,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ) -> None:
        self._session = session
        self.origin = origin
        self._username = username
        self._password = password
        self._tz = tz
        self._spacing = spacing
        self._sleep = sleep
        self._last: float | None = None
        self._ids: AccountIds | None = None

    async def _request(self, method: str, target: str, **kwargs: Any) -> tuple[URL, str]:
        """Send one request, following redirects only within the portal origin."""
        base = URL(self.origin).origin()
        url = urljoin(self.origin, target)
        for _ in range(_MAX_REDIRECTS):
            if URL(url).origin() != base:
                raise PortalAuthError("The portal redirected to a different site")
            if self._last is not None:
                wait = self._spacing - (time.monotonic() - self._last)
                if wait > 0:
                    await self._sleep(wait)
            self._last = time.monotonic()
            async with self._session.request(method, url, allow_redirects=False, **kwargs) as response:
                if response.status in (401, 403):
                    raise PortalAuthError("The portal declined the session")
                if response.status in _REDIRECTS:
                    location = response.headers.get("Location")
                    if not location:
                        raise PortalAuthError("The portal returned an incomplete redirect")
                    if method != "GET" and response.status in (307, 308):
                        raise PortalAuthError("The portal asked to resend a form")
                    url = urljoin(url, location)
                    method, kwargs = "GET", {}
                    continue
                if response.status >= 500:
                    raise PortalServerError(f"The portal returned HTTP {response.status}")
                response.raise_for_status()
                return URL(str(response.url)), await response.text()
        raise PortalAuthError("The portal redirected too many times")

    async def _login(self, login_page: str | None = None) -> tuple[URL, str]:
        """Submit the sign-in form; return where the portal landed."""
        if login_page is None:
            _, login_page = await self._request("GET", LOGIN_PATH)
        try:
            action, fields = parse.login_form(login_page, self._username, self._password)
        except parse.PortalDataError as err:
            raise PortalAuthError(str(err)) from err
        data = FormData(default_to_multipart=True)
        for name, value in fields:
            data.add_field(name, value)
        url, page = await self._request("POST", action, data=data)
        if _same_path(url, LOGIN_PATH):
            raise PortalAuthError("Sign-in failed or the portal requires verification")
        return url, page

    async def account(self) -> AccountIds:
        """Sign in if needed and return the account the portal selected."""
        if self._ids is not None:
            return self._ids
        url, page = await self._request("GET", USAGE_PATH)
        if _same_path(url, LOGIN_PATH):
            url, page = await self._login(page)
            if not _same_path(url, USAGE_PATH):
                url, page = await self._request("GET", USAGE_PATH)
        if not _same_path(url, USAGE_PATH):
            raise PortalAuthError("The portal did not open the usage page")
        self._ids = parse.account_ids(page)
        return self._ids

    async def _call[T](
        self, path: str, payload: Callable[[AccountIds], dict], read: Callable[[str], T], open_first: str | None = None
    ) -> T:
        """POST to the portal, signing in again once if the session expired. `open_first` is a page to open before each POST."""
        for attempt in range(2):
            ids = await self.account()
            if open_first:
                await self._request("GET", open_first)
            try:
                url, body = await self._request(
                    "POST", path, json=payload(ids),
                    headers={"Origin": self.origin, "X-Requested-With": "XMLHttpRequest"},
                )
            except PortalServerError:
                # A stale portal session can keep answering 500 while a fresh sign-in works.
                if attempt:
                    raise
                self._session.cookie_jar.clear()
                self._ids = None
                continue
            try:
                if _same_path(url, LOGIN_PATH):
                    raise parse.SessionExpired
                return read(body)
            except parse.SessionExpired:
                if attempt:
                    break
                self._ids = None
                if _same_path(url, LOGIN_PATH):
                    url, page = await self._login(body)
                    if _same_path(url, USAGE_PATH):
                        self._ids = parse.account_ids(page)
                # Otherwise account() reopens the usage page and signs in only if sent to the login page.
        # Signed in fine, but the API still says expired: a portal problem, not bad credentials.
        raise parse.PortalDataError("The portal session keeps expiring")

    async def daily(self, start: date, end: date) -> list[DailyReading]:
        return await self._call(
            API + "GetDailyUsageData",
            lambda ids: {
                "keymbr": ids.keymbr, "MemberSep": ids.mbrsep, "StartDate": _fmt(start), "EndDate": _fmt(end),
                "IsEnergy": "false", "IsPPM": "false", "IsCostEnable": "3",
            },
            parse.daily,
        )

    async def interval(self, start: date, end: date) -> list[tuple[date, list[HourlyReading], bool]]:
        """Hourly readings per day, one request per INTERVAL_MAX_DAYS_PER_REQUEST days."""
        result = []
        day = start
        while day <= end:
            chunk_end = min(end, day + timedelta(days=INTERVAL_MAX_DAYS_PER_REQUEST - 1))
            readings, complete = await self._call(
                API + "GetIntervalData",
                lambda ids, s=day, e=chunk_end: {
                    "keymbr": ids.keymbr, "MemberSep": ids.mbrsep,
                    "StartDate": _fmt(s), "EndDate": _fmt(e), "IntervalType": INTERVAL_TYPE,
                },
                lambda body: parse.interval(body, self._tz),
            )
            result.append((day, readings, complete))
            day = chunk_end + timedelta(days=1)
        return result

    async def bills(self) -> list[Bill]:
        return await self._call(
            BILLS_PATH,
            lambda ids: {
                "key": ids.keymbr.zfill(8), "mbrSep": ids.mbrsep, "date": "",
                "from": "pageLoad", "param422": "2", "isPPM": "0",
            },
            parse.bills,
            open_first=HISTORY_PATH,
        )
