# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit & numerical cross-check tests for R3 radio_kernel & R4 dsp/observation."""

from __future__ import annotations

import math
import pathlib
import sys
import unittest
import zlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
UNIFIED = ROOT / "firmware" / "esp32_firmware" / "unified"
sys.path.insert(0, str(ROOT / "analysis"))

import esp_sdr_iq  # noqa: E402
import esp_sdr_noise  # noqa: E402


def _radix2_fft(re: list[float], im: list[float]) -> tuple[list[float], list[float]]:
    """Mirror of components/dsp/fg_dsp.c::fg_dsp_radix2_fft."""
    n = len(re)
    re = list(re)
    im = list(im)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            re[i], re[j] = re[j], re[i]
            im[i], im[j] = im[j], im[i]
    length = 2
    while length <= n:
        ang = -2.0 * math.pi / length
        wlen_r, wlen_i = math.cos(ang), math.sin(ang)
        half = length >> 1
        for i in range(0, n, length):
            wr, wi = 1.0, 0.0
            for k in range(half):
                u = i + k
                v = u + half
                vr = re[v] * wr - im[v] * wi
                vi = re[v] * wi + im[v] * wr
                re[v] = re[u] - vr
                im[v] = im[u] - vi
                re[u] += vr
                im[u] += vi
                wr, wi = wr * wlen_r - wi * wlen_i, wr * wlen_i + wi * wlen_r
        length <<= 1
    return re, im


def _pack_rx_word(i_val: int, q_val: int) -> int:
    return ((i_val & 0x3FF) << 10) | (q_val & 0x3FF)


def _unpack_i(word: int) -> int:
    v = (word >> 10) & 0x3FF
    return v - 1024 if v >= 512 else v


def _unpack_q(word: int) -> int:
    v = word & 0x3FF
    return v - 1024 if v >= 512 else v


class TestR3RadioKernelContract(unittest.TestCase):
    def setUp(self) -> None:
        self.h = (UNIFIED / "components" / "radio_kernel" / "include" / "radio_kernel.h").read_text(encoding="utf-8")
        self.c = (UNIFIED / "components" / "radio_kernel" / "radio_kernel.c").read_text(encoding="utf-8")

    def test_states_and_versioned_ids_present(self) -> None:
        for state in ("SUBMITTED", "WAITING", "RUNNING", "COMPLETED", "FAILED", "CANCELED"):
            self.assertIn(f"RK_STATE_{state}", self.h)
        for fld in ("task_id", "session_id", "boot_id", "seq", "obs_id", "deadline_ms", "deadline_missed"):
            self.assertIn(fld, self.h)

    def test_static_bounded_table_and_counters(self) -> None:
        self.assertIn("RK_MAX_TASKS 16U", self.h)
        self.assertNotIn("malloc(", self.c)
        self.assertNotIn("calloc(", self.c)
        for ctr in (
            "admitted",
            "rejected",
            "completed",
            "failed",
            "canceled",
            "deadline_misses",
            "restoration_failures",
            "queue_depth",
            "queue_peak",
        ):
            self.assertIn(ctr, self.h)

    def test_admission_cancel_dup_and_selftest(self) -> None:
        for needle in (
            "radio_hal_get_status",
            "RADIO_OWNER_IDLE",
            "ESP_ERR_INVALID_STATE",
            "dup_rejected",
            "invalid_rejected",
            "cancel_ok",
            "deadline_miss_ok",
            "busy_rejected",
        ):
            self.assertIn(needle, self.c)


class TestR4DspAndObservation(unittest.TestCase):
    def test_dsp_fft_matches_esp_sdr_iq_analysis(self) -> None:
        """Verify fg_dsp radix-2 FFT & SNR math agrees with analysis/esp_sdr_iq.py."""
        n = 256
        tone_bin = 16
        win = [0.5 * (1.0 - math.cos(2.0 * math.pi * i / n)) for i in range(n)]
        re_in = [100.0 * math.cos(2.0 * math.pi * tone_bin * i / n) * win[i] for i in range(n)]
        im_in = [100.0 * math.sin(2.0 * math.pi * tone_bin * i / n) * win[i] for i in range(n)]

        re_c, im_c = _radix2_fft(re_in, im_in)
        cplx_ref = [complex(r, q) for r, q in zip(re_in, im_in)]
        ref = esp_sdr_iq.fft_radix2(cplx_ref)

        max_err = max(abs(complex(r, q) - z) for r, q, z in zip(re_c, im_c, ref))
        self.assertLess(max_err, 1e-10)

        half = n >> 1
        psd = [((re_c[(k + half) & (n - 1)] ** 2) + (im_c[(k + half) & (n - 1)] ** 2)) / (n * n) for k in range(n)]
        peak_bin = max(range(n), key=lambda k: psd[k])
        self.assertEqual(peak_bin, half + tone_bin)

        # Verify normalized passband/stopband bins match esp_sdr_noise.band_bins at 80 MS/s.
        pb_ref, sb_ref = esp_sdr_noise.band_bins(n, 80e6)
        pb_c = sorted((k + half) & (n - 1) for k in range(n) if abs(k - half) / n <= 0.125)
        sb_c = sorted((k + half) & (n - 1) for k in range(n) if 0.25 <= abs(k - half) / n <= 0.4375)
        self.assertEqual(pb_c, sorted(pb_ref))
        self.assertEqual(sb_c, sorted(sb_ref))

        stop = [psd[k] for k in range(n) if 0.25 <= abs(k - half) / n <= 0.4375]
        stop_mean = max(sum(stop) / len(stop), 1e-12)
        snr_db = 10.0 * math.log10(psd[peak_bin] / stop_mean)
        self.assertGreater(snr_db, 30.0)

    def test_iq_unpack_and_q_negated_wire_format(self) -> None:
        words = [_pack_rx_word(100, -40), _pack_rx_word(-200, 80), _pack_rx_word(511, 0), _pack_rx_word(0, -512)]
        self.assertEqual([(_unpack_i(w), _unpack_q(w)) for w in words], [(100, -40), (-200, 80), (511, 0), (0, -512)])
        iq8 = bytearray()
        for w in words:
            iv = max(-128, min(127, _unpack_i(w) >> 2))
            qv = max(-128, min(127, -(_unpack_q(w) >> 2)))
            iq8.extend([iv & 0xFF, qv & 0xFF])
        self.assertEqual(list(iq8[:4]), [25, 10, (-50) & 0xFF, (-20) & 0xFF])
        self.assertNotEqual(zlib.crc32(iq8) & 0xFFFFFFFF, 0)

    def test_obs_v1_schema_fields_complete(self) -> None:
        h = (UNIFIED / "components" / "observation" / "include" / "obs.h").read_text(encoding="utf-8")
        c = (UNIFIED / "components" / "observation" / "obs.c").read_text(encoding="utf-8")
        for fld in (
            "obs_id",
            "boot_id",
            "task_id",
            "source_kind",
            "ts_us",
            "freq_mhz",
            "bw_khz",
            "sample_rate_hz",
            "gain_mode",
            "gain_code",
            "power_val",
            "power_unit",
            "snr_val",
            "freq_err_hz",
            "clipping_pct",
            "capture_us",
            "requested_us",
            "coverage_pct",
            "calibration",
            "valid",
            "crc32",
        ):
            self.assertIn(fld, h)
            self.assertIn(f"{fld}=", c)

    def test_dsp_deduped_and_commands_wired(self) -> None:
        sdr_c = (UNIFIED / "components" / "sdr_rx" / "sdr_rx.c").read_text(encoding="utf-8")
        fc_c = (UNIFIED / "components" / "flipper_compat" / "flipper_compat.c").read_text(encoding="utf-8")
        main_c = (UNIFIED / "main" / "app_main.c").read_text(encoding="utf-8")
        self.assertIn("fg_dsp_iq_stats", sdr_c)
        self.assertIn("fg_dsp_radix2_fft", fc_c)
        self.assertIn("fg_dsp_pack_iq8", fc_c)
        self.assertNotIn("fc_radix2_fft", fc_c)
        for cmd in ("UTASK", "UTASK_SELFTEST", "UDSP_SELFTEST", "UOBS", "UOBS_SELFTEST", "UINFO", "UCYCLE"):
            self.assertIn(f'"{cmd}"', main_c)

    def test_zero_tx_symbols_and_guard_assertions(self) -> None:
        forbidden = (
            "esp_wifi_80211_tx",
            "esp_sdr_dac_",
            "esp_sdr_tx_",
        )
        sdr_tx_only = ("force_tx_gain", "rom_pbus_xpd_tx_on")
        for path in UNIFIED.rglob("*.c"):
            text = path.read_text(encoding="utf-8")
            for sym in forbidden:
                self.assertNotIn(sym, text, f"forbidden TX symbol {sym} in {path}")
            for sym in sdr_tx_only:
                if sym in text:
                    self.assertEqual(path.name, "sdr_tx.c", f"{sym} only allowed in sdr_tx.c, found in {path}")
                    self.assertIn("CONFIG_FG_LAB_SDR_TX_ENABLE", text)
                    self.assertIn("fg_tx_gate_check(FG_TX_SCOPE_SDR_TX)", text)
            if "esp_wifi_connect" in text:
                self.assertIn("CONFIG_FG_LAB_TX_ENABLE", text)
                self.assertIn("fg_tx_gate_check(", text)
        ld = (UNIFIED / "components" / "sdr_rx" / "radio_guard.ld").read_text(encoding="utf-8")
        self.assertIn("_iram_end <= 0x403a0000", ld)
        self.assertIn("_data_end <= 0x3fcb0000", ld)
        self.assertIn("_bss_end <= 0x3fcb0000", ld)


if __name__ == "__main__":
    unittest.main()
