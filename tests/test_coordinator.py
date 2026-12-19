"""Coordinator, setup and sensors (portal is faked, data synthetic)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.meridian_portal.const import (
    BACKLOG_RETRY, CONF_HOURLY_BACKFILL_DAYS, CONF_ORIGIN, DOMAIN, MAX_INTERVAL_DAYS_PER_UPDATE, UPDATE_INTERVAL,
)
from custom_components.meridian_portal.coordinator import MeridianCoordinator
from custom_components.meridian_portal.models import AccountIds, Bill, DailyReading, HourlyReading, account_key
from custom_components.meridian_portal.parse import PortalDataError
from custom_components.meridian_portal.portal import PortalAuthError

ORIGIN = "https://portal.example"
IDS = AccountIds("00012345", "012345-001")
KEY = account_key(ORIGIN, IDS.mbrsep)
TZ = ZoneInfo("America/New_York")
TODAY = date(2026, 12, 17)


def daily(day, kwh="30"):
    return DailyReading(day, Decimal(kwh), Decimal("37689"), 41.0, 50.0, 30.0, 24.0, 0.0, Decimal("28"))


def kwh(day):
    return "42" if day == TODAY - timedelta(days=1) else "30"


def hours(day):
    """Hours that add up to the day's total, as the portal sends once a day is loaded."""
    start = datetime(day.year, day.month, day.day, tzinfo=TZ).astimezone(UTC)
    return [HourlyReading(start + timedelta(hours=h), Decimal(kwh(day)) / 24, 40.0) for h in range(24)]


def days(first, last):
    return [daily(first + timedelta(days=i), kwh(first + timedelta(days=i))) for i in range((last - first).days + 1)]


BILL = Bill(date(2026, 11, 4), date(2026, 12, 3), Decimal("683"), Decimal("96.92"), date(2026, 12, 25))


@pytest.fixture
def entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=KEY, title="Example Co-op",
        data={CONF_ORIGIN: ORIGIN, CONF_USERNAME: "123456001", CONF_PASSWORD: "secret"},
        options={CONF_HOURLY_BACKFILL_DAYS: 30},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def portal():
    with patch("custom_components.meridian_portal.coordinator.MeridianPortal") as cls, \
         patch("custom_components.meridian_portal.coordinator._today", return_value=TODAY):
        p = cls.return_value
        p.account = AsyncMock(return_value=IDS)
        p.daily = AsyncMock(side_effect=days)
        p.interval = AsyncMock(side_effect=lambda s, e: [(s, hours(s), True)])
        p.bills = AsyncMock(return_value=[BILL])
        yield p


@pytest.fixture
def stats():
    with patch("custom_components.meridian_portal.coordinator.async_add_external_statistics") as add:
        yield add


async def _coordinator(hass, entry):
    coordinator = MeridianCoordinator(hass, entry)
    await coordinator._async_setup()
    return coordinator


async def test_first_refresh_backfills_daily_90(hass, entry, portal, stats):
    coordinator = await _coordinator(hass, entry)
    data = await coordinator._async_update_data()
    portal.daily.assert_awaited_once_with(TODAY - timedelta(days=90), TODAY - timedelta(days=1))
    ids = [call.args[1]["statistic_id"] for call in stats.call_args_list]
    sid = entry.entry_id.lower()
    assert f"{DOMAIN}:{sid}_energy" in ids
    assert f"{DOMAIN}:{sid}_temperature" in ids
    assert not any(KEY in i for i in ids)
    assert data.latest.day == TODAY - timedelta(days=1)
    assert data.bill == BILL


async def test_later_refresh_reads_last_week(hass, entry, portal, stats):
    coordinator = await _coordinator(hass, entry)
    await coordinator._async_update_data()
    portal.daily.reset_mock()
    await coordinator._async_update_data()
    portal.daily.assert_awaited_once_with(TODAY - timedelta(days=7), TODAY - timedelta(days=1))


async def test_hourly_backlog_chunks(hass, entry, portal, stats):
    coordinator = await _coordinator(hass, entry)
    await coordinator._async_update_data()
    days = [call.args[0] for call in portal.interval.await_args_list]
    assert len(days) == MAX_INTERVAL_DAYS_PER_UPDATE
    assert days[0] == TODAY - timedelta(days=1)  # newest first
    assert coordinator.update_interval == BACKLOG_RETRY
    for _ in range(2):
        await coordinator._async_update_data()
    assert portal.interval.await_count == 30
    assert coordinator.update_interval == UPDATE_INTERVAL


async def test_bills_fetched_once_per_day(hass, entry, portal, stats):
    coordinator = await _coordinator(hass, entry)
    await coordinator._async_update_data()
    await coordinator._async_update_data()
    portal.bills.assert_awaited_once()


async def test_auth_error_raises_reauth(hass, entry, portal, stats):
    portal.account.side_effect = PortalAuthError("no")
    coordinator = await _coordinator(hass, entry)
    with pytest.raises(ConfigEntryAuthFailed):
        await coordinator._async_update_data()


async def test_other_account_raises_reauth(hass, entry, portal, stats):
    portal.account.return_value = AccountIds("00099999", "099999-001")
    coordinator = await _coordinator(hass, entry)
    with pytest.raises(ConfigEntryAuthFailed):
        await coordinator._async_update_data()


async def test_data_error_is_update_failed(hass, entry, portal, stats):
    portal.daily.side_effect = PortalDataError("bad")
    coordinator = await _coordinator(hass, entry)
    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()


async def test_history_persisted_and_reloaded(hass, entry, portal, stats):
    coordinator = await _coordinator(hass, entry)
    await coordinator._async_update_data()
    await coordinator.store.async_save(coordinator._store_data())  # flush delayed save
    again = await _coordinator(hass, entry)
    assert again.history.daily == coordinator.history.daily
    assert again.history.complete == coordinator.history.complete
    assert again.bills == coordinator.bills


async def test_statistics_accepted_by_recorder(hass, entry, portal):
    coordinator = await _coordinator(hass, entry)
    await coordinator._async_update_data()
    await async_wait_recording_done(hass)


async def test_setup_creates_sensors(hass, entry, portal, stats):
    hass.config.units = US_CUSTOMARY_SYSTEM  # sensors report °F; avoid conversion in assertions
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    states = {s.entity_id: s for s in hass.states.async_all("sensor")}
    by_key = {s.attributes.get("friendly_name"): s for s in states.values()}
    energy = by_key["Example Co-op Last day energy"]
    assert energy.state == "42"
    assert energy.attributes["date"] == "2026-12-16"
    assert by_key["Example Co-op Meter reading"].state == "37689"
    assert by_key["Example Co-op Average temperature"].state == "41.0"
    assert by_key["Example Co-op Heating degree days"].state == "24.0"
    bill = by_key["Example Co-op Last bill amount"]
    assert bill.state == "96.92"
    cost = by_key["Example Co-op Last day cost"]
    assert float(cost.state) == pytest.approx(42 * 96.92 / 683, abs=0.01)  # after the last bill: latest rate
    assert cost.attributes["date"] == "2026-12-16"
    assert cost.attributes["rate"] == pytest.approx(96.92 / 683, abs=1e-4)
    # cycle since the 12/03 read: 12/04..12/16, 30 kWh a day except 42 yesterday
    assert by_key["Example Co-op Billing cycle days"].state == "13"
    assert by_key["Example Co-op Billing cycle energy"].state == "402"
    assert float(by_key["Example Co-op Billing cycle cost"].state) == pytest.approx(402 * 96.92 / 683, abs=0.01)
    projected = by_key["Example Co-op Projected bill"]
    assert float(projected.state) == pytest.approx(402 * 96.92 / 683 / 13 * 29, abs=0.01)
    assert projected.attributes["cycle_start"] == "2026-12-04"
    assert bill.attributes["period_start"] == "2026-11-04"
    assert bill.attributes["due"] == "2026-12-25"
    assert by_key["Example Co-op Last bill energy"].state == "683"
    assert cost.state == f"{42 * 96.92 / 683:.2f}"  # money in whole cents
    status = by_key["Example Co-op Data status"]
    assert status.state == "ok"
    assert status.attributes["pending_day"] is None
    assert "next_update" in status.attributes and "last_success" in status.attributes
    assert by_key["Example Co-op Next update"].attributes["device_class"] == "timestamp"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_no_progress_no_fast_retry(hass, entry, portal, stats):
    portal.interval.side_effect = lambda s, e: [(s, [], False)]
    coordinator = await _coordinator(hass, entry)
    await coordinator._async_update_data()
    assert coordinator.update_interval == UPDATE_INTERVAL


async def test_bills_failure_does_not_block_usage(hass, entry, portal, stats):
    portal.bills.side_effect = PortalDataError("no bills here")
    coordinator = await _coordinator(hass, entry)
    data = await coordinator._async_update_data()
    assert data.latest.day == TODAY - timedelta(days=1)
    assert data.bill is None
    await coordinator._async_update_data()
    portal.bills.assert_awaited_once()  # not retried the same day


def test_account_key_is_not_a_plain_hash():
    import hashlib
    plain = hashlib.sha256(f"{ORIGIN}|{IDS.mbrsep}".encode()).hexdigest()[:10]
    assert account_key(ORIGIN, IDS.mbrsep) != plain
    assert account_key(ORIGIN, IDS.mbrsep) == account_key(ORIGIN, IDS.mbrsep)


async def test_remove_entry_clears_statistics(hass, entry, portal, stats):
    from custom_components.meridian_portal import async_remove_entry
    with patch("custom_components.meridian_portal.get_instance") as rec:
        await async_remove_entry(hass, entry)
    cleared = rec.return_value.async_clear_statistics.call_args.args[0]
    sid = entry.entry_id.lower()
    assert set(cleared) == {f"{DOMAIN}:{sid}_energy", f"{DOMAIN}:{sid}_temperature", f"{DOMAIN}:{sid}_cost"}


async def test_bills_only_checked_when_next_bill_is_due(hass, entry, portal, stats):
    coordinator = await _coordinator(hass, entry)
    await coordinator._async_update_data()  # no bills known yet: fetched
    assert portal.bills.await_count == 1
    with patch("custom_components.meridian_portal.coordinator._today", return_value=date(2026, 12, 20)):
        await coordinator._async_update_data()  # last read 12/03: next bill not due yet
    assert portal.bills.await_count == 1
    with patch("custom_components.meridian_portal.coordinator._today", return_value=date(2026, 12, 31)):
        await coordinator._async_update_data()  # 28 days after the last read: check
    assert portal.bills.await_count == 2


async def test_statistics_reach_the_real_recorder(hass, entry, portal):
    """No mock: the recorder must accept the metadata and points we import."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import list_statistic_ids

    coordinator = await _coordinator(hass, entry)
    await coordinator.async_refresh()
    await async_wait_recording_done(hass)
    ids = {s["statistic_id"] for s in await get_instance(hass).async_add_executor_job(list_statistic_ids, hass)}
    assert f"{DOMAIN}:{coordinator.stat_id}_energy" in ids
    assert f"{DOMAIN}:{coordinator.stat_id}_temperature" in ids
    assert f"{DOMAIN}:{coordinator.stat_id}_cost" in ids


async def test_stored_history_is_published_again_after_restart(hass, entry, portal, stats):
    """A lost import (or a restart) must not leave the statistics missing until new data arrives."""
    first = await _coordinator(hass, entry)
    for _ in range(4):  # finish the hourly backlog, as in a real install
        await first.async_refresh()
    assert not first.history.missing_hourly_days(TODAY, 30)
    await first.store.async_save(first._store_data())
    portal.bills.reset_mock()
    stats.reset_mock()

    second = await _coordinator(hass, entry)
    second.bills_fetched = TODAY  # nothing new from the portal
    portal.daily.side_effect = lambda first, last: []
    portal.interval.side_effect = lambda s, e: []
    await second.async_refresh()
    assert {call.args[1]["statistic_id"].rsplit("_", 1)[1] for call in stats.call_args_list} == {
        "energy", "temperature", "cost"}


async def test_cost_statistic_in_usd(hass, entry, portal, stats):
    hass.config.currency = "EUR"  # bills are in USD whatever Home Assistant's currency is
    coordinator = await _coordinator(hass, entry)
    await coordinator.async_refresh()
    meta, points = next(c.args[1:] for c in stats.call_args_list if c.args[1]["statistic_id"].endswith("_cost"))
    assert meta["unit_of_measurement"] == "USD"
    assert meta["unit_class"] is None and meta["has_sum"] is True
    assert meta["name"] == "Example Co-op cost"
    assert points[-1]["sum"] > 0


from datetime import timedelta as _td

from aiohttp import ClientError as _ClientError

from custom_components.meridian_portal import coordinator as coord_mod
from custom_components.meridian_portal.const import STALE_AFTER, TRANSIENT_RETRY


async def _ok_then(hass, entry):
    coordinator = await _coordinator(hass, entry)
    coordinator.data = await coordinator._async_update_data()
    return coordinator


async def test_transient_error_keeps_last_data_and_retries_soon(hass, entry, portal, stats):
    coordinator = await _ok_then(hass, entry)
    good = coordinator.data
    portal.daily.side_effect = _ClientError("500, message='Internal Server Error'")
    intervals = []
    for _ in range(4):
        assert (await coordinator._async_update_data()).latest == good.latest
        intervals.append(coordinator.update_interval)
    assert TRANSIENT_RETRY == (_td(minutes=15), _td(minutes=30), _td(minutes=60))
    assert intervals == [_td(minutes=15), _td(minutes=30), _td(minutes=60), _td(minutes=60)]


async def test_success_after_transient_error_restores_normal_interval(hass, entry, portal, stats):
    coordinator = await _ok_then(hass, entry)
    portal.daily.side_effect = _ClientError("500")
    await coordinator._async_update_data()
    portal.daily.side_effect = days
    await coordinator._async_update_data()
    assert coordinator.failures == 0
    assert coordinator.update_interval not in TRANSIENT_RETRY
    portal.daily.side_effect = _ClientError("500")
    await coordinator._async_update_data()
    assert coordinator.update_interval == _td(minutes=15)


async def test_failure_longer_than_stale_after_goes_unavailable(hass, entry, portal, stats):
    coordinator = await _ok_then(hass, entry)
    portal.daily.side_effect = TimeoutError()
    assert STALE_AFTER == _td(hours=24)
    later = coord_mod._now() + STALE_AFTER + _td(minutes=1)
    with patch.object(coord_mod, "_now", return_value=later), pytest.raises(UpdateFailed):
        await coordinator._async_update_data()
    assert coordinator.update_interval == _td(minutes=15)


async def test_work_done_before_a_failure_is_published_on_next_success(hass, entry, portal, stats):
    coordinator = await _ok_then(hass, entry)
    coordinator._publish_pending = False
    stats.reset_mock()
    portal.interval.side_effect = _ClientError("500")
    coordinator.history.complete.discard(max(coordinator.history.complete))
    await coordinator._async_update_data()
    stats.assert_not_called()
    portal.interval.side_effect = lambda s, e: [(s, hours(s), True)]
    portal.daily.side_effect = days
    await coordinator._async_update_data()
    assert stats.called


async def test_after_restart_a_portal_error_keeps_the_stored_data(hass, entry, portal, stats):
    first = await _ok_then(hass, entry)
    await first.store.async_save(first._store_data())
    portal.daily.side_effect = _ClientError("500")
    restarted = await _coordinator(hass, entry)
    data = await restarted._async_update_data()
    assert data.latest == first.data.latest
    assert restarted.update_interval == _td(minutes=15)


async def test_after_restart_stored_data_older_than_stale_after_goes_unavailable(hass, entry, portal, stats):
    first = await _ok_then(hass, entry)
    await first.store.async_save(first._store_data())
    portal.daily.side_effect = _ClientError("500")
    restarted = await _coordinator(hass, entry)
    later = coord_mod._now() + STALE_AFTER + _td(minutes=1)
    with patch.object(coord_mod, "_now", return_value=later), pytest.raises(UpdateFailed):
        await restarted._async_update_data()


def _with_pending_yesterday(first, last):
    rows = days(first, last - timedelta(days=1))
    return rows + [DailyReading(last, Decimal("0"), None, None, None, None, None, None, None, pending=True)]


async def test_pending_day_is_ignored_and_reported(hass, entry, portal, stats):
    portal.daily.side_effect = _with_pending_yesterday
    coordinator = await _coordinator(hass, entry)
    now = coord_mod._now()
    with patch.object(coord_mod, "_now", return_value=now):
        data = await coordinator._async_update_data()
    yesterday = TODAY - timedelta(days=1)
    assert data.latest.day == yesterday - timedelta(days=1)
    assert data.status == "incomplete"
    assert data.pending_day == yesterday
    assert data.next_update == now + coordinator.update_interval
    assert data.last_success == now


async def test_status_ok_when_nothing_pending(hass, entry, portal, stats):
    coordinator = await _coordinator(hass, entry)
    data = await coordinator._async_update_data()
    assert data.status == "ok" and data.pending_day is None and data.last_error is None


async def test_portal_error_is_reported_with_next_retry(hass, entry, portal, stats):
    coordinator = await _ok_then(hass, entry)
    portal.daily.side_effect = _ClientError("500, message='Internal Server Error'")
    now = coord_mod._now()
    with patch.object(coord_mod, "_now", return_value=now):
        data = await coordinator._async_update_data()
    assert data.status == "portal_error"
    assert "500" in data.last_error
    assert data.next_update == now + _td(minutes=15)
    assert data.latest == coordinator.data.latest
