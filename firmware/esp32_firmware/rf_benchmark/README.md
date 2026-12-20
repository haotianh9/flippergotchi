# RF benchmark firmware (ESP32-S2 / ESP32-S3)

Shared **passive** Wi-Fi receive benchmark for campaign E05–E10
([`docs/rf_characterization_campaign.md`](../../../docs/rf_characterization_campaign.md)).
It never associates, never joins a network and never transmits. It puts the radio in
promiscuous receive mode on one channel and counts frames/RSSI for a fixed window.

## Build

```powershell
powershell -ExecutionPolicy Bypass -File tools/build_rf_benchmark.ps1
```

This compiles both targets with Arduino ESP32 core 2.0.11:

- S2: `esp32:esp32:esp32s2:CDCOnBoot=cdc,UploadMode=cdc,FlashSize=4M,PartitionScheme=min_spiffs`
- S3: `esp32:esp32:esp32s3:CDCOnBoot=cdc,USBMode=hwcdc,UploadMode=default,FlashSize=4M,PartitionScheme=min_spiffs`

Flashing requires explicit user approval (`AGENTS.md`). Console I/O is on the native USB
CDC port at 115200 baud.

## Line protocol

| Command | Reply |
| --- | --- |
| `RBINFO` | `RBINFO CHIP:<ESP32S2\|ESP32S3> FW:rf-benchmark-1 PROTO:1 MODE:rx` |
| `RBCAPS` | `RBCAPS CHIP:<chip> WIFI:1 PROMISC:1 CSI:0 CHANNELS:1-14` |
| `RBSTART channel=<1-14> duration_ms=<100-3600000>` | `RBSTARTED CHANNEL:<ch> DURATION_MS:<ms>` or `RBERR BUSY\|ARG` |
| `RBSTAT` | `RBSTAT STATE:<IDLE\|RUNNING\|DONE> CHANNEL:.. ELAPSED_MS:.. DURATION_MS:.. FRAMES:.. MGMT:.. RSSI_MIN:.. RSSI_MAX:.. RSSI_SUM:.. CSI_FRAMES:..` |
| `RBHIST` | `RBHIST N:101 BINS:<c0>,...,<c100>` (bin `i` = RSSI `-100+i` dBm) |
| `RBSTOP` | `RBSTAT ...` with state `DONE` |
| `RBRESET` | `RBRESET OK` |
| `RBHELP` | command list |

When a run finishes on its own the firmware prints one asynchronous line:

```text
RBDONE CHANNEL:<ch> ELAPSED_MS:<ms> FRAMES:<n>
```

## Notes and limits

- `CSI:0`: CSI capture is not enabled in this first version; E10 remains open.
- RSSI is the driver-reported per-frame value in dBm; it is **not** calibrated input power.
  Do not present it as absolute sensitivity.
- `RBHIST` is binned at 1 dBm over -100..0 dBm; the host computes median/MAD from it.
- The radio is only in promiscuous mode while a run is active; `RBSTOP`/`RBRESET`/window end
  disables promiscuous receive.
- Host driver: `tools/rf_benchmark_runner.py` (writes sanitized `rf-bench-v1` manifests).
