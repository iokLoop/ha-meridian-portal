# Changelog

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
