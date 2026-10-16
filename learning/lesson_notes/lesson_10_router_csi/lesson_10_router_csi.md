# Lesson 10 Note - Router CSI

## Theory Focus

- Router CSI is collected while the ESP32 is joined to a chosen AP.
- Connected sensing is often more controlled than fully passive sensing.
- Router CSI should be compared against passive CSI, not confused with it.
- Router lifecycle telemetry and CSI telemetry can coexist in one retained run.

## Core Actions

- `Router CSI Summary`
- `Router CSI Raw`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_10_router_csi/data/`

Primary retained runs:

- `experiments/flipper_sd/devrun_2026-05-23_200502_CSIRSum/`
  - `run_info.json`
  - `flippergotchi/logs/session_108.log`
  - `flippergotchi/telemetry/session_108.jsonl`
  - `flippergotchi/modules/module_102.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_205324_CSIRRaw/`
  - `run_info.json`
  - `flippergotchi/logs/session_117.log`
  - `flippergotchi/modules/module_111.jsonl`

Supporting retained run:

- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/`
  - `flippergotchi/telemetry/session_106.jsonl`

## Actual Retained Observations

- `session_108.jsonl` proves router `CSI_SUM` on the Flipper path together with Wi-Fi lifecycle and `RSSI_LINK`.
- The router-summary run contains:
  - `4` structured `csi_summary` records
  - `27` auxiliary router lifecycle or link-RSSI records
  - `csi_source = router`
  - `csi_len = 384` on all retained summary samples
  - stable `RSSI = -34 dBm` on the retained summary rows
- The structured sequence shows router-state and CSI coexistence:
  - `CONNECTING`
  - `GOT_IP`
  - `CONNECTED`
  - `MAINTAIN_ON`
  - repeated `RSSI_LINK`
  - interleaved `csi_summary`
- `session_117.log` preserves router raw `CSI_DATA,...` while the structured path stays compact.
- Compared with passive CSI, the retained router CSI run is much more controlled:
  - one chosen SSID
  - one connected AP context
  - stable BSSID in the retained samples
  - simultaneous session health signals

## Data Figures

### Router CSI Run Record Mix

```mermaid
xychart-beta
    title "Router CSI Summary Run Record Mix"
    x-axis ["wifi_event", "wifi_status", "link_rssi", "csi_summary"]
    y-axis "records" 0 --> 22
    bar [4, 4, 19, 4]
```

### Router CSI Summary Snapshot

| Sample Count | RSSI | LEN | AMP_MEAN x100 | AMP_STD x100 | Noise Floor | SRC | BSSID |
| ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 4 | -34 | 384 | 1578-1603 | 1602-1668 | -93 | `router` | `<redacted-bssid>` |

### Why Router CSI Feels More Controlled

| Dimension | Router CSI Evidence |
| --- | --- |
| AP identity | retained summary samples all point to one AP BSSID |
| link context | `WIFI_EVENT`, `WIFI_STATUS`, and `RSSI_LINK` are present in the same run |
| signal stability | retained router summary RSSI is stable at `-34 dBm` |
| raw retention | raw `CSI_DATA,...` still exists for deeper debugging |

## Suggested Reading Order

1. `docs/lesson_notes/lesson_10_router_csi/data/README.md`
2. `session_108.jsonl`
3. `session_108.log`
4. `session_117.log`
5. `module_102.jsonl`
6. `session_106.jsonl`
7. `docs/lesson_notes/lesson_10_router_csi/lesson_10_router_csi_worked_sheet.md`

## What This Lesson Can Answer

- What changes when CSI is collected during a router session?
- Why might router CSI be a more controlled sensing signal than passive CSI?
- How do router lifecycle and CSI records coexist?

## What This Lesson Cannot Answer Yet

- a complete stability benchmark across many APs
- future multi-band or C5-only CSI behavior
- a full motion-sensing interpretation pipeline

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_10_router_csi/lesson_10_router_csi_worked_sheet.md`
