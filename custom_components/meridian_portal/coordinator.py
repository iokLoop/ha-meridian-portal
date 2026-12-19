"""Fetch portal data on a schedule, keep it, and publish statistics."""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
import logging
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp import ClientError

from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, UnitOfEnergy, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    BACKLOG_RETRY, CONF_HOURLY_BACKFILL_DAYS, CONF_ORIGIN, CONF_TIMEZONE, DAILY_BACKFILL_DAYS,
    DEFAULT_HOURLY_BACKFILL_DAYS, DEFAULT_TIMEZONE, DOMAIN, MAX_INTERVAL_DAYS_PER_UPDATE, STALE_AFTER,
    TRANSIENT_RETRY, UPDATE_INTERVAL,
)
from .history import BillingCycle, History, bill_rate, billing_cycle, cost_points
from .models import Bill, DailyReading, account_key
from .parse import PortalDataError
from .portal import MeridianPortal, PortalAuthError

_LOGGER = logging.getLogger(__name__)
RECENT_DAYS = 7
# Meters are read about every 30 days and the bill follows a few days later.
BILL_CHECK_AFTER = timedelta(days=28)


def _now() -> datetime:
    return dt_util.utcnow()


def _today(tz: ZoneInfo) -> date:
    return datetime.now(tz).date()


@dataclass
class MeridianData:
    latest: DailyReading | None
    bill: Bill | None
    rate: Decimal | None = None  # price per kWh for the latest day
    cycle: BillingCycle | None = None
    status: str = "ok"  # ok | incomplete | portal_error
    pending_day: date | None = None  # listed by the portal but not loaded yet: ignored
    last_success: datetime | None = None
    next_update: datetime | None = None
    last_error: str | None = None


class MeridianCoordinator(DataUpdateCoordinator[MeridianData]):
    """One portal account: daily and hourly usage, weather and bills."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=entry.title, config_entry=entry,
                         update_interval=UPDATE_INTERVAL, always_update=False)
        self.tz = ZoneInfo(entry.options.get(CONF_TIMEZONE, DEFAULT_TIMEZONE))
        self.backfill_days = entry.options.get(CONF_HOURLY_BACKFILL_DAYS, DEFAULT_HOURLY_BACKFILL_DAYS)
        self.key = entry.unique_id
        # Statistic, entity and storage ids use the entry id: never derived from the account number.
        self.stat_id = entry.entry_id.lower()
        self.origin = entry.data[CONF_ORIGIN]
        self.session = async_create_clientsession(hass, auto_cleanup=False)
        self.portal = MeridianPortal(self.session, self.origin, entry.data[CONF_USERNAME],
                                     entry.data[CONF_PASSWORD], self.tz)
        self.store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{self.stat_id}", private=True)
        self.history = History()
        self.bills: list[Bill] = []
        self.bills_fetched: date | None = None
        self.failures = 0
        self.last_success: datetime | None = None
        self.pending_day: date | None = None

    def _bill_due(self, today: date) -> bool:
        """Bills come monthly: ask once when none is known, then daily from BILL_CHECK_AFTER the last read."""
        if self.bills_fetched == today:
            return False
        if not self.bills:
            return True
        return today >= self.bills[0].period_end + BILL_CHECK_AFTER

    def _store_data(self) -> dict[str, Any]:
        return {
            "history": self.history.to_dict(),
            "bills": [
                {"period_start": b.period_start.isoformat() if b.period_start else None,
                 "period_end": b.period_end.isoformat(), "kwh": str(b.kwh), "amount": str(b.amount),
                 "due": b.due.isoformat() if b.due else None}
                for b in self.bills
            ],
            "last_success": self.last_success.isoformat() if self.last_success else None,
        }

    async def _async_setup(self) -> None:
        saved = await self.store.async_load() or {}
        self.history = History.from_dict(saved.get("history", {}))
        self.bills = [
            Bill(date.fromisoformat(b["period_start"]) if b["period_start"] else None,
                 date.fromisoformat(b["period_end"]), Decimal(b["kwh"]), Decimal(b["amount"]),
                 date.fromisoformat(b["due"]) if b["due"] else None)
            for b in saved.get("bills", [])
        ]
        if saved.get("last_success"):
            self.last_success = datetime.fromisoformat(saved["last_success"])
        if self.history.daily:
            # Serve the stored values until the portal answers, so a failed first refresh is not a blank.
            self.data = self._build_data()
        # Re-import once per start: imports are idempotent and a lost one would otherwise wait for new data.
        self._publish_pending = True

    async def _async_update_data(self) -> MeridianData:
        today = _today(self.tz)
        yesterday = today - timedelta(days=1)
        try:
            ids = await self.portal.account()
            if account_key(self.origin, ids.mbrsep) != self.key:
                raise PortalAuthError("The portal signed in to a different account")
            first = today - timedelta(days=DAILY_BACKFILL_DAYS if not self.history.daily else RECENT_DAYS)
            readings = await self.portal.daily(first, yesterday)
            changed = self.history.merge_daily(readings)
            latest_real = self.history.latest_daily()
            pending = [r.day for r in readings if r.pending
                       and (latest_real is None or r.day > latest_real.day)]
            self.pending_day = max(pending) if pending else None
            if self.pending_day:
                _LOGGER.info("The portal has not loaded %s yet; showing the last loaded day", self.pending_day)
            missing = self.history.missing_hourly_days(today, self.backfill_days)
            batch = list(reversed(missing))[:MAX_INTERVAL_DAYS_PER_UPDATE]  # newest first
            progress = False
            for day in batch:
                self.history.record_attempt(day)
                for got_day, readings, complete in await self.portal.interval(day, day):
                    changed |= self.history.merge_hourly(got_day, readings, complete)
                    progress |= complete
                if day not in self.history.complete:
                    _LOGGER.debug("No complete hourly data yet for %s", day)
                changed = True  # attempts are stored
            if self._bill_due(today):
                self.bills_fetched = today
                try:
                    bills = await self.portal.bills()
                except PortalDataError as err:
                    _LOGGER.debug("Bill history unavailable: %s", err)
                else:
                    if bills != self.bills:
                        self.bills, changed = bills, True
        except PortalAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (PortalDataError, ClientError, TimeoutError) as err:
            return self._transient_failure(err)

        self.failures, self.last_success = 0, _now()
        # Hurry through a backlog only while it is making progress.
        self.update_interval = BACKLOG_RETRY if progress and len(missing) > len(batch) else UPDATE_INTERVAL
        self.store.async_delay_save(self._store_data, 10)  # also keeps last_success current
        if changed or self._publish_pending:
            self._publish_pending = False
            self._publish()
        return self._build_data(next_update=_now() + self.update_interval)

    def _build_data(self, next_update: datetime | None = None) -> MeridianData:
        latest = self.history.latest_daily()
        rate = bill_rate(self.bills, latest.day) if latest else None
        return MeridianData(latest, self.bills[0] if self.bills else None, rate,
                            billing_cycle(self.history, self.bills),
                            status="incomplete" if self.pending_day else "ok",
                            pending_day=self.pending_day, last_success=self.last_success,
                            next_update=next_update)

    def _transient_failure(self, err: Exception) -> MeridianData:
        """Keep the last good data through a short portal outage; retry sooner, backing off."""
        self.failures += 1
        self.update_interval = TRANSIENT_RETRY[min(self.failures, len(TRANSIENT_RETRY)) - 1]
        # Whatever was merged before the error is saved now and published on the next success.
        self._publish_pending = True
        self.store.async_delay_save(self._store_data, 10)
        if self.data is None or self.last_success is None or _now() - self.last_success > STALE_AFTER:
            raise UpdateFailed(str(err)) from err
        _LOGGER.warning("Portal error, keeping the last data and retrying in %s: %s", self.update_interval, err)
        return replace(self.data, status="portal_error", last_error=str(err)[:200],
                       next_update=_now() + self.update_interval)

    def _publish(self) -> None:
        name = self.config_entry.title
        if energy := self.history.energy_points(self.tz):
            async_add_external_statistics(self.hass, {
                "source": DOMAIN, "statistic_id": f"{DOMAIN}:{self.stat_id}_energy", "name": f"{name} energy",
                "unit_of_measurement": UnitOfEnergy.KILO_WATT_HOUR, "unit_class": "energy",
                "has_sum": True, "mean_type": StatisticMeanType.NONE,
            }, energy)
        if cost := cost_points(self.history, self.tz, self.bills):
            async_add_external_statistics(self.hass, {
                "source": DOMAIN, "statistic_id": f"{DOMAIN}:{self.stat_id}_cost", "name": f"{name} cost",
                "unit_of_measurement": "USD", "unit_class": None,
                "has_sum": True, "mean_type": StatisticMeanType.NONE,
            }, cost)
        if temperature := self.history.temperature_points():
            async_add_external_statistics(self.hass, {
                "source": DOMAIN, "statistic_id": f"{DOMAIN}:{self.stat_id}_temperature",
                "name": f"{name} temperature", "unit_of_measurement": UnitOfTemperature.FAHRENHEIT,
                "unit_class": "temperature", "has_sum": False, "mean_type": StatisticMeanType.ARITHMETIC,
            }, temperature)
