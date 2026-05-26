# Lesson 5 Worked Study Sheet - Passive Station Or Client Observation

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 5 - Passive Station Or Client Observation

## 1. Theory Keywords

- `station (STA)`: a client-side Wi-Fi participant such as a phone or laptop.
- `passive observation`: listening without joining the network.
- `probe request`: client discovery traffic.
- `EAPOL`: link-layer security exchange often associated with join or reconnect behavior.
- `relationship hint`: a raw-log line that suggests a client/AP pairing without giving a full session trace.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet`
- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP`
- curated bundle:
  - `docs/lesson_notes/lesson_05_station_passive_observation/data`

## 3. Files Opened

- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/flippergotchi/windows/windows_29.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/flippergotchi/logs/session_115.log`
- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/flippergotchi/logs/session_77.log`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/flippergotchi/modules/module_109.jsonl`

## 4. Key Table Or Diagram

| Evidence Source | What It Shows | Count |
| --- | --- | ---: |
| Packet window | `probes` | 2 |
| Packet window | `data_frames` | 1 |
| Packet window | `eapol` | 1 |
| Packet raw log | direct `sta -> ap` lines | 2 |
| TrackAP raw log | relationship lines total | 4 |

## 5. What This Action Actually Observed

- The packet window gives direct evidence that client-related activity happened during the five-second dwell.
- The packet raw log recorded two explicit `sta -> ap` lines, which is stronger than only seeing AP beacons.
- The supporting `TrackAP` run shows that relationship hints can continue to appear in another passive discovery action.
- The data is enough to prove "clients can be observed passively sometimes," but not enough to claim "the system always sees all clients."

## 6. What This Action Still Could Not Observe

- It could not build a complete client inventory.
- It could not guarantee that every visible AP would also reveal clients during the same dwell.
- It could not explain the meaning of encrypted higher-layer traffic.
- It could not fully reconstruct reconnect timing from one short passive run.

## 7. Signal And Telemetry Notes

- `windows_29.jsonl` is the main structured source for this lesson.
- `session_115.log` and `session_77.log` are important because client/AP relationship hints are easiest to see in raw text.
- `telemetry/session_115.jsonl` is less central here than in Lessons 1-3 because this lesson is more about packet activity and relationship hints than AP inventory.
- `module_109.jsonl` confirms the action lifecycle and output paths.

## 8. My Conclusion

Lesson 5 is where passive Wi-Fi observation starts to feel more realistic. Clients are not
continuously visible the way AP beacons are. Instead, passive client evidence appears when a device
happens to probe, exchange data, or participate in an EAPOL-related event during the short dwell.
The retained data proves that this can happen, but it also proves that the evidence is sparse and
timing-dependent.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to compare channels well I need the next lesson because RSSI, beacon counts, and packet activity do not all describe observability in the same way.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
