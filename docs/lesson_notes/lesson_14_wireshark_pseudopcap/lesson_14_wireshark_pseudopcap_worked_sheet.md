# Lesson 14 Worked Study Sheet - Wireshark Pseudo-PCAP Versus Real Raw PCAP

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 14 - Wireshark Pseudo-PCAP Versus Real Raw PCAP

## 1. Theory Keywords

- `pseudo-PCAP`: a PCAP-shaped export that carries structured JSON, not raw Wi-Fi frames.
- `JSON payload`: the actual application data inside the generated UDP packet.
- `display filter`: Wireshark filtering over the generated UDP transport.
- `source of truth`: the canonical retained JSONL and raw log artifacts.
- `fallback reader`: the stdlib parser used when `pyshark + tshark` are unavailable.

## 2. Retained Runs And Tools Used

- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet`
- `tools/export_wireshark.py`
- `tools/inspect_wireshark.py`
- curated bundle:
  - `docs/lesson_notes/lesson_14_wireshark_pseudopcap/data`

## 3. Files Opened

- `tools/export_wireshark.py`
- `tools/inspect_wireshark.py`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/flippergotchi/telemetry/session_118.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/flippergotchi/windows/windows_31.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/flippergotchi/windows/windows_29.jsonl`

## 4. Key Table Or Diagram

| Export File | UDP Port | Data Source |
| --- | ---: | --- |
| `telemetry_events.pcap` | 57770 | telemetry JSONL |
| `analysis_windows.pcap` | 57771 | on-device or analysis windows JSONL |
| `channel_summary.pcap` | 57772 | analysis summary channels |
| `top_aps.pcap` | 57773 | top AP summary rows |

## 5. What This Action Actually Observed

- The project keeps JSONL and raw logs as canonical retained evidence.
- The Wireshark path is a visualization/export layer generated later.
- The exporter wraps each record inside Ethernet/IPv4/UDP so Wireshark can filter and display it.
- The inspector script then reads those pseudo-packets with either `pyshark + tshark` or a stdlib fallback.

## 6. What This Action Still Could Not Observe

- It did not become a real raw monitor-mode Wi-Fi capture.
- It did not preserve full 802.11 frame bytes from the air.
- It did not replace the need to keep source JSONL files.
- It did not justify treating the generated PCAP as equivalent to a native Wireshark RF capture.

## 7. Signal And Telemetry Notes

- This lesson is script-boundary heavy rather than RF-metric heavy.
- The most important facts are the UDP ports, payload semantics, and canonical-data boundary.
- If Wireshark is unavailable, the stdlib fallback still proves the export is structured JSON wrapped as packets.

## 8. My Conclusion

Lesson 14 is mostly about honesty in tooling. The current Wireshark export is useful because it
makes retained telemetry easier to inspect, not because it magically turns the system into a raw
802.11 monitor capture stack. Once that boundary is clear, the pseudo-PCAP path becomes much easier
to use correctly.

## 9. Bridge To The Next Lesson

`This was the last lesson in the current hardware-only course, so the next step is not a new lesson but choosing which retained action family you want to revisit more deeply or extend in the project roadmap.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
