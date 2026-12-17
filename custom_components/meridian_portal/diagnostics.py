"""Diagnostics: enough to debug a portal, nothing that identifies the account."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

TO_REDACT = {CONF_USERNAME, CONF_PASSWORD, "unique_id"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Shape of what the integration holds; no credentials, account numbers or meter readings."""
    redacted = async_redact_data({"title": entry.title, "unique_id": entry.unique_id,
                                  "data": dict(entry.data), "options": dict(entry.options)}, TO_REDACT)
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is None:  # setup failed: still useful to see the entry
        return {"entry": redacted, "loaded": False}
    history = coordinator.history
    daily = sorted(history.daily)
    bills = coordinator.bills
    return {
        "entry": redacted,
        "loaded": True,
        "timezone": coordinator.tz.key,
        "last_update_success": coordinator.last_update_success,
        "history": {
            "daily_days": len(daily),
            "first_daily": daily[0].isoformat() if daily else None,
            "last_daily": daily[-1].isoformat() if daily else None,
            "hourly_days": len(history.hourly),
            "complete_hourly_days": len(history.complete),
            "pending_attempts": {d.isoformat(): n for d, n in sorted(history.attempts.items())},
        },
        "bills": {
            "count": len(bills),
            "latest_period_end": bills[0].period_end.isoformat() if bills else None,
            "fetched": coordinator.bills_fetched.isoformat() if coordinator.bills_fetched else None,
        },
    }
