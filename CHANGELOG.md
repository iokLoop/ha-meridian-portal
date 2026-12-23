# Changelog

## 0.1.8 (2026-12-22)

- German translation (thanks @lejacobdev, #1).

## 0.1.7 (2026-12-22)

- CI: pin `habluetooth<10` for the test environment.

## 0.1.6 (2026-12-20)

- When the portal answers a data request with a server error (5xx), sign in again with a fresh session once before giving up. A stale session could keep getting 500 errors for a whole day while a new sign-in worked.

## 0.1.5 (2026-12-19)

- Days the portal lists before loading them (0 kWh, no meter reading, "No data" weather) are ignored instead of
  showing 0 kWh and $0; a placeholder already stored is dropped.
- New **Data status** sensor (`ok`, `incomplete`, `portal_error`) with the ignored day, last loaded day, last
  success, next update and last error as attributes, and a **Next update** timestamp sensor.
- Money sensors are rounded to whole cents.

## 0.1.4 (2026-12-19)

- Portals that write "No data" in a number field no longer break the update (treated as a missing value).
- After a restart the sensors show the stored values right away, so a portal error on the first refresh no longer leaves them unavailable (still within the 24-hour limit).

## 0.1.3 (2026-12-18)

- A transient portal error (5xx, timeout) no longer makes every sensor unavailable: the last good data is kept and the update is retried after 15, 30 and then 60 minutes. Sensors go unavailable only if the portal keeps failing for more than 24 hours.
- Data merged before a failed update is saved and published on the next success.

## 0.1.2 (2026-12-17)
- Spanish translation.

## 0.1.1 (2026-12-17)
- Brand icon (shown by HACS and Home Assistant 2026.3+).

## 0.1.0 (2026-12-17)
- Hourly and daily energy statistics for the Energy dashboard, with backfill.
- Energy cost statistic, priced at each bill period's rate.
- A day's hours count as complete only when they add up to its daily total (the portal pads loading days with zeros).
- Statistics are re-imported once per start; a day without complete hours still writes every hour, so stale hourly sums are overwritten.
- Billing cycle sensors read 0 right after a meter read; the projected bill uses only days the portal has published.
- Removing the integration also removes its cost statistic.
- Co-op weather (hourly temperature statistic; daily temperature and degree-day sensors).
- Meter reading and bill sensors (amount, kWh, billing period, due date). Bill history is checked only when the next bill is due.
- Known portals: Owen Electric Cooperative, York Electric Cooperative (each with its time zone); any Meridian portal by address, using Home Assistant's time zone.
- Diagnostics download with credentials, account number and meter readings left out.
- Last day cost, billing cycle (days, kWh, cost so far) and projected bill sensors.
- Account ids read from the portal page (fixes HTTP 500 on portals that need a zero-padded member key).
