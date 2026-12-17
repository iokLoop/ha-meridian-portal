# Meridian portal — endpoint notes

Observed on 2026-12-17 against a live Meridian portal (Owen Electric) in one spaced session.
No account values are recorded here: only paths, payload keys, response keys and behavior.

## Session
- Login form: `GET /onlineportal/Customer-Login`, POST the form (`txtUsername`, `txtPassword`, `*_btnLogin`, all hidden ASP.NET fields).
- The login page contains an MFA verification modal and a conditional captcha.
- After login, `GET /onlineportal/My-Account/Usage-History` contains hidden inputs
  `*_hdnkeymbr` (8 digits, zero-padded) and `*_hdnmbrsep` (`NNNNNN-NNN`). Use them as-is.

## Usage API (`/onlineportal/DesktopModules/MeterUsage/API/MeterData.aspx/…`)
All `POST`, JSON body, response wrapped in `{"d": {...}}` with `d.errorObject.errortype`
(`""` OK, `"SessionExpired"`, `"Nodata"`).

| Method | Payload keys | Notes |
|---|---|---|
| `GetDailyUsageData` | `keymbr, MemberSep, StartDate, EndDate, IsEnergy, IsPPM, IsCostEnable` (dates `MM/DD/YYYY`) | `d.Items[]`. Data fields: `DAILYTIMESTAMPFORMAT, TOTALENERGY, USEDFROMGRID, ENDREADING, AVG_TEMP, MAX_TEMP, MIN_TEMP, H_DEGREE_DAY, C_DEGREE_DAY, AVERAGEUSAGE`. HTTP 500 if `keymbr` is not zero-padded. 90 days in one call works. |
| `GetIntervalData` | `keymbr, MemberSep, StartDate, EndDate, IntervalType` (`"60"`) | `d.Items[]` with `UsageHourDate` (`MM/DD/YYYY hh:mm AM`), `KWH`, `Temp`, `Humidity`, `WindSpeed`. **Only single days work**: a 3-day range returns `Items: []` with no error. |
| `GetMonthlyUsageData` | `keymbr, MemberSep, StartMonth, EndMonth` (`M/d/yyyy`) | Returned `Nodata` for a 12-month range. Not needed (bills cover monthly totals). |

**Decision:** `INTERVAL_MAX_DAYS_PER_REQUEST = 1`.

## Bills (`/onlineportal/DesktopModules/PortalApi/Api/AccountHistoryController.aspx/GetAccountHistory`)
- Payload: `key` (= keymbr, zero-padded to 8), `mbrSep`, `date: ""`, `from: "pageLoad"`, `param422: "2"`, `isPPM: "0"`.
- Response: `d.BillHistory` with `NextMeterReadDate`, `DueDate`, `HistoryItems[]` (18 bills returned).
- Item fields with data: `BillingDate`, `MeterReadDate`, `DueDate` (all `MM/DD/YY`), `BillMoYr` (`YYMM`), `TotalKwh`, `NetKWH`, `Balance` (the bill's total amount, matches the printed bill), `BillType` (`NORMAL`).
- Billing period of a bill = previous bill's `MeterReadDate` → this bill's `MeterReadDate`.
- `d.BillHistory` also carries account name/number: never store or log them.

**Decision:** bills are **in v1** (Task 7b).
