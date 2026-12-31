# Water Meter

Read-only Home Assistant integration for the watergdd.com online service.

- Current meter reading (m³)
- Water used (m³)
- Water charge (CNY)
- Sewage charge (CNY)

Shared attributes include the meter month, previous reading, payment status and water use type.
When the API fails, entities become `unavailable` instead of reporting 0.

Unofficial project, not affiliated with the service operator. Endpoint paths and fields were
checked against the public web frontend on 2026-12-31; a neighbour confirmed live login and all
four sensor readings after the 2.0.2 request-header fix. Multi-account, re-authentication and
long-term token refresh remain unverified.

Safety: read-only queries only; no payment, account changes, device control, captcha bypass or third-party data transfer. Requests go only to watergdd.com.
