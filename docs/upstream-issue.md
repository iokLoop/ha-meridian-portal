# Draft issue for ajmeese7/ha-meridian-utility-usage (not posted)

**Title:** Daily usage request returns HTTP 500 on portals that expect a zero-padded member key

Hi, and thanks for this integration — it was the starting point for getting my co-op's data into Home Assistant.

On at least one Meridian portal (Owen Electric Cooperative, `https://billing.owenelectric.com`) the account
shown on the page is `NNNNNN-NNN` (six digits before the dash), but the usage page's hidden field
`*_MeterUsage_hdnkeymbr` holds the member key **zero-padded to 8 digits**. `electric_payload()` sends
`account.rsplit("-", 1)[0]` (6 digits), and `GetDailyUsageData` answers **HTTP 500**. Sending the padded value works.

Possible fix (one line), matching what the gas payload already does:

```python
"keymbr": account.rsplit("-", 1)[0].zfill(8),
```

or, more robustly, read `keymbr` and `MemberSep` from the hidden inputs `input[id$=_hdnkeymbr]` /
`input[id$=_hdnmbrsep]` on the Usage-History page.

For reference, the same portal also serves hourly data via `MeterData.aspx/GetIntervalData`
(`keymbr`, `MemberSep`, `StartDate`, `EndDate`, `IntervalType: "60"`; single days only) and bill history via
`AccountHistoryController.aspx/GetAccountHistory`. I built these into a separate integration
(credited to your project) in case they are useful.
