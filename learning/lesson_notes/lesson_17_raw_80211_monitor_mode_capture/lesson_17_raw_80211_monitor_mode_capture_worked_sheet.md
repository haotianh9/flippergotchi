# Lesson 17 Worked Study Sheet - Current-Hardware Raw-ish Packet Boundary

This is an evidence-backed filled sheet using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 17 - Current-Hardware Raw-ish Packet Boundary

## 1. Theory Keywords

- `packet summary`: structured per-window or per-run packet-family counts.
- `frame bytes`: packet bytes closer to raw 802.11 evidence.
- `raw-ish`: closer to source packet retention than summary-only telemetry.
- `product path`: the normal `Flipper -> UART -> ESP32` lesson path.
- `upper-bound path`: what firmware source or direct debugging shows may be possible.

## 2. Retained Runs Used

- canonical Flipper-side packet evidence:
  - `experiments/flipper_sd/devrun_2026-06-08_215129_Packet`
  - `experiments/flipper_sd/devrun_2026-06-08_221029_Packet`
- canonical Flipper-side bounded raw-frame evidence:
  - `experiments/flipper_sd/devrun_2026-06-08_224621_Packet`
- supporting source-path evidence:
  - `firmware/esp32_firmware/ESP32Marauder/esp32_marauder/Buffer.cpp`
  - `firmware/esp32_firmware/ESP32Marauder/esp32_marauder/WiFiScan.cpp`
- curated bundle:
  - `docs/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/data`

## 3. Files Opened

- `docs/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/data/README.md`
- `experiments/flipper_sd/devrun_2026-06-08_215129_Packet/flippergotchi/telemetry/session_17.jsonl`
- `experiments/flipper_sd/devrun_2026-06-08_221029_Packet/flippergotchi/windows/windows_16.jsonl`
- `docs/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/data/product_raw_capture_2026-06-08/pcap_summary.json`
- `docs/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/lesson_17_raw_80211_monitor_mode_capture.md`

## 4. Key Table Or Diagram

| Artifact Class | Current Availability |
| --- | --- |
| raw UART log | yes |
| telemetry JSONL | yes |
| packet window summary | yes |
| `FGPKT_SUM` | yes |
| bounded raw frame-byte lesson artifact | yes |
| raw `EAPOL` example | not yet retained |
| protected/encrypted data-frame example | not yet retained |

## 5. What This Action Actually Observed

- The current product path definitely retains `FGPKT_SUM`.
- It also retains packet-family windows such as:
  - `mgmt_frames`
  - `data_frames`
  - `eapol`
  - `unique_transmitter_count`
  - `unique_receiver_count`
- It now also retains a bounded raw-frame `.pcap` on the Flipper product path.
- The current retained `.pcap` summary is:
  - `14` total packets
  - `10` management
  - `2` data
  - `0` EAPOL-like
  - `0` protected data
- That means the course already has stronger packet evidence than simple beacon counting.

## 6. What This Action Still Could Not Observe

- a canonical retained raw `EAPOL` frame-byte example
- a canonical retained protected/encrypted data-frame example
- a proved full monitor-mode-grade packet capture workflow

## 7. Signal And Telemetry Notes

- The firmware source confirms a higher upper bound:
  - `Buffer::append(...)`
  - `pcapOpen(...)`
  - `saveSerial()`
- The accepted lesson artifacts no longer stop at packet-family summary.
- So the honest teaching boundary is between:
  - `bounded raw bytes retained now`
  - `stronger raw exemplars still missing`

## 8. My Conclusion

Lesson 17 should not be taught as "no raw capability exists." The better conclusion is: current
hardware now gives both retained packet-family summary and a bounded retained frame-byte `.pcap` on
the product path. The remaining boundary is narrower: the lesson set still lacks a canonical raw
`EAPOL` sample, a canonical protected/encrypted data-frame sample, and evidence strong enough to
call the stack full monitor-mode-grade capture.

## 9. Bridge To The Next Lesson

`Once the packet boundary is clear, the next question is how to read security-related packet evidence without confusing packet visibility with password visibility.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
