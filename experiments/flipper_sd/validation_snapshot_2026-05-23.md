# FlipperGotchi Validation Snapshot - 2026-05-23

Historical note:

- this file is the retained May 23 validation baseline
- it is useful for understanding the earlier closeout sample set
- it is not the only current evidence source anymore
- newer accepted lesson-tail datasets now live under `learning/notes/<cluster>/data/<topic>/`

This note maps the current end-to-end Flipper validation runs to the action catalog. All runs
below used the normal validation topology:

- `computer -> Flipper USB`
- `Flipper UART -> ESP32`

The ESP32 was running the Flipper-UART firmware built with `-DMARAUDER_DEBUG_USB_BOOT` during this
snapshot. That matters for log verbosity, but it does not change the action/API surface that was
validated. Follow-up smoke attempts on 2026-05-23 showed repeated `BROWN_OUT_RST` loops on the
flagless experimental Flipper-UART image, including the later lean-boot and TX-capped rebuilds, so
the debug-flavored build remains the currently validated runtime image.

After validation closeout, the `devrun_*` folder set was cleaned so that the main
`experiments/flipper_sd/` directory keeps one retained capture per action plus one retained
flagless-runtime failure artifact.

The older historical `pull_*` export that used to sit beside these retained runs was removed during
closeout cleanup. The README and canonical report workflow now use generic `pull_<timestamp>/`
examples instead of depending on one old retained export snapshot.

Teaching-only fresh comparison runs are now kept under `experiments/flipper_sd/supplemental/`
instead of mixed into the top-level validated retained set.

The latest refresh pass currently lives in:

- `experiments/flipper_sd/supplemental/refresh_2026-05-25/accepted/`
- `experiments/flipper_sd/supplemental/refresh_2026-05-25/rejected/`

In that May 25 pass, only the fresh passive-CSI summary run was accepted as valid teaching
evidence. Fresh Beacon, Packet, and Router-Link attempts are retained only as rejected trace runs
because they did not produce usable structured outputs.

For a theory-first study path over this retained set, use:

- `learning/study_guides/flippergotchi_wifi_study_plan.md`
- `learning/study_guides/flippergotchi_wifi_study_template.md`
- `docs/current_hardware_development_guide.md`
- `docs/current_hardware_bandwidth_constraints.md`
- `learning/study_guides/future_extensions.md`
- `learning/notes/README.md`

Current course boundary:

- current hardware only: `Flipper Zero + current ESP32 Wi-Fi board + current v0.7 app + current owned Marauder-compatible firmware + Flipper SD + Windows analysis tools`
- no `GPS`, `ESP32-C5`, `LoRa`, `HaLow`, `openwifi`, or multi-node topics in the current lesson path
- `Active Deauth Trial` remains a manual controlled lab, not a default auto-loop behavior

The retained closeout set is:

- `experiments/flipper_sd/devrun_2026-05-23_200337_APScan/`
- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/`
- `experiments/flipper_sd/devrun_2026-05-23_200435_CSIPSum/`
- `experiments/flipper_sd/devrun_2026-05-23_200502_CSIRSum/`
- `experiments/flipper_sd/devrun_2026-05-23_200535_CSIPRaw/`
- `experiments/flipper_sd/devrun_2026-05-23_205324_CSIRRaw/`
- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/`
- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/`
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/`
- `experiments/flipper_sd/devrun_2026-05-23_180047_Validate/`
- `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth/`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/`
- `experiments/flipper_sd/devrun_2026-05-23_194315_APScan/`

## What The Retained Data Obtained

- `Discovery`: retained captures now show a clean AP inventory, tracked-AP station observations,
  a cold manual `sniffbeacon` dwell window on channel `1`, and a cold manual `sniffraw` packet
  window with nonzero `probes`, `data_frames`, and `eapol`.
- `Passive CSI`: retained captures include structured `CSI_SUM` records with nonzero `SEEN/EMIT`
  counts and retained raw `CSI_DATA,...` samples that stay in raw logs only.
- `Router session and connected sensing`: retained captures include `WIFI_EVENT`,
  `WIFI_STATUS`, `RSSI_LINK`, router `CSI_SUM`, and raw router `CSI_DATA,...` while the ESP32 is
  connected to `<redacted-target>`.
- `Active owned-network actions`: retained captures show explicit validation metadata for
  `<redacted-target> / <redacted-bssid>` on channel `1`, plus a bounded deauth trial on the same
  owned target.
- `Integrated automation`: the retained `Auto Agent` sample shows the baseline policy loop
  progressing through `fgcap`, `AP Scan`, scheduler-driven `Beacon Sniffer`, and periodic
  `Passive CSI Summary`. Router escalation is still validated separately by the retained `RLink`
  and `CSIRSum` captures.

## Verified Runnable Actions

| Action | Status | Sample Data | What It Proves |
| --- | --- | --- | --- |
| `AP Scan` | Verified | `experiments/flipper_sd/devrun_2026-05-23_200337_APScan/` | `scanall` launches cleanly, raw UART is logged, and beacon/AP telemetry is structured on the Flipper path. |
| `Tracked AP` | Verified | `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/` | The tracked-AP discovery action produces normal scan telemetry and station/AP observations after a cold launch. |
| `Beacon Sniffer` | Verified | `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/` | After the final manual scheduler bootstrap fix, a cold manual launch bootstraps candidates with `scanall`, selects channel `1`, executes `sniffbeacon`, and emits a real dwell window in `windows_28.jsonl`. |
| `Packet Sniffer` | Verified | `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/` | After the final manual scheduler bootstrap fix, a cold manual launch bootstraps candidates, selects channel `1`, runs `sniffraw`, and records packet-activity counters into `windows_29.jsonl`. |
| `Scheduler Benchmark` | Verified | `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/` | The benchmark policy runs `fgcap`, bootstraps with AP Scan, advances into beacon windows, and injects passive CSI summary without router escalation. |
| `Passive CSI Summary` | Verified | `experiments/flipper_sd/devrun_2026-05-23_200435_CSIPSum/` | `CSI_SUM` reaches the Flipper path, is parsed into JSONL, reports `SRC:passive`, and now shows nonzero `SEEN/EMIT` after the final CSI timeout fix. |
| `Passive CSI Raw` | Verified | `experiments/flipper_sd/devrun_2026-05-23_200535_CSIPRaw/` | `CSI_DATA,...` stays in raw logs and is not mirrored into structured host telemetry. |
| `Router Link Check` | Verified | `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/` | Router session connect/maintain/status works end to end, including `WIFI_STATUS`, `WIFI_EVENT`, and `RSSI_LINK`. |
| `Router CSI Summary` | Verified | `experiments/flipper_sd/devrun_2026-05-23_200502_CSIRSum/` | Connected CSI reaches the Flipper path with parsed `CSI_SUM`, router lifecycle, and link RSSI. |
| `Router CSI Raw` | Verified | `experiments/flipper_sd/devrun_2026-05-23_205324_CSIRRaw/` | Raw router CSI is preserved in raw logs while structured telemetry stays focused on summary/router state; the retained run also keeps concurrent `RSSI_LINK` updates during the connected session. |
| `Targeted Beacon Sniffer` | Verified | `experiments/flipper_sd/devrun_2026-05-23_180047_Validate/` | The targeted beacon sniffer path is now a distinct owned-target preflight: fixed-channel `sniffbeacon`, explicit validation metadata, and confirmation that the allowlisted target was observed. |
| `Active Deauth Trial` | Verified | `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth/` | The owned-network bounded deauth path arms, starts, caps duration, and stops cleanly with explicit action metadata. |
| `Auto Agent` | Verified | `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/` | The retained bounded auto-policy run executed `AP Scan -> Beacon Sniffer -> Beacon Sniffer -> Passive CSI Summary -> Beacon Sniffer`, with `policy_reason` recorded at each cycle and scheduler windows retained in `windows_31.jsonl`. |

## Remaining Limits

| Action | Current State | Evidence |
| --- | --- | --- |
| ESP32 flagless firmware runtime | The flagless Flipper-UART image currently fails its Flipper-path smoke run with repeated `BROWN_OUT_RST` resets before normal Marauder replies are established, including the later lean-boot and TX-capped rebuilds. The `-DMARAUDER_DEBUG_USB_BOOT` Flipper-UART image remains the stable validated runtime for now. | `experiments/flipper_sd/devrun_2026-05-23_194315_APScan/`, `C:\fg\b_flipper_uart\esp32_marauder.ino.bin`, `C:\fg\b_flipper_uart_dbg\esp32_marauder.ino.bin` |

## Host Tooling Note

`tools/run_flippergotchi_action.py` now pulls `windows/windows_*.jsonl` in addition to logs,
telemetry, modules, and `start_debug.txt`. This was required to make scheduler-driven `Beacon`,
`Bench`, and `Auto` runs inspectable from the host side.
