# Lesson 20 Worked Study Sheet - Router Link Performance

This is an evidence-backed filled sheet using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 20 - Router Link Performance

## 1. Theory Keywords

- `GOT_IP`: proof that the ESP32 is no longer only observing and is now present on the LAN.
- `RSSI_LINK`: signal strength after join, not just passive observation strength.
- `link_ping`: gateway reachability, RTT, and loss.
- `receiver-assisted throughput`: actual local-link payload transfer to a LAN receiver.
- `20A/20B split`: no-PC core and receiver-assisted extension answer different questions.

## 2. Retained Runs Used

- router-link baseline:
  - `docs/lesson_notes/lesson_20_router_link_performance/data/router_link_primary_2026-06-17/`
- `20A` no-PC accepted run:
  - `docs/lesson_notes/lesson_20_router_link_performance/data/router_speed_20a_primary_2026-06-17/`
- `20B` receiver-assisted accepted run:
  - `docs/lesson_notes/lesson_20_router_link_performance/data/router_speed_20b_primary_2026-06-17/`
- combined analyzer summary:
  - `docs/generated/signal_model_overview_2026-06-17.md`

## 3. Files Opened

- `router_link_primary_2026-06-17/flippergotchi/telemetry/session_89.jsonl`
- `router_speed_20a_primary_2026-06-17/flippergotchi/logs/session_90.log`
- `router_speed_20a_primary_2026-06-17/flippergotchi/telemetry/session_90.jsonl`
- `router_speed_20b_primary_2026-06-17/flippergotchi/logs/session_91.log`
- `router_speed_20b_primary_2026-06-17/flippergotchi/telemetry/session_91.jsonl`
- `router_speed_20b_primary_2026-06-17/receiver_summary.json`

## 4. Key Table Or Diagram

| Version | Required Capability | Accepted Retained Result | Main Lesson |
| --- | --- | --- | --- |
| `20A` no-PC | known saved profile only | `GOT_IP`, gateway ping success, `RSSI_LINK`, clean disconnect | this version measures reachability, RTT, and loss |
| `20B` receiver-assisted | known profile plus LAN receiver | UDP `speed_test` telemetry and matching receiver bytes | this version measures local goodput |

### Concrete Accepted Values

| Item | Value |
| --- | --- |
| joined SSID | `<redacted-target>` |
| joined channel | `11` |
| `20A` gateway | `192.0.2.1` |
| `20A` ping result | `RTT_MS:8`, `LOSS_PCT:0` |
| `20B` gateway ping result | `RTT_MS:4`, `LOSS_PCT:0` |
| `20B` UDP target | `<redacted-target>:5001` |
| `20B` sender bytes | `3072` |
| `20B` receiver bytes | `3072` |
| `20B` receiver packets | `3` |
| `20B` throughput field | `THROUGHPUT_MBPS_X100:491` |

## 5. What This Action Actually Observed

- `20A` really joined the AP and reached `GOT_IP`.
- `20A` really pinged the gateway successfully.
- `20B` really emitted a retained `SPEED_TEST` event.
- `20B` receiver-side data confirms that the ESP32 really delivered UDP payload.

## 6. What This Action Still Could Not Observe

- stable canonical TCP throughput
- a cleaned-up firmware duration field with literal millisecond semantics
- repeated joined throughput experiments across many channels and CSI conditions

## 7. Signal And Telemetry Notes

- This lesson is where `known password` materially changes what data exists.
- Passive-only sensing can never produce `GOT_IP`, gateway ping, or throughput.
- `RSSI_LINK` is a joined-link signal; passive RSSI is not the same thing.
- `20B` currently proves UDP, not yet a full TCP lesson.
- The retained `SPEED_TEST` line currently prints `DURATION_MS:5` even though the request was
  `5000 ms`; treat that as a current firmware output detail, not as a reason to reject the run.

## 8. My Conclusion

Lesson 20 is now real on current hardware. `20A` proves that the Flipper-side path can join and
measure the owned link without a second host. `20B` proves that, when a LAN receiver exists, the
same path can retain actual UDP transfer evidence instead of only command emission.

## 9. Bridge To The Next Lesson

`This lesson closes the current-hardware curriculum tail by showing the difference between seeing a network and measuring a joined link on that network.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why `20A` and `20B` are different: yes
- I can identify the accepted current-hardware files: yes
- I can explain one remaining limitation of the speed-test path: yes
