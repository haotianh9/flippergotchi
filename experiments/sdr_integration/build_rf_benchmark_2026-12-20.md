# RF benchmark firmware build — offline evidence (2026-12-20)

Companion: [`docs/rf_characterization_campaign.md`](../../docs/rf_characterization_campaign.md) E04,
[`firmware/esp32_firmware/rf_benchmark/`](../../firmware/esp32_firmware/rf_benchmark/README.md).
**Build only:** nothing was flashed, no board was connected, no measurement was taken.

## Result

Shared passive Wi-Fi benchmark firmware compiled for both targets with the installed
Arduino ESP32 core `2.0.11` via `tools/build_rf_benchmark.ps1` (warnings-all clean).

| Target | FQBN | App `.bin` | Flash use | Global RAM | SHA-256 |
| --- | --- | ---: | --- | --- | --- |
| ESP32-S2 | `esp32:esp32:esp32s2:CDCOnBoot=cdc,UploadMode=cdc,FlashSize=4M,PartitionScheme=min_spiffs` | 678,512 B | 678,154 B / 1,966,080 B (34%) | 49,664 B (15%) | `8859280134b1fc983ef446a65753e334530b6afe9c555a120f2580a0d0b63c09` |
| ESP32-S3 | `esp32:esp32:esp32s3:CDCOnBoot=cdc,USBMode=hwcdc,UploadMode=default,FlashSize=4M,PartitionScheme=min_spiffs` | 671,616 B | 671,257 B / 1,966,080 B (34%) | 43,068 B (13%) | `faffd9fd938f6aa79e92077246d289d4f6bbf53cbb999d3bd57fec415fc00d14` |

Build artifacts are outside the repo under `C:\fg\b_rf_bench_s2` and `C:\fg\b_rf_bench_s3`.

## Tool mechanics validated offline

`tools/rf_benchmark_runner.py --simulate` produced two `rf-bench-v1` manifests per board,
clearly marked `SIMULATED — not a measurement`. `analysis/analyze_rf_benchmark.py` and
`analysis/compare_rf_boards.py` consumed them and emitted summary JSON/Markdown plus an SVG.
This validates the data path only; simulated values are **not** RF evidence and were written
under ignored `tmp/`, not committed.

## Protocol scope

- Passive promiscuous receive only; no association, no network join, no transmit.
- `CSI:0`; E10 CSI quality is not implemented in this version.
- Host-side runner computes median/MAD from the 101-bin RSSI histogram and records frame counts,
  RSSI min/max/mean, elapsed time and CSI=0.

## Next gates

- Flash S2/S3 benchmark firmware only with explicit user approval.
- Verify `RBINFO`/`RBCAPS` on both boards (E01–E03) before running E05.
- Run E05 common-source reception at fixed channel/distance/orientation with five repeats.
