"""Set up a Meridian portal account, its options, and reauthentication."""

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiohttp import ClientError
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .const import (
    CONF_HOURLY_BACKFILL_DAYS, CONF_ORIGIN, CONF_PORTAL, CONF_TIMEZONE, CONF_URL, CUSTOM_PORTAL,
    DEFAULT_HOURLY_BACKFILL_DAYS, DEFAULT_TIMEZONE, DOMAIN, KNOWN_PORTALS, MAX_HOURLY_BACKFILL_DAYS,
)
from .models import account_key
from .parse import PortalDataError, alternate_username, normalize_origin
from .portal import MeridianPortal, PortalAuthError

EXAMPLE_URL = "https://billing.example.com/onlineportal"
PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class MeridianPortalConfigFlow(ConfigFlow, domain=DOMAIN):
    """Sign in once, read a week of usage, then save the account."""

    VERSION = 1

    async def _check(self, origin: str, username: str, password: str) -> tuple[str | None, dict[str, str], str]:
        """Return (account key or None, errors, alternate username)."""
        alternate = alternate_username(username) or ""
        session = async_create_clientsession(self.hass, auto_cleanup=False)
        try:
            client = MeridianPortal(session, origin, username, password, ZoneInfo(DEFAULT_TIMEZONE))
            ids = await client.account()
            yesterday = date.today() - timedelta(days=1)
            await client.daily(yesterday - timedelta(days=6), yesterday)
        except PortalAuthError:
            return None, {"base": "invalid_auth_alternate" if alternate else "invalid_auth"}, alternate
        except (ClientError, TimeoutError):
            return None, {"base": "cannot_connect"}, alternate
        except PortalDataError:
            return None, {"base": "unavailable_data"}, alternate
        finally:
            session.detach()
        return account_key(origin, ids.mbrsep), {}, alternate

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"alternate": "", "example_url": EXAMPLE_URL}
        if user_input is not None:
            portal = user_input[CONF_PORTAL]
            try:
                if portal == CUSTOM_PORTAL:
                    origin = normalize_origin(user_input.get(CONF_URL) or "")
                    title = origin.removeprefix("https://")
                    timezone = self.hass.config.time_zone
                else:
                    title, origin, timezone = KNOWN_PORTALS[portal]
            except ValueError:
                errors["base"] = "invalid_url"
            else:
                key, errors, placeholders["alternate"] = await self._check(
                    origin, user_input[CONF_USERNAME], user_input[CONF_PASSWORD])
                if key:
                    await self.async_set_unique_id(key)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title=title, data={
                        CONF_ORIGIN: origin,
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    }, options={CONF_TIMEZONE: timezone})
        schema = vol.Schema({
            vol.Required(CONF_PORTAL, default="owen_electric"): vol.In(
                {key: name for key, (name, _, _) in KNOWN_PORTALS.items()} | {CUSTOM_PORTAL: "Other Meridian portal"}),
            vol.Optional(CONF_URL): str,
            vol.Required(CONF_USERNAME): str,
            vol.Required(CONF_PASSWORD): PASSWORD,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors,
                                    description_placeholders=placeholders)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        placeholders = {"alternate": ""}
        if user_input is not None:
            key, errors, placeholders["alternate"] = await self._check(
                entry.data[CONF_ORIGIN], user_input[CONF_USERNAME], user_input[CONF_PASSWORD])
            if key:
                if key != entry.unique_id:
                    return self.async_abort(reason="wrong_account")
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
        schema = vol.Schema({
            vol.Required(CONF_USERNAME, default=entry.data.get(CONF_USERNAME, "")): str,
            vol.Required(CONF_PASSWORD): PASSWORD,
        })
        return self.async_show_form(step_id="reauth_confirm", data_schema=schema, errors=errors,
                                    description_placeholders=placeholders)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return MeridianPortalOptionsFlow()


class MeridianPortalOptionsFlow(OptionsFlow):
    """Meter timezone and how many days of hourly history to fetch."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                ZoneInfo(user_input[CONF_TIMEZONE])
            except (ZoneInfoNotFoundError, ValueError):
                errors[CONF_TIMEZONE] = "invalid_timezone"
            else:
                return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        schema = vol.Schema({
            vol.Required(CONF_TIMEZONE, default=options.get(CONF_TIMEZONE, DEFAULT_TIMEZONE)): str,
            vol.Required(
                CONF_HOURLY_BACKFILL_DAYS,
                default=options.get(CONF_HOURLY_BACKFILL_DAYS, DEFAULT_HOURLY_BACKFILL_DAYS),
            ): vol.All(vol.Coerce(int), vol.Range(min=0, max=MAX_HOURLY_BACKFILL_DAYS)),
        })
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
