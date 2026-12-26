# R0 offline baseline — NoModem S3 image size and fixed-memory headroom (2026-12-20)

Companion: [`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md) §8.10–8.11.
This is **evidence collection only**. No S3 hardware was used, no firmware was flashed, and no
Wi-Fi/SDR coexistence or common-SDK build was performed.

## Provenance

| Item | Value |
| --- | --- |
| Source tree | `C:/fg/NoModem` @ `c47d28d` (same commit as `vendor/NoModem` pin) |
| ESP-IDF | v6.1.1 at `C:/fg/esp-idf` |
| Builds | pre-existing `apps/cell_scan/build` and `apps/lte_sockets/build`, built 2026-12-19 |
| Measurement | `idf.py size`, `gen_esp32part.py --verify`, linker `.map`, `sha256sum` on 2026-12-20 |
| Host | Windows, PowerShell, `IDF_PATH=C:/fg/esp-idf`, `IDF_TOOLS_PATH=C:/fg/espressif` |

`lte_sockets` was built with `LTE_SOCKETS_LAB=1` against the **example** cell and placeholder
SoftSIM, as recorded in `C:/fg/NoModem/SETUP_REPORT.md`. The image exists; no SIM was loaded and
no transmission happened.

## Flash image and partition measurements

| Image | App `.bin` | `idf.py size` total | Flash code | Flash data | DIRAM used | DIRAM total | App partition |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `cell_scan` (RX-only) | 327,104 B | 326,994 B | 175,640 B | 80,464 B | 94,166 B (27.55%) | 341,760 B | 4032 KiB factory @0x10000 |
| `lte_sockets` (lab-configured, TX-capable image) | 566,304 B | 566,186 B | 369,288 B | 119,272 B | 113,510 B (33.21%) | 341,760 B | 3840 KiB factory @0x10000 + 192 KiB `prach` @0x3d0000 |

SHA-256: `cell_scan.bin` `98a0437f70f263b109f15887a58478464f6e3d970bb89fbd07ed42b3cf9e2fb4`,
`lte_sockets.bin` `367ad887e20a686f6ff4b306579d483b3cf9f07fbd86418886d57b0493d5dfdb`.

Combined flash arithmetic only (not a merged build):

| Pair | Sum | Fits 1,920 KiB app partition? |
| --- | ---: | --- |
| Marauder (1,001,408 B) + ESP-SDR bridge (649,312 B) | 1,650,720 B | yes, 1,966,080 B capacity |
| Marauder + `lte_sockets` | 1,567,712 B | yes |
| ESP-SDR bridge + `lte_sockets` | 1,215,616 B | yes |

This remains a fallback measurement for dual-partition baselines, not the Radio OS architecture.

## Fixed RF memory headroom (linker map)

Both NoModem S3 builds use `dram0_0_seg` / `iram0_0_seg` at `0x3fc88000` / `0x40378000`, length
`0x53700`, and carry the same linker assertions:

```text
ASSERT ((_iram_end <= 0x403a0000), esp_sdr: IRAM alias reaches the radio dump banks)
ASSERT ((_data_end <= 0x3fcb0000), esp_sdr: .data reaches the radio dump banks)
ASSERT ((_bss_end  <= 0x3fcb0000), esp_sdr: .bss reaches the radio dump banks)
```

| Build | `_data_end` | `_bss_end` | `_iram_end` | `.data` → guard | `.bss` → guard | IRAM → guard |
| --- | --- | --- | --- | ---: | ---: | ---: |
| `cell_scan` | `0x3fc995cf` | `0x3fc9f0e0` | `0x40385000` | 92,721 B | 69,408 B | 110,592 B |
| `lte_sockets` | `0x3fc9afcf` | `0x3fca3c20` | `0x40385f00` | 86,065 B | 50,144 B | 106,752 B |

The 192 KiB region `0x3fcb0000..0x3fce0000` is reserved with `SOC_RESERVE_MEMORY_REGION` and
enforced at link time; it cannot be recovered from the heap. The tightest observed margin is the
`lte_sockets` `.bss` headroom of **50,144 B**. A merged image must additionally fit Marauder/Wi-Fi
buffers and FreeRTOS stacks inside that margin or move them below the guard. The margin is a
measured property of these two builds, **not** a proof that a merged image fits.

## What is still unknown

- IDF 6.1.1 hosting the Arduino Core as a component — untested.
- Merged static layout with both guard regions and Wi-Fi buffers — untested.
- Raw ADC/Wi-Fi coexistence on real hardware — untested.
- S3 hardware bring-up — blocked this session: the newly attached USB device enumerated as
  `USB\VID_0000&PID_0003` with `CM_PROB_FAILED_POST_START` ("configuration descriptor request
  failed"); no valid COM port was exposed. The earlier S3 board's NoModem console uses only
  USB-Serial-JTAG, not the CH343 UART0 bridge.

## Reproduction

```powershell
$env:IDF_TOOLS_PATH='C:\fg\espressif'; $env:IDF_PATH='C:\fg\esp-idf'
. C:\fg\esp-idf\export.ps1
$env:IDF_PATH='C:/fg/esp-idf'; $env:HOME='[local path withheld]'; $env:CCACHE_DISABLE='1'
idf.py -C 'C:/fg/NoModem/apps/cell_scan' -B 'C:/fg/NoModem/apps/cell_scan/build' --no-ccache -DCCACHE_ENABLE=OFF size
idf.py -C 'C:/fg/NoModem/apps/lte_sockets' -B 'C:/fg/NoModem/apps/lte_sockets/build' --no-ccache -DCCACHE_ENABLE=OFF size
python C:/fg/esp-idf/components/partition_table/gen_esp32part.py --verify <partition-table.bin>
```
