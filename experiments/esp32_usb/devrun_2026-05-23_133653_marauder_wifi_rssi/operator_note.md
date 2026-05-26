# Marauder USB Wi-Fi/RSSI Note

Result: Wi-Fi/RSSI only.

Observed:
- Direct USB Marauder console accepted help and gcap.
- Station connect, status, maintain, and disconnect were exercised using runtime-provided credentials only.
- Passwords were redacted from outbound command markers in the host-captured log.
- This run is intended to prove CLI responsiveness plus WIFI_STATUS, WIFI_EVENT, and RSSI_LINK behavior.
