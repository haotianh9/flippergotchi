# Live `unified-r9-3` Clean-Room S3 SDR DAC TX, Auto-TX Policy & Two-Board Trials (2026-12-26)

Status: **PASS (with 2 tooling/bench findings)** — Zero-touch `230400` flash (`6d681bca...`, 3/3 hashes verified); **`USDR_TX_CAPS` + `USDR_TX_SELFTEST ok=1`**; **`stopscan` preserves `lab_auto`**; **5/5 fail-closed rejects** (disarmed, wrong-scope, `4000`/`5180 MHz` HW limit, `2140 MHz` unshielded OOB, `gain=7`); **5/5 live `2437 MHz gain=0` waveforms** (`cw`, `twotone`, `bpsk`, `lte_pss`, `nr_pss`, all `pll_ok=1 guard_ok=1`); **`test_unified_r9.py --require-cell-e2e --restore-auto` 14/14 PASS (`boot_auto_arm: true`)**; **`test_unified_r7.py --cell --lab-tx` 14/14 PASS**; **5/5 native Flipper `SDRTx` actions (`session_585..589.log`, `0` drops, `0` parser errors)**; live two-board `S3 -> S2` (`COM11`, `S2SDR 6`) ran `11/11` `SPEC` + `186/186` `CAP16` TX bursts cleanly on open-bench CH6 (`2437 MHz gain=0`).

> Open-bench safety & sanitization note: Live RF emission occurred **exclusively** at `2437 MHz` (`2.4 GHz` ISM) at the weakest ladder setting (`gain=0`). Out-of-ISM (`4000`, `5180`, `2140 shielded=0`) and `gain=7` commands were exercised **strictly as fail-closed rejections**. All raw serial transcripts remain under gitignored `tmp/runs/2026-12-s3-unified/r9_3_sdr_tx_2026-12-26/`. Zero SSIDs, BSSIDs, MACs, passphrases, or raw IQ payloads appear in this report.

## 1. Builds, Packaging, SD Sync & Zero-Touch Flash (`unified-r9-3`)

| Artifact | Size (B) | SHA-256 | Boot TX Policy |
|---|---:|---|---|
| Field `C:\fg\b_unified_s3_r9_ble\unified_r2.bin` | `861,168` | `a205163839681a4728bc2a0110dbcda80943422efb2595885e15822e59ccb0ed` | `CONFIG_FG_LAB_TX_ENABLE=y`, `CONFIG_FG_LAB_SDR_TX_ENABLE=y`, `auto_tx=0` (**boots DISARMED**) |
| Lab `C:\fg\b_unified_s3_r9_lab\unified_r2.bin` | `864,816` | `6d681bca7eddb50deb9eeae0e406fe8c42f94b842f14cf2271932ead109f40e1` | `CONFIG_FG_LAB_TX_ENABLE=y`, `CONFIG_FG_LAB_SDR_TX_ENABLE=y`, `CONFIG_FG_LAB_TX_AUTO_ARM=y` (`auto_tx=1`, **boots AUTO-ARMED**) |
| Flipper FAP `firmware/flipper_app/dist/flippergotchi.fap` | `141,456` | `493659A4C03A01CFEDC043E7CCEF26A0C5CCC55156A8AC8C532FE07BC83FB195` | MD5 `48f7d6ab62b191fd5a4148863b05651b`, `Target: 7, API: 87.1` (`SDRTx` + `FGSDR TX` parser) |
| ESP-SDR restore `release/esp_flasher/flippergotchi_s3_espsdr/Firmware.bin` | `675,056` | `d0b40288c049f69ae9c121b3aaea02a1507d4f7b89431a095c3ad484d29f9a49` | Untouched |

- **Bundle (`release/esp_flasher/flippergotchi_s3_unified/manifest.json`):** `"firmware_version": "unified-r9-3 (lab_tx=1)"`, `Firmware.bin=6d681bca...`, `flipper_fap=493659a4...` (`141,456 B`).
- **SD sync (`tools/push_unified_s3_to_flipper.py --port COM5`):** **6/6 MD5 verified** (`flippergotchi.fap` `48f7d6ab62b191fd5a4148863b05651b`, `Firmware.bin` `e7b40a79...`, `manifest.json` `63083546...`, `bootloader.bin` `dfe88cc1...`, `partitions.bin` `ce84da71...`, `README.txt` `18df7f4e...`).
- **Flash (`tools/flash_s3_via_flipper.py --port COM5 --method bridge --mode full --baud 230400`, `flash_r9_3_lab_230400.log`):**
  - `FLASH_RC=0` (total command `56 s`, zero physical `RST` tap), **3/3 `Hash of data verified.`**: `0x0` `18,832 B` (`0.9 s`), `0x8000` `3,072 B` (`0.0 s`), `0x10000` `864,816 B` (`29.9 s`, `231.3 kbit/s`).
  - Live boot: `UINFO fw=unified-r9-3 target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 sdr_tx=1 auto_tx=1 ble=1 sdr_bank=0x3fcb0000-0x3fce0000 sdr_max_samples=16380 rates=80,40,16 gain_max=82 boot_reason=WDT boot_id=dd69cbfd uptime_ms=2014`.
  - Capabilities: `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE`.
- **ESP32-S2 enumeration:** Present on **`COM11`** (`VID_303A:PID_0002`), responds **`S2SDR 6 burst 12284`**.

## 2. Physical 4G LTE / 5G NR Coverage & Hardware Limit (`1842–2700 MHz`)

- `USDR_TX_CAPS`: `enabled=1 freq_min_mhz=1842 freq_max_mhz=2700 ism_min_mhz=2402 ism_max_mhz=2480 ism_max_gain=6 oob_max_gain=3 max_samples=16380 max_bursts=200 max_total_us=100000 bands_4ghz_5ghz_hw_supported=0 rates=40,80 waveforms=cw,twotone,bpsk,lte_pss,nr_pss`.
- **silicon coverage:** Consistent with upstream ESP-SDR `NoModem` and `newmodem` studies, the ESP32-S3 RFPLL locks only across **`1842–2700 MHz`** (using the 5/6 LO divider below `2210 MHz`), which covers **mid-band FDD/TDD 4G LTE and 5G NR bands inside `1842–2700 MHz`** (e.g., B3/n3 ~1845–1870, B1/n1 ~2120–2160, B40/n40 ~2320–2350, B7/n7 ~2630–2660 MHz — OOB TX requires a shielded fixture, `shielded=1`, `gain<=3`). **4 GHz and 5 GHz bands (`>2700 MHz`, e.g., `4000 MHz`, `5180 MHz`, n77/n78/n79, 5 GHz Wi-Fi) are physically unsupported by ESP32-S3 RF silicon** and fail closed with `step=freq_hw_limit`.

## 3. Clean-Room SDR DAC TX Gate, Rejects & 5 Waveforms (`r9_3_tx_transcript.log`)

- `USDR_TX_SELFTEST`: **`ok=1 pack_ok=1 waveforms_ok=1 disarmed_rejected=1 oob_unshielded_rejected=1 hw_limit_4g_rejected=1 hw_limit_5g_rejected=1 gain_cap_rejected=1`**.
- **Auto-arm & routine `stopscan`:** `UTX_ARM confirm=1 auto=1` -> `UTX_STATUS armed=1 auto_arm=1 scope=all reason=lab_auto` -> `USDR_TX freq=2437 wf=cw tone_khz=1000 gain=0 bursts=10` (`ok=1`, `pll_ok=1`, `crc32=9e37a402`, `tx_us=546`, `guard_ok=1`) -> `stopscan` (`DONE STATUS:OK`) -> `UTX_STATUS` **stays `armed=1 auto_arm=1 reason=lab_auto`**! Manual `UTX_DISARM` -> `armed=0 auto_arm=0 reason=manual`.

| Test | Command | Result |
|---|---|---|
| Disarmed (`U*`) | `USDR_TX freq=2437 wf=cw gain=0 bursts=10` | `ok=0 step=tx_gate err=259 guard_ok=1` |
| Disarmed (Flipper) | `fgsdr tx 2437 cw 0 10` | `FGSDR TX ERR TX_DISARMED` |
| 4 GHz HW limit | `USDR_TX freq=4000 wf=cw gain=0 bursts=10` | `ok=0 step=freq_hw_limit err=262 guard_ok=1` |
| 5 GHz HW limit | `USDR_TX freq=5180 wf=cw gain=0 bursts=10` | `ok=0 step=freq_hw_limit err=262 guard_ok=1` |
| Unshielded OOB | `USDR_TX freq=2140 wf=cw gain=0 bursts=10 shielded=0` | `ok=0 step=shielded_required err=259 guard_ok=1` |
| Gain cap | `USDR_TX freq=2437 wf=cw gain=7 bursts=10` | `ok=0 step=gain_limit err=258 guard_ok=1` |
| Live `cw` | `USDR_TX freq=2437 wf=cw tone_khz=1000 gain=0 bursts=20` | **`ok=1 bursts_done=20 pll_ok=1 crc32=9e37a402 tx_us=1082 guard_ok=1`** |
| Live `twotone` | `USDR_TX freq=2437 wf=twotone tone_khz=1000 gain=0 bursts=20` | **`ok=1 bursts_done=20 pll_ok=1 crc32=de0f5766 tx_us=1082 guard_ok=1`** |
| Live `bpsk` | `USDR_TX freq=2437 wf=bpsk tone_khz=1000 gain=0 bursts=20` | **`ok=1 bursts_done=20 pll_ok=1 crc32=fb239d32 tx_us=1084 guard_ok=1`** |
| Live `lte_pss` | `USDR_TX freq=2437 wf=lte_pss tone_khz=1000 gain=0 bursts=20` | **`ok=1 bursts_done=20 pll_ok=1 crc32=e6a6c88b tx_us=1085 guard_ok=1`** |
| Live `nr_pss` | `USDR_TX freq=2437 wf=nr_pss tone_khz=1000 gain=0 bursts=20` | **`ok=1 bursts_done=20 pll_ok=1 crc32=dd6282cc tx_us=1083 guard_ok=1`** |

- **`tools/test_sdr_tx_trial.py --port COM5 --s2-port COM11` (`sdr_tx_two_board.json`):** **10/11 checks true** — all 10 S3 checks pass (incl. all 5 waveforms + `post_tx_disarm_and_restore`); only `two_board_rf_delta` returned `0.0` due to the runner's non-concurrent `SPEC 2437 256 16` call (not valid on `S2SDR 6`, see §4 & §6).

## 4. Concurrent Two-Board S3 TX -> S2 RX Trial (`2437 MHz`, `+2 MHz` CW, `gain=0`, `COM11`)

Saved in `tmp/runs/2026-12-s3-unified/r9_3_sdr_tx_2026-12-26/two_board_rf_proof.json` (S3 `rate=40 MS/s`, `4096` samples, `bursts=200` repeated concurrently while S2 received at `2437 MHz`, `16 MS/s`, `GAIN MANUAL 40`):

| S2 RX Mode | S3 TX Calls (OK) | Baseline (`+2 MHz` / `-2 MHz` / noise) | TX-ON (`+2 MHz` / `-2 MHz` / noise) | TX-OFF (`+2 MHz` / `-2 MHz` / noise) | Delta (`+2 MHz` / `-2 MHz`) |
|---|---|---|---|---|---|
| `SPEC` max (`256` bins, `0` drops) | `11 / 11` | `139` / `139` / `20` codes (`715` frames) | `141` / `144` / `20` codes (`1,189` frames) | `139` / `145` / `20` codes (`714` frames) | **`+2.0` / `+5.0` codes** |
| `CAP16` FFT (`4096` smp, `100%` CRC32) | `186 / 186` | `45.58` / `41.34` / `-6.74` dB (`16/16`) | `46.99` / `45.93` / `-6.64` dB (`32/32`) | `35.22` / `35.41` / `-6.97` dB (`16/16`) | **`+1.40` / `+4.58` dB** |

- **RF interpretation:** All `197/197` concurrent S3 DAC TX calls succeeded with zero hangs, faults, or S2 drops. At the weakest open-bench `gain=0` setting on **active Wi-Fi Channel 6 (`2437 MHz`)**, strong ambient Wi-Fi bursts (`139`–`145` codes, `35`–`47 dB`) dominate the max-hold spectrum, leaving only a modest `+1.4` to `+4.6 dB` delta. A clean high-SNR CW peak demonstration requires either a shielded coax fixture or a quiet ISM channel (outside active CH6 traffic, subject to test policy).

## 5. `r9` / `r7` Regressions & 5/5 Native Flipper Zero `SDRTx` Proof

- **`tools/test_unified_r9.py --port COM6 --require-cell-e2e --restore-auto` (`r9_3_live.json`):** **`R9_RC=0`, `passed: true` (14/14 checks, `failures: []`, `boot_auto_arm: true`, `fgscan_active_result_count: 17`, `uble_adv_ok_count: 2`, `lte_e2e_count: 1`, `nr_e2e_count: 1`, `cell_sweep_count: 2`, `join_tx_disarmed_count: 1`, `ramp_hits_total: 0`)**.
- **`tools/test_unified_r7.py --port COM6 --cell --lab-tx` (`r7_live.json`):** **`R7_RC=0`, `passed: true` (14/14 checks, `failures: []`, `boot_ids: ["dd69cbfd"]`, `ramp_hits: 0`, `ucycle_count: 1`, `cell_sum_count: 2`, `cell_selftest_count: 1`)**.
- **5/5 Native Flipper Zero `SDRTx` Actions on `COM5` (`flipper_native/`, `0` drops, `0` parse errors):**

| # | Tag | Action | Session | Drops / PerR | Result |
|---:|---|---|---|---|---|
| 1 | `auto_tx` | `SDRTx` | `session_585.log` | `0 / 0` | **PASS:** **`FGSDR TX FREQ:2437 WF:cw GAIN:0 BURSTS:20 PLL:1 TX_US:1085`**, `DONE STATUS:OK` |
| 2 | `disarm` | `LabDisarm` | `session_586.log` | `0 / 0` | **PASS:** `FGCAP` -> `FGLAB DISARMED`, `DONE STATUS:OK` |
| 3 | `disarmed_tx` | `SDRTx` | `session_587.log` | `0 / 0` | **PASS:** **`FGSDR TX ERR TX_DISARMED`**, `DONE STATUS:OK` |
| 4 | `arm_30s` | `LabArm` | `session_588.log` | `0 / 0` | **PASS:** `FGCAP` -> `FGLAB ARMED SCOPE:all MS:30000`, `DONE STATUS:OK` |
| 5 | `armed_tx` | `SDRTx` | `session_589.log` | `0 / 0` | **PASS:** **`FGSDR TX FREQ:2437 WF:cw GAIN:0 BURSTS:20 PLL:1 TX_US:1090`**, `DONE STATUS:OK` |

<a name="6-two-honest-minor-findings-for-follow-up"></a>

## 6. Two Minor Findings for Follow-Up

1. **`sdr_tx_selftest()` clears `auto_arm`:** Verified live on `COM6` — before `USDR_TX_SELFTEST`: `armed=1 auto_arm=1 reason=lab_auto`; immediately after: `armed=0 auto_arm=0 reason=selftest`. Unlike `fg_tx_gate_selftest()`, `sdr_tx_selftest()` does not save/restore the prior gate state.
2. **`tools/test_sdr_tx_trial.py` `_s2_spec_peak()`:** Sends sequential `SPEC 2437 256 16` (invalid args on `S2SDR 6`, which expects `FREQ 2437` + `SPEC <ms> 1 1 <det> <rate_code> <bins>` overlapped concurrently with S3 TX).

Port state at completion: `COM5` closed cleanly back to single-CDC idle (`0483:5740`); `COM11` S2 idle (`303A:0002`, `S2SDR 6`); ESP32-S3 left on `unified-r9-3` Lab (`6d681bca...`, `armed=1 auto_arm=1 scope=all reason=lab_auto`).
