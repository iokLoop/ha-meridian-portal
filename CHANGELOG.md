# Changelog

## 0.1.0 (unreleased)
- Hourly and daily energy statistics for the Energy dashboard, with backfill.
- Co-op weather (hourly temperature statistic; daily temperature and degree-day sensors).
- Meter reading and bill sensors (amount, kWh, billing period, due date). Bill history is checked only when the next bill is due.
- Known portals: Owen Electric Cooperative, York Electric Cooperative; any Meridian portal by address.
- Account ids read from the portal page (fixes HTTP 500 on portals that need a zero-padded member key).
