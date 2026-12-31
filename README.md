# Home Assistant Water Meter

[中文](README.zh-Hans.md) · [Changelog](CHANGELOG.md)

Unofficial Home Assistant custom integration for the watergdd.com online service: sign in with the
account phone number and password, read the latest meter record, and expose read-only sensors for
usage and charges. Install via HACS (custom repository) or manually.

> **Status**: Endpoint paths and fields were checked against the service's public web frontend on
> 2026-12-31. A neighbour confirmed live login and all four sensor readings with a real account
> after the request-header fix (feedback received 2026-12-31); version 2.0.2 includes that fix
> plus the config-flow session cleanup. Multi-account selection, re-authentication, long-term
> token refresh and future API changes are still unverified. This project is not affiliated with
> or endorsed by the service operator, and the private web API may change without notice.

## Features

- Phone number + password login (the password is submitted as MD5, as required by the web
  frontend).
- Lists the account's user numbers (`archiveNo`) and lets you choose one when there are several.
- Picks the latest record by `readMeterMonth` from `readingArray` and creates four sensors:

| Sensor | API field | Unit | Device class / state class |
| --- | --- | --- | --- |
| Current reading | `thisMonthRead` | m³ | water / total_increasing |
| Water used | `reallyUse` | m³ | water / total_increasing |
| Water charge | `totalWaterFee` | CNY | monetary / total |
| Sewage charge | `sewWaFee` | CNY | monetary / total |

In a Chinese Home Assistant UI the sensors are named 本期读数 / 实用水量 / 实收水费 / 实收污水处理费.

Shared attributes: `read_meter_month`, `last_month_read`, `collection_status`, `water_use_type`.

- Failures, missing fields and invalid numbers make entities `unavailable` instead of reporting 0.
- Read-only: no payment, no valve control, and no storage of the account holder's name, address or
  phone number inside sensors.

## Installation

### HACS custom repository

1. HACS → Integrations → menu → **Custom repositories**.
2. Add `https://github.com/ruifenggong/ha-water-meter` with category **Integration**.
3. Search for “Water Meter” and install it.
4. Restart Home Assistant.

### Manual

Copy `custom_components/watergdd/` into your Home Assistant `config/custom_components/watergdd/`
directory and restart Home Assistant. No extra Python requirements are needed.

## Configuration

Settings → Devices & services → Add integration → search “Water Meter”.

Enter the phone number and password of the water account. If the account has several user
numbers, select the one to add. The integration creates a device named after the last four digits
of the user number and four sensors.

### Options

Settings → Devices & services → Water Meter → Configure. The default polling interval is 1800
seconds (allowed range 300–86400). The meter only changes after it is read, so 6 hours or more is
recommended.

### Re-authentication

If the password changes or the login expires, Home Assistant prompts for re-authentication. Enter
the phone number and password again; if the original user number is no longer on the account the
flow lets you choose or switches automatically.

## Data and reliability

- Polls every 30 minutes by default. The login token is kept in memory only; Home Assistant
  restarts and expired tokens trigger one automatic re-login.
- Authentication errors start Home Assistant's re-authentication flow. Network and API errors become
  `UpdateFailed`, leaving entities `unavailable` rather than showing fake zeros.
- Optional fields (such as `sewWaFee`) missing from a response make the corresponding sensor
  `unknown`; they are never filled with 0.
- The polling interval is configurable in the integration options and reloads the entry on change.

## Privacy and security

- TLS certificate verification is enabled and the integration uses Home Assistant's aiohttp
  session. It does not use `requests` and does not disable certificate checks.
- Phone number and password never appear in entity attributes, device names or logs. Diagnostics
  redact the phone number, password and user number.
- The integration uses only the Python standard library and components shipped with Home
  Assistant; there are no extra dependencies.

## Safety statement

This integration only performs read-only queries:

- It signs in with the credentials you provide and calls the meter-reading endpoints of the
  watergdd.com online service.
- It does not pay bills, make payments, modify account information, control valves or devices, or
  register or change accounts.
- It does not bypass captchas or verification codes, does not collect or upload data to any third
  party, and only sends requests to `https://www.watergdd.com`.
- Credentials stay in the local Home Assistant config entry and are never written to logs.

## Troubleshooting

| Message | Likely cause |
| --- | --- |
| Invalid phone number or password | Wrong credentials, or no password set for the online account |
| Unable to reach the water service | Network, DNS, TLS chain, or site maintenance |
| No water account found | No user number is bound to this account |
| The water service returned an error | Provider-side error or an API change; check the HA log |
| Entity is `unavailable` | The last update failed; check the HA log, the entity recovers on the next success |
| Entity is `unknown` | That optional field was absent from the response, not 0 |
| Re-authentication prompt after a password change | Expected; enter the phone number and password again |

For debugging, enable the integration logger:

```yaml
logger:
  logs:
    custom_components.watergdd: debug
```

Logs and diagnostics never contain the password or token. When a field is missing, the error
message lists the missing field name and the field names that were present, which helps when the
API changes.

## Known limitations

- Only the latest meter record is read; arrears, monthly history, balances and payment are not
  implemented.
- Only phone number + password login is supported (no WeChat OAuth or SMS login).
- One config entry per user number; add the integration again for additional user numbers.
- Endpoints and fields were checked against the web frontend on 2026-12-31 and basic login and
  readings were confirmed with a neighbour's live account; multi-account selection, re-authentication,
  long-term token refresh and API changes still need observation.
- The site certificate currently expires on 2027-01-08. Do not disable TLS verification if it
  lapses; wait for the operator to renew it.

## Development

```bash
python3 -B tests/selftest_watergdd.py
```

The offline self-test currently passes 91 checks. GitHub Actions additionally runs hassfest and
HACS validation.

```text
custom_components/watergdd/   Home Assistant integration
tests/selftest_watergdd.py    Offline self-test
.github/workflows/validate.yml CI checks
```

## License

[Apache License 2.0](LICENSE). Copyright 2026 mijia_auto contributors.

This is an independent implementation based on the service's public web frontend. No code was
copied from third-party repositories.

## Disclaimer

This project is not affiliated with, endorsed by, or supported by the service operator. Use at
your own risk.
