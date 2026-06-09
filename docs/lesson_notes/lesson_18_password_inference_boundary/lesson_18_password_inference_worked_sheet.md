# Lesson 18 Worked Study Sheet - Security-Related Evidence In Current-Hardware Packets

This is an evidence-backed filled sheet using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 18 - Security-Related Evidence In Current-Hardware Packets

## 1. Theory Keywords

- `EAPOL presence`: visible security-related traffic around association or reconnect.
- `passive evidence`: what the air reveals without joining.
- `authorized-link evidence`: what appears after using a known saved profile.
- `packet visibility`: seeing packet families or events in the artifacts.
- `active-link validation`: proving your own session is really up.

## 2. Retained Runs Used

- positive known-profile validation:
  - `experiments/flipper_sd/devrun_2026-06-08_205719_RLink`
- packet-summary evidence:
  - `experiments/flipper_sd/devrun_2026-06-08_215129_Packet`
  - `experiments/flipper_sd/devrun_2026-06-08_221029_Packet`
- router-speed diagnostic:
  - `experiments/flipper_sd/devrun_2026-06-08_221844_RSpeed`
- curated bundle:
  - `docs/lesson_notes/lesson_18_password_inference_boundary/data`

## 3. Files Opened

- `docs/lesson_notes/lesson_18_password_inference_boundary/data/README.md`
- `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/lesson_16_authorized_wifi_decoding_boundary.md`
- `docs/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/lesson_17_raw_80211_monitor_mode_capture.md`
- `docs/lesson_notes/lesson_18_password_inference_boundary/lesson_18_password_inference.md`

## 4. Key Table Or Diagram

| Evidence Type | What It Tells Me |
| --- | --- |
| passive packet summary | packet-family activity in the environment |
| bounded raw packet `.pcap` | some real frame bytes were retained on the Flipper product path |
| `EAPOL` appearance | a security-related state change may have occurred |
| known-profile validation | my saved password/profile really works on the owned AP |
| router-speed diagnostic | active-link actions only make sense after association |

## 5. What This Action Actually Observed

- Passive packet artifacts can show security-related activity such as `EAPOL`.
- Passive packet artifacts can now also include bounded retained frame bytes.
- The known-profile run proves the AP can really be joined.
- The router-speed diagnostics show that active-link measurements depend on that join state.
- So the current stack already separates:
  - environment evidence
  - link-validation evidence

## 6. What This Action Still Could Not Observe

- a canonical retained raw `EAPOL` handshake lesson artifact
- a canonical retained protected/encrypted data-frame sample
- a stable successful active-link measurement on every v0.7 diagnostic run
- a product-path retained raw packet dataset matching a Linux monitor-mode workflow

## 7. Signal And Telemetry Notes

- `EAPOL presence` is useful because it marks security-related transitions.
- It is still different from:
  - `GOT_IP`
  - `RSSI_LINK`
  - gateway ping
- The main reading rule is:
  - passive packet evidence describes the environment
  - known-profile evidence describes the owned link

## 8. My Conclusion

Lesson 18 is most useful when read as an evidence-separation lesson. The current artifacts already
let me compare passive packet visibility, known-profile validation, and active-link diagnostics. The
important thing is not to mix those categories together.

## 9. Bridge To The Next Lesson

`Once the packet evidence is separated correctly, the next practical question is whether that evidence is repeatable across repeated packet runs and manual client behavior.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
