# Water Meter

Read-only Home Assistant integration for the watergdd.com online service.

- Current meter reading (m³)
- Water used (m³)
- Water charge (CNY)
- Sewage charge (CNY)

Shared attributes include the meter month, previous reading, payment status and water use type.
When the API fails, entities become `unavailable` instead of reporting 0.

Unofficial project, not affiliated with the service operator. Endpoint paths and fields were
checked against the public web frontend on 2026-12-31; live account validation is still pending.

Safety: read-only queries only; no payment, account changes, device control, captcha bypass or third-party data transfer. Requests go only to watergdd.com.
