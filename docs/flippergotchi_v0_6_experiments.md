# FlipperGotchi v0.6 Verification Matrix

This document is the v0.6 action-by-action verification checklist. The app is no longer described
as `legacy` plus `sensing`; every runnable behavior is now a first-class action in one catalog.

If you want to study Wi-Fi concepts from the retained validation data instead of using this file as
an engineering checklist, start with `docs/flippergotchi_wifi_study_plan.md`.

That study path is intentionally limited to the current validated hardware/software stack. Future
extensions such as `GPS`, `ESP32-C5`, `LoRa`, `HaLow`, and `openwifi` are kept outside the current
course and current retained validation set.

Each verified sample set should include:

- raw UART log
- telemetry JSONL
- action metadata JSONL
- window JSONL when the action writes windows
- short operator note describing what the sample proves

## Discovery Actions

### AP Scan

Goal: build AP inventory and bootstrap scheduler candidates.

Expected:

- raw log shows `scanall`
- telemetry JSONL contains AP records with `action="AP Scan"`
- analyzer produces channel candidates

### Beacon Sniffer

Goal: produce one scheduler-scored passive dwell window.

Expected:

- `channel -s <n>` plus `sniffbeacon` in raw log
- window JSONL has novelty split and score breakdown
- telemetry records carry `policy_reason` when run under Auto Agent

### Packet Sniffer

Goal: collect activity counters on a scheduler-selected channel when configured.

Expected:

- action can cold-start by bootstrapping scheduler candidates with `AP Scan`
- raw log shows `scanall`, then `channel -s <n>`, then the configured packet-sniffer command
- window records capture packet-activity counters such as `probes`, `data_frames`, and `eapol`

### Scheduler Benchmark

Goal: exercise the unified policy engine in passive-only benchmark mode.

Expected:

- capability probe still runs
- router and active escalation stay disabled
- repeated passive windows are logged with action metadata

### Tracked AP

Goal: refresh known AP observations and investigate stability or channel mismatch cases.

Expected:

- raw log shows the configured tracking command
- telemetry records keep `reported_channel`, compatibility `channel`, and `channel_mismatch`

## CSI Actions

### Passive CSI Summary

Goal: collect compact CSI summaries on a fixed passive channel.

Expected:

- raw log shows `channel -s <n>` and `csi -start -src passive -fmt summary`
- telemetry JSONL contains `record_type="csi_summary"`
- `csi_source="passive"`

### Passive CSI Raw

Goal: smoke-test sampled raw CSI passthrough.

Expected:

- raw log contains sampled `CSI_DATA,...`
- structured host NDJSON does not mirror full raw CSI
- action stops cleanly with `csi -stop`

### Router CSI Summary

Goal: stage a Flipper-owned profile into the ESP32 session and collect summary CSI while connected.

Expected:

- action requires a selected Flipper Wi-Fi profile
- raw log shows `fgcap`, `wifi -connect` or compatibility join, and router CSI start
- telemetry JSONL contains `WIFI_STATUS`, `WIFI_EVENT`, `RSSI_LINK`, and `csi_summary`
- `csi_source="router"`

### Router CSI Raw

Goal: smoke-test sampled raw router CSI without live host mirroring of full raw payloads.

Expected:

- raw log contains `CSI_DATA,...`
- structured logs still record router lifecycle and link RSSI

## Router Action

### Router Link Check

Goal: connect with the selected Flipper profile, maintain the link, and emit link RSSI/status
without starting CSI.

Expected:

- raw log shows `wifi -connect`, `wifi -maintain`, and `wifi -status` when the additive API is available
- telemetry JSONL contains `link_rssi`, `wifi_status`, and `wifi_event`
- no password appears in raw or structured logs

## Active Actions

### Active Validation

Goal: run the configured owned-network validation workflow.

Expected:

- action is blocked when allowlist configuration is incomplete
- action metadata records allowlist readiness plus validation phases
- raw log shows fixed-channel owned-target validation rather than a generic `scanall` placeholder
- telemetry can be compared against previous passive observations

### Active Deauth Trial

Goal: run the bounded owned-network deauth trial against the configured target.

Current target:

- SSID `<redacted-target>`
- BSSID `<redacted-bssid>`
- channel `1`

Expected:

- action metadata records arm/start/stop or complete phases
- trial duration remains capped
- raw log shows bounded deauth launch and stop
- auto use only happens when the active auto-allow flag is explicitly enabled

## Utility Actions

### WiFi Profiles

Goal: create, edit, select, and delete Flipper-side Wi-Fi profiles.

Expected:

- profiles persist on Flipper SD card
- selected profile preview appears on the main view
- passwords do not appear in host NDJSON or generated reports

### Logs/Session

Goal: expose log-session inspection entry without starting RF activity.

Expected:

- action does not start UART orchestration
- UI stays responsive and points the operator at the SD-card log location

## Auto-Agent Scenarios

The integrated Auto Agent must be tested in these scenarios:

1. no scheduler candidates yet
2. `fgcap` missing or no additive firmware support
3. additive firmware present but no Wi-Fi profile selected
4. passive-only run
5. passive plus router run
6. passive plus router plus active-validation run when enabled
7. passive plus router plus deauth run when enabled and allowlisted
8. router disconnect and reconnect path
9. active-action cooldown and repeated-failure behavior

Expected for every auto run:

- action metadata records the chosen action and `policy_reason`
- raw CSI actions are never auto-selected
- utility actions are never auto-selected
- active actions only run when their auto-allow flags are enabled and prerequisites are satisfied

## Sample Data Targets

The preferred v0.6 sample set should include:

- one AP Scan session
- one Beacon Sniffer session
- one Packet Sniffer session
- one Passive CSI Summary session
- one Passive CSI Raw smoke session
- one Router Link Check session
- one Router CSI Summary session
- one Router CSI Raw smoke session
- one Active Validation session
- one Active Deauth Trial session on the owned target
- one integrated Auto Agent session spanning discovery, CSI, router, and optional active phases

## Current Validation Snapshot

As of May 23, 2026, the Flipper path is validated end to end with the normal runtime wiring:

- `computer -> Flipper USB`
- `Flipper UART -> ESP32`

The canonical sample map for this snapshot is:

- `experiments/flipper_sd/validation_snapshot_2026-05-23.md`

The `devrun_*` folder set has been cleaned so that `experiments/flipper_sd/` now keeps one
retained capture per action plus one retained flagless-runtime failure artifact.

### Verified Flipper-Path Samples

- `AP Scan`: validated.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_200337_APScan/`
- `Beacon Sniffer`: validated.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/`
  The final May 23 rerun confirms that cold manual launch now reaches `channel -s 1`
  and `sniffbeacon` after the bootstrap scan, with a real dwell window in `windows_28.jsonl`.
- `Tracked AP`: validated.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/`
- `Packet Sniffer`: validated.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/`
  The final May 23 rerun confirms that cold manual launch now reaches `channel -s 1`
  and `sniffraw` after the bootstrap scan, with packet counters recorded in `windows_29.jsonl`.
- `Passive CSI Summary`: validated.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_200435_CSIPSum/`
- `Passive CSI Raw`: validated as a smoke path.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_200535_CSIPRaw/`
- `Router Link Check`: validated.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/`
- `Router CSI Summary`: validated.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_200502_CSIRSum/`
- `Router CSI Raw`: validated as a smoke path.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_205324_CSIRRaw/`
- `Active Validation`: validated.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_180047_Validate/`
  This run observed the allowlisted target
  `<redacted-target> / <redacted-bssid>`
  on channel `1` and recorded explicit validation metadata.
- `Scheduler Benchmark`: validated.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/`
  This run produced:
  `AP Scan -> Beacon Sniffer -> Beacon Sniffer -> Passive CSI Summary`
  plus `windows_20.jsonl` scheduler-window evidence.
- `Auto Agent`: validated as a real integrated policy loop.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/`
  This run produced:
  `AP Scan -> Beacon Sniffer -> Beacon Sniffer -> Passive CSI Summary -> Beacon Sniffer`
  with policy reasons recorded in action metadata and window records. The retained `RLink` and
  `CSIRSum` samples continue to cover the router-session escalation path directly.
- `Active Deauth Trial`: validated on the owned target.
  Artifact set:
  `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth/`

### Runtime Profile Status

- The May 23 snapshot uses the Flipper-UART image built with
  `-DMARAUDER_DEBUG_USB_BOOT` as the validated runtime profile.
- Follow-up smoke attempts on the flagless experimental image
  `C:\fg\b_flipper_uart\esp32_marauder.ino.bin` continued to show repeated
  `BROWN_OUT_RST` loops instead of stable Marauder replies, including after a leaner boot path
  rebuild and a Flipper-only Wi-Fi TX power cap.

### Interpretation

- The Flipper app, unified action system, scheduler windows, CSI summary path, router session
  orchestration, active-trial guardrails, and auto-policy loop are all functioning on the real
  UART path.
- The remaining gap is no longer an app-definition problem; it is the flagless runtime image on
  the Flipper-powered ESP32 path.
- Until that experimental no-flag image is stabilized, `C:\fg\b_flipper_uart_dbg\esp32_marauder.ino.bin`
  is the stable validated ESP32 image and should be treated as the standard deployment profile for
  end-to-end FlipperGotchi runs.
- `tools/run_flippergotchi_action.py` now pulls `windows/windows_*.jsonl`, which is required for
  scheduler-driven validation evidence.
