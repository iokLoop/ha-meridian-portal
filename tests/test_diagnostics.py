"""Diagnostics never expose credentials or the account number."""

import json
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.meridian_portal.const import CONF_ORIGIN, CONF_TIMEZONE, DOMAIN
from custom_components.meridian_portal.diagnostics import async_get_config_entry_diagnostics
from custom_components.meridian_portal.history import History
from custom_components.meridian_portal.models import Bill, DailyReading

ACCOUNT = "012345-001"


async def test_diagnostics_redacts_secrets(hass):
    entry = MockConfigEntry(
        domain=DOMAIN, title="Owen Electric Cooperative", unique_id=f"https://billing.owenelectric.com|{ACCOUNT}",
        data={CONF_ORIGIN: "https://billing.owenelectric.com", CONF_USERNAME: "012345001", CONF_PASSWORD: "hunter2"},
        options={CONF_TIMEZONE: "America/New_York"})
    entry.add_to_hass(hass)
    history = History()
    history.merge_daily([DailyReading(date(2026, 12, 16), Decimal(42), Decimal(38083),
                                      31.0, 37.0, 27.0, 34.0, 0.0, Decimal(30))])
    coordinator = MagicMock()
    coordinator.history = history
    coordinator.bills = [Bill(date(2026, 11, 4), date(2026, 12, 3), Decimal(683), Decimal("96.92"), date(2026, 12, 25))]
    coordinator.bills_fetched = date(2026, 12, 17)
    coordinator.last_update_success = True
    coordinator.tz.key = "America/New_York"
    entry.runtime_data = coordinator

    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(diag, default=str)
    for secret in ("hunter2", "012345001", ACCOUNT, "38083"):
        assert secret not in text
    assert diag["entry"]["data"][CONF_ORIGIN] == "https://billing.owenelectric.com"
    assert diag["entry"]["options"] == {CONF_TIMEZONE: "America/New_York"}
    assert diag["history"]["daily_days"] == 1
    assert diag["history"]["last_daily"] == "2026-12-16"
    assert diag["bills"]["count"] == 1
    assert diag["bills"]["latest_period_end"] == "2026-12-03"


async def test_diagnostics_when_setup_failed(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="Example", unique_id=f"x|{ACCOUNT}",
                            data={CONF_ORIGIN: "https://billing.example.com", CONF_USERNAME: "u", CONF_PASSWORD: "p"})
    entry.add_to_hass(hass)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["loaded"] is False
    assert ACCOUNT not in json.dumps(diag)
