# Meridian Portal for Home Assistant

Unofficial Home Assistant integration for electric co-ops whose member portal is built by
**Meridian Cooperative** (formerly SEDC). It signs in to the same website you use to see your
bill and brings your usage into Home Assistant.

**Tested with:** Owen Electric Cooperative (Kentucky) and York Electric Cooperative (South Carolina).
Other co-ops on the same portal should work by entering their portal address.

## What you get
- **Hourly energy (kWh)** as a long-term statistic for the **Energy dashboard**, with history backfilled
  (90 days of daily data, and by default 30 days of hourly data). Days without hourly data are recorded
  as one daily total at 23:00; hours are never invented.
- **Co-op weather** as an hourly temperature statistic.
- **Sensors:** last day energy, meter reading, average/high/low temperature, heating and cooling
  degree days, average daily usage, last bill amount and last bill energy (with billing period and due date).

Data comes from the portal, so it is **not real time**: the co-op usually publishes the previous day.
The integration checks every 6 hours.

## Does my co-op use Meridian?
Open your co-op's "pay bill" or "my account" site. If the address contains `/onlineportal/` and the
page footer says **"Copyright … Meridian Cooperative"**, it is a Meridian portal.

## Install
1. In HACS, add this repository as a **custom repository** (category: Integration) and install **Meridian Portal**.
2. Restart Home Assistant.
3. **Settings → Devices & services → Add integration → Meridian Portal.**
4. Pick your co-op, or **Other Meridian portal** and paste its address
   (for example `https://billing.example.com/onlineportal`).
5. Enter the username and password you use on the portal.
6. In **Settings → Dashboards → Energy**, add the statistic **"<your co-op> energy"** as grid consumption.

### Username format
Use exactly what you type on the website. Some co-ops use the account number with a dash
(`123456-001`), others without it (`123456001`), others an e-mail. If sign-in fails and your username is
an account number, the error suggests the other format. The integration never retries a failed sign-in on
its own: repeated failures can trigger the portal's captcha or lock your account.

### Options
- **Meter timezone** (default `America/New_York`).
- **Days of hourly history to fetch** (0–90, default 30). Backfill is fetched in small, spaced batches.

## Limits
- If the portal asks for a verification code (MFA) or a captcha, updates stop and Home Assistant asks you to
  sign in again. Sign in on the co-op's website first, then re-enter your credentials.
- Net-metered (solar) accounts are not supported yet: the integration stops rather than report wrong numbers.
- Cost per day is not provided by the portal; bill totals are.

## Privacy
Your username and password are stored in Home Assistant's configuration like any other integration.
Requests go only to your co-op's portal, spaced at least 2 seconds apart. Account numbers are never used as
entity or statistic ids, and credentials are never logged.

## Disclaimer
Not affiliated with, endorsed by, or supported by Meridian Cooperative or any utility. It reads the member
website, which can change without notice.

## Credits
Built on the work of **[Meridian Utility Usage](https://github.com/ajmeese7/ha-meridian-utility-usage)** by
**ajmeese7** (Apache-2.0), which figured out the portal sign-in and usage requests. The sign-in and redirect
handling here are derived from it. Thank you!

## License
Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
