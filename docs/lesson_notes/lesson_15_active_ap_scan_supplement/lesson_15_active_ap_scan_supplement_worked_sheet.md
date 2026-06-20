# Lesson 15 Worked Study Sheet - Active AP Scan Supplement

This is a planning-oriented filled sheet using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 15 - Active AP Scan Supplement

## 1. Theory Keywords

- `passive inventory`: observe APs without transmitting active probe traffic.
- `active discovery`: send probe traffic to discover AP responses.
- `directed active scan`: target one SSID or allowlisted discovery scope.
- `transport_kind=active`: canonical metadata signal showing the action is on the active RF path.
- `allowlist`: explicit permission boundary for targeted active behavior.

## 2. Retained Runs Used

- no retained validation run yet
- implemented code surface, but no retained validation run yet
- supporting prior lesson:
  - `docs/lesson_notes/lesson_03_ap_scan_vs_beacon`

## 3. Files Opened

- `docs/lesson_notes/lesson_15_active_ap_scan_supplement/lesson_15_active_ap_scan_supplement.md`
- `docs/lesson_notes/lesson_15_active_ap_scan_supplement/data/README.md`
- `docs/current_hardware_development_guide.md`

## 4. Key Table Or Diagram

| Layer | Current v0.7 Surface |
| --- | --- |
| ESP32 command | `fgscan -type active -ssid <own_ssid> -channel <n> -duration <ms>` |
| ESP32 output | `FGSCAN RESULT ...`, `FGSCAN DONE COUNT:<n>` |
| Flipper actions | `Active Scan`, `Directed Active Scan` |
| Telemetry kind | `active_scan_ap` |
| Module metadata | `transport_kind=active`, `requires_allowlist=true` |
| Analyzer split | passive inventory vs active discovery |

## 5. What This Action Actually Observed

- the code surface now exists, but no canonical retained lesson run has been captured yet

## 6. What This Action Still Could Not Observe

- current runtime behavior
- discovery yield
- false-positive/false-negative behavior
- scheduler interaction

## 7. Signal And Telemetry Notes

- current `kind`: `active_scan_ap`
- current module field: `transport_kind=active`
- current log marker: explicit active-scan stage
- current analyzer split: passive vs active AP results

## 8. My Conclusion

The minimal additive design should keep active AP discovery narrow and explicit. It should not
replace the current passive `AP Scan` baseline. Instead, it should introduce a new command, a new
structured output family, and clear metadata that makes active RF behavior visible in logs,
telemetry, and analysis.

## 9. Bridge To The Next Lesson

`This supplement is useful because it shows how to extend AP inventory work, and in v0.7 the code surface now exists. The remaining work is current-hardware validation and a clean retained lesson bundle.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action would be separate from passive scan: yes
- I can identify the most important future output files: yes
- I can explain one limitation of this action: yes
