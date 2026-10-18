# Capture Inventory

Every `raw_frames/*.pcap` under `experiments/flipper_sd/`, scanned with
`analysis/extract_handshake.py`. All captures are linktype **105** (raw 802.11, no radiotap).

| Run | Capture | Frames | EAPOL-Key | Mode-22000 records | SSID |
|---|---|---:|---:|---:|---|
| `devrun_2026-06-08_224621_Packet` | `session_0.pcap` | 14 | 0 | 0 | — |
| `devrun_2026-06-08_230522_Packet` | `session_1.pcap` | 11 | 0 | 0 | — |
| `devrun_2026-06-09_083135_Packet` | `session_2.pcap` | 10 | 0 | 0 | — |
| `devrun_2026-06-14_224747_EAPMan` | `session_3.pcap` | 13 | 0 | 0 | — |
| `devrun_2026-06-14_225353_EAPMan` | `session_4.pcap` | 12 | 0 | 0 | — |
| `devrun_2026-06-14_225451_EAPMan` | `session_5.pcap` | 11 | 0 | 0 | — |
| `devrun_2026-06-14_232529_EAPMan` | `session_6.pcap` | 17 | 0 | 0 | — |
| `devrun_2026-06-15_230559_Packet` | `session_8.pcap` | 107 | 0 | 0 | — |
| `devrun_2026-06-15_231059_Packet` | `session_9.pcap` | 58 | 0 | 0 | — |
| `devrun_2026-06-15_231110_Packet` | `session_10.pcap` | 53 | 0 | 0 | — |
| `devrun_2026-06-15_231121_Packet` | `session_11.pcap` | 54 | 0 | 0 | — |
| `devrun_2026-06-15_231254_Packet` | `session_12.pcap` | 92 | 0 | 0 | — |
| `devrun_2026-06-15_231307_Packet` | `session_13.pcap` | 95 | 0 | 0 | — |
| `devrun_2026-06-15_231356_EAPMan` | `session_14.pcap` | 109 | 0 | 0 | — |
| `devrun_2026-06-15_231413_EAPMan` | `session_15.pcap` | 111 | 0 | 0 | — |
| `devrun_2026-06-15_231441_EAPMan` | `session_16.pcap` | 108 | 0 | 0 | — |
| `devrun_2026-06-15_231625_EAPMan` | `session_17.pcap` | 112 | 0 | 0 | — |
| `devrun_2026-06-15_231642_EAPMan` | `session_18.pcap` | 111 | 0 | 0 | — |
| `devrun_2026-06-15_231749_EAPMan` | `session_19.pcap` | 109 | 0 | 0 | — |
| `devrun_2026-06-15_231846_EAPMan` | `session_20.pcap` | 110 | 0 | 0 | — |
| `devrun_2026-06-17_224545_EAPMan` | `session_21.pcap` | 109 | 0 | 0 | — |
| `devrun_2026-06-17_224923_EAPMan` | `session_22.pcap` | 110 | 0 | 0 | — |
| `devrun_2026-06-17_225515_EAPMan` | `session_23.pcap` | 0 | 0 | 0 | — |
| `devrun_2026-06-17_225924_EAPMan` | `session_24.pcap` | 112 | 0 | 0 | — |
| `devrun_2026-06-17_231522_EAPMan` | `session_25.pcap` | 114 | 8 | 2 | <redacted-target> |

**25 captures, 1 with EAPOL-Key frames.** Only one yields handshake records.

## What The Scan Shows

- Most `EAPMan` runs captured ~110 frames of management traffic with **zero** EAPOL. A passive
  `sniffpmkid` dwell only sees a handshake if a client happens to reconnect inside the window —
  which is why so many attempts produced nothing.
- `devrun_2026-06-17_225515_EAPMan` (`session_23.pcap`) is **empty** (0 frames): a failed capture,
  kept for traceability.
- `devrun_2026-06-17_231522_EAPMan` (`session_25.pcap`) is the only capture with a complete 4-way
  handshake: 8 EAPOL-Key frames (M1, M2, M3×5, M4) plus a PMKID in M1.

## Related

- `learning/evidence/manual_reconnect_primary_2026-06-17/` holds the curated copy of `session_25`.
- `learning/notes/c2_owned_link/owned_link.md` (Handshake Audit) analyses that capture.

> Captures are gitignored (`*.pcap`), so this index is tracked while the files it describes are not.
