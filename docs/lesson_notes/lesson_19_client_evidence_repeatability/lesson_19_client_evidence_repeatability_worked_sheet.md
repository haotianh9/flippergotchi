# Lesson 19 Worked Study Sheet - Client Evidence Repeatability

This is an evidence-backed filled sheet using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 19 - Client Evidence Repeatability

## 1. Theory Keywords

- `repeatability`: whether the same sensing action gives similar evidence across runs.
- `packet-family yield`: how many management/data/security packets appear in one dwell.
- `sparse evidence`: useful client-related evidence exists, but not uniformly.
- `relationship hint`: a TrackAP clue relating a station-like address to an AP.
- `channel dominance`: some channels produce much richer packet windows than others.

## 2. Retained Runs Used

- repeatability bundle:
  - `experiments/flipper_sd/supplemental/lesson_19/repeatability_2026-06-08_220552_same_location_v07`
- TrackAP comparison:
  - `experiments/flipper_sd/devrun_2026-06-08_221235_TrackAP`
- curated bundle:
  - `docs/lesson_notes/lesson_19_client_evidence_repeatability/data`

## 3. Files Opened

- `docs/lesson_notes/lesson_19_client_evidence_repeatability/data/README.md`
- `experiments/flipper_sd/supplemental/lesson_19/repeatability_2026-06-08_220552_same_location_v07/repeatability_summary.json`
- `experiments/flipper_sd/devrun_2026-06-08_221235_TrackAP/flippergotchi/logs/session_30.log`
- `docs/lesson_notes/lesson_19_client_evidence_repeatability/lesson_19_client_evidence_repeatability.md`

## 4. Key Table Or Diagram

| Run | Channel | Mgmt | Data | EAPOL | Unique TX | Unique RX |
| --- | --- | --- | --- | --- | --- | --- |
| `run_02` | `1` | `618` | `362` | `0` | `46` | `22` |
| `run_03` | `11` | `947` | `477` | `0` | `70` | `33` |
| `run_04` | `1` | `1228` | `747` | `0` | `76` | `40` |
| `run_05` | `11` | `1474` | `841` | `0` | `77` | `44` |
| `run_06` | `11` | `2077` | `1139` | `0` | `82` | `48` |

## 5. What This Action Actually Observed

- Repeatability is real enough to study, but not flat.
- Channel `11` was especially strong in this retained bundle.
- Data-frame counts and unique transmitter counts changed a lot across runs.
- That supports the lesson claim that client evidence is real but timing-sensitive.

## 6. What This Action Still Could Not Observe

- a guaranteed `EAPOL` event in every repeatability bundle
- complete census-quality station visibility
- deterministic one-to-one identity mapping for every observed station-like address

## 7. Signal And Telemetry Notes

- `mgmt_frames` and `data_frames` are already strong repeatability signals.
- `EAPOL` is valuable but sparse.
- `TrackAP` adds relationship-style hints that packet windows alone do not provide.
- The comparison run should be used to remind yourself that not every address-like line is a human
  client.

## 8. My Conclusion

Lesson 19 is now a real experiment, not just a suggestion. The retained bundle shows that repeated
packet runs can produce noticeably different yields, which is exactly why client evidence should be
treated as sparse, timing-dependent, and channel-dependent.

## 9. Bridge To The Next Lesson

`Once repeatability is established, the next step is to measure the owned router link itself: first without a receiver, then with a receiver for throughput.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
