# Meridian Portal Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A public Home Assistant custom integration (`meridian_portal`) that reads hourly and daily electricity usage, meter reading and co-op weather from any Meridian Cooperative member portal (tested: Owen Electric, York Electric) into Energy statistics and sensors.

**Architecture:** Pure, HA-free modules (`parse.py`, `portal.py`, `history.py`) hold all portal and data logic and are unit-tested with synthetic fixtures. Thin HA layers (`coordinator.py`, `sensor.py`, `config_flow.py`) store readings, publish external statistics and expose sensors. Login/redirect handling is derived from `ajmeese7/ha-meridian-utility-usage` (Apache-2.0).

**Tech Stack:** Python 3.14, Home Assistant ≥ 2026.12.2, aiohttp, beautifulsoup4 (`>=4.14.3,<5`), pytest + pytest-homeassistant-custom-component, uv.

**Spec:** `docs/superpowers/specs/2026-12-17-meridian-portal-design.md`

## Global Constraints

- Everything in the integration is **English**: code, comments, UI strings, logs, README, CHANGELOG.
- Domain `meridian_portal`, repo `ha-meridian-portal`; must not reuse `meridian_usage`.
- **Never** commit real portal responses, account numbers, names or addresses. Fixtures are hand-written synthetic data.
- No automatic login retries. One re-login per update at most (session expiry); auth failures raise `ConfigEntryAuthFailed`.
- Requests to the portal spaced ≥ `REQUEST_SPACING = 2.0` s; never log credentials, cookies, account numbers or raw bodies.
- Redirects only within the configured portal origin (keep the original's check).
- Username is sent exactly as typed (with dash, without dash, or email). The data-API `keymbr`/`MemberSep` come from hidden fields `*_hdnkeymbr` / `*_hdnmbrsep` on `/onlineportal/My-Account/Usage-History`, never derived from the username.
- Known portals: `owen_electric` → `https://billing.owenelectric.com` (“Owen Electric Cooperative”), `york_electric` → `https://www2.yorkelectric.net` (“York Electric Cooperative”), or a custom `https://` origin.
- Defaults: update every 6 h; daily backfill 90 days; hourly backfill 30 days (option, 0–90); meter timezone `America/New_York` (option); `IntervalType` `"60"`.
- Days without hourly data: one point at 23:00 local with the daily total; never split a daily total into invented hours. When hourly data later arrives for that day it replaces the lump.
- Statistic IDs: `meridian_portal:<id>_energy` (kWh, `has_sum`), `meridian_portal:<id>_temperature` (°F, arithmetic mean). `<id>` = first 10 hex chars of `sha256(f"{origin}|{mbrsep}")`; also the config entry `unique_id`.
- Credits: keep the original's Apache-2.0 `LICENSE`; `NOTICE` and README “Credits” link to https://github.com/ajmeese7/ha-meridian-utility-usage; files derived from it carry a header saying so and that they were modified.

## Review Focus

1. **DST days** (e.g. 2026-11-01 has 25 hourly rows, two “01:00 AM”; 2027-03-14 has 23): hours must map to distinct, correct UTC instants and the day must still count as complete. → test in Task 3.
2. **Partial or `NaN` hourly rows for the most recent day**: skip those hours, treat the day as incomplete and fetch it again next update (no zeros written). → test in Task 3 and Task 5.
3. **Session expired mid-update** (HTTP 200 with `d.errorObject.errortype == "SessionExpired"`, or redirect to Customer-Login): re-login once, then fail the update; never loop. → test in Task 4.
4. **MFA or captcha after login** (still on Customer-Login after POST, or page shows the MFA verification): `PortalAuthError` → reauth flow, no retry. → test in Task 4.
5. **Custom portal URL variants** (`https://host/`, `https://host/onlineportal`, `https://host/onlineportal/Customer-Login`, `http://…`): normalize to `https://host`; reject non-https. → test in Task 6.

---

### Task 1: Portal discovery spike (no product code)

One authenticated session from the developer's Mac with `~/.env/owen.env` (`OWEN_USER`, `OWEN_PASS`), using the existing probe under the scratchpad as a base. Answers questions the later tasks depend on. Results go to `docs/portal-notes.md` **without any account values** (field names, shapes and yes/no only).

**Files:**
- Create: `docs/portal-notes.md`

- [ ] **Step 1:** In one session (≤ 6 requests, 3 s apart), check: (a) does `GetIntervalData` accept `StartDate`≠`EndDate` (e.g. 3 days) and return all hours; (b) the monthly endpoint used by the “Monthly” tab (search `Monthly.js` offline first); (c) the bill-history endpoint (search the Account/Bill-History page's JS offline first, call once).
- [ ] **Step 2:** Write `docs/portal-notes.md`: endpoints, payload keys, response keys that carry data, and the decision `INTERVAL_MAX_DAYS_PER_REQUEST = <n>` (1 if ranges fail). Bills: “in v1” only if one call returns amount, kWh and period; otherwise “0.2”.
- [ ] **Step 3:** `git add docs/portal-notes.md && git commit -m "docs: portal endpoint notes"`

### Task 2: Repository scaffold, licensing and test harness

**Files:**
- Create: `LICENSE` (copy of the original's Apache-2.0), `NOTICE`, `README.md` (skeleton with Credits), `CHANGELOG.md`, `hacs.json`, `pyproject.toml` (pytest config + dev deps), `.gitignore`, `custom_components/meridian_portal/__init__.py` (empty placeholder), `custom_components/meridian_portal/manifest.json`, `custom_components/meridian_portal/const.py`, `tests/__init__.py`, `tests/test_const.py`, `.github/workflows/validate.yml`

**Interfaces:**
- Produces (`const.py`): `DOMAIN = "meridian_portal"`, `KNOWN_PORTALS: dict[str, tuple[str, str]]` (key → (name, origin)), `CONF_PORTAL`, `CONF_ORIGIN`, `CONF_TIMEZONE`, `CONF_HOURLY_BACKFILL_DAYS`, `DEFAULT_TIMEZONE = "America/New_York"`, `DEFAULT_HOURLY_BACKFILL_DAYS = 30`, `DAILY_BACKFILL_DAYS = 90`, `UPDATE_INTERVAL = timedelta(hours=6)`, `REQUEST_SPACING = 2.0`, `INTERVAL_TYPE = "60"`, `INTERVAL_MAX_DAYS_PER_REQUEST` (from Task 1), `MAX_INTERVAL_DAYS_PER_UPDATE = 10`, `BACKLOG_RETRY = timedelta(minutes=5)`.

- [ ] **Step 1:** `tests/test_const.py::test_known_portals` asserts `KNOWN_PORTALS["owen_electric"] == ("Owen Electric Cooperative", "https://billing.owenelectric.com")` and the York entry; `test_manifest` loads `manifest.json` and asserts `domain == "meridian_portal"`, `config_flow is True`, `iot_class == "cloud_polling"`, `"beautifulsoup4>=4.14.3,<5" in requirements`, `dependencies == ["recorder"]`.
- [ ] **Step 2:** `uv venv --python 3.14 .venv && uv pip install -p .venv pytest pytest-homeassistant-custom-component aiohttp 'beautifulsoup4>=4.14.3,<5'`; run `.venv/bin/pytest tests/test_const.py -q` → FAIL (missing module).
- [ ] **Step 3:** Create the files. `hacs.json`: `{"name": "Meridian Portal", "homeassistant": "2026.12.2", "country": "US"}`. CI: pytest job on 3.14 + hassfest + `hacs/action` (same three jobs as the original). `NOTICE` names the original project, author and license.
- [ ] **Step 4:** `.venv/bin/pytest tests/test_const.py -q` → PASS.
- [ ] **Step 5:** Commit `chore: scaffold integration, licensing and test harness`.

### Task 3: Parsers and data model (pure)

**Files:**
- Create: `custom_components/meridian_portal/models.py`, `custom_components/meridian_portal/parse.py`, `tests/fixtures/` (`login.html`, `usage_history.html`, `daily.json`, `interval.json`, `interval_dst_fall.json`, `interval_partial.json`, `session_expired.json`), `tests/test_parse.py`

**Interfaces:**
- Produces (`models.py`): frozen dataclasses `AccountIds(keymbr: str, mbrsep: str)`, `DailyReading(day: date, kwh: Decimal, meter_reading: Decimal | None, avg_temp: float | None, max_temp: float | None, min_temp: float | None, heating_degree_days: float | None, cooling_degree_days: float | None, average_usage: Decimal | None)`, `HourlyReading(start: datetime, kwh: Decimal, temp: float | None)` (`start` tz-aware UTC).
- Produces (`parse.py`): `class PortalDataError(ValueError)`, `class SessionExpired(Exception)`, `login_form(html: str, username: str, password: str) -> tuple[str, list[tuple[str, str]]]` (derived from original), `account_ids(html: str) -> AccountIds`, `daily(body: str) -> list[DailyReading]`, `interval(body: str, tz: ZoneInfo) -> tuple[list[HourlyReading], bool]` (bool = day complete), `alternate_username(username: str) -> str | None`, `normalize_origin(url: str) -> str`.

- [ ] **Step 1: Tests** (fixtures synthetic, field names from the spec):
  - `test_account_ids_from_hidden_fields`: `<input id="dnn_ctr1_MeterUsage_hdnkeymbr" value="00012345">` + `hdnmbrsep` `"012345-001"` → `AccountIds("00012345", "012345-001")`.
  - `test_account_ids_missing_raises`: page without the fields → `PortalDataError`.
  - `test_daily_maps_fields`: row with `DAILYTIMESTAMPFORMAT "12/16/2026"`, `TOTALENERGY "42"`, `ENDREADING "37689"`, `AVG_TEMP "41"`, `H_DEGREE_DAY "24"`, `C_DEGREE_DAY "0"` → one `DailyReading(date(2026,12,16), Decimal("42"), Decimal("37689"), 41.0, …, 24.0, 0.0, …)`; `"NaN"`/`""` → `None`; missing `TOTALENERGY` → row skipped.
  - `test_daily_rejects_net_metering`: `USEDFROMGRID` ≠ `TOTALENERGY` → `PortalDataError` (kept from original).
  - `test_interval_24_rows`: 24 rows `UsageHourDate "12/16/2026 12:00 AM"`…`"11:00 PM"`, `KWH "0.402"` → 24 readings, first `start == datetime(2026,12,16,5,0,tzinfo=UTC)`, complete `True`.
  - `test_interval_dst_fall_back`: 25 rows for 11/01/2026 with two `01:00 AM` → 25 distinct UTC starts, the two 01:00 rows 1 h apart, complete `True`.
  - `test_interval_partial_day`: 24 rows, last 6 `KWH "NaN"` → 18 readings, complete `False`.
  - `test_session_expired`: `{"d": {"errorObject": {"errorid": "1", "errortype": "SessionExpired", "errordesc": "/x"}}}` → `daily()` and `interval()` raise `SessionExpired`.
  - `test_alternate_username`: `"123456001"` → `"123456-001"`; `"123456-001"` → `"123456001"`; `"a@b.com"` → `None`.
  - `test_normalize_origin`: the five URL variants in Review Focus #5 → `"https://host"`; `http://host` → `ValueError`.
- [ ] **Step 2:** `.venv/bin/pytest tests/test_parse.py -q` → FAIL.
- [ ] **Step 3:** Implement. `interval()`: parse `UsageHourDate` as `%m/%d/%Y %I:%M %p`; for a repeated local wall time assign `fold=1` to the second occurrence before converting to UTC; complete = no `NaN` rows and row count ∈ {23, 24, 25}.
- [ ] **Step 4:** `.venv/bin/pytest tests/test_parse.py -q` → PASS.
- [ ] **Step 5:** Commit `feat: portal response parsers and data model`.

### Task 4: Portal client (pure, async)

**Files:**
- Create: `custom_components/meridian_portal/portal.py`, `tests/test_portal.py`

**Interfaces:**
- Consumes: Task 3 parsers/models.
- Produces: `class PortalAuthError(Exception)`, `class PortalAccountMismatch(PortalAuthError)`, `class MeridianPortal(session: aiohttp.ClientSession, origin: str, username: str, password: str, tz: ZoneInfo, spacing: float = REQUEST_SPACING)` with `async def account(self) -> AccountIds` (logs in if needed, opens Usage-History, caches ids), `async def daily(self, start: date, end: date) -> list[DailyReading]`, `async def interval(self, start: date, end: date) -> list[tuple[date, list[HourlyReading], bool]]`. Paths: `LOGIN_PATH = "/onlineportal/Customer-Login"`, `USAGE_PATH = "/onlineportal/My-Account/Usage-History"`, `API = "/onlineportal/DesktopModules/MeterUsage/API/MeterData.aspx/"` + `GetDailyUsageData` / `GetIntervalData`. Daily payload keys: `keymbr, MemberSep, StartDate, EndDate, IsEnergy="false", IsPPM="false", IsCostEnable="3"`; interval: `keymbr, MemberSep, StartDate, EndDate, IntervalType`. Dates `MM/DD/YYYY`.

- [ ] **Step 1: Tests** with a fake session (AsyncMock, as the original's tests do):
  - `test_login_then_reads_ids`: GET usage → 302 to login → GET login → POST form → 302 to usage → ids returned; exactly that request sequence.
  - `test_still_on_login_after_post_is_auth_error` (MFA/captcha/bad password) → `PortalAuthError`, POST sent once.
  - `test_cross_origin_redirect_rejected` → `PortalAuthError`.
  - `test_session_expired_relogs_once`: first data call returns SessionExpired, re-login, second call OK → data; if the second also expires → `PortalAuthError`.
  - `test_requests_are_spaced`: with `spacing=2.0` and a patched `asyncio.sleep`, consecutive requests await ≥ 2.0 s between them.
  - `test_interval_splits_ranges`: with `INTERVAL_MAX_DAYS_PER_REQUEST = 1`, `interval(d, d+2)` makes 3 POSTs with `StartDate == EndDate`.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement (redirect loop and form handling derived from the original; add header comment). **Step 4:** run → PASS.
- [ ] **Step 5:** Commit `feat: Meridian portal client`.

### Task 5: History store and statistics (pure)

**Files:**
- Create: `custom_components/meridian_portal/history.py`, `tests/test_history.py`

**Interfaces:**
- Produces: `class History` with `daily: dict[date, DailyReading]`, `hourly: dict[date, list[HourlyReading]]`, `complete: set[date]`, methods `merge_daily(list[DailyReading]) -> bool`, `merge_hourly(day: date, readings: list[HourlyReading], complete: bool) -> bool` (return True if changed), `missing_hourly_days(today: date, backfill_days: int) -> list[date]` (oldest first, excludes complete days, includes incomplete ones), `to_dict() -> dict` / `from_dict(dict) -> History` (JSON-safe), `energy_points(tz: ZoneInfo) -> list[dict]`, `temperature_points() -> list[dict]`.

- [ ] **Step 1: Tests:**
  - `test_energy_uses_hourly_when_available`: day A hourly (24 × 1 kWh), day B daily only (30 kWh) → B is one point at 23:00 local with `+30`; A is 24 hourly points; `sum` strictly cumulative.
  - `test_hourly_replaces_daily_lump` after `merge_hourly` for B.
  - `test_incomplete_day_refetched`: `missing_hourly_days` includes an incomplete day and excludes complete ones; never older than `backfill_days`.
  - `test_round_trip_dict`.
  - `test_temperature_points_hourly_mean` (points only for hours with `temp`).
- [ ] **Step 2–4:** fail → implement → pass. **Step 5:** commit `feat: history store and statistics points`.

### Task 6: Config flow, options and reauth

**Files:**
- Create: `custom_components/meridian_portal/config_flow.py`, `custom_components/meridian_portal/strings.json`, `custom_components/meridian_portal/translations/en.json`, `tests/conftest.py`, `tests/test_config_flow.py`

**Interfaces:**
- Consumes: `MeridianPortal`, `normalize_origin`, `alternate_username`, `KNOWN_PORTALS`.
- Produces: config entry data `{CONF_ORIGIN, CONF_USERNAME, CONF_PASSWORD}`, options `{CONF_TIMEZONE, CONF_HOURLY_BACKFILL_DAYS}`, `unique_id = <id>`; title = portal name or host.

- [ ] **Step 1: Tests** (pytest-homeassistant-custom-component, portal patched):
  - `test_user_flow_known_portal` → entry created with Owen origin; one `account()` + one `daily()` call made.
  - `test_user_flow_custom_url` → origin normalized; `http://` → error `invalid_url`.
  - `test_invalid_auth_suggests_other_format`: auth error with username `123456001` → form error `invalid_auth` and description placeholder `alternate = "123456-001"`; portal called **once**.
  - `test_duplicate_account_aborts` (same unique_id).
  - `test_reauth_updates_password`; `test_reauth_other_account_aborts` (`PortalAccountMismatch`).
  - `test_options_backfill_range` (0–90 accepted, 91 rejected).
- [ ] **Step 2–4:** fail → implement → pass. English copy in `strings.json`, e.g. invalid auth: `"Sign-in failed. If your username is an account number, try {alternate}. Repeated failures can trigger the portal's captcha."`
- [ ] **Step 5:** commit `feat: config flow, options and reauth`.

### Task 7: Coordinator, sensors and setup

**Files:**
- Create: `custom_components/meridian_portal/coordinator.py`, `custom_components/meridian_portal/sensor.py`, `tests/test_coordinator.py`, `tests/test_sensor.py`
- Modify: `custom_components/meridian_portal/__init__.py`

**Interfaces:**
- Consumes: Tasks 3–6.
- Produces: `MeridianCoordinator(DataUpdateCoordinator[DailyReading | None])`; sensors (unique_id `<id>_<key>`): `yesterday_energy` (kWh, device_class energy, no state_class), `meter_reading` (kWh, energy, `total_increasing`), `average_temperature`, `high_temperature`, `low_temperature` (°F, temperature, measurement), `heating_degree_days`, `cooling_degree_days` (measurement), `average_usage` (kWh); each with attribute `date`.

- [ ] **Step 1: Tests:**
  - `test_first_refresh_backfills_daily_90`: one `daily(today-90, today-1)` call; stats published via patched `async_add_external_statistics` with id `meridian_portal:<id>_energy`.
  - `test_hourly_backlog_chunks`: 30 missing days → first update fetches ≤ `MAX_INTERVAL_DAYS_PER_UPDATE` days and schedules the next refresh at `BACKLOG_RETRY`; later normal interval is `UPDATE_INTERVAL`.
  - `test_auth_error_raises_reauth` → `ConfigEntryAuthFailed`; `test_data_error_is_update_failed`.
  - `test_history_persisted_and_reloaded` (Store round-trip).
  - `test_sensors_show_latest_day` values and `date` attribute.
- [ ] **Step 2–4:** fail → implement → pass. Coordinator uses its own `async_create_clientsession(hass, auto_cleanup=False)` and detaches it on unload (as the original).
- [ ] **Step 5:** commit `feat: coordinator, sensors and setup`.

### Task 7b (only if Task 1 put bills in v1): Bill sensors

Same pattern as Tasks 3/4/7: `parse.bills(body) -> list[Bill]` (`Bill(period_start: date, period_end: date, kwh: Decimal, amount: Decimal, due: date | None)`), `MeridianPortal.bills()`, fetched once per day, sensors `last_bill_amount` (monetary, USD), `last_bill_energy` (kWh), attributes `period_start`, `period_end`, `due`. Tests from a synthetic fixture shaped like `docs/portal-notes.md`. If Task 1 said “0.2”, skip and list it in CHANGELOG “Planned”.

### Task 8: README, CHANGELOG and release check

**Files:**
- Modify: `README.md`, `CHANGELOG.md`

- [ ] **Step 1:** README (English): what it does; supported/tested co-ops (Owen Electric KY, York Electric SC); how to tell if your co-op uses Meridian (`/onlineportal/` URL, “Copyright … Meridian Cooperative” footer); install via HACS custom repository; configuration (username formats, MFA/captcha caveat, ~1-day delay); Energy dashboard setup; privacy; “not affiliated with Meridian Cooperative or any utility”; **Credits** to ajmeese7/ha-meridian-utility-usage.
- [ ] **Step 2:** `.venv/bin/pytest -q` → all PASS; `grep -rEn "[0-9]{6}-[0-9]{3}" --include='*' . | grep -v -E "123456|012345"` → no output (no real account numbers anywhere).
- [ ] **Step 3:** CHANGELOG `0.1.0`; commit `docs: README, credits and changelog`.

### Task 9: Upstream courtesy (draft only)

- [ ] **Step 1:** Write `docs/upstream-issue.md`: English issue text for ajmeese7/ha-meridian-utility-usage explaining that some portals (Owen Electric) require the zero-padded `keymbr` from `*_hdnkeymbr` and return HTTP 500 otherwise, with the one-line fix. **Do not post**: the user decides when and from which account.
- [ ] **Step 2:** commit `docs: draft upstream issue`.

---
Out of scope for this plan (separate, need the user's confirmation): creating the public GitHub repo, installing on the user's Home Assistant (update to 2026.12.2 + backup first), and the private analysis piece.
