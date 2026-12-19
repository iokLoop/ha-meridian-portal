"""Constants for the Meridian Portal integration."""

from datetime import timedelta

DOMAIN = "meridian_portal"

# key -> (display name, portal origin, IANA time zone of the co-op's meters).
# Only portals confirmed to work belong here; others go in the README's "Reported" table.
KNOWN_PORTALS: dict[str, tuple[str, str, str]] = {
    "owen_electric": ("Owen Electric Cooperative", "https://billing.owenelectric.com", "America/New_York"),
    "york_electric": ("York Electric Cooperative", "https://www2.yorkelectric.net", "America/New_York"),
}

CONF_PORTAL = "portal"
CONF_ORIGIN = "origin"
CONF_URL = "url"
CUSTOM_PORTAL = "custom"
CONF_TIMEZONE = "timezone"
CONF_HOURLY_BACKFILL_DAYS = "hourly_backfill_days"

DEFAULT_TIMEZONE = "America/New_York"
DEFAULT_HOURLY_BACKFILL_DAYS = 30
MAX_HOURLY_BACKFILL_DAYS = 90
DAILY_BACKFILL_DAYS = 90

UPDATE_INTERVAL = timedelta(hours=6)
BACKLOG_RETRY = timedelta(minutes=5)
# After a transient portal error (5xx, timeout): retry sooner, backing off, keeping the last good data.
TRANSIENT_RETRY = (timedelta(minutes=15), timedelta(minutes=30), timedelta(minutes=60))
# Sensors go unavailable only when the portal has failed for longer than this.
STALE_AFTER = timedelta(hours=24)
REQUEST_SPACING = 2.0
INTERVAL_TYPE = "60"
# The portal returns no rows for multi-day interval requests (docs/portal-notes.md).
INTERVAL_MAX_DAYS_PER_REQUEST = 1
MAX_INTERVAL_DAYS_PER_UPDATE = 10
