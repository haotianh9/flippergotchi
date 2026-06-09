# Lesson 20 Worked Study Sheet - Router Link Performance

This is an evidence-backed filled sheet using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 20 - Router Link Performance

## 1. Theory Keywords

- `GOT_IP`: proof that the station join progressed into usable LAN presence.
- `link_ping`: gateway reachability, RTT, and loss measurement.
- `receiver-assisted throughput`: local-link goodput measurement using a LAN receiver.
- `RSSI_LINK`: link-side signal strength after association.
- `20A/20B split`: no-PC core and receiver-assisted extension answer different questions.

## 2. Retained Runs Used

- positive known-profile baseline:
  - `experiments/flipper_sd/devrun_2026-06-08_205719_RLink`
- `20A` no-PC diagnostic:
  - `experiments/flipper_sd/devrun_2026-06-08_220054_RSpeed`
  - `experiments/flipper_sd/devrun_2026-06-08_231202_RSpeed`
- `20B` receiver-assisted diagnostic:
  - `experiments/flipper_sd/devrun_2026-06-08_221844_RSpeed`
- curated bundle:
  - `docs/lesson_notes/lesson_20_router_link_performance/data`

## 3. Files Opened

- `docs/lesson_notes/lesson_20_router_link_performance/data/README.md`
- `experiments/flipper_sd/devrun_2026-06-08_220054_RSpeed/flippergotchi/telemetry/session_25.jsonl`
- `experiments/flipper_sd/devrun_2026-06-08_221844_RSpeed/flippergotchi/logs/session_31.log`
- `docs/lesson_notes/lesson_20_router_link_performance/lesson_20_router_link_performance.md`

## 4. Key Table Or Diagram

| Version | Current Retained Evidence | Main Lesson |
| --- | --- | --- |
| `20A` no-PC | join sequencing is now correct; `wifi -connect` and legacy `join` were both attempted | this version measures reachability/RTT/loss |
| `20B` receiver-assisted | throughput command emission exists; transfer did not complete | this version measures goodput when link and receiver both cooperate |

### Password/Profile Split

| Situation | Data Available |
| --- | --- |
| passive only, no join | observed RSSI, beacon yield, packet-family summary, passive CSI |
| known profile, active join | `GOT_IP`, IP/gateway, `RSSI_LINK`, `link_ping`, throughput command path |

## 5. What This Action Actually Observed

- The course now has retained diagnostics for both `20A` and `20B`.
- `20A` proved:
  - `FGCAP`
  - `Router Speed Test`
  - `wifi -connect` emits `WIFI_EVENT/WIFI_STATUS`
  - fallback from `wifi -connect` to legacy `join`
- `20B` proved:
  - SD-backed receiver config loading
  - UDP throughput command emission toward `<redacted-target>:5001`

## 6. What This Action Still Could Not Observe

- a successful canonical `GOT_IP -> ping success -> disconnect` `20A` run on the current v0.7 path
- a successful retained UDP goodput measurement in `20B`
- a stable TCP-throughput canonical dataset

## 7. Signal And Telemetry Notes

- `20A` is the minimum owned-link measurement path and does not need a second host.
- `20B` adds throughput and therefore needs a receiver.
- The known-profile baseline matters because without it there is no owned-link measurement layer at
  all.
- `RSSI_LINK` belongs to the active-link side of the model, not the passive-only side.
- The current runtime blocker is now narrower:
  - join bring-up itself
  - not premature app-side entry into ping or throughput

## 8. My Conclusion

Lesson 20 now has real retained current-hardware evidence on both branches. The no-PC branch is the
gateway-ping core, and the receiver-assisted branch is the throughput extension. Both depend on the
same prerequisite: a known working profile that can bring the ESP32 onto the owned network.

## 9. Bridge To The Next Lesson

`This lesson closes the current-hardware curriculum tail by turning owned-link validation into owned-link measurement.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
