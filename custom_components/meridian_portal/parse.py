"""Parse Meridian portal pages and API responses.

``login_form`` is derived from "Meridian Utility Usage"
(https://github.com/ajmeese7/ha-meridian-utility-usage), Apache-2.0; modified.
"""

from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
import json
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from .models import AccountIds, Bill, DailyReading, HourlyReading

LOGIN_PATH = "/onlineportal/Customer-Login"
_MISSING = {"", "nan", "n/a", "--", "none", "null"}


class PortalDataError(ValueError):
    """The portal returned data that is missing or not understood."""


class SessionExpired(Exception):
    """The portal session ended; sign in again."""


def login_form(html: str, username: str, password: str) -> tuple[str, list[tuple[str, str]]]:
    """Return the form action and fields, keeping the form's hidden state."""
    form = BeautifulSoup(html, "html.parser").select_one("form#Form")
    if form is None:
        raise PortalDataError("The portal did not show its sign-in form")
    user = form.select_one("input#txtUsername")
    secret = form.select_one("input#txtPassword")
    submit = form.select_one("input[type=submit][id$=_btnLogin]")
    if any(c is None or not c.get("name") for c in (user, secret, submit)):
        raise PortalDataError("The portal sign-in form has changed")
    fields = [(c["name"], c.get("value", "")) for c in form.select("input[type=hidden][name]:not([disabled])")]
    fields += [(user["name"], username), (secret["name"], password), (submit["name"], submit.get("value", "Sign In"))]
    return form.get("action", LOGIN_PATH), fields


def account_ids(html: str) -> AccountIds:
    """Read the zero-padded member key and member-separator from the usage page."""
    soup = BeautifulSoup(html, "html.parser")
    key = soup.select_one("input[id$=_hdnkeymbr]")
    sep = soup.select_one("input[id$=_hdnmbrsep]")
    if key is None or sep is None or not key.get("value") or not sep.get("value"):
        raise PortalDataError("The usage page did not identify the account")
    return AccountIds(key["value"].strip(), sep["value"].strip())


def _d(body: str) -> dict:
    try:
        d = json.loads(body)["d"]
    except (ValueError, KeyError, TypeError) as err:
        raise PortalDataError("The portal returned an unexpected response") from err
    if not isinstance(d, dict):
        raise PortalDataError("The portal returned an unexpected response")
    kind = ((d.get("errorObject") or {}).get("errortype") or "").strip()
    if kind == "SessionExpired":
        raise SessionExpired
    if kind and kind != "Nodata":
        raise PortalDataError(f"The portal reported an error: {kind}")
    return d


def _items(d: dict) -> list[dict]:
    items = d.get("Items") or []
    if not isinstance(items, list):
        raise PortalDataError("The portal returned an unexpected response")
    return items


def _decimal(value: object) -> Decimal | None:
    text = str(value if value is not None else "").strip().replace(",", "")
    if text.lower() in _MISSING:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation as err:
        raise PortalDataError("The portal returned an invalid number") from err
    if not number.is_finite():
        return None
    return number


def _float(value: object) -> float | None:
    number = _decimal(value)
    return None if number is None else float(number)


def _date(value: str) -> date:
    for fmt in ("%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    raise PortalDataError("The portal returned an invalid date")


def daily(body: str) -> list[DailyReading]:
    """Daily kWh, meter reading and weather; days without kWh are skipped."""
    readings = []
    for row in _items(_d(body)):
        kwh = _decimal(row.get("TOTALENERGY"))
        if kwh is None:
            continue
        grid = _decimal(row.get("USEDFROMGRID"))
        if grid is not None and grid != kwh:
            raise PortalDataError("The meter reports net energy; only grid import is supported")
        readings.append(DailyReading(
            day=_date(str(row["DAILYTIMESTAMPFORMAT"])),
            kwh=kwh,
            meter_reading=_decimal(row.get("ENDREADING")),
            avg_temp=_float(row.get("AVG_TEMP")),
            max_temp=_float(row.get("MAX_TEMP")),
            min_temp=_float(row.get("MIN_TEMP")),
            heating_degree_days=_float(row.get("H_DEGREE_DAY")),
            cooling_degree_days=_float(row.get("C_DEGREE_DAY")),
            average_usage=_decimal(row.get("AVERAGEUSAGE")),
        ))
    return readings


def interval(body: str, tz: ZoneInfo) -> tuple[list[HourlyReading], bool]:
    """Hourly kWh for one day and whether the day is complete."""
    rows = _items(_d(body))
    readings: list[HourlyReading] = []
    seen: set[datetime] = set()
    complete = len(rows) in (23, 24, 25)
    for row in rows:
        local = datetime.strptime(str(row["UsageHourDate"]).strip(), "%m/%d/%Y %I:%M %p")
        # A repeated wall time (DST fall back) is the second, later hour.
        fold = 1 if local in seen else 0
        seen.add(local)
        kwh = _decimal(row.get("KWH"))
        if kwh is None:
            complete = False
            continue
        start = local.replace(tzinfo=tz, fold=fold).astimezone(UTC)
        readings.append(HourlyReading(start=start, kwh=kwh, temp=_float(row.get("Temp"))))
    readings.sort(key=lambda r: r.start)
    return readings, complete and bool(readings)


def bills(body: str) -> list[Bill]:
    """Bills, newest first. A bill's period starts at the previous bill's meter read."""
    try:
        items = json.loads(body)["d"]["BillHistory"]["HistoryItems"] or []
    except (ValueError, KeyError, TypeError) as err:
        raise PortalDataError("The portal returned an unexpected bill history") from err
    rows = sorted(
        ((_date(i["MeterReadDate"]), i) for i in items if i.get("MeterReadDate")),
        key=lambda pair: pair[0],
        reverse=True,
    )
    result = []
    for index, (read_date, item) in enumerate(rows):
        kwh, amount = _decimal(item.get("TotalKwh")), _decimal(item.get("Balance"))
        if kwh is None or amount is None:
            continue
        previous = rows[index + 1][0] if index + 1 < len(rows) else None
        due = item.get("DueDate")
        result.append(Bill(previous, read_date, kwh, amount, _date(due) if due else None))
    return result


def alternate_username(username: str) -> str | None:
    """The other account-number format (with/without the dash), if it is one."""
    text = username.strip()
    if m := re.fullmatch(r"(\d+)-(\d{3})", text):
        return m[1] + m[2]
    if re.fullmatch(r"\d{4,}", text):
        return f"{text[:-3]}-{text[-3:]}"
    return None


def normalize_origin(url: str) -> str:
    """Reduce any portal URL to its https origin."""
    parts = urlsplit(url.strip())
    if parts.scheme.lower() != "https" or not parts.hostname:
        raise ValueError("The portal address must start with https://")
    host = parts.hostname.lower()
    return f"https://{host}" + (f":{parts.port}" if parts.port else "")
