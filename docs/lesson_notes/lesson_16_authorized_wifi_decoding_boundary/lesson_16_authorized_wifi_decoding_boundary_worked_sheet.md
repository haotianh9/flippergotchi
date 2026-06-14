# Lesson 16 Worked Study Sheet - Authorized Wi-Fi Observation On Current Hardware

This is an evidence-backed filled sheet using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 16 - Authorized Wi-Fi Observation On Current Hardware

## 1. Theory Keywords

- `known profile`: a saved SSID/password pair already available to the device.
- `authorized join`: using that known profile to really associate with your own AP.
- `passive evidence`: artifacts collected without joining the network.
- `active link evidence`: artifacts collected after trying to join and use the owned link.
- `validation by use`: proving the password works because the device actually gets on the network.

## 2. Retained Runs Used

- positive known-profile validation:
  - `experiments/flipper_sd/devrun_2026-06-08_205719_RLink`
- supporting router-session diagnostics:
  - `experiments/flipper_sd/devrun_2026-06-08_220054_RSpeed`
  - `experiments/flipper_sd/devrun_2026-06-08_221844_RSpeed`
- curated bundle:
  - `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/data`

## 3. Files Opened

- `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/data/README.md`
- `experiments/flipper_sd/devrun_2026-06-08_205719_RLink/flippergotchi/logs/session_7.log`
- `experiments/flipper_sd/devrun_2026-06-08_220054_RSpeed/flippergotchi/telemetry/session_25.jsonl`
- `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/lesson_16_authorized_wifi_decoding_boundary.md`

## 4. Key Table Or Diagram

| Data Situation | What The Current Hardware Retains |
| --- | --- |
| without password / passive only | AP inventory, beacon evidence, packet-family summary, bounded raw frame-byte PCAP, passive CSI, observed RSSI |
| with known saved profile | connection attempts, `WIFI_EVENT`, `WIFI_STATUS`, `GOT_IP`, IP/gateway, `RSSI_LINK`, `link_ping`, throughput command path |

## 5. What This Action Actually Observed

- The known-profile validation run really joined the owned network.
- The raw log shows:
  - `IP address: 192.0.2.1`
  - `Gateway: 192.0.2.1`
- That is stronger than just seeing a remembered SSID in configuration.
- It proves the saved password/profile is usable on current hardware.
- It does **not** prove that packet contents were decoded.

## 6. What This Action Still Could Not Observe

- a stable v0.7 router-session on every new runtime path
- successful ping/throughput from every diagnostic run
- a guarantee that every `wifi -connect` path behaves as smoothly as the older successful join
- any real packet decoding result
- decrypted payload content
- a canonical raw `EAPOL` decode sample
- a canonical protected/encrypted data-frame decode sample

## 6A. Which Missing Items Still Fit Current Hardware

| Missing Item | Current Hardware Or New Hardware? | Plain Answer |
| --- | --- | --- |
| another successful join with IP/gateway | current hardware | already proven once; just needs more clean reruns |
| stable `RSSI_LINK` plus ping/throughput lesson data | current hardware | this is a runtime/firmware completion issue, not a board-upgrade issue |
| retained raw `EAPOL` frame bytes | current hardware should still be tried | needs a targeted capture that actually catches and preserves them |
| retained protected/encrypted data-frame bytes | current hardware should still be tried | needs a targeted capture from the same session |
| decoded packet-content lesson artifact | maybe beyond the finished Flipper lesson path | the main gap is the retained raw sample and reproducible decode workflow, not just the password |

## 7. Signal And Telemetry Notes

- `with password` changes the artifact family, not just the comfort level of the operator.
- Passive-only runs stop at environment evidence.
- Known-profile runs add:
  - `GOT_IP`
  - router identity
  - `RSSI_LINK`
  - active-link measurements
- Passive packet runs can now also add:
  - a retained bounded raw frame-byte `.pcap`

## 8. My Conclusion

Lesson 16 is where the course should clearly split into two data models. Without password, I can
observe the air. With a known saved profile, I can validate the owned link itself. The June 8
`RLink` run is the key proof because it shows a real association with IP and gateway assignment.
What is still missing is not "another theory paragraph" but a better retained raw packet bundle:
raw `EAPOL`, protected frame bytes, and a same-session link to the successful join.

## 9. Bridge To The Next Lesson

`Once the known-profile join is real, the next question becomes: what packet-level evidence and raw-ish visibility does the current hardware actually retain?`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
