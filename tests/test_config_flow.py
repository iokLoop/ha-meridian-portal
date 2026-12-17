"""Config, options and reauth flows (portal is faked)."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.meridian_portal.const import (
    CONF_HOURLY_BACKFILL_DAYS, CONF_ORIGIN, CONF_PORTAL, CONF_TIMEZONE, CONF_URL, DOMAIN,
)
from custom_components.meridian_portal.models import AccountIds, account_key
from custom_components.meridian_portal.portal import PortalAuthError

OWEN = "https://billing.owenelectric.com"
IDS = AccountIds("00012345", "012345-001")


@pytest.fixture
def portal():
    with patch("custom_components.meridian_portal.config_flow.MeridianPortal") as cls, \
         patch("custom_components.meridian_portal.async_setup_entry", return_value=True):
        instance = cls.return_value
        instance.account = AsyncMock(return_value=IDS)
        instance.daily = AsyncMock(return_value=[])
        yield cls, instance


async def _start(hass, **fields):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    data = {CONF_PORTAL: "owen_electric", CONF_USERNAME: "123456001", CONF_PASSWORD: "secret", **fields}
    return await hass.config_entries.flow.async_configure(result["flow_id"], data)


async def test_user_flow_known_portal(hass, portal):
    cls, instance = portal
    result = await _start(hass)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Owen Electric Cooperative"
    assert result["data"] == {CONF_ORIGIN: OWEN, CONF_USERNAME: "123456001", CONF_PASSWORD: "secret"}
    assert result["result"].unique_id == account_key(OWEN, IDS.mbrsep)
    assert result["options"] == {CONF_TIMEZONE: "America/New_York"}
    assert cls.call_args.args[1] == OWEN
    instance.account.assert_awaited_once()
    instance.daily.assert_awaited_once()


async def test_user_flow_custom_url(hass, portal):
    result = await _start(hass, **{CONF_PORTAL: "custom", CONF_URL: "https://Other.Example/onlineportal/"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_ORIGIN] == "https://other.example"
    assert result["title"] == "other.example"


async def test_custom_portal_uses_home_assistant_timezone(hass, portal):
    await hass.config.async_set_time_zone("America/Chicago")
    result = await _start(hass, **{CONF_PORTAL: "custom", CONF_URL: "https://other.example"})
    assert result["options"] == {CONF_TIMEZONE: "America/Chicago"}


async def test_user_flow_rejects_http(hass, portal):
    result = await _start(hass, **{CONF_PORTAL: "custom", CONF_URL: "http://other.example"})
    assert result["errors"] == {"base": "invalid_url"}


async def test_custom_without_url(hass, portal):
    result = await _start(hass, **{CONF_PORTAL: "custom"})
    assert result["errors"] == {"base": "invalid_url"}


async def test_invalid_auth_suggests_other_format(hass, portal):
    _, instance = portal
    instance.account.side_effect = PortalAuthError("no")
    result = await _start(hass)
    assert result["errors"] == {"base": "invalid_auth_alternate"}
    assert result["description_placeholders"]["alternate"] == "123456-001"
    instance.account.assert_awaited_once()


async def test_invalid_auth_email(hass, portal):
    _, instance = portal
    instance.account.side_effect = PortalAuthError("no")
    result = await _start(hass, **{CONF_USERNAME: "me@example.com"})
    assert result["errors"] == {"base": "invalid_auth"}


async def test_cannot_connect(hass, portal):
    _, instance = portal
    instance.account.side_effect = TimeoutError
    result = await _start(hass)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_duplicate_account_aborts(hass, portal):
    MockConfigEntry(domain=DOMAIN, unique_id=account_key(OWEN, IDS.mbrsep), data={}).add_to_hass(hass)
    result = await _start(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


def _entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=account_key(OWEN, IDS.mbrsep),
        data={CONF_ORIGIN: OWEN, CONF_USERNAME: "123456001", CONF_PASSWORD: "old"},
    )
    entry.add_to_hass(hass)
    return entry


async def test_reauth_updates_password(hass, portal):
    entry = _entry(hass)
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: "123456001", CONF_PASSWORD: "new"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new"


async def test_reauth_other_account_aborts(hass, portal):
    _, instance = portal
    entry = _entry(hass)
    instance.account.return_value = AccountIds("00099999", "099999-001")
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: "other", CONF_PASSWORD: "new"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert entry.data[CONF_PASSWORD] == "old"


async def test_options_backfill_range(hass, portal):
    entry = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_TIMEZONE: "America/Chicago", CONF_HOURLY_BACKFILL_DAYS: 90})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_TIMEZONE: "America/Chicago", CONF_HOURLY_BACKFILL_DAYS: 90}
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_TIMEZONE: "America/Chicago", CONF_HOURLY_BACKFILL_DAYS: 91})


async def test_options_rejects_bad_timezone(hass, portal):
    entry = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_TIMEZONE: "Mars/Olympus", CONF_HOURLY_BACKFILL_DAYS: 30})
    assert result["errors"] == {CONF_TIMEZONE: "invalid_timezone"}


async def test_form_text_has_no_urls(hass, portal):
    import json
    import re
    from pathlib import Path
    root = Path(__file__).parents[1] / "custom_components" / "meridian_portal"
    for name in ("strings.json", "translations/en.json"):
        assert not re.search(r"https?://", (root / name).read_text()), name
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["description_placeholders"]["example_url"].startswith("https://")
