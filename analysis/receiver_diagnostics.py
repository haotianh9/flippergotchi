#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Space Observatory P0 Receiver Diagnostics (R01-R09), Clean-Room BLE 1M GFSK
Raw-IQ Decoder (SO-02), UTC Clock Verification (SO-03), and Sprint 6 WP2
Sampling Phase Efficiency Evaluator.

Original FlipperGotchi host DSP & diagnostics module (LicenseRef-MITNC-1.0).
Zero third-party GPL/AGPL code is copied or imported. BLE 1M PHY framing,
Gaussian pulse shaping (BT=0.5, h=0.5), 7-bit channel whitening (x^7+x^4+1),
and 24-bit advertising CRC (init=0x555555, poly=0x00065B) are implemented
clean-room from the public Bluetooth Core Specification (Vol 6, Part A & B).

Optional cross-checking against an external checkout of
``esp32-space-observatory`` runs strictly as a black-box subprocess on binary
files and skips cleanly (``status="skipped_upstream_absent"``) when absent.

Works in pure Python (stdlib-only) and automatically accelerates inner kernels
with NumPy when installed.
"""

from __future__ import annotations

import cmath
import datetime as dt
import hashlib
import json
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_DIR = Path(__file__).resolve().parent
TOOLS_DIR = ROOT / "tools"
for _p in (ANALYSIS_DIR, TOOLS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import s3_iq_capture as s3cap  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402

try:
    import numpy as _np  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - stdlib-only CI path
    _np = None

HAS_NUMPY: bool = _np is not None

SCHEMA_VERSION = "fg-rx-diag-v1"
BLE_DECODE_SCHEMA = "fg-ble-1m-iq-v1"
WP2_EFFICIENCY_SCHEMA = "fg-wp2-sampling-efficiency-v1"

DEFAULT_SPACE_OBS_DIR = Path(r"C:\fg\space-observatory")
DEFAULT_SAMPLE_RATE_HZ: float = 16_000_000.0
DEFAULT_BURST_SAMPLES: int = 16_380

# Bluetooth Core Spec Vol 6, Part A & B constants (public standard).
BLE_SYMBOL_RATE_HZ: float = 1_000_000.0
BLE_GFSK_BT: float = 0.5
BLE_GFSK_MOD_INDEX: float = 0.5
BLE_ADV_ACCESS_ADDRESS: int = 0x8E89BED6
BLE_CRC24_INIT: int = 0x555555
BLE_CRC24_POLY: int = 0x00065B
BLE_ADV_CHANNELS: tuple[int, ...] = (37, 38, 39)
BLE_PDU_TYPE_NAMES: dict[int, str] = {
    0: "ADV_IND",
    1: "ADV_DIRECT_IND",
    2: "ADV_NONCONN_IND",
    3: "SCAN_REQ",
    4: "SCAN_RSP",
    5: "CONNECT_IND",
    6: "ADV_SCAN_IND",
    7: "ADV_EXT_IND",
}
BLE_PDU_TYPES_WITH_ADVA: frozenset[int] = frozenset({0, 1, 2, 4, 6})

ALL_DIAGNOSTIC_IDS: tuple[str, ...] = (
    "R01",
    "R02",
    "R03",
    "R04",
    "R05",
    "R06",
    "R07",
    "R08",
    "R09",
    "WP2",
)

_GFSK_PULSE_CACHE: dict[tuple[int, float, int], list[float]] = {}
_BLE_LPF_CACHE: dict[tuple[int, float, float], list[float]] = {}


def _want_numpy(use_numpy: bool | None) -> bool:
    if use_numpy is None:
        return HAS_NUMPY
    return bool(use_numpy and HAS_NUMPY)


def _median(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    s = sorted(float(v) for v in values)
    m = len(s)
    mid = m // 2
    if m % 2 == 1:
        return s[mid]
    return 0.5 * (s[mid - 1] + s[mid])


def _mean(values: Sequence[float]) -> float:
    return (sum(float(v) for v in values) / len(values)) if values else 0.0


def _std(values: Sequence[float]) -> float:
    if len(values) <= 1:
        return 0.0
    m = _mean(values)
    var = sum((float(v) - m) ** 2 for v in values) / len(values)
    return math.sqrt(max(0.0, var))


def _linear_fit(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float, float]:
    """Centered OLS fit y = slope * x + intercept; returns (slope, intercept, rmse)."""
    n = len(xs)
    if n == 0 or len(ys) != n:
        raise ValueError("xs and ys must be non-empty and equal length")
    if n == 1:
        return 0.0, float(ys[0]), 0.0
    xm = _mean(xs)
    ym = _mean(ys)
    dx = [float(x) - xm for x in xs]
    dy = [float(y) - ym for y in ys]
    sxx = sum(v * v for v in dx)
    if sxx <= 1e-18:
        slope = 0.0
    else:
        slope = sum(a * b for a, b in zip(dx, dy)) / sxx
    intercept = ym - slope * xm
    rmse = math.sqrt(
        sum((float(y) - (ym + slope * (float(x) - xm))) ** 2 for x, y in zip(xs, ys)) / n
    )
    return slope, intercept, rmse


# =====================================================================
# SO-02: Clean-Room MITNC-1.0 BLE 1M GFSK Physical-Layer Codec
# =====================================================================


def ble_channel_freq_mhz(channel: int) -> float:
    """Return Bluetooth LE RF center frequency in MHz for logical channel 0..39."""
    ch = int(channel)
    if ch == 37:
        return 2402.0
    if ch == 38:
        return 2426.0
    if ch == 39:
        return 2480.0
    if 0 <= ch <= 10:
        return 2404.0 + 2.0 * ch
    if 11 <= ch <= 36:
        return 2428.0 + 2.0 * (ch - 11)
    raise ValueError(f"BLE channel must be in 0..39, got {channel!r}")


def ble_bytes_to_bits_lsb(data: bytes) -> list[int]:
    """Unpack bytes into on-air LSB-first bit list."""
    out: list[int] = []
    for byte in data:
        for i in range(8):
            out.append((byte >> i) & 1)
    return out


def ble_bits_lsb_to_bytes(bits: Sequence[int]) -> bytes:
    """Pack an LSB-first bit sequence (length multiple of 8) into bytes."""
    if len(bits) % 8 != 0:
        raise ValueError(f"bit length {len(bits)} must be a multiple of 8")
    out = bytearray(len(bits) // 8)
    for byte_idx in range(len(out)):
        acc = 0
        base = byte_idx * 8
        for i in range(8):
            if bits[base + i] & 1:
                acc |= 1 << i
        out[byte_idx] = acc
    return bytes(out)


def ble_crc24_bits(
    pdu_bits: Sequence[int],
    *,
    init: int = BLE_CRC24_INIT,
    poly: int = BLE_CRC24_POLY,
) -> list[int]:
    """Compute Bluetooth LE 24-bit CRC on unwhitened PDU bits (Vol 6, Part B, §3.1.1).

    Position 0 holds LSB of ``init``, position 23 holds MSB of ``init``.
    Transmitted order is position 23 down to position 0 (MSB first).
    """
    lfsr = int(init) & 0xFFFFFF
    tap_poly = int(poly) & 0xFFFFFF
    for bit in pdu_bits:
        fb = ((lfsr >> 23) & 1) ^ (int(bit) & 1)
        lfsr = (lfsr << 1) & 0xFFFFFF
        if fb:
            lfsr ^= tap_poly
    return [(lfsr >> (23 - k)) & 1 for k in range(24)]


def ble_crc24_hex_from_bits(crc_bits: Sequence[int]) -> str:
    """Format 24 transmitted CRC bits (pos 23..0) as a 6-character lowercase hex value."""
    val = 0
    for b in crc_bits[:24]:
        val = (val << 1) | (int(b) & 1)
    return f"{val:06x}"


def ble_whiten_bits(bits: Sequence[int], channel: int) -> list[int]:
    """Apply Bluetooth LE 7-bit data whitening/de-whitening ``x^7 + x^4 + 1`` (Vol 6, Part B, §3.2)."""
    ch = int(channel)
    if not (0 <= ch <= 39):
        raise ValueError(f"BLE channel must be in 0..39, got {channel!r}")
    s0 = 1
    s1 = (ch >> 5) & 1
    s2 = (ch >> 4) & 1
    s3 = (ch >> 3) & 1
    s4 = (ch >> 2) & 1
    s5 = (ch >> 1) & 1
    s6 = ch & 1
    out: list[int] = [0] * len(bits)
    for idx, bit in enumerate(bits):
        fb = s6
        out[idx] = (int(bit) & 1) ^ fb
        s0, s1, s2, s3, s4, s5, s6 = fb, s0, s1, s2, s3 ^ fb, s4, s5
    return out


def redact_ble_adva(adva_bytes: bytes) -> str:
    """Return deterministic 12-hex redacted SHA-256 hash of a 6-byte BLE AdvA."""
    if len(adva_bytes) != 6:
        raise ValueError(f"BLE AdvA must be 6 bytes, got {len(adva_bytes)}")
    return hashlib.sha256(b"fg-ble-adva-v1:" + bytes(adva_bytes)).hexdigest()[:12]


def build_ble_adv_air_bits(
    channel: int,
    adv_addr_bytes: bytes,
    payload_bytes: bytes = b"",
    *,
    pdu_type: int = 0,
    tx_add: int = 1,
    rx_add: int = 0,
    access_address: int = BLE_ADV_ACCESS_ADDRESS,
    crc_init: int = BLE_CRC24_INIT,
) -> dict[str, Any]:
    """Build exact BLE 1M advertising on-air bit stream (preamble + AA + whitened(PDU + CRC24))."""
    adva = bytes(adv_addr_bytes)
    adv_data = bytes(payload_bytes)
    if len(adva) != 6:
        raise ValueError(f"adv_addr_bytes must be 6 bytes, got {len(adva)}")
    if len(adv_data) > 31:
        raise ValueError(f"legacy advertising payload_bytes max is 31 bytes, got {len(adv_data)}")
    pdu_t = int(pdu_type) & 0x0F
    pdu_payload = adva + adv_data
    hdr0 = pdu_t | ((int(tx_add) & 1) << 6) | ((int(rx_add) & 1) << 7)
    hdr1 = len(pdu_payload) & 0xFF
    pdu_bytes = bytes([hdr0, hdr1]) + pdu_payload
    pdu_bits = ble_bytes_to_bits_lsb(pdu_bytes)
    crc_bits = ble_crc24_bits(pdu_bits, init=crc_init)
    whitened_bits = ble_whiten_bits(pdu_bits + crc_bits, channel)

    aa_bytes = struct.pack("<I", int(access_address) & 0xFFFFFFFF)
    aa_bits = ble_bytes_to_bits_lsb(aa_bytes)
    preamble_byte = 0xAA if aa_bits[0] == 0 else 0x55
    preamble_bits = ble_bytes_to_bits_lsb(bytes([preamble_byte]))
    air_bits = preamble_bits + aa_bits + whitened_bits
    return {
        "channel": int(channel),
        "preamble_byte": preamble_byte,
        "access_address": int(access_address) & 0xFFFFFFFF,
        "pdu_type": pdu_t,
        "pdu_type_name": BLE_PDU_TYPE_NAMES.get(pdu_t, f"TYPE_{pdu_t}"),
        "tx_add": int(tx_add) & 1,
        "rx_add": int(rx_add) & 1,
        "payload_length": len(pdu_payload),
        "adv_data_length": len(adv_data),
        "adva_hash": redact_ble_adva(adva),
        "crc24_hex": ble_crc24_hex_from_bits(crc_bits),
        "pdu_bytes": pdu_bytes,
        "air_bits": air_bits,
        "packet_duration_us": float(len(air_bits)),
    }


def _gaussian_gfsk_pulse(sps: int, bt: float = BLE_GFSK_BT, span_syms: int = 3) -> list[float]:
    key = (int(sps), round(float(bt), 6), int(span_syms))
    cached = _GFSK_PULSE_CACHE.get(key)
    if cached is not None:
        return cached
    half = (span_syms * sps) // 2
    n_taps = 2 * half + 1
    sigma_sym = math.sqrt(math.log(2.0)) / (2.0 * math.pi * bt)
    inv_sqrt2_sig = 1.0 / (math.sqrt(2.0) * sigma_sym)
    raw: list[float] = []
    for k in range(n_taps):
        u = float(k - half) / float(sps)
        val = 0.5 * (math.erf((u + 0.5) * inv_sqrt2_sig) - math.erf((u - 0.5) * inv_sqrt2_sig))
        raw.append(val)
    total = sum(raw)
    taps = [v / total for v in raw]
    _GFSK_PULSE_CACHE[key] = taps
    return taps


def modulate_ble_1m_gfsk(
    air_bits: Sequence[int],
    *,
    sps: int = 16,
    bt: float = BLE_GFSK_BT,
    mod_index: float = BLE_GFSK_MOD_INDEX,
    initial_phase_rad: float = 0.0,
    use_numpy: bool | None = None,
) -> list[complex]:
    """Modulate on-air BLE 1M bits into unit-envelope baseband GFSK complex samples."""
    n_bits = len(air_bits)
    if n_bits == 0:
        return []
    taps = _gaussian_gfsk_pulse(sps, bt=bt, span_syms=3)
    half = len(taps) // 2
    n_out = n_bits * sps
    phase_scale = math.pi * float(mod_index)

    if _want_numpy(use_numpy):
        imp = _np.zeros(n_out, dtype=_np.float64)
        syms = _np.asarray([1.0 if (b & 1) else -1.0 for b in air_bits], dtype=_np.float64)
        imp[0::sps] = syms
        g = _np.asarray(taps, dtype=_np.float64)
        dphi = _np.convolve(imp, g, mode="full")[half : half + n_out] * phase_scale
        phi = initial_phase_rad + _np.cumsum(dphi)
        sig = _np.exp(1j * phi)
        return sig.tolist()

    dphi_list = [0.0] * n_out
    for m, bit in enumerate(air_bits):
        sym = phase_scale if (bit & 1) else -phase_scale
        center = m * sps
        for k, tap in enumerate(taps):
            pos = center + k - half
            if 0 <= pos < n_out:
                dphi_list[pos] += sym * tap
    out: list[complex] = []
    phi_acc = float(initial_phase_rad)
    for step in dphi_list:
        phi_acc += step
        out.append(complex(math.cos(phi_acc), math.sin(phi_acc)))
    return out


def synthesize_ble_adv_iq16msps(
    channel: int,
    adv_addr_bytes: bytes,
    payload_bytes: bytes = b"",
    *,
    cfo_hz: float = 0.0,
    snr_db: float | None = 20.0,
    gain: float = 64.0,
    seed: int = 0,
    center_freq_mhz: float | None = None,
    sample_rate_hz: float = DEFAULT_SAMPLE_RATE_HZ,
    total_samples: int = DEFAULT_BURST_SAMPLES,
    start_sample: int | None = None,
    pdu_type: int = 0,
    tx_add: int = 1,
    rx_add: int = 0,
    dc_offset: complex = 0j,
    quantize_iq8: bool = True,
    invert_iq: bool = False,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Synthesize a 16 MS/s BLE 1M GFSK advertising burst with exact CRC-24 and whitening.

    ``snr_db`` is defined as in-band SNR inside the 1 MHz BLE symbol bandwidth
    while AWGN spans the full ``sample_rate_hz`` Nyquist bandwidth (matching
    ``analysis/sdr_signal_analysis.py`` wideband noise calibration).
    ``gain`` sets the pre-quantization complex carrier amplitude in IQ8 LSBs
    (clipping naturally when ``gain > 127`` and ``quantize_iq8=True``).
    """
    ch_freq_mhz = ble_channel_freq_mhz(channel)
    fc_mhz = ch_freq_mhz if center_freq_mhz is None else float(center_freq_mhz)
    sps = int(round(float(sample_rate_hz) / BLE_SYMBOL_RATE_HZ))
    if abs(sps * BLE_SYMBOL_RATE_HZ - float(sample_rate_hz)) > 1.0:
        raise ValueError(f"sample_rate_hz {sample_rate_hz} must be an integer multiple of 1 MS/s")

    pkt = build_ble_adv_air_bits(
        channel,
        adv_addr_bytes,
        payload_bytes,
        pdu_type=pdu_type,
        tx_add=tx_add,
        rx_add=rx_add,
    )
    rng = random.Random(int(seed))
    phase0 = rng.uniform(-math.pi, math.pi)
    bb_pkt = modulate_ble_1m_gfsk(
        pkt["air_bits"],
        sps=sps,
        bt=BLE_GFSK_BT,
        mod_index=BLE_GFSK_MOD_INDEX,
        initial_phase_rad=phase0,
        use_numpy=use_numpy,
    )
    pkt_len = len(bb_pkt)
    if total_samples < pkt_len + 256:
        raise ValueError(f"total_samples={total_samples} too small for BLE packet length {pkt_len}")

    if start_sample is None:
        max_start = max(256, total_samples - pkt_len - 256)
        st = rng.randint(256, max_start) if max_start > 256 else 256
    else:
        st = int(start_sample)
        if st < 0 or st + pkt_len > total_samples:
            raise ValueError(f"start_sample={st} with pkt_len={pkt_len} exceeds total_samples={total_samples}")

    amp = float(gain)
    df_total_hz = (ch_freq_mhz - fc_mhz) * 1_000_000.0 + float(cfo_hz)

    if _want_numpy(use_numpy):
        buf = _np.zeros(total_samples, dtype=_np.complex128)
        pkt_arr = _np.asarray(bb_pkt, dtype=_np.complex128) * amp
        # Short 8-sample raised-cosine edge ramp to avoid unrealistic hard step clicks.
        ramp_n = min(8, pkt_len // 8)
        if ramp_n > 1:
            ramp = 0.5 * (1.0 - _np.cos(_np.linspace(0.0, math.pi, ramp_n)))
            pkt_arr[:ramp_n] *= ramp
            pkt_arr[-ramp_n:] *= ramp[::-1]
        buf[st : st + pkt_len] = pkt_arr
        if df_total_hz != 0.0:
            idx = _np.arange(total_samples, dtype=_np.float64)
            buf *= _np.exp((2j * math.pi * df_total_hz / float(sample_rate_hz)) * idx)
        if snr_db is not None:
            sig_pwr = amp * amp
            noise_inband = sig_pwr / (10.0 ** (float(snr_db) / 10.0))
            noise_full = noise_inband * (float(sample_rate_hz) / BLE_SYMBOL_RATE_HZ)
            sigma = math.sqrt(noise_full / 2.0)
            np_rng = _np.random.default_rng(int(seed) + 73_939)
            buf += np_rng.normal(0.0, sigma, total_samples) + 1j * np_rng.normal(0.0, sigma, total_samples)
        if dc_offset != 0j:
            buf += complex(dc_offset)
        if invert_iq:
            buf = _np.conj(buf)
        samples_f: list[complex] = buf.tolist()
    else:
        buf_list: list[complex] = [0j] * total_samples
        ramp_n = min(8, pkt_len // 8)
        for k, z in enumerate(bb_pkt):
            w = 1.0
            if ramp_n > 1 and k < ramp_n:
                w = 0.5 * (1.0 - math.cos(math.pi * k / (ramp_n - 1)))
            elif ramp_n > 1 and k >= pkt_len - ramp_n:
                j = pkt_len - 1 - k
                w = 0.5 * (1.0 - math.cos(math.pi * j / (ramp_n - 1)))
            buf_list[st + k] = z * (amp * w)
        if df_total_hz != 0.0:
            buf_list = sdr.apply_cfo_correction(
                buf_list, -df_total_hz, float(sample_rate_hz), use_numpy=False
            )
        if snr_db is not None:
            sig_pwr = amp * amp
            noise_inband = sig_pwr / (10.0 ** (float(snr_db) / 10.0))
            noise_full = noise_inband * (float(sample_rate_hz) / BLE_SYMBOL_RATE_HZ)
            sigma = math.sqrt(noise_full / 2.0)
            buf_list = [
                z + complex(rng.gauss(0.0, sigma), rng.gauss(0.0, sigma))
                for z in buf_list
            ]
        if dc_offset != 0j:
            dc_c = complex(dc_offset)
            buf_list = [z + dc_c for z in buf_list]
        if invert_iq:
            buf_list = [z.conjugate() for z in buf_list]
        samples_f = buf_list

    if quantize_iq8:
        iq8_wire = sdr.iq8_pack(samples_f, negate_q=True, scale=1.0)
        iq_out = sdr.iq8_unpack(iq8_wire, negate_q=True)
        clipped_count = sum(1 for z in iq_out if abs(z.real) >= 127.0 or abs(z.imag) >= 127.0)
    else:
        iq8_wire = sdr.iq8_pack(samples_f, negate_q=True, scale=1.0)
        iq_out = samples_f
        clipped_count = 0

    return {
        "iq": iq_out,
        "iq8_wire_bytes": iq8_wire,
        "channel": int(channel),
        "channel_freq_mhz": ch_freq_mhz,
        "center_freq_mhz": fc_mhz,
        "sample_rate_hz": float(sample_rate_hz),
        "total_samples": total_samples,
        "start_sample": st,
        "packet_samples": pkt_len,
        "cfo_hz": float(cfo_hz),
        "cfo_ppm": round(float(cfo_hz) / ch_freq_mhz, 4),
        "snr_db": snr_db,
        "gain": amp,
        "clipped_samples": clipped_count,
        "invert_iq": bool(invert_iq),
        "quantize_iq8": bool(quantize_iq8),
        "pdu_type": pkt["pdu_type"],
        "pdu_type_name": pkt["pdu_type_name"],
        "payload_length": pkt["payload_length"],
        "adv_data_length": pkt["adv_data_length"],
        "adva_hash": pkt["adva_hash"],
        "crc24_hex": pkt["crc24_hex"],
        "packet_duration_us": pkt["packet_duration_us"],
    }


def _get_ble_lpf_taps(num_taps: int, cutoff_norm: float, kaiser_beta: float = 6.0) -> list[float]:
    key = (int(num_taps), round(float(cutoff_norm), 6), round(float(kaiser_beta), 4))
    cached = _BLE_LPF_CACHE.get(key)
    if cached is not None:
        return cached
    taps = sdr.design_lowpass_fir(num_taps, cutoff_norm, kaiser_beta=kaiser_beta)
    _BLE_LPF_CACHE[key] = taps
    return taps


def _fir_decimate_to_ble_rate(
    samples: Sequence[complex],
    sample_rate_hz: float,
    target_rate_hz: float = 4_000_000.0,
    *,
    cutoff_hz: float = 900_000.0,
    use_numpy: bool | None = None,
) -> tuple[list[complex], float]:
    """Anti-aliased Kaiser-windowed FIR decimation to ``target_rate_hz`` (4 MS/s default)."""
    fs = float(sample_rate_hz)
    ft = float(target_rate_hz)
    ratio = fs / ft
    decim = int(round(ratio))
    if decim >= 1 and abs(decim * ft - fs) <= 1.0:
        if decim == 1:
            cutoff_norm = min(0.45, max(0.05, cutoff_hz / fs))
            taps = _get_ble_lpf_taps(33, cutoff_norm, 6.0)
        else:
            cutoff_norm = min(0.45 / decim, max(0.02, cutoff_hz / fs))
            num_taps = max(33, 16 * decim + 1)
            if num_taps % 2 == 0:
                num_taps += 1
            taps = _get_ble_lpf_taps(num_taps, cutoff_norm, 6.0)
        half = len(taps) // 2
        n_in = len(samples)
        if _want_numpy(use_numpy):
            x = _np.asarray(samples, dtype=_np.complex128)
            h = _np.asarray(taps, dtype=_np.float64)
            y_full = _np.convolve(x, h, mode="full")[half : half + n_in]
            return y_full[0::decim].tolist(), ft
        out: list[complex] = []
        tlen = len(taps)
        for center in range(0, n_in, decim):
            sr = 0.0
            si = 0.0
            base = center - half
            k0 = 0 if base >= 0 else -base
            k1 = tlen if base + tlen <= n_in else (n_in - base)
            for k in range(k0, k1):
                w = taps[k]
                z = samples[base + k]
                sr += z.real * w
                si += z.imag * w
            out.append(complex(sr, si))
        return out, ft

    # General rational fallback via sdr_signal_analysis polyphase resampler.
    up = int(round(ft / 100_000.0))
    down = int(round(fs / 100_000.0))
    y = sdr.fir_resample_rational(
        samples, up, down, half_lobes=10, cutoff_ratio=0.85, kaiser_beta=6.0, use_numpy=use_numpy
    )
    return y, ft


def _fm_discriminator_hz(
    samples: Sequence[complex],
    sample_rate_hz: float,
    *,
    use_numpy: bool | None = None,
) -> list[float]:
    """Compute instantaneous frequency in Hz via lag-1 conjugate phase difference."""
    n = len(samples)
    if n == 0:
        return []
    scale = float(sample_rate_hz) / (2.0 * math.pi)
    if _want_numpy(use_numpy):
        y = _np.asarray(samples, dtype=_np.complex128)
        f = _np.zeros(n, dtype=_np.float64)
        if n >= 2:
            prod = y[1:] * _np.conj(y[:-1])
            f[1:] = _np.arctan2(prod.imag, prod.real) * scale
        return f.tolist()
    f_list = [0.0] * n
    for k in range(1, n):
        prod = samples[k] * samples[k - 1].conjugate()
        f_list[k] = math.atan2(prod.imag, prod.real) * scale
    return f_list


def _smooth_3tap(values: Sequence[float], *, use_numpy: bool | None = None) -> list[float]:
    n = len(values)
    if n < 3:
        return list(values)
    if _want_numpy(use_numpy):
        arr = _np.asarray(values, dtype=_np.float64)
        out = arr.copy()
        out[1:-1] = 0.25 * arr[:-2] + 0.5 * arr[1:-1] + 0.25 * arr[2:]
        return out.tolist()
    out_list = list(values)
    for k in range(1, n - 1):
        out_list[k] = 0.25 * values[k - 1] + 0.5 * values[k] + 0.25 * values[k + 1]
    return out_list


def _sync_correlation_curve(
    f_smooth: Sequence[float],
    sync_syms: Sequence[float],
    sps: int,
    *,
    use_numpy: bool | None = None,
) -> list[float]:
    """Zero-mean normalized Pearson correlation against 40-bit BLE preamble+AA.

    Invariant to arbitrary constant CFO; returns +1.0 for normal IQ polarity and
    -1.0 for inverted (conjugated) IQ polarity.
    """
    m = len(sync_syms)
    n = len(f_smooth)
    span = (m - 1) * sps + 1
    if n < span:
        return []
    n_lags = n - span + 1
    a_mean = sum(sync_syms) / float(m)
    a_zero = [v - a_mean for v in sync_syms]
    a_norm = math.sqrt(sum(v * v for v in a_zero))

    if _want_numpy(use_numpy):
        arr = _np.asarray(f_smooth, dtype=_np.float64)
        a = _np.asarray(a_zero, dtype=_np.float64)
        idx = _np.arange(n_lags, dtype=_np.int64)[:, None] + (_np.arange(m, dtype=_np.int64) * sps)[None, :]
        win = arr[idx]
        win_zero = win - _np.mean(win, axis=1, keepdims=True)
        v_norm = _np.sqrt(_np.sum(win_zero * win_zero, axis=1))
        num = win_zero @ a
        denom = _np.maximum(v_norm * a_norm, 1e-12)
        corr = num / denom
        return corr.tolist()

    out = [0.0] * n_lags
    inv_m = 1.0 / float(m)
    for lag in range(n_lags):
        vals = [f_smooth[lag + k * sps] for k in range(m)]
        vm = sum(vals) * inv_m
        num = 0.0
        v_sq = 0.0
        for v, az in zip(vals, a_zero):
            vz = v - vm
            num += vz * az
            v_sq += vz * vz
        denom = math.sqrt(v_sq) * a_norm
        out[lag] = (num / denom) if denom > 1e-12 else 0.0
    return out


def _estimate_packet_cfo_and_snr(
    y_decim: Sequence[complex],
    start_idx: int,
    air_bits: Sequence[int],
    sps: int,
    decim_rate_hz: float,
    cfo_init_hz: float,
    *,
    use_numpy: bool | None = None,
) -> tuple[float, float]:
    """Refine CFO by stripping ideal GFSK phase from decoded bits and estimate in-band SNR (dB)."""
    pkt_samples = len(air_bits) * sps
    end_idx = min(len(y_decim), start_idx + pkt_samples)
    seg = y_decim[start_idx:end_idx]
    n_seg = len(seg)
    if n_seg < 32:
        return float(cfo_init_hz), 0.0

    ideal = modulate_ble_1m_gfsk(
        air_bits, sps=sps, bt=BLE_GFSK_BT, mod_index=BLE_GFSK_MOD_INDEX, use_numpy=use_numpy
    )[:n_seg]

    # Strip initial CFO and ideal GFSK modulation to expose residual carrier tone.
    margin = min(16, n_seg // 8)
    lag = max(1, min(64, (n_seg - 2 * margin) // 3))
    if _want_numpy(use_numpy):
        y_arr = _np.asarray(seg, dtype=_np.complex128)
        s_arr = _np.asarray(ideal, dtype=_np.complex128)
        k_idx = _np.arange(n_seg, dtype=_np.float64)
        derot = y_arr * _np.exp((-2j * math.pi * cfo_init_hz / decim_rate_hz) * k_idx) * _np.conj(s_arr)
        core = derot[margin : n_seg - margin]
        if core.size > lag:
            acc = _np.sum(core[lag:] * _np.conj(core[:-lag]))
            delta_cfo = (math.atan2(float(acc.imag), float(acc.real)) * decim_rate_hz) / (
                2.0 * math.pi * lag
            )
            if abs(delta_cfo) > 30_000.0:
                delta_cfo = 0.0
        else:
            delta_cfo = 0.0
        cfo_refined = float(cfo_init_hz) + float(delta_cfo)

        # Residual EVM noise estimate + off-packet noise check.
        derot2 = y_arr * _np.exp((-2j * math.pi * cfo_refined / decim_rate_hz) * k_idx) * _np.conj(s_arr)
        core2 = derot2[margin : n_seg - margin]
        amp_est = _np.mean(core2)
        sig_pwr = float(abs(amp_est) ** 2)
        err_pwr = float(_np.mean(_np.abs(core2 - amp_est) ** 2))
    else:
        step = -2.0 * math.pi * cfo_init_hz / decim_rate_hz
        derot_l = [
            seg[k] * cmath.exp(1j * step * k) * ideal[k].conjugate()
            for k in range(n_seg)
        ]
        core_l = derot_l[margin : n_seg - margin]
        if len(core_l) > lag:
            acc_c = sum(core_l[k + lag] * core_l[k].conjugate() for k in range(len(core_l) - lag))
            delta_cfo = (math.atan2(acc_c.imag, acc_c.real) * decim_rate_hz) / (
                2.0 * math.pi * lag
            )
            if abs(delta_cfo) > 30_000.0:
                delta_cfo = 0.0
        else:
            delta_cfo = 0.0
        cfo_refined = float(cfo_init_hz) + float(delta_cfo)
        step2 = -2.0 * math.pi * cfo_refined / decim_rate_hz
        core2_l = [
            seg[k] * cmath.exp(1j * step2 * k) * ideal[k].conjugate()
            for k in range(margin, n_seg - margin)
        ]
        amp_est = sum(core2_l) / max(1, len(core2_l))
        sig_pwr = abs(amp_est) ** 2
        err_pwr = sum(abs(v - amp_est) ** 2 for v in core2_l) / max(1, len(core2_l))

    # Prefer off-packet noise floor when enough quiet samples exist, cross-checked against EVM.
    guard = 32
    quiet_powers: list[float] = []
    if start_idx > guard + 64:
        quiet_powers.extend(
            z.real * z.real + z.imag * z.imag for z in y_decim[: start_idx - guard]
        )
    if end_idx + guard + 64 < len(y_decim):
        quiet_powers.extend(
            z.real * z.real + z.imag * z.imag for z in y_decim[end_idx + guard :]
        )

    # Convert decimated-band noise (4 MS/s -> ~1.8 MHz LPF ENBW) into 1 MHz BLE symbol bandwidth.
    # For high SNR or full-burst packets, EVM residual inside the packet is equally reliable.
    noise_est = err_pwr
    if len(quiet_powers) >= 128:
        quiet_med = _median(quiet_powers) / math.log(2.0)  # exponential median -> mean power
        if quiet_med > 1e-12:
            # Blend conservatively using the larger of quiet-floor and residual EVM when quantization dominates.
            noise_est = max(quiet_med * (BLE_SYMBOL_RATE_HZ / 1_800_000.0), err_pwr * 0.25)

    snr_db = 10.0 * math.log10(max(sig_pwr, 1e-12) / max(noise_est, 1e-12))
    snr_db = max(-20.0, min(60.0, snr_db))
    return cfo_refined, snr_db


def _attempt_ble_decode_at_lag(
    y_decim: Sequence[complex],
    f_smooth: Sequence[float],
    lag: int,
    channel: int,
    sps: int,
    decim_rate_hz: float,
    sample_rate_hz: float,
    sync_bits: Sequence[int],
    corr_score: float,
    *,
    iq_sign_inverted: bool = False,
    max_aa_bit_errors: int = 2,
    use_numpy: bool | None = None,
) -> dict[str, Any] | None:
    """Slice, de-whiten, and CRC-24 verify one BLE 1M candidate packet starting at ``lag``."""
    n_dec = len(f_smooth)
    # Unbiased CFO estimate from +1 and -1 sync symbols (eliminates 22 vs 18 bit imbalance bias).
    pos_vals = [f_smooth[lag + k * sps] for k, b in enumerate(sync_bits) if b == 1]
    neg_vals = [f_smooth[lag + k * sps] for k, b in enumerate(sync_bits) if b == 0]
    cfo_init = 0.5 * (_mean(pos_vals) + _mean(neg_vals))
    if abs(cfo_init) > 350_000.0:
        return None

    # Check Access Address (bits 8..39 of sync_bits) bit errors after CFO threshold slicing.
    aa_errors = 0
    for k in range(8, 40):
        pred = 1 if f_smooth[lag + k * sps] >= cfo_init else 0
        if pred != sync_bits[k]:
            aa_errors += 1
            if aa_errors > max_aa_bit_errors:
                return None

    # Need at least 40 sync bits + 16 header bits + 24 CRC bits = 80 bits.
    hdr_bit_start = 40
    if lag + (hdr_bit_start + 16 + 24 - 1) * sps >= n_dec:
        return None

    # Slice 16-bit PDU header and de-whiten to learn payload length.
    hdr_w_bits = [
        1 if f_smooth[lag + (hdr_bit_start + k) * sps] >= cfo_init else 0
        for k in range(16)
    ]
    hdr_bits = ble_whiten_bits(hdr_w_bits, channel)
    hdr_bytes = ble_bits_lsb_to_bytes(hdr_bits)
    pdu_type = hdr_bytes[0] & 0x0F
    tx_add = (hdr_bytes[0] >> 6) & 1
    rx_add = (hdr_bytes[0] >> 7) & 1
    payload_len = hdr_bytes[1]

    # Legacy advertising PDUs have 0..37 byte payload; extended allows up to 255.
    max_len = 37 if pdu_type in (0, 1, 2, 3, 4, 5, 6) else 255
    if payload_len > max_len:
        return None
    if pdu_type in BLE_PDU_TYPES_WITH_ADVA and payload_len < 6:
        return None

    total_bits = 40 + 16 + payload_len * 8 + 24
    if lag + (total_bits - 1) * sps >= n_dec:
        return None

    # Slice full whitened PDU + CRC-24.
    w_bits = [
        1 if f_smooth[lag + (hdr_bit_start + k) * sps] >= cfo_init else 0
        for k in range(16 + payload_len * 8 + 24)
    ]
    plain_bits = ble_whiten_bits(w_bits, channel)
    pdu_bits = plain_bits[: 16 + payload_len * 8]
    rx_crc_bits = plain_bits[16 + payload_len * 8 :]
    exp_crc_bits = ble_crc24_bits(pdu_bits, init=BLE_CRC24_INIT)
    if rx_crc_bits != exp_crc_bits:
        return None

    pdu_bytes = ble_bits_lsb_to_bytes(pdu_bits)
    pdu_payload = pdu_bytes[2:]
    adva_hash: str | None = None
    adv_data_len = len(pdu_payload)
    if pdu_type in BLE_PDU_TYPES_WITH_ADVA and len(pdu_payload) >= 6:
        adva_hash = redact_ble_adva(pdu_payload[:6])
        adv_data_len = len(pdu_payload) - 6

    air_bits = list(sync_bits) + w_bits
    cfo_refined, snr_db = _estimate_packet_cfo_and_snr(
        y_decim,
        lag,
        air_bits,
        sps,
        decim_rate_hz,
        cfo_init,
        use_numpy=use_numpy,
    )
    ch_freq_mhz = ble_channel_freq_mhz(channel)
    decim_factor = float(sample_rate_hz) / float(decim_rate_hz)
    start_sample_orig = int(round(lag * decim_factor))
    return {
        "channel": int(channel),
        "channel_freq_mhz": ch_freq_mhz,
        "pdu_type": pdu_type,
        "pdu_type_name": BLE_PDU_TYPE_NAMES.get(pdu_type, f"TYPE_{pdu_type}"),
        "tx_add": tx_add,
        "rx_add": rx_add,
        "payload_length": payload_len,
        "adv_data_length": adv_data_len,
        "crc24_ok": True,
        "crc24_hex": ble_crc24_hex_from_bits(rx_crc_bits),
        "access_address_hex": f"{BLE_ADV_ACCESS_ADDRESS:08x}",
        "aa_bit_errors": aa_errors,
        "sync_corr": round(float(corr_score), 4),
        "cfo_hz": round(float(cfo_refined), 2),
        "cfo_ppm": round(float(cfo_refined) / ch_freq_mhz, 4),
        "snr_db": round(float(snr_db), 2),
        "packet_duration_us": float(total_bits),
        "start_sample": start_sample_orig,
        "start_offset_us": round(1_000_000.0 * start_sample_orig / float(sample_rate_hz), 3),
        "adva_hash": adva_hash,
        "iq_sign_inverted": bool(iq_sign_inverted),
    }


def decode_ble_1m_iq(
    iq: Sequence[complex] | bytes | bytearray,
    center_freq_mhz: float,
    sample_rate_hz: float = DEFAULT_SAMPLE_RATE_HZ,
    channels: Sequence[int] = BLE_ADV_CHANNELS,
    *,
    corr_threshold: float = 0.52,
    check_inverted_iq: bool = True,
    max_candidates_per_channel: int = 24,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Clean-room BLE 1M GFSK raw-IQ decoder over advertising channels (37, 38, 39).

    Pipeline per in-passband channel:
    1. Baseband frequency shift from ``center_freq_mhz`` to target BLE channel.
    2. Anti-aliased Kaiser-windowed FIR decimation to ``4 MS/s`` (4 samples/symbol).
    3. FM phase discriminator + 3-tap matched smoothing.
    4. Zero-mean 40-bit Preamble (`0xAA`) + Access Address (`0x8E89BED6`) correlation
       (checking both normal and inverted IQ polarity for R02 spectral sign check).
    5. Unbiased DC/CFO estimation, symbol timing selection, 7-bit de-whitening,
       and exact 24-bit CRC verification.
    6. Ideal-GFSK phase-stripping CFO refinement, SNR estimation, and AdvA redaction.
    """
    if isinstance(iq, (bytes, bytearray)):
        samples = sdr.iq8_unpack(bytes(iq), negate_q=True)
    else:
        samples = list(iq)

    n_samples = len(samples)
    fs = float(sample_rate_hz)
    fc_mhz = float(center_freq_mhz)
    if n_samples == 0:
        raise ValueError("iq must be non-empty")
    if fs <= 0.0:
        raise ValueError("sample_rate_hz must be positive")

    aa_bits = ble_bytes_to_bits_lsb(struct.pack("<I", BLE_ADV_ACCESS_ADDRESS))
    preamble_bits = ble_bytes_to_bits_lsb(bytes([0xAA]))
    sync_bits = preamble_bits + aa_bits
    sync_syms = [1.0 if b else -1.0 for b in sync_bits]

    packets: list[dict[str, Any]] = []
    inverted_packets: list[dict[str, Any]] = []
    channels_scanned: list[dict[str, Any]] = []

    target_rate_hz = 4_000_000.0
    sps = 4

    for ch in channels:
        ch_int = int(ch)
        ch_freq = ble_channel_freq_mhz(ch_int)
        df_hz = (ch_freq - fc_mhz) * 1_000_000.0
        max_offset = 0.5 * fs - 600_000.0
        if abs(df_hz) > max_offset:
            channels_scanned.append({
                "channel": ch_int,
                "channel_freq_mhz": ch_freq,
                "offset_mhz": round(df_hz / 1e6, 3),
                "in_passband": False,
                "packets_decoded": 0,
                "inverted_decoded": 0,
                "peak_sync_corr": 0.0,
            })
            continue

        shifted = (
            sdr.apply_cfo_correction(samples, df_hz, fs, use_numpy=use_numpy)
            if abs(df_hz) > 1e-3
            else samples
        )
        y_dec, eff_rate = _fir_decimate_to_ble_rate(
            shifted, fs, target_rate_hz=target_rate_hz, cutoff_hz=900_000.0, use_numpy=use_numpy
        )
        f_inst = _fm_discriminator_hz(y_dec, eff_rate, use_numpy=use_numpy)
        f_smooth = _smooth_3tap(f_inst, use_numpy=use_numpy)
        corr = _sync_correlation_curve(f_smooth, sync_syms, sps, use_numpy=use_numpy)

        if not corr:
            channels_scanned.append({
                "channel": ch_int,
                "channel_freq_mhz": ch_freq,
                "offset_mhz": round(df_hz / 1e6, 3),
                "in_passband": True,
                "packets_decoded": 0,
                "inverted_decoded": 0,
                "peak_sync_corr": 0.0,
            })
            continue

        peak_pos = max(corr)
        peak_neg = min(corr)

        def _search_orientation(inverted: bool) -> list[dict[str, Any]]:
            if inverted:
                scores = [-c for c in corr]
                f_use = [-v for v in f_smooth]
                y_use = [z.conjugate() for z in y_dec]
            else:
                scores = corr
                f_use = f_smooth
                y_use = y_dec

            # Collect local peaks above threshold spaced by at least 2 symbols.
            cands: list[tuple[float, int]] = []
            n_c = len(scores)
            for idx in range(n_c):
                sc = scores[idx]
                if sc < corr_threshold:
                    continue
                if idx > 0 and scores[idx - 1] > sc:
                    continue
                if idx + 1 < n_c and scores[idx + 1] > sc:
                    continue
                cands.append((sc, idx))
            cands.sort(key=lambda pair: pair[0], reverse=True)

            found: list[dict[str, Any]] = []
            accepted_lags: list[int] = []
            for sc, peak_lag in cands[: max_candidates_per_channel * 2]:
                if any(abs(peak_lag - prev) < 32 * sps for prev in accepted_lags):
                    continue
                # Fine +/-1 sample fractional-symbol timing search around correlation peak.
                best_pkt: dict[str, Any] | None = None
                for delta in (0, -1, 1):
                    cand_lag = peak_lag + delta
                    if cand_lag < 0 or cand_lag >= n_c:
                        continue
                    pkt_rec = _attempt_ble_decode_at_lag(
                        y_use,
                        f_use,
                        cand_lag,
                        ch_int,
                        sps,
                        eff_rate,
                        fs,
                        sync_bits,
                        scores[cand_lag],
                        iq_sign_inverted=inverted,
                        use_numpy=use_numpy,
                    )
                    if pkt_rec is not None:
                        if best_pkt is None or pkt_rec["sync_corr"] > best_pkt["sync_corr"]:
                            best_pkt = pkt_rec
                if best_pkt is not None:
                    found.append(best_pkt)
                    accepted_lags.append(peak_lag)
                    if len(found) >= max_candidates_per_channel:
                        break
            return found

        norm_found = _search_orientation(inverted=False)
        inv_found = _search_orientation(inverted=True) if check_inverted_iq else []
        packets.extend(norm_found)
        inverted_packets.extend(inv_found)
        channels_scanned.append({
            "channel": ch_int,
            "channel_freq_mhz": ch_freq,
            "offset_mhz": round(df_hz / 1e6, 3),
            "in_passband": True,
            "packets_decoded": len(norm_found),
            "inverted_decoded": len(inv_found),
            "peak_sync_corr": round(float(peak_pos), 4),
            "min_sync_corr": round(float(peak_neg), 4),
        })

    if packets and not inverted_packets:
        orientation = "normal"
        iq_sign_ok: bool | None = True
    elif inverted_packets and not packets:
        orientation = "inverted"
        iq_sign_ok = False
    elif packets and inverted_packets:
        orientation = "mixed"
        iq_sign_ok = False
    else:
        orientation = "none"
        iq_sign_ok = None

    return {
        "schema": BLE_DECODE_SCHEMA,
        "center_freq_mhz": fc_mhz,
        "sample_rate_hz": fs,
        "samples": n_samples,
        "channels_requested": [int(c) for c in channels],
        "channels_scanned": channels_scanned,
        "packets_decoded": len(packets),
        "inverted_packets_decoded": len(inverted_packets),
        "spectral_orientation": orientation,
        "iq_sign_ok": iq_sign_ok,
        "packets": packets,
        "inverted_packets": inverted_packets,
    }


def crosscheck_ble_with_space_observatory(
    iq8_path: str | Path,
    center_mhz: float,
    *,
    channel: int = 37,
    upstream_dir: str | Path = DEFAULT_SPACE_OBS_DIR,
    timeout_s: float = 30.0,
) -> dict[str, Any]:
    """Optional external black-box BLE cross-check against ``C:\\fg\\space-observatory``.

    Strictly clean-room: never imports any code from ``upstream_dir``. Invokes an
    external compiled/CLI executable via ``subprocess.run`` only when present,
    and returns ``status="skipped_upstream_absent"`` cleanly otherwise.
    """
    up_path = Path(upstream_dir)
    iq_file = Path(iq8_path)
    base_res: dict[str, Any] = {
        "upstream_dir": str(up_path),
        "iq8_path": str(iq_file),
        "center_mhz": float(center_mhz),
        "channel": int(channel),
        "returncode": None,
        "upstream_packets": None,
        "stdout_excerpt": None,
    }
    if not up_path.is_dir():
        return {
            **base_res,
            "status": "skipped_upstream_absent",
            "note": "External space-observatory checkout not present; clean-room MITNC BLE decoder is authoritative.",
        }
    if not iq_file.is_file():
        return {
            **base_res,
            "status": "error_input_missing",
            "note": f"IQ8 file not found: {iq_file}",
        }

    # Discover candidate black-box CLI binaries/scripts without importing any upstream source.
    decoders_dir = up_path / "decoders"
    candidate_bins = [
        decoders_dir / "c6_band_det",
        decoders_dir / "ble_decode",
        decoders_dir / "ble_decoder",
        decoders_dir / "ble_scan",
        up_path / "scripts" / "decode_ble.py",
    ]
    found_cli = next((p for p in candidate_bins if p.is_file()), None)
    if found_cli is None:
        return {
            **base_res,
            "status": "skipped_ble_cli_absent",
            "note": "External space-observatory checkout found, but no standalone BLE decoder CLI binary is present.",
        }

    def _to_wsl(p: Path) -> str:
        s = str(p.resolve())
        if len(s) >= 2 and s[1] == ":":
            return f"/mnt/{s[0].lower()}{s[2:].replace(chr(92), '/')}"
        return s.replace("\\", "/")

    tmp_ctx: tempfile.TemporaryDirectory[str] | None = None
    target_path = iq_file
    try:
        if found_cli.name == "c6_band_det":
            raw_bytes = iq_file.read_bytes()
            # If input is raw .iq8 (32,760 B per 16,380-sample burst), wrap into standard 4+4-bit FSB1 container.
            if not raw_bytes.startswith(b"F") and len(raw_bytes) >= 32760:
                tmp_ctx = tempfile.TemporaryDirectory(prefix="fg_fsb1_xcheck_")
                fsb_out = Path(tmp_ctx.name) / "xcheck.fsb1.bin"
                chunks: list[bytes] = []
                n_bursts = len(raw_bytes) // 32760
                for b_idx in range(n_bursts):
                    buf = raw_bytes[b_idx * 32760 : (b_idx + 1) * 32760]
                    vals = struct.unpack("<32760b", buf)
                    i_v = vals[0::2]
                    qn_v = vals[1::2]
                    mi = sum(i_v) / 16380.0
                    mqn = sum(qn_v) / 16380.0
                    peak = max(max(abs(v - mi) for v in i_v), max(abs(v - mqn) for v in qn_v), 1.0)
                    sc = 6.5 / peak
                    p44 = bytearray(16380)
                    for k in range(16380):
                        iv = max(-8, min(7, int(round((i_v[k] - mi) * sc))))
                        qnv = max(-8, min(7, int(round((qn_v[k] - mqn) * sc))))
                        p44[k] = (iv & 0x0F) | ((qnv & 0x0F) << 4)
                    hdr = struct.pack(
                        "<4sIQQQHHBBBBQI",
                        b"FSB1",
                        b_idx,
                        b_idx * 14_560_000,
                        10_000,
                        163_840,
                        16380,
                        int(round(center_mhz)),
                        6,
                        4,
                        0,
                        60,
                        0,
                        16380,
                    )
                    body = hdr + bytes(p44)
                    crc = zlib.crc32(body) & 0xFFFFFFFF
                    rec_payload = struct.pack("<d", 1798755000.0 + b_idx * 0.091) + body + struct.pack("<I", crc)
                    chunks.append(b"F" + struct.pack("<I", len(rec_payload)) + rec_payload)
                fsb_out.write_bytes(b"".join(chunks))
                target_path = fsb_out

            if os.name == "nt":
                if shutil.which("wsl") is None:
                    return {
                        **base_res,
                        "status": "skipped_wsl_unavailable",
                        "note": "WSL not available on Windows host to invoke Linux upstream binary.",
                    }
                cmd = ["wsl", _to_wsl(found_cli), "ble", _to_wsl(target_path), str(int(round(center_mhz))), str(int(channel))]
            else:
                cmd = [str(found_cli), "ble", str(target_path), str(int(round(center_mhz))), str(int(channel))]
        elif found_cli.suffix == ".py":
            cmd = [sys.executable, "-B", str(found_cli), str(iq_file), str(float(center_mhz))]
        elif os.name == "nt":
            if shutil.which("wsl") is None:
                return {
                    **base_res,
                    "status": "skipped_wsl_unavailable",
                    "note": "WSL not available on Windows host to invoke Linux upstream binary.",
                }
            cmd = ["wsl", _to_wsl(found_cli), _to_wsl(iq_file), str(float(center_mhz))]
        else:
            cmd = [str(found_cli), str(iq_file), str(float(center_mhz))]

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=float(timeout_s),
            check=False,
        )
    except Exception as exc:
        return {
            **base_res,
            "status": "error_subprocess",
            "note": str(exc),
        }
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()

    stdout = proc.stdout.strip()
    parsed: Any = None
    if stdout:
        try:
            parsed = json.loads(stdout)
        except json.JSONDecodeError:
            parsed = None
    return {
        **base_res,
        "status": "ok" if proc.returncode == 0 else "upstream_nonzero_exit",
        "returncode": proc.returncode,
        "upstream_packets": parsed,
        "stdout_excerpt": stdout[:400],
        "stderr_excerpt": proc.stderr.strip()[:400],
    }


# =====================================================================
# Quantization Helpers for R08 (IQ8 vs IQ4 vs Clipped)
# =====================================================================


def quantize_iq4_nibble(
    samples: Sequence[complex],
    *,
    scale: float | None = None,
) -> list[complex]:
    """Quantize complex samples to 4-bit signed ``[-8, 7]`` per I/Q component."""
    if not samples:
        return []
    if scale is None:
        peak = max((max(abs(z.real), abs(z.imag)) for z in samples), default=1.0)
        eff_scale = 6.0 / max(peak, 1e-12)
    else:
        eff_scale = float(scale)
    out: list[complex] = []
    for z in samples:
        iv = max(-8, min(7, int(round(z.real * eff_scale))))
        qv = max(-8, min(7, int(round(z.imag * eff_scale))))
        out.append(complex(float(iv), float(qv)))
    return out


def quantize_iq8_clipped(
    samples: Sequence[complex],
    *,
    overdrive: float = 2.5,
) -> tuple[list[complex], float]:
    """Apply overdrive scaling and signed 8-bit ``[-128, 127]`` clipping; returns (iq, clipping_pct)."""
    if not samples:
        return [], 0.0
    wire = sdr.iq8_pack(samples, negate_q=True, scale=float(overdrive))
    unpacked = sdr.iq8_unpack(wire, negate_q=True)
    clipped = sum(1 for z in unpacked if abs(z.real) >= 127.0 or abs(z.imag) >= 127.0)
    return unpacked, (100.0 * clipped) / len(unpacked)


# =====================================================================
# SO-01: Unified Receiver Diagnostics R01 - R09
# =====================================================================


def _diag_result(
    test_id: str,
    name: str,
    status: str,
    summary: str,
    metrics: dict[str, Any],
    *,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "test_id": test_id,
        "name": name,
        "status": status,
        "summary": summary,
        "metrics": metrics,
        "details": details or {},
    }


def run_r01_sample_rate_length_check(
    bursts: Sequence[dict[str, Any]],
    *,
    expected_rate_msps: float = 16.0,
    expected_samples: int | None = None,
    expected_tone_hz: float | None = None,
    tone_tol_hz: float = 25_000.0,
    capture_us_tol_pct: float = 25.0,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """R01: Verify burst sample lengths, capture duration vs rate, CRC/PLL flags, and tone rate."""
    if not bursts:
        return _diag_result("R01", "Sample-Rate and Burst Length Check", "SKIP", "No bursts supplied.", {})

    fs = float(expected_rate_msps) * 1_000_000.0
    length_mismatches = 0
    cap_us_outliers = 0
    crc_failures = 0
    pll_unlocked = 0
    ts_non_monotonic = 0
    tone_errors_hz: list[float] = []
    rate_ppm_errors: list[float] = []
    prev_ts: int | None = None

    for b in bursts:
        iq_data = b.get("iq")
        n_samp = int(b.get("samples", len(iq_data) if iq_data is not None else 0))
        if expected_samples is not None and n_samp != int(expected_samples):
            length_mismatches += 1
        if iq_data is not None and len(iq_data) != n_samp:
            length_mismatches += 1
        if not bool(b.get("crc_ok", True)):
            crc_failures += 1
        if not bool(b.get("pll_in_window", True)):
            pll_unlocked += 1
        ts_val = int(b.get("ts_us", 0))
        if prev_ts is not None and ts_val > 0 and ts_val <= prev_ts:
            ts_non_monotonic += 1
        if ts_val > 0:
            prev_ts = ts_val

        exp_cap_us = (1_000_000.0 * n_samp) / fs
        cap_us = float(b.get("capture_us", exp_cap_us))
        if exp_cap_us > 0.0:
            rel_err_pct = 100.0 * abs(cap_us - exp_cap_us) / exp_cap_us
            if rel_err_pct > capture_us_tol_pct and abs(cap_us - exp_cap_us) > 50.0:
                cap_us_outliers += 1

        if expected_tone_hz is not None and iq_data is not None and len(iq_data) >= 64:
            est = sdr.estimate_cfo(iq_data, fs, mode="tone", use_numpy=use_numpy)
            meas_hz = float(est["total_cfo_hz"])
            err_hz = meas_hz - float(expected_tone_hz)
            tone_errors_hz.append(err_hz)
            if abs(float(expected_tone_hz)) > 1.0:
                rate_ppm_errors.append(1_000_000.0 * err_hz / float(expected_tone_hz))

    tone_ok = (not tone_errors_hz) or (max(abs(e) for e in tone_errors_hz) <= float(tone_tol_hz))
    ok = (
        length_mismatches == 0
        and crc_failures == 0
        and ts_non_monotonic == 0
        and cap_us_outliers == 0
        and tone_ok
    )
    status = "PASS" if ok else "FAIL"
    metrics: dict[str, Any] = {
        "burst_count": len(bursts),
        "expected_rate_msps": float(expected_rate_msps),
        "length_mismatches": length_mismatches,
        "crc_failures": crc_failures,
        "pll_unlocked": pll_unlocked,
        "ts_non_monotonic": ts_non_monotonic,
        "capture_us_outliers": cap_us_outliers,
        "tone_error_max_abs_hz": round(max((abs(e) for e in tone_errors_hz), default=0.0), 2),
        "effective_rate_error_ppm": round(_median(rate_ppm_errors), 3) if rate_ppm_errors else None,
    }
    summary = (
        f"{len(bursts)} burst(s) checked at {expected_rate_msps:g} MS/s: "
        f"length_mismatches={length_mismatches}, crc_failures={crc_failures}, "
        f"max_tone_err={metrics['tone_error_max_abs_hz']:.1f} Hz."
    )
    return _diag_result("R01", "Sample-Rate and Burst Length Check", status, summary, metrics)


def run_r02_iq_sign_and_irr(
    samples: Sequence[complex],
    sample_rate_hz: float = DEFAULT_SAMPLE_RATE_HZ,
    *,
    expected_tone_hz: float | None = None,
    center_freq_mhz: float | None = None,
    ble_channels: Sequence[int] = BLE_ADV_CHANNELS,
    min_irr_db: float = 15.0,
    fft_size: int = 1024,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """R02: Check IQ ``(I, -Q)`` sign convention, spectral IRR (dB), and I/Q imbalance."""
    if not samples:
        return _diag_result("R02", "IQ Sign and Image Rejection Ratio", "SKIP", "No samples supplied.", {})

    n_fft = min(fft_size, sdr._prev_pow2(len(samples)))
    spec = sdr.compute_spectrum(
        samples, sample_rate_hz, fft_size=n_fft, window="hann", remove_dc=True, use_numpy=use_numpy
    )
    iq_stats = sdr.analyze_iq_explorer(samples, sample_rate_hz)

    freqs = spec["freqs_hz"]
    psd_db = spec["psd_db"]
    dc_bin = n_fft // 2

    if expected_tone_hz is not None and abs(float(expected_tone_hz)) > 1.0:
        bin_hz = sample_rate_hz / n_fft
        pos_bin = min(n_fft - 1, max(0, dc_bin + int(round(float(expected_tone_hz) / bin_hz))))
        img_bin = min(n_fft - 1, max(0, dc_bin - int(round(float(expected_tone_hz) / bin_hz))))
        # Local 3-bin peak around expected tone and its mirror image.
        p_pos = max(psd_db[max(0, pos_bin - 1) : min(n_fft, pos_bin + 2)])
        p_img = max(psd_db[max(0, img_bin - 1) : min(n_fft, img_bin + 2)])
        measured_irr_db = p_pos - p_img
        iq_sign_ok = measured_irr_db > 0.0
    else:
        # Exclude DC +/-2 bins and compare dominant peak against its mirror image.
        best_bin = max(
            (k for k in range(n_fft) if abs(k - dc_bin) > 2),
            key=lambda k: psd_db[k],
            default=dc_bin,
        )
        mirror_bin = min(n_fft - 1, max(0, 2 * dc_bin - best_bin))
        p_pos = psd_db[best_bin]
        p_img = max(psd_db[max(0, mirror_bin - 1) : min(n_fft, mirror_bin + 2)])
        measured_irr_db = p_pos - p_img
        iq_sign_ok = True

    ble_orientation: str | None = None
    if center_freq_mhz is not None:
        ble_res = decode_ble_1m_iq(
            samples,
            center_freq_mhz,
            sample_rate_hz=sample_rate_hz,
            channels=ble_channels,
            check_inverted_iq=True,
            use_numpy=use_numpy,
        )
        ble_orientation = str(ble_res["spectral_orientation"])
        if ble_res["iq_sign_ok"] is False:
            iq_sign_ok = False
        elif ble_res["iq_sign_ok"] is True and expected_tone_hz is None:
            iq_sign_ok = True

    status = "PASS" if (iq_sign_ok and measured_irr_db >= float(min_irr_db)) else (
        "FAIL" if not iq_sign_ok else "WARN"
    )
    metrics = {
        "iq_sign_ok": bool(iq_sign_ok),
        "measured_irr_db": round(float(measured_irr_db), 2),
        "covariance_irr_est_db": round(float(iq_stats["image_rejection_est_db"]), 2),
        "iq_gain_imbalance_db": round(float(iq_stats["iq_gain_imbalance_db"]), 4),
        "iq_quadrature_error_deg": round(float(iq_stats["iq_quadrature_error_deg"]), 4),
        "peak_freq_hz": round(float(spec["peak_freq_hz"]), 2),
        "ble_spectral_orientation": ble_orientation,
    }
    summary = (
        f"iq_sign_ok={iq_sign_ok}, measured IRR={metrics['measured_irr_db']:.2f} dB, "
        f"gain_imb={metrics['iq_gain_imbalance_db']:.3f} dB, "
        f"quad_err={metrics['iq_quadrature_error_deg']:.2f} deg."
    )
    return _diag_result("R02", "IQ Sign and Image Rejection Ratio", status, summary, metrics)


def run_r03_noise_floor_sweep(
    records: Sequence[dict[str, Any]],
    *,
    fft_size: int = 256,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """R03: Characterize receiver noise floor, spectral flatness, and clipping vs frequency & gain."""
    if not records:
        return _diag_result("R03", "Noise Floor vs Frequency and Gain", "SKIP", "No sweep records supplied.", {})

    points: list[dict[str, Any]] = []
    by_freq: dict[float, list[dict[str, Any]]] = {}

    for rec in records:
        iq_data = rec["iq"]
        fs = float(rec.get("sample_rate_hz", float(rec.get("rate_msps", 16)) * 1e6))
        freq_mhz = float(rec.get("freq_mhz", 0.0))
        gain_code = int(rec.get("gain_code", -1))
        health = sdr.analyze_noise_spur_clipping(
            iq_data, fs, fft_size=min(fft_size, sdr._prev_pow2(len(iq_data))), use_numpy=use_numpy
        )
        pt = {
            "freq_mhz": freq_mhz,
            "gain_code": gain_code,
            "noise_floor_db": round(float(health["noise_floor_median_db"]), 3),
            "noise_floor_mad_db": round(float(health["noise_floor_mad_db"]), 3),
            "spectral_flatness": round(float(health["spectral_flatness"]), 4),
            "clipping_pct": round(float(health["clipping_pct"]), 4),
            "headroom_db": round(float(health["headroom_db"]), 3),
        }
        points.append(pt)
        by_freq.setdefault(freq_mhz, []).append(pt)

    gain_slopes: list[float] = []
    monotonic_pairs = 0
    total_pairs = 0
    clipping_onset_gains: list[int] = []
    for freq, pts in sorted(by_freq.items()):
        manual = sorted((p for p in pts if p["gain_code"] >= 0), key=lambda p: p["gain_code"])
        if len(manual) >= 2:
            slope, _ic, _rmse = _linear_fit(
                [float(p["gain_code"]) for p in manual],
                [float(p["noise_floor_db"]) for p in manual],
            )
            gain_slopes.append(slope)
            for a, b in zip(manual[:-1], manual[1:]):
                if b["gain_code"] > a["gain_code"]:
                    total_pairs += 1
                    if b["noise_floor_db"] >= a["noise_floor_db"] - 0.5:
                        monotonic_pairs += 1
        for p in manual:
            if p["clipping_pct"] > 0.5:
                clipping_onset_gains.append(p["gain_code"])
                break

    floors = [p["noise_floor_db"] for p in points]
    all_finite = all(math.isfinite(v) for v in floors)
    monotonic_frac = (monotonic_pairs / total_pairs) if total_pairs > 0 else 1.0
    status = "PASS" if (all_finite and monotonic_frac >= 0.75) else "WARN"
    metrics = {
        "point_count": len(points),
        "frequency_count": len(by_freq),
        "noise_floor_min_db": round(min(floors), 3),
        "noise_floor_median_db": round(_median(floors), 3),
        "noise_floor_max_db": round(max(floors), 3),
        "noise_floor_span_db": round(max(floors) - min(floors), 3),
        "gain_slope_db_per_step_median": round(_median(gain_slopes), 4) if gain_slopes else None,
        "gain_monotonic_fraction": round(monotonic_frac, 4),
        "clipping_onset_gain_min": min(clipping_onset_gains) if clipping_onset_gains else None,
    }
    summary = (
        f"{len(points)} (freq, gain) points across {len(by_freq)} freq(s): "
        f"noise floor {metrics['noise_floor_min_db']:.2f}..{metrics['noise_floor_max_db']:.2f} dB, "
        f"monotonic_frac={monotonic_frac:.2f}."
    )
    return _diag_result("R03", "Noise Floor vs Frequency and Gain", status, summary, metrics, details={"points": points})


def run_r04_dc_offset_analysis(
    records: Sequence[dict[str, Any]],
    *,
    warn_dc_lsb: float = 40.0,
    fft_size: int = 256,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """R04: Measure static and time-varying DC offset vs frequency and post-removal suppression."""
    if not records:
        return _diag_result("R04", "DC Offset vs Frequency and Time", "SKIP", "No records supplied.", {})

    per_rec: list[dict[str, Any]] = []
    times_s: list[float] = []
    dc_mags: list[float] = []
    raw_proms: list[float] = []
    clean_proms: list[float] = []

    for idx, rec in enumerate(records):
        iq_data = rec["iq"]
        fs = float(rec.get("sample_rate_hz", float(rec.get("rate_msps", 16)) * 1e6))
        t_s = float(rec.get("t_s", float(rec.get("ts_us", idx * 100_000)) / 1e6))
        n_fft = min(fft_size, sdr._prev_pow2(len(iq_data)))
        i_mean = sum(z.real for z in iq_data) / len(iq_data)
        q_mean = sum(z.imag for z in iq_data) / len(iq_data)
        dc_mag = math.hypot(i_mean, q_mean)
        sp_raw = sdr.compute_spectrum(iq_data, fs, fft_size=n_fft, remove_dc=False, use_numpy=use_numpy)
        sp_clean = sdr.compute_spectrum(iq_data, fs, fft_size=n_fft, remove_dc=True, use_numpy=use_numpy)
        dc_bin = n_fft // 2
        raw_prom = sp_raw["psd_db"][dc_bin] - sp_raw["noise_floor_db"]
        clean_prom = sp_clean["psd_db"][dc_bin] - sp_clean["noise_floor_db"]
        times_s.append(t_s)
        dc_mags.append(dc_mag)
        raw_proms.append(raw_prom)
        clean_proms.append(clean_prom)
        per_rec.append({
            "freq_mhz": float(rec.get("freq_mhz", 0.0)),
            "t_s": round(t_s, 6),
            "i_mean_lsb": round(i_mean, 4),
            "q_mean_lsb": round(q_mean, 4),
            "dc_mag_lsb": round(dc_mag, 4),
            "dc_spur_raw_db": round(raw_prom, 2),
            "dc_spur_after_remove_dc_db": round(clean_prom, 2),
        })

    drift_lsb_per_s, _ic, drift_rmse = _linear_fit(times_s, dc_mags)
    max_dc = max(dc_mags)
    suppression_db = _median([r - c for r, c in zip(raw_proms, clean_proms)])
    status = "PASS" if (max_dc <= float(warn_dc_lsb) or max(clean_proms) < 6.0) else "WARN"
    metrics = {
        "record_count": len(per_rec),
        "dc_mag_median_lsb": round(_median(dc_mags), 4),
        "dc_mag_max_lsb": round(max_dc, 4),
        "dc_drift_lsb_per_s": round(drift_lsb_per_s, 6),
        "dc_drift_rmse_lsb": round(drift_rmse, 4),
        "dc_spur_raw_median_db": round(_median(raw_proms), 2),
        "dc_spur_post_remove_dc_median_db": round(_median(clean_proms), 2),
        "dc_suppression_db": round(suppression_db, 2),
    }
    summary = (
        f"DC offset median={metrics['dc_mag_median_lsb']:.2f} LSB (max {max_dc:.2f} LSB), "
        f"drift={metrics['dc_drift_lsb_per_s']:.4f} LSB/s, "
        f"remove_dc suppression={metrics['dc_suppression_db']:.1f} dB."
    )
    return _diag_result("R04", "DC Offset vs Frequency and Time", status, summary, metrics, details={"records": per_rec})


def run_r05_lo_shift_spur_separation(
    iq_lo1: Sequence[complex],
    lo1_mhz: float,
    iq_lo2: Sequence[complex],
    lo2_mhz: float,
    *,
    sample_rate_hz: float = DEFAULT_SAMPLE_RATE_HZ,
    fft_size: int = 1024,
    spur_threshold_db: float = 10.0,
    match_tol_hz: float = 150_000.0,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """R05: Separate external RF carriers, stationary internal spurs, and I/Q images via LO shift."""
    delta_lo_hz = (float(lo2_mhz) - float(lo1_mhz)) * 1_000_000.0
    if abs(delta_lo_hz) < 100_000.0:
        return _diag_result(
            "R05",
            "LO-Shift Spur and Image Separation",
            "SKIP",
            "LO shift magnitude < 100 kHz; cannot separate external carriers from internal spurs.",
            {"delta_lo_mhz": round(delta_lo_hz / 1e6, 4)},
        )

    n_fft = min(fft_size, sdr._prev_pow2(min(len(iq_lo1), len(iq_lo2))))
    h1 = sdr.analyze_noise_spur_clipping(
        iq_lo1, sample_rate_hz, fft_size=n_fft, spur_threshold_db=spur_threshold_db, use_numpy=use_numpy
    )
    h2 = sdr.analyze_noise_spur_clipping(
        iq_lo2, sample_rate_hz, fft_size=n_fft, spur_threshold_db=spur_threshold_db, use_numpy=use_numpy
    )
    peaks1 = h1["spurs"]
    peaks2 = h2["spurs"]

    external_signals: list[dict[str, Any]] = []
    internal_spurs: list[dict[str, Any]] = []
    image_artifacts: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []

    for p1 in peaks1:
        f1 = float(p1["freq_hz"])
        # Expected baseband positions in capture 2 for each physical mechanism:
        exp_ext = f1 - delta_lo_hz
        exp_spur = f1
        exp_img = f1 + delta_lo_hz

        best_ext = min(peaks2, key=lambda p: abs(float(p["freq_hz"]) - exp_ext), default=None)
        best_spur = min(peaks2, key=lambda p: abs(float(p["freq_hz"]) - exp_spur), default=None)
        best_img = min(peaks2, key=lambda p: abs(float(p["freq_hz"]) - exp_img), default=None)

        err_ext = abs(float(best_ext["freq_hz"]) - exp_ext) if best_ext else 1e12
        err_spur = abs(float(best_spur["freq_hz"]) - exp_spur) if best_spur else 1e12
        err_img = abs(float(best_img["freq_hz"]) - exp_img) if best_img else 1e12

        min_err = min(err_ext, err_spur, err_img)
        if min_err > float(match_tol_hz):
            unmatched.append({"f_bb1_hz": round(f1, 1), "prominence_db": round(p1["prominence_db"], 2)})
        elif min_err == err_ext and best_ext is not None:
            external_signals.append({
                "rf_freq_mhz": round(float(lo1_mhz) + f1 / 1e6, 4),
                "f_bb1_hz": round(f1, 1),
                "f_bb2_hz": round(float(best_ext["freq_hz"]), 1),
                "shift_error_hz": round(float(best_ext["freq_hz"]) - exp_ext, 1),
                "prominence_db": round(p1["prominence_db"], 2),
            })
        elif min_err == err_spur and best_spur is not None:
            internal_spurs.append({
                "f_bb1_hz": round(f1, 1),
                "f_bb2_hz": round(float(best_spur["freq_hz"]), 1),
                "shift_error_hz": round(float(best_spur["freq_hz"]) - exp_spur, 1),
                "prominence_db": round(p1["prominence_db"], 2),
            })
        elif best_img is not None:
            image_artifacts.append({
                "f_bb1_hz": round(f1, 1),
                "f_bb2_hz": round(float(best_img["freq_hz"]), 1),
                "shift_error_hz": round(float(best_img["freq_hz"]) - exp_img, 1),
                "prominence_db": round(p1["prominence_db"], 2),
            })

    classified = len(external_signals) + len(internal_spurs) + len(image_artifacts)
    status = "PASS" if (classified > 0 or len(peaks1) == 0) else "WARN"
    metrics = {
        "lo1_mhz": float(lo1_mhz),
        "lo2_mhz": float(lo2_mhz),
        "delta_lo_mhz": round(delta_lo_hz / 1e6, 4),
        "peaks_lo1": len(peaks1),
        "peaks_lo2": len(peaks2),
        "external_signal_count": len(external_signals),
        "internal_spur_count": len(internal_spurs),
        "image_artifact_count": len(image_artifacts),
        "unmatched_count": len(unmatched),
    }
    summary = (
        f"LO shift {lo1_mhz:g} -> {lo2_mhz:g} MHz ({delta_lo_hz / 1e6:+.2f} MHz): "
        f"external={len(external_signals)}, internal_spurs={len(internal_spurs)}, "
        f"images={len(image_artifacts)}."
    )
    return _diag_result(
        "R05",
        "LO-Shift Spur and Image Separation",
        status,
        summary,
        metrics,
        details={
            "external_signals": external_signals,
            "internal_spurs": internal_spurs,
            "image_artifacts": image_artifacts,
            "unmatched": unmatched,
        },
    )


def run_r06_frequency_offset_drift_model(
    observations: Sequence[dict[str, Any]],
    *,
    max_residual_hz: float = 2_500.0,
) -> dict[str, Any]:
    """R06: Fit frequency offset & thermal drift model ``f_obs(t) = f0 + dF_D(t) + b_RX(t) + b_TX(t) + eta(t)``."""
    if not observations:
        return _diag_result("R06", "Frequency Offset and Drift Model", "SKIP", "No frequency observations supplied.", {})

    ts: list[float] = []
    residuals_rx: list[float] = []
    f0_vals: list[float] = []
    has_doppler = False
    has_b_tx = False

    for obs in observations:
        t_s = float(obs["t_s"])
        f_obs = float(obs["f_obs_hz"])
        f0 = float(obs["f0_hz"])
        d_doppler = float(obs.get("doppler_hz", 0.0))
        b_tx = float(obs.get("b_tx_hz", 0.0))
        if abs(d_doppler) > 1e-9 or obs.get("doppler_hz") is not None:
            has_doppler = True
        if abs(b_tx) > 1e-9 or obs.get("b_tx_hz") is not None:
            has_b_tx = True
        ts.append(t_s)
        f0_vals.append(f0)
        residuals_rx.append(f_obs - f0 - d_doppler - b_tx)

    t0 = min(ts)
    dt_vals = [t - t0 for t in ts]
    slope_hz_per_s, b_rx0_hz, eta_rmse_hz = _linear_fit(dt_vals, residuals_rx)
    etas = [r - (b_rx0_hz + slope_hz_per_s * dt_v) for r, dt_v in zip(residuals_rx, dt_vals)]
    f0_ref_mhz = _median(f0_vals) / 1_000_000.0 if f0_vals else 0.0

    # Two-sample Allan-like frequency deviation on consecutive eta differences.
    if len(etas) >= 3:
        diffs = [etas[k + 1] - etas[k] for k in range(len(etas) - 1)]
        adev_hz = math.sqrt(0.5 * sum(d * d for d in diffs) / len(diffs))
    else:
        adev_hz = eta_rmse_hz

    b_rx0_ppm = (b_rx0_hz / f0_ref_mhz) if f0_ref_mhz > 0.0 else None
    drift_ppm_per_min = (60.0 * slope_hz_per_s / f0_ref_mhz) if f0_ref_mhz > 0.0 else None
    eta_rmse_ppm = (eta_rmse_hz / f0_ref_mhz) if f0_ref_mhz > 0.0 else None

    status = "PASS" if eta_rmse_hz <= float(max_residual_hz) else "WARN"
    metrics = {
        "observation_count": len(observations),
        "span_s": round(max(dt_vals) - min(dt_vals), 3),
        "f0_ref_mhz": round(f0_ref_mhz, 4),
        "b_rx_initial_hz": round(b_rx0_hz, 3),
        "b_rx_initial_ppm": round(b_rx0_ppm, 4) if b_rx0_ppm is not None else None,
        "b_rx_drift_hz_per_s": round(slope_hz_per_s, 6),
        "b_rx_drift_ppm_per_min": round(drift_ppm_per_min, 6) if drift_ppm_per_min is not None else None,
        "eta_rmse_hz": round(eta_rmse_hz, 3),
        "eta_rmse_ppm": round(eta_rmse_ppm, 5) if eta_rmse_ppm is not None else None,
        "eta_max_abs_hz": round(max(abs(e) for e in etas), 3),
        "two_sample_adev_hz": round(adev_hz, 3),
        "doppler_compensated": has_doppler,
        "b_tx_separated": has_b_tx,
        "model_equation": "f_obs(t) = f0 + delta_f_D(t) + b_RX(t) + b_TX(t) + eta(t)",
    }
    summary = (
        f"N={len(observations)} over {metrics['span_s']:.1f} s: "
        f"b_RX(t0)={metrics['b_rx_initial_hz']:+.1f} Hz "
        f"({metrics['b_rx_initial_ppm']:+.3f} ppm), "
        f"drift={metrics['b_rx_drift_hz_per_s']:+.4f} Hz/s, "
        f"eta_RMSE={metrics['eta_rmse_hz']:.1f} Hz."
    )
    return _diag_result("R06", "Frequency Offset and Drift Model", status, summary, metrics)


def run_r07_utc_clock_accuracy(
    *,
    clock_probes: Sequence[dict[str, Any]] | None = None,
    clock_model: dict[str, Any] | None = None,
    bursts: Sequence[dict[str, Any]] | None = None,
    ground_truth_utc_s: Sequence[float] | None = None,
    max_uncertainty_s: float = 0.050,
) -> dict[str, Any]:
    """R07: Validate SO-03 device-to-UTC linear clock model, RTT bounds, and per-burst UTC mapping."""
    model = clock_model
    if model is None and clock_probes:
        model = s3cap.fit_device_utc_clock(clock_probes)
    if model is None:
        return _diag_result("R07", "UTC Clock Mapping Accuracy", "SKIP", "No clock probes or utc_clock_model supplied.", {})

    burst_list = [dict(b) for b in (bursts or ())]
    if burst_list and "burst_start_utc_epoch_s" not in burst_list[0]:
        s3cap.annotate_bursts_with_utc(burst_list, model)

    monotonic_ok = True
    prev_epoch: float | None = None
    max_burst_unc_s = float(model.get("max_sigma_t_s", model.get("sigma_t_s", 0.0)))
    for b in burst_list:
        ep = b.get("burst_start_utc_epoch_s")
        if ep is not None:
            if prev_epoch is not None and float(ep) < prev_epoch:
                monotonic_ok = False
            prev_epoch = float(ep)
        u = b.get("utc_uncertainty_s")
        if u is not None and float(u) > max_burst_unc_s:
            max_burst_unc_s = float(u)

    gt_max_err_s: float | None = None
    gt_rmse_s: float | None = None
    gt_within_bound = True
    if ground_truth_utc_s is not None and len(ground_truth_utc_s) == len(burst_list) and burst_list:
        errs = [
            float(b["burst_start_utc_epoch_s"]) - float(gt)
            for b, gt in zip(burst_list, ground_truth_utc_s)
        ]
        gt_max_err_s = max(abs(e) for e in errs)
        gt_rmse_s = math.sqrt(sum(e * e for e in errs) / len(errs))
        for b, err in zip(burst_list, errs):
            bound = max(float(b.get("utc_uncertainty_s", max_burst_unc_s)) * 3.0, 1e-4)
            if abs(err) > bound:
                gt_within_bound = False

    unc_ok = max_burst_unc_s <= float(max_uncertainty_s)
    ok = monotonic_ok and unc_ok and gt_within_bound and bool(model.get("boot_id_consistent", True))
    status = "PASS" if ok else "FAIL"
    metrics: dict[str, Any] = {
        "fit_mode": model["fit_mode"],
        "probe_count": model["probe_count"],
        "clock_drift_ppm": model["clock_drift_ppm"],
        "median_rtt_half_width_s": model["median_rtt_half_width_s"],
        "max_rtt_half_width_s": model["max_rtt_half_width_s"],
        "residual_rmse_s": model["residual_rmse_s"],
        "sigma_t_s": model["sigma_t_s"],
        "max_burst_uncertainty_s": round(max_burst_unc_s, 6),
        "bursts_checked": len(burst_list),
        "utc_monotonic": monotonic_ok,
        "gt_max_abs_err_s": round(gt_max_err_s, 6) if gt_max_err_s is not None else None,
        "gt_rmse_s": round(gt_rmse_s, 6) if gt_rmse_s is not None else None,
        "gt_within_3sigma": gt_within_bound if gt_max_err_s is not None else None,
    }
    summary = (
        f"fit_mode={model['fit_mode']} ({model['probe_count']} probes), "
        f"drift={model['clock_drift_ppm']:+.2f} ppm, sigma_t={model['sigma_t_s'] * 1000.0:.3f} ms, "
        f"residual_rmse={model['residual_rmse_s'] * 1000.0:.3f} ms."
    )
    return _diag_result("R07", "UTC Clock Mapping Accuracy", status, summary, metrics, details={"utc_clock_model": model})


def run_r08_ble_raw_iq_diagnostics(
    *,
    bursts: Sequence[dict[str, Any]] | None = None,
    seed: int = 2026,
    crosscheck_upstream: bool = False,
    upstream_dir: str | Path = DEFAULT_SPACE_OBS_DIR,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """R08: BLE 1M raw-IQ decode rate, CFO error, gain sensitivity, and IQ8 vs IQ4/clipped comparison."""
    if bursts:
        decoded_total = 0
        inverted_total = 0
        unique_adva: set[str] = set()
        cfos_hz: list[float] = []
        snrs_db: list[float] = []
        for b in bursts:
            fc_mhz = float(b.get("freq_mhz", 2402.0))
            fs = float(b.get("sample_rate_hz", float(b.get("rate_msps", 16)) * 1e6))
            dec = decode_ble_1m_iq(b["iq"], fc_mhz, sample_rate_hz=fs, use_numpy=use_numpy)
            decoded_total += dec["packets_decoded"]
            inverted_total += dec["inverted_packets_decoded"]
            for p in dec["packets"]:
                if p.get("adva_hash"):
                    unique_adva.add(str(p["adva_hash"]))
                cfos_hz.append(float(p["cfo_hz"]))
                snrs_db.append(float(p["snr_db"]))
        metrics = {
            "mode": "captured_bursts",
            "bursts_analyzed": len(bursts),
            "packets_decoded": decoded_total,
            "inverted_packets_decoded": inverted_total,
            "decode_rate_per_burst": round(decoded_total / max(1, len(bursts)), 4),
            "unique_adva_hashes": len(unique_adva),
            "cfo_hz_median": round(_median(cfos_hz), 2) if cfos_hz else None,
            "snr_db_median": round(_median(snrs_db), 2) if snrs_db else None,
        }
        status = "PASS" if inverted_total == 0 else "WARN"
        summary = (
            f"Analyzed {len(bursts)} burst(s): decoded={decoded_total} BLE 1M CRC24-valid packet(s), "
            f"unique_adva_hashes={len(unique_adva)}, inverted={inverted_total}."
        )
        return _diag_result("R08", "BLE 1M Raw-IQ Decode Diagnostics", status, summary, metrics)

    # Synthetic controlled characterization across ch 37/38/39, CFO, gain, and IQ8/IQ4/clipped.
    adva = bytes([0x01, 0x00, 0x00, 0x00, 0x00, 0x02])  # RFC 7042 doc-range synthetic AdvA
    adv_payload = bytes([0x02, 0x01, 0x06, 0x0B, 0x09]) + b"FG-SO02-RX"
    cfo_cases = [
        (37, -40_000.0),
        (37, 0.0),
        (38, +25_000.0),
        (39, +40_000.0),
    ]
    channel_trials: list[dict[str, Any]] = []
    cfo_errors_hz: list[float] = []
    for idx, (ch, cfo) in enumerate(cfo_cases):
        syn = synthesize_ble_adv_iq16msps(
            ch, adva, adv_payload, cfo_hz=cfo, snr_db=18.0, gain=64.0, seed=seed + idx, use_numpy=use_numpy
        )
        dec = decode_ble_1m_iq(syn["iq"], syn["center_freq_mhz"], channels=(ch,), use_numpy=use_numpy)
        ok = dec["packets_decoded"] == 1 and dec["packets"][0]["crc24_ok"]
        err_hz = (dec["packets"][0]["cfo_hz"] - cfo) if ok else None
        if err_hz is not None:
            cfo_errors_hz.append(abs(err_hz))
        channel_trials.append({
            "channel": ch,
            "true_cfo_hz": cfo,
            "decoded": ok,
            "est_cfo_hz": dec["packets"][0]["cfo_hz"] if ok else None,
            "cfo_err_hz": round(err_hz, 2) if err_hz is not None else None,
            "snr_db": dec["packets"][0]["snr_db"] if ok else None,
            "adva_hash": dec["packets"][0]["adva_hash"] if ok else None,
        })

    # Gain sensitivity sweep (low -> nominal -> saturated).
    gain_sweep: list[dict[str, Any]] = []
    for idx, g_val in enumerate((12.0, 32.0, 64.0, 110.0, 220.0)):
        syn_g = synthesize_ble_adv_iq16msps(
            37, adva, adv_payload, cfo_hz=12_000.0, snr_db=18.0, gain=g_val, seed=seed + 100 + idx, use_numpy=use_numpy
        )
        dec_g = decode_ble_1m_iq(syn_g["iq"], 2402.0, channels=(37,), use_numpy=use_numpy)
        ok_g = dec_g["packets_decoded"] == 1
        gain_sweep.append({
            "gain_lsb": g_val,
            "clipped_samples": syn_g["clipped_samples"],
            "decoded": ok_g,
            "cfo_err_hz": round(dec_g["packets"][0]["cfo_hz"] - 12_000.0, 2) if ok_g else None,
            "snr_db": dec_g["packets"][0]["snr_db"] if ok_g else None,
        })

    # Quantization comparison: IQ8 vs IQ4 vs hard-clipped IQ8 on identical baseband burst.
    base_syn = synthesize_ble_adv_iq16msps(
        38,
        adva,
        adv_payload,
        cfo_hz=-18_000.0,
        snr_db=16.0,
        gain=64.0,
        seed=seed + 200,
        quantize_iq8=False,
        use_numpy=use_numpy,
    )
    iq_iq8 = sdr.iq8_unpack(sdr.iq8_pack(base_syn["iq"], negate_q=True, scale=1.0), negate_q=True)
    iq_iq4 = quantize_iq4_nibble(base_syn["iq"])
    iq_clipped, clip_pct = quantize_iq8_clipped(base_syn["iq"], overdrive=3.0)
    quant_comparison: dict[str, dict[str, Any]] = {}
    for label, sig_q, c_pct in (
        ("iq8", iq_iq8, 0.0),
        ("iq4", iq_iq4, 0.0),
        ("iq8_clipped_3x", iq_clipped, clip_pct),
    ):
        dec_q = decode_ble_1m_iq(sig_q, 2426.0, channels=(38,), use_numpy=use_numpy)
        ok_q = dec_q["packets_decoded"] == 1
        quant_comparison[label] = {
            "decoded": ok_q,
            "clipping_pct": round(c_pct, 3),
            "cfo_err_hz": round(dec_q["packets"][0]["cfo_hz"] - (-18_000.0), 2) if ok_q else None,
            "snr_db": dec_q["packets"][0]["snr_db"] if ok_q else None,
        }

    # Optional external black-box cross-check (gracefully skips when C:\fg\space-observatory absent).
    crosscheck: dict[str, Any]
    if crosscheck_upstream:
        with tempfile.TemporaryDirectory() as tmp:
            p_iq8 = Path(tmp) / "ble_ch37.iq8"
            p_iq8.write_bytes(
                synthesize_ble_adv_iq16msps(37, adva, adv_payload, seed=seed + 300, use_numpy=use_numpy)[
                    "iq8_wire_bytes"
                ]
            )
            crosscheck = crosscheck_ble_with_space_observatory(p_iq8, 2402.0, upstream_dir=upstream_dir)
    else:
        crosscheck = {
            "status": "skipped_not_requested",
            "upstream_dir": str(upstream_dir),
        }

    ch_pass = sum(1 for t in channel_trials if t["decoded"])
    max_cfo_err = max(cfo_errors_hz) if cfo_errors_hz else 999_999.0
    status = "PASS" if (ch_pass == len(channel_trials) and max_cfo_err <= 2_500.0 and quant_comparison["iq8"]["decoded"]) else "FAIL"
    metrics = {
        "mode": "synthetic_characterization",
        "channel_cfo_pass": ch_pass,
        "channel_cfo_total": len(channel_trials),
        "decode_rate": round(ch_pass / len(channel_trials), 4),
        "cfo_abs_err_max_hz": round(max_cfo_err, 2),
        "cfo_abs_err_median_hz": round(_median(cfo_errors_hz), 2) if cfo_errors_hz else None,
        "gain_sweep_decoded": sum(1 for g in gain_sweep if g["decoded"]),
        "gain_sweep_total": len(gain_sweep),
        "iq8_decoded": quant_comparison["iq8"]["decoded"],
        "iq4_decoded": quant_comparison["iq4"]["decoded"],
        "iq8_clipped_decoded": quant_comparison["iq8_clipped_3x"]["decoded"],
        "upstream_crosscheck_status": crosscheck["status"],
    }
    summary = (
        f"BLE 1M ch 37/38/39 (+/-40 kHz CFO): {ch_pass}/{len(channel_trials)} CRC24 pass, "
        f"max |CFO err|={metrics['cfo_abs_err_max_hz']:.1f} Hz; "
        f"IQ8/IQ4/clipped={metrics['iq8_decoded']}/{metrics['iq4_decoded']}/{metrics['iq8_clipped_decoded']}."
    )
    return _diag_result(
        "R08",
        "BLE 1M Raw-IQ Decode Diagnostics",
        status,
        summary,
        metrics,
        details={
            "channel_cfo_trials": channel_trials,
            "gain_sweep": gain_sweep,
            "quantization_comparison": quant_comparison,
            "upstream_crosscheck": crosscheck,
        },
    )


def run_r09_longitudinal_drift_summary(
    sessions: Sequence[dict[str, Any]],
    *,
    max_cfo_drift_ppm_per_hr: float = 10.0,
    heap_floor_bytes: int = 60_000,
) -> dict[str, Any]:
    """R09: Summarize longitudinal stability of CFO, noise floor, DC offset, UTC drift, heap, and rx_desc_drops."""
    if not sessions:
        return _diag_result("R09", "Longitudinal Drift Summary", "SKIP", "No longitudinal sessions supplied.", {})

    ordered = sorted(sessions, key=lambda s: float(s.get("epoch_s", 0.0)))
    t0 = float(ordered[0].get("epoch_s", 0.0))
    hours = [(float(s.get("epoch_s", t0)) - t0) / 3600.0 for s in ordered]

    def _trend(key: str) -> dict[str, Any]:
        pts = [(h, float(s[key])) for h, s in zip(hours, ordered) if s.get(key) is not None]
        if not pts:
            return {"count": 0, "slope_per_hr": None, "min": None, "median": None, "max": None, "span": None}
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        slope, _ic, rmse = _linear_fit(xs, ys)
        return {
            "count": len(pts),
            "slope_per_hr": round(slope, 5),
            "rmse": round(rmse, 5),
            "min": round(min(ys), 4),
            "median": round(_median(ys), 4),
            "max": round(max(ys), 4),
            "span": round(max(ys) - min(ys), 4),
        }

    cfo_tr = _trend("cfo_ppm")
    nf_tr = _trend("noise_floor_db")
    dc_tr = _trend("dc_offset_lsb")
    utc_tr = _trend("utc_clock_drift_ppm")

    heaps = [int(s["heap_int_min"]) for s in ordered if s.get("heap_int_min") is not None]
    drops = [int(s["rx_desc_drops"]) for s in ordered if s.get("rx_desc_drops") is not None]
    heap_min = min(heaps) if heaps else None
    drops_delta = (drops[-1] - drops[0]) if len(drops) >= 2 else (drops[0] if drops else None)

    cfo_ok = (cfo_tr["slope_per_hr"] is None) or (abs(float(cfo_tr["slope_per_hr"])) <= float(max_cfo_drift_ppm_per_hr))
    heap_ok = (heap_min is None) or (heap_min >= int(heap_floor_bytes))
    status = "PASS" if (cfo_ok and heap_ok) else "WARN"
    metrics = {
        "session_count": len(ordered),
        "span_hours": round(hours[-1] - hours[0], 4) if len(hours) >= 2 else 0.0,
        "cfo_ppm_drift_per_hr": cfo_tr["slope_per_hr"],
        "cfo_ppm_span": cfo_tr["span"],
        "noise_floor_db_drift_per_hr": nf_tr["slope_per_hr"],
        "dc_offset_lsb_drift_per_hr": dc_tr["slope_per_hr"],
        "utc_clock_drift_ppm_median": utc_tr["median"],
        "heap_int_min_bytes": heap_min,
        "rx_desc_drops_delta": drops_delta,
    }
    summary = (
        f"{len(ordered)} sessions over {metrics['span_hours']:.2f} h: "
        f"cfo_drift={metrics['cfo_ppm_drift_per_hr']} ppm/h, "
        f"heap_min={heap_min}, rx_desc_drops_delta={drops_delta}."
    )
    return _diag_result(
        "R09",
        "Longitudinal Drift Summary",
        status,
        summary,
        metrics,
        details={
            "cfo_ppm_trend": cfo_tr,
            "noise_floor_db_trend": nf_tr,
            "dc_offset_lsb_trend": dc_tr,
            "utc_clock_drift_ppm_trend": utc_tr,
        },
    )


# =====================================================================
# Sprint 6 WP2: Sampling Phase Efficiency Evaluator
# =====================================================================


def evaluate_wp2_sampling_efficiency(
    schedules: Sequence[dict[str, Any]] | None = None,
    *,
    emitter_period_us: int = 20_000,
    emitter_window_us: int = 1_500,
    emitter_phase_us: int = 3_000,
    n_bursts: int = 60,
    capture_us: int = 1_024,
    seed: int = 2026,
) -> dict[str, Any]:
    """Sprint 6 WP2: Separate host wait from device capture time & compare valid decodes/s.

    Compares sampling schedules (by default ``fixed_91ms`` vs ``jittered_91ms`` vs
    ``fast_schedule``) on BOTH modulo phase uniformity AND the primary operational
    metric **effective valid decodes per second** (``valid_decodes / total_wall_time_s``),
    preventing optimization of gap uniformity alone when added host wait lowers net
    decode throughput.
    """
    sched_list: list[dict[str, Any]]
    if schedules is not None:
        sched_list = list(schedules)
    else:
        rng = random.Random(int(seed))
        # Build 3 canonical Sprint 6 WP2 schedules on a shared periodic broadcast emitter:
        # 1. fixed_91ms: fixed 91 ms cycle (device transfer + fixed host cadence, 0 gap std -> high aliasing risk)
        # 2. jittered_91ms: 91 ms base + uniform [0, 20] ms host jitter sleep (breaks aliasing, adds +10 ms host wait)
        # 3. fast_schedule: back-to-back device-paced cadence (~12.7 ms cycle, coprime to 5/10/20 ms, zero host sleep)
        specs = [
            ("fixed_91ms", "fixed", 14_000, 75_976, 0.0, 0.0),
            ("jittered_91ms", "jitter", 14_000, 75_976, 0.0, 20.0),
            ("fast_schedule", "fixed", 11_700, 0, 0.0, 0.0),
        ]
        sched_list = []
        for name, p_mode, dev_xfer_us, base_host_wait_us, j_min_ms, j_max_ms in specs:
            bursts_rec: list[dict[str, Any]] = []
            t_cursor_us = 1_000_000
            for idx in range(int(n_bursts)):
                if idx == 0:
                    host_wait_us = 0
                    applied_jit_ms = 0.0
                    gap_us = 0
                else:
                    jit_ms = rng.uniform(j_min_ms, j_max_ms) if p_mode == "jitter" else 0.0
                    applied_jit_ms = jit_ms
                    host_wait_us = int(base_host_wait_us + round(jit_ms * 1000.0))
                    gap_us = int(dev_xfer_us + host_wait_us)
                    t_cursor_us += gap_us
                start_us = t_cursor_us
                end_us = start_us + int(capture_us)
                t_cursor_us = end_us

                # Emitter is active for emitter_window_us every emitter_period_us starting at emitter_phase_us.
                # A burst yields a valid decode if the capture interval overlaps the emitter window.
                win_start = emitter_phase_us % emitter_period_us
                win_end = win_start + emitter_window_us
                b_mod_start = start_us % emitter_period_us
                b_mod_end = b_mod_start + int(capture_us)
                overlap = (
                    (b_mod_start < win_end and b_mod_end > win_start)
                    or (b_mod_end > emitter_period_us and (b_mod_end - emitter_period_us) > win_start)
                )
                bursts_rec.append({
                    "seq": idx,
                    "ts_us": end_us,
                    "capture_us": int(capture_us),
                    "gap_us": gap_us,
                    "samples": int(capture_us * 16),
                    "rate_msps": 16,
                    "device_transfer_us": 0 if idx == 0 else int(dev_xfer_us),
                    "host_wait_us": host_wait_us,
                    "applied_jitter_ms": round(applied_jit_ms, 4),
                    "valid_decode": bool(overlap),
                })
            sched_list.append({
                "name": name,
                "phase_mode": p_mode,
                "jitter_min_ms": j_min_ms,
                "jitter_max_ms": j_max_ms,
                "bursts": bursts_rec,
            })

    evaluated: list[dict[str, Any]] = []
    for sched in sched_list:
        name = str(sched["name"])
        b_recs = list(sched["bursts"])
        n = len(b_recs)
        if n == 0:
            continue
        p_mode = str(sched.get("phase_mode", "fixed"))
        j_min = float(sched.get("jitter_min_ms", 0.0))
        j_max = float(sched.get("jitter_max_ms", 0.0))

        timing = s3cap.compute_capture_timing(b_recs, rate_msps=16)
        phase_diag = s3cap.compute_phase_coverage_diagnostics(
            b_recs, phase_mode=p_mode, jitter_min_ms=j_min, jitter_max_ms=j_max
        )

        device_cap_us = int(timing["capture_us_total"])
        total_wall_us = max(1, int(timing["total_wall_us"]))

        # Separate host wait from device capture & device transfer overhead.
        host_wait_us_total = 0
        dev_xfer_us_total = 0
        for idx, b in enumerate(b_recs):
            if idx == 0:
                continue
            if "host_wait_us" in b:
                hw = max(0, int(b["host_wait_us"]))
            else:
                hw = max(0, int(round(float(b.get("applied_jitter_ms", 0.0)) * 1000.0)))
            gap = max(0, int(b.get("gap_us", 0)))
            if "device_transfer_us" in b:
                dx = max(0, int(b["device_transfer_us"]))
            else:
                dx = max(0, gap - hw)
            host_wait_us_total += hw
            dev_xfer_us_total += dx

        valid_decodes = sum(1 for b in b_recs if bool(b.get("valid_decode", False)))
        total_wall_s = total_wall_us / 1_000_000.0
        dev_cap_s = device_cap_us / 1_000_000.0
        dev_xfer_s = dev_xfer_us_total / 1_000_000.0
        host_wait_s = host_wait_us_total / 1_000_000.0
        eff_decodes_per_s = valid_decodes / total_wall_s
        decodes_per_cap_s = (valid_decodes / dev_cap_s) if dev_cap_s > 0.0 else 0.0

        h10 = phase_diag["gap_mod_us"]["10000"]
        h20 = phase_diag["gap_mod_us"]["20000"]
        evaluated.append({
            "schedule": name,
            "phase_mode": p_mode,
            "burst_count": n,
            "valid_decodes": valid_decodes,
            "decode_hit_rate_per_burst": round(valid_decodes / n, 6),
            "effective_valid_decodes_per_s": round(eff_decodes_per_s, 4),
            "valid_decodes_per_capture_s": round(decodes_per_cap_s, 2),
            "bursts_per_s": round(n / total_wall_s, 4),
            "device_capture_time_s": round(dev_cap_s, 6),
            "device_transfer_time_s": round(dev_xfer_s, 6),
            "host_wait_time_s": round(host_wait_s, 6),
            "total_wall_time_s": round(total_wall_s, 6),
            "capture_duty_cycle_eta": round(dev_cap_s / total_wall_s, 6),
            "host_wait_fraction": round(host_wait_s / total_wall_s, 6),
            "gap_median_ms": round(timing["gap_us_median"] / 1000.0, 3),
            "phase_uniformity_10ms": h10["uniformity_score"],
            "phase_uniformity_20ms": h20["uniformity_score"],
            "bin_occupancy_20ms": h20["bin_occupancy"],
            "aliasing_risk": phase_diag["overall_aliasing_risk"],
        })

    ranked = sorted(evaluated, key=lambda r: r["effective_valid_decodes_per_s"], reverse=True)
    best = ranked[0] if ranked else None
    by_name = {r["schedule"]: r for r in evaluated}
    speedup_fast_vs_fixed = None
    if "fast_schedule" in by_name and "fixed_91ms" in by_name:
        denom = max(by_name["fixed_91ms"]["effective_valid_decodes_per_s"], 1e-9)
        speedup_fast_vs_fixed = round(by_name["fast_schedule"]["effective_valid_decodes_per_s"] / denom, 3)

    metrics = {
        "schema": WP2_EFFICIENCY_SCHEMA,
        "schedules_evaluated": len(evaluated),
        "best_schedule_by_decodes_per_s": best["schedule"] if best else None,
        "best_effective_valid_decodes_per_s": best["effective_valid_decodes_per_s"] if best else 0.0,
        "fast_vs_fixed_decodes_per_s_ratio": speedup_fast_vs_fixed,
    }
    summary = (
        f"Evaluated {len(evaluated)} schedules: top throughput = "
        f"{best['schedule']} ({best['effective_valid_decodes_per_s']:.2f} valid decodes/s, "
        f"host_wait={best['host_wait_fraction'] * 100.0:.1f}%)."
        if best
        else "No schedules evaluated."
    )
    return _diag_result(
        "WP2",
        "Sampling Phase Efficiency (Host Wait vs Device Capture)",
        "PASS" if evaluated else "SKIP",
        summary,
        metrics,
        details={"schedules": evaluated, "ranking": [r["schedule"] for r in ranked]},
    )


# =====================================================================
# Unified Suite Runner (mock / replay / live) + JSON & Markdown Reports
# =====================================================================


def parse_test_selection(spec: str | Sequence[str]) -> tuple[str, ...]:
    """Parse ``--tests`` selector (``all`` or comma-separated subset of R01..R09, WP2)."""
    if isinstance(spec, str):
        tokens = [t.strip().upper() for t in spec.split(",") if t.strip()]
    else:
        tokens = [str(t).strip().upper() for t in spec if str(t).strip()]
    if not tokens or "ALL" in tokens:
        return ALL_DIAGNOSTIC_IDS
    selected: list[str] = []
    for tok in tokens:
        if tok not in ALL_DIAGNOSTIC_IDS:
            raise ValueError(f"unknown diagnostic test ID {tok!r}; allowed: {', '.join(ALL_DIAGNOSTIC_IDS)}")
        if tok not in selected:
            selected.append(tok)
    return tuple(selected)


def _load_replay_captures(replay_paths: Sequence[str | Path]) -> list[dict[str, Any]]:
    files: list[Path] = []
    for raw in replay_paths:
        p = Path(raw)
        if p.is_dir():
            files.extend(sorted(p.rglob("*.json")))
        elif p.is_file():
            files.append(p)
        else:
            raise FileNotFoundError(f"replay path not found: {p}")
    loaded: list[dict[str, Any]] = []
    for fp in files:
        try:
            meta = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if "iq_file" not in meta and fp.suffix == ".json":
            continue
        cap = sdr.load_iq8_capture(fp, verify_crc=True)
        loaded.append(cap)
    return loaded


def run_receiver_diagnostics_suite(
    *,
    source: str = "mock",
    tests: str | Sequence[str] = "all",
    port: str | None = None,
    transport: str = s3cap.TRANSPORT_AUTO,
    baud: int = s3cap.DEFAULT_INIT_BAUD,
    replay_paths: Sequence[str | Path] = (),
    seed: int = 2026,
    crosscheck_upstream: bool = False,
    upstream_dir: str | Path = DEFAULT_SPACE_OBS_DIR,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Execute unified SO-01 (R01-R09) + SO-02 + SO-03 + Sprint 6 WP2 receiver diagnostics."""
    norm_source = str(source).strip().lower()
    if norm_source not in ("mock", "replay", "live"):
        raise ValueError(f"source must be mock, replay, or live; got {source!r}")
    selected = parse_test_selection(tests)
    results: dict[str, dict[str, Any]] = {}
    device_state: dict[str, Any] = {}

    if norm_source == "mock":
        rng = random.Random(int(seed))
        # Generate deterministic mock captures via MockS3IqSerial for R01/R07/health.
        mock_ser = s3cap.MockS3IqSerial(
            tone_mhz=1.0, amplitude=64.0, inter_burst_gap_us=15_000, rx_desc_drops=0, console="usb_jtag"
        )
        # Deterministic synthetic clock probes (+22.5 ppm drift, 2 ms RTT).
        base_utc = 1_798_700_000.0
        true_slope = 1.0 + 22.5e-6
        clock_probes = [
            {
                "source": "UINFO",
                "device_uptime_ms": int(t_dev * 1000),
                "host_t0_utc_s": base_utc + true_slope * t_dev - 0.001,
                "host_t1_utc_s": base_utc + true_slope * t_dev + 0.001,
                "boot_id": "mock0001",
            }
            for t_dev in (1.0, 11.0, 21.0, 31.0)
        ]
        cap_res = s3cap.run_capture_session(
            ser=mock_ser,
            freq_mhz=2402,
            samples=4096,
            rate_msps=16,
            bursts=5,
            transport="usb_jtag",
            utc_clock_samples=clock_probes,
        )
        device_state = dict(cap_res["final_device_state"])
        raw_payload = cap_res["payload"]
        mock_bursts: list[dict[str, Any]] = []
        for b in cap_res["bursts"]:
            off = int(b["byte_offset"])
            nbytes = int(b["bytes"])
            entry = dict(b)
            entry["iq"] = sdr.iq8_unpack(raw_payload[off : off + nbytes], negate_q=True)
            mock_bursts.append(entry)

        if "R01" in selected:
            results["R01"] = run_r01_sample_rate_length_check(
                mock_bursts, expected_rate_msps=16.0, expected_samples=4096, expected_tone_hz=1_000_000.0, use_numpy=use_numpy
            )
        if "R02" in selected:
            results["R02"] = run_r02_iq_sign_and_irr(
                mock_bursts[0]["iq"], DEFAULT_SAMPLE_RATE_HZ, expected_tone_hz=1_000_000.0, use_numpy=use_numpy
            )
        if "R03" in selected:
            r03_recs: list[dict[str, Any]] = []
            for f_mhz in (2140.0, 2402.0, 2655.0):
                for g_code in (20, 40, 60, 75):
                    sigma = 1.5 * (10.0 ** ((g_code - 20) / 40.0))
                    iq_noise = [
                        complex(
                            max(-128, min(127, int(round(rng.gauss(0.0, sigma))))),
                            max(-128, min(127, int(round(rng.gauss(0.0, sigma))))),
                        )
                        for _ in range(2048)
                    ]
                    r03_recs.append({"freq_mhz": f_mhz, "gain_code": g_code, "rate_msps": 16, "iq": iq_noise})
            results["R03"] = run_r03_noise_floor_sweep(r03_recs, use_numpy=use_numpy)
        if "R04" in selected:
            r04_recs: list[dict[str, Any]] = []
            for k in range(6):
                dc_i = 12.0 + 0.05 * k
                dc_q = -8.0 - 0.03 * k
                iq_dc = [
                    complex(dc_i + rng.gauss(0.0, 3.0), dc_q + rng.gauss(0.0, 3.0))
                    for _ in range(2048)
                ]
                r04_recs.append({"freq_mhz": 2402.0, "t_s": float(k * 10.0), "rate_msps": 16, "iq": iq_dc})
            results["R04"] = run_r04_dc_offset_analysis(r04_recs, use_numpy=use_numpy)
        if "R05" in selected:
            # LO1=2400 MHz, LO2=2402 MHz (+2 MHz shift):
            # External carrier at 2403.0 MHz -> +3.0 MHz at LO1, +1.0 MHz at LO2.
            # Internal spur stationary at -5.0 MHz in both captures.
            n5 = 4096
            def _mk_tone_pair(ext_bb_hz: float, spur_bb_hz: float, s_offset: int) -> list[complex]:
                r_loc = random.Random(int(seed) + s_offset)
                out5: list[complex] = []
                for k in range(n5):
                    z = (
                        35.0 * cmath.exp(2j * math.pi * ext_bb_hz * k / DEFAULT_SAMPLE_RATE_HZ)
                        + 25.0 * cmath.exp(2j * math.pi * spur_bb_hz * k / DEFAULT_SAMPLE_RATE_HZ)
                        + complex(r_loc.gauss(0.0, 2.0), r_loc.gauss(0.0, 2.0))
                    )
                    out5.append(z)
                return out5
            iq_lo1 = _mk_tone_pair(+3_000_000.0, -5_000_000.0, 501)
            iq_lo2 = _mk_tone_pair(+1_000_000.0, -5_000_000.0, 502)
            results["R05"] = run_r05_lo_shift_spur_separation(
                iq_lo1, 2400.0, iq_lo2, 2402.0, sample_rate_hz=DEFAULT_SAMPLE_RATE_HZ, use_numpy=use_numpy
            )
        if "R06" in selected:
            f0_hz = 2_402_000_000.0
            r06_obs = []
            for k in range(12):
                t_s = float(k * 5.0)
                doppler = 1_200.0 * math.sin(0.05 * t_s)
                b_rx = 36_000.0 + 1.5 * t_s
                b_tx = 200.0
                eta = rng.gauss(0.0, 25.0)
                r06_obs.append({
                    "t_s": t_s,
                    "f0_hz": f0_hz,
                    "doppler_hz": doppler,
                    "b_tx_hz": b_tx,
                    "f_obs_hz": f0_hz + doppler + b_rx + b_tx + eta,
                })
            results["R06"] = run_r06_frequency_offset_drift_model(r06_obs)
        if "R07" in selected:
            gt_utc = [
                base_utc + true_slope * ((int(b["ts_us"]) - int(b["capture_us"])) / 1_000_000.0)
                for b in mock_bursts
            ]
            results["R07"] = run_r07_utc_clock_accuracy(
                clock_model=cap_res["utc_clock_model"],
                bursts=mock_bursts,
                ground_truth_utc_s=gt_utc,
            )
        if "R08" in selected:
            results["R08"] = run_r08_ble_raw_iq_diagnostics(
                seed=seed,
                crosscheck_upstream=crosscheck_upstream,
                upstream_dir=upstream_dir,
                use_numpy=use_numpy,
            )
        if "R09" in selected:
            r09_sessions = [
                {
                    "epoch_s": base_utc + i * 1800.0,
                    "cfo_ppm": 15.0 + 0.15 * i,
                    "noise_floor_db": -22.5 + 0.05 * i,
                    "dc_offset_lsb": 14.0 + 0.2 * i,
                    "utc_clock_drift_ppm": 22.5 + 0.1 * i,
                    "heap_int_min": 118_000 - i * 128,
                    "rx_desc_drops": 0,
                }
                for i in range(6)
            ]
            results["R09"] = run_r09_longitudinal_drift_summary(r09_sessions)
        if "WP2" in selected:
            results["WP2"] = evaluate_wp2_sampling_efficiency(seed=seed)

    elif norm_source == "replay":
        if not replay_paths:
            raise ValueError("--replay-path is required when --source replay")
        captures = _load_replay_captures(replay_paths)
        if not captures:
            raise ValueError("no valid .json + .iq8 captures found under replay_paths")

        all_bursts: list[dict[str, Any]] = []
        replay_sessions: list[dict[str, Any]] = []
        r03_recs = []
        r04_recs = []
        r09_sessions = []
        clock_model_first: dict[str, Any] | None = None
        for idx, cap in enumerate(captures):
            meta = cap["metadata"]
            if clock_model_first is None and meta.get("utc_clock_model"):
                clock_model_first = meta["utc_clock_model"]
            fds = meta.get("final_device_state") or {}
            if fds:
                device_state = dict(fds)
            fc_mhz = cap["center_freq_hz"] / 1_000_000.0
            rate_msps = cap["sample_rate_hz"] / 1_000_000.0
            meta_bursts = meta.get("bursts") or []
            sess_bursts: list[dict[str, Any]] = []
            for b_i, b_obj in enumerate(cap["bursts"]):
                mb = meta_bursts[b_i] if b_i < len(meta_bursts) else {}
                rec = {
                    "seq": b_obj.seq,
                    "ts_us": b_obj.ts_us,
                    "capture_us": b_obj.capture_us,
                    "gap_us": b_obj.gap_us,
                    "samples": b_obj.samples,
                    "rate_msps": b_obj.rate_msps or rate_msps,
                    "sample_rate_hz": cap["sample_rate_hz"],
                    "freq_mhz": b_obj.freq_mhz or fc_mhz,
                    "gain_code": b_obj.gain_code,
                    "pll_in_window": b_obj.pll_in_window,
                    "crc_ok": b_obj.crc32_ok,
                    "iq": b_obj.iq,
                }
                for uk in ("burst_start_utc_iso", "burst_start_utc_epoch_s", "utc_uncertainty_s", "applied_jitter_ms"):
                    if uk in mb:
                        rec[uk] = mb[uk]
                all_bursts.append(rec)
                sess_bursts.append(rec)
                r03_recs.append(rec)
                r04_recs.append(rec)
            replay_sessions.append({
                "name": "replay_capture" if len(captures) == 1 else f"replay_{idx}_{int(round(fc_mhz))}mhz",
                "phase_mode": str(meta.get("phase_mode", "fixed")),
                "jitter_min_ms": float(meta.get("jitter_min_ms", 0.0)),
                "jitter_max_ms": float(meta.get("jitter_max_ms", 0.0)),
                "bursts": sess_bursts,
            })

            # Longitudinal point per replay capture.
            sp0 = sdr.compute_spectrum(cap["bursts"][0].iq, cap["sample_rate_hz"], fft_size=256, use_numpy=use_numpy)
            st0 = sdr.analyze_iq_explorer(cap["bursts"][0].iq, cap["sample_rate_hz"])
            r09_sessions.append({
                "epoch_s": float(
                    meta_bursts[0].get("burst_start_utc_epoch_s", idx * 60.0)
                    if meta_bursts
                    else idx * 60.0
                ),
                "noise_floor_db": sp0["noise_floor_db"],
                "dc_offset_lsb": st0["dc_offset_mag"],
                "utc_clock_drift_ppm": (
                    meta["utc_clock_model"]["clock_drift_ppm"] if meta.get("utc_clock_model") else None
                ),
                "heap_int_min": fds.get("heap_int_min"),
                "rx_desc_drops": fds.get("rx_desc_drops"),
            })

        if "R01" in selected:
            results["R01"] = run_r01_sample_rate_length_check(
                all_bursts,
                expected_rate_msps=captures[0]["sample_rate_hz"] / 1e6,
                use_numpy=use_numpy,
            )
        if "R02" in selected:
            b0 = all_bursts[0]
            results["R02"] = run_r02_iq_sign_and_irr(
                b0["iq"], b0["sample_rate_hz"], center_freq_mhz=b0["freq_mhz"], use_numpy=use_numpy
            )
        if "R03" in selected:
            results["R03"] = run_r03_noise_floor_sweep(r03_recs, use_numpy=use_numpy)
        if "R04" in selected:
            results["R04"] = run_r04_dc_offset_analysis(r04_recs, use_numpy=use_numpy)
        if "R05" in selected:
            distinct_freqs: dict[float, dict[str, Any]] = {}
            for b in all_bursts:
                f = float(b["freq_mhz"])
                if f not in distinct_freqs:
                    distinct_freqs[f] = b
            fsorted = sorted(distinct_freqs.keys())
            if len(fsorted) >= 2:
                b1, b2 = distinct_freqs[fsorted[0]], distinct_freqs[fsorted[1]]
                results["R05"] = run_r05_lo_shift_spur_separation(
                    b1["iq"], fsorted[0], b2["iq"], fsorted[1], sample_rate_hz=b1["sample_rate_hz"], use_numpy=use_numpy
                )
            else:
                results["R05"] = _diag_result(
                    "R05",
                    "LO-Shift Spur and Image Separation",
                    "SKIP",
                    "Replay bundle has < 2 distinct center frequencies.",
                    {"distinct_frequencies": len(fsorted)},
                )
        if "R06" in selected:
            obs_r06: list[dict[str, Any]] = []
            for b in all_bursts:
                dec = decode_ble_1m_iq(b["iq"], b["freq_mhz"], sample_rate_hz=b["sample_rate_hz"], use_numpy=use_numpy)
                for p in dec["packets"]:
                    t_s = float(b.get("burst_start_utc_epoch_s", b["ts_us"] / 1e6))
                    f0 = p["channel_freq_mhz"] * 1_000_000.0
                    obs_r06.append({"t_s": t_s, "f0_hz": f0, "f_obs_hz": f0 + p["cfo_hz"]})
            results["R06"] = run_r06_frequency_offset_drift_model(obs_r06)
        if "R07" in selected:
            results["R07"] = run_r07_utc_clock_accuracy(clock_model=clock_model_first, bursts=all_bursts)
        if "R08" in selected:
            results["R08"] = run_r08_ble_raw_iq_diagnostics(bursts=all_bursts, use_numpy=use_numpy)
        if "R09" in selected:
            results["R09"] = run_r09_longitudinal_drift_summary(r09_sessions)
        if "WP2" in selected:
            replay_schedules: list[dict[str, Any]] = []
            for sess in replay_sessions:
                sess_marked = []
                for b in sess["bursts"]:
                    dec = decode_ble_1m_iq(b["iq"], b["freq_mhz"], sample_rate_hz=b["sample_rate_hz"], use_numpy=use_numpy)
                    sess_marked.append({**b, "valid_decode": dec["packets_decoded"] > 0})
                replay_schedules.append({
                    "name": sess["name"],
                    "phase_mode": sess["phase_mode"],
                    "jitter_min_ms": sess["jitter_min_ms"],
                    "jitter_max_ms": sess["jitter_max_ms"],
                    "bursts": sess_marked,
                })
            results["WP2"] = evaluate_wp2_sampling_efficiency(schedules=replay_schedules)

    else:  # live
        if not port:
            raise ValueError("--port is required when --source live")
        ok_ser, msg_ser = s3cap.check_pyserial_available()
        if not ok_ser:
            raise RuntimeError(msg_ser)
        # Execute bounded strictly receive-only live capture sweeps on S3 (always IDLE/115200 teardown).
        live_caps: list[dict[str, Any]] = []
        for freq_mhz in (2402, 2404, 2426):
            res_live = s3cap.run_capture_session(
                port=port,
                freq_mhz=freq_mhz,
                samples=8192,
                rate_msps=16,
                bursts=4,
                capture_baud=baud,
                transport=transport,
                calibrate_utc_clock=True,
            )
            device_state = dict(res_live["final_device_state"])
            live_caps.append(res_live)
        live_bursts: list[dict[str, Any]] = []
        live_sessions: list[dict[str, Any]] = []
        for cap_l in live_caps:
            raw_l = cap_l["payload"]
            sess_bursts_l: list[dict[str, Any]] = []
            for b in cap_l["bursts"]:
                off = int(b["byte_offset"])
                nb = int(b["bytes"])
                rec_l = {
                    **b,
                    "sample_rate_hz": float(cap_l["rate_msps"]) * 1e6,
                    "iq": sdr.iq8_unpack(raw_l[off : off + nb], negate_q=True),
                }
                live_bursts.append(rec_l)
                sess_bursts_l.append(rec_l)
            live_sessions.append({
                "name": f"live_{int(cap_l['freq_mhz'])}mhz",
                "freq_mhz": int(cap_l["freq_mhz"]),
                "phase_mode": str(cap_l.get("phase_mode", "fixed")),
                "jitter_min_ms": float(cap_l.get("jitter_min_ms", 0.0)),
                "jitter_max_ms": float(cap_l.get("jitter_max_ms", 0.0)),
                "utc_clock_model": cap_l.get("utc_clock_model"),
                "final_device_state": dict(cap_l.get("final_device_state", {})),
                "bursts": sess_bursts_l,
            })
        if "R01" in selected:
            results["R01"] = run_r01_sample_rate_length_check(live_bursts, expected_rate_msps=16.0, use_numpy=use_numpy)
        if "R02" in selected:
            results["R02"] = run_r02_iq_sign_and_irr(
                live_bursts[0]["iq"], 16e6, center_freq_mhz=2402.0, use_numpy=use_numpy
            )
        if "R03" in selected:
            results["R03"] = run_r03_noise_floor_sweep(live_bursts, use_numpy=use_numpy)
        if "R04" in selected:
            results["R04"] = run_r04_dc_offset_analysis(live_bursts, use_numpy=use_numpy)
        if "R05" in selected and len(live_caps) >= 2:
            b1 = live_bursts[0]
            b2 = next((b for b in live_bursts if int(b["freq_mhz"]) == 2404), live_bursts[-1])
            results["R05"] = run_r05_lo_shift_spur_separation(
                b1["iq"], float(b1["freq_mhz"]), b2["iq"], float(b2["freq_mhz"]), use_numpy=use_numpy
            )
        if "R06" in selected:
            obs_live: list[dict[str, Any]] = []
            for b in live_bursts:
                dec = decode_ble_1m_iq(b["iq"], b["freq_mhz"], sample_rate_hz=b["sample_rate_hz"], use_numpy=use_numpy)
                for p in dec["packets"]:
                    t_s = float(b.get("burst_start_utc_epoch_s", b["ts_us"] / 1e6))
                    f0 = p["channel_freq_mhz"] * 1e6
                    obs_live.append({"t_s": t_s, "f0_hz": f0, "f_obs_hz": f0 + p["cfo_hz"]})
            results["R06"] = run_r06_frequency_offset_drift_model(obs_live)
        if "R07" in selected:
            all_live_probes: list[dict[str, Any]] = []
            for cap_l in live_caps:
                cm = cap_l.get("utc_clock_model")
                if isinstance(cm, dict) and isinstance(cm.get("probes"), list):
                    for pr in cm["probes"]:
                        if "device_time_s" in pr and "host_t0_utc_s" in pr and "host_t1_utc_s" in pr:
                            all_live_probes.append({
                                "source": pr.get("source", "UINFO"),
                                "device_time_s": pr["device_time_s"],
                                "host_t0_utc_s": pr["host_t0_utc_s"],
                                "host_t1_utc_s": pr["host_t1_utc_s"],
                                "boot_id": pr.get("boot_id"),
                            })
            agg_clock = (
                s3cap.fit_device_utc_clock(all_live_probes, min_span_s=5.0)
                if all_live_probes
                else live_caps[0].get("utc_clock_model")
            )
            results["R07"] = run_r07_utc_clock_accuracy(
                clock_model=agg_clock, bursts=live_bursts
            )
        if "R08" in selected:
            results["R08"] = run_r08_ble_raw_iq_diagnostics(bursts=live_bursts, use_numpy=use_numpy)
        if "R09" in selected:
            r09_live_sessions = []
            for idx_s, sess_l in enumerate(live_sessions):
                if not sess_l["bursts"]:
                    continue
                b0 = sess_l["bursts"][0]
                fds_l = sess_l["final_device_state"]
                r09_live_sessions.append({
                    "epoch_s": float(b0.get("burst_start_utc_epoch_s", b0["ts_us"] / 1e6 if b0.get("ts_us") else idx_s)),
                    "utc_clock_drift_ppm": (
                        sess_l["utc_clock_model"]["clock_drift_ppm"] if sess_l.get("utc_clock_model") else None
                    ),
                    "heap_int_min": fds_l.get("heap_int_min", device_state.get("heap_int_min")),
                    "rx_desc_drops": fds_l.get("rx_desc_drops", device_state.get("rx_desc_drops")),
                })
            results["R09"] = run_r09_longitudinal_drift_summary(r09_live_sessions)
        if "WP2" in selected:
            live_wp2_schedules: list[dict[str, Any]] = []
            for sess_l in live_sessions:
                sess_marked_l = []
                for b in sess_l["bursts"]:
                    dec = decode_ble_1m_iq(
                        b["iq"], b["freq_mhz"], sample_rate_hz=b["sample_rate_hz"], use_numpy=use_numpy
                    )
                    sess_marked_l.append({**b, "valid_decode": dec["packets_decoded"] > 0})
                live_wp2_schedules.append({
                    "name": sess_l["name"],
                    "phase_mode": sess_l["phase_mode"],
                    "jitter_min_ms": sess_l["jitter_min_ms"],
                    "jitter_max_ms": sess_l["jitter_max_ms"],
                    "bursts": sess_marked_l,
                })
            results["WP2"] = evaluate_wp2_sampling_efficiency(schedules=live_wp2_schedules)

    statuses = [r["status"] for r in results.values()]
    overall = (
        "FAIL"
        if "FAIL" in statuses
        else ("WARN" if "WARN" in statuses else "PASS")
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": norm_source,
        "tests_requested": list(selected),
        "overall_status": overall,
        "pass_count": sum(1 for s in statuses if s == "PASS"),
        "warn_count": sum(1 for s in statuses if s == "WARN"),
        "fail_count": sum(1 for s in statuses if s == "FAIL"),
        "skip_count": sum(1 for s in statuses if s == "SKIP"),
        "numpy_enabled": HAS_NUMPY,
        "device_state": device_state,
        "results": results,
    }


def render_diagnostics_markdown(report: dict[str, Any]) -> str:
    """Render a concise, evidence-linked Markdown report from a diagnostics suite result."""
    lines = [
        f"# Receiver Diagnostics Report ({report['source']})",
        "",
        (
            f"Overall status: **{report['overall_status']}** "
            f"(`PASS={report['pass_count']}`, `WARN={report['warn_count']}`, "
            f"`FAIL={report['fail_count']}`, `SKIP={report['skip_count']}`)."
        ),
        f"Generated UTC: `{report['generated_at_utc']}` | NumPy: `{report['numpy_enabled']}`.",
        "",
        "| ID | Diagnostic | Status | Summary |",
        "| --- | --- | --- | --- |",
    ]
    for tid in report.get("tests_requested", []):
        r = report["results"].get(tid)
        if not r:
            continue
        lines.append(f"| `{r['test_id']}` | {r['name']} | **{r['status']}** | {r['summary']} |")

    dev = report.get("device_state") or {}
    if dev:
        lines.extend([
            "",
            "## Device Health Snapshot",
            "",
            (
                f"- `rf_owner={dev.get('rf_owner')}`, `rf_uncertain={dev.get('rf_uncertain')}`, "
                f"`heap_int_min={dev.get('heap_int_min')}`, `rx_desc_drops={dev.get('rx_desc_drops')}`, "
                f"`baud_reverted_to_115200={dev.get('baud_reverted_to_115200')}`."
            ),
        ])

    wp2 = report["results"].get("WP2")
    if wp2 and wp2.get("details", {}).get("schedules"):
        lines.extend([
            "",
            "## Sprint 6 WP2 Sampling Phase Efficiency",
            "",
            "| Schedule | Mode | Valid Decodes | Effective Decodes/s | Device Capture (s) | Host Wait (s) | Host Wait % | Mod-20 ms Uniformity |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ])
        for row in wp2["details"]["schedules"]:
            lines.append(
                f"| `{row['schedule']}` | `{row['phase_mode']}` | {row['valid_decodes']}/{row['burst_count']} "
                f"| {row['effective_valid_decodes_per_s']:.2f} | {row['device_capture_time_s']:.4f} "
                f"| {row['host_wait_time_s']:.4f} | {row['host_wait_fraction'] * 100.0:.1f}% "
                f"| {row['phase_uniformity_20ms']:.3f} |"
            )

    lines.append("")
    return "\n".join(lines)


def write_diagnostics_report(report: dict[str, Any], out_dir: str | Path) -> dict[str, Path]:
    """Write ``receiver_diagnostics_report.json`` and ``receiver_diagnostics_report.md``."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "receiver_diagnostics_report.json"
    md_path = out / "receiver_diagnostics_report.md"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_diagnostics_markdown(report), encoding="utf-8")
    return {"json": json_path, "markdown": md_path}


def run_selftest(*, seed: int = 2026) -> dict[str, Any]:
    """Run deterministic offline self-test across R01-R09, SO-02 BLE, SO-03 UTC, and WP2."""
    report = run_receiver_diagnostics_suite(source="mock", tests="all", seed=seed)
    # Also verify negative-control IQ-sign inversion detection & AWGN zero-false-positive check.
    adva = bytes([0x01, 0x00, 0x00, 0x00, 0x00, 0x02])
    syn_inv = synthesize_ble_adv_iq16msps(
        37, adva, b"INV-CHECK", cfo_hz=15_000.0, snr_db=20.0, gain=64.0, seed=seed + 901, invert_iq=True
    )
    dec_inv = decode_ble_1m_iq(syn_inv["iq"], 2402.0, channels=(37,))
    inv_ok = (
        dec_inv["packets_decoded"] == 0
        and dec_inv["inverted_packets_decoded"] == 1
        and dec_inv["spectral_orientation"] == "inverted"
        and dec_inv["iq_sign_ok"] is False
    )

    rng = random.Random(seed + 902)
    awgn = [complex(rng.gauss(0.0, 20.0), rng.gauss(0.0, 20.0)) for _ in range(8192)]
    dec_awgn = decode_ble_1m_iq(awgn, 2402.0, channels=(37,))
    awgn_ok = dec_awgn["packets_decoded"] == 0 and dec_awgn["inverted_packets_decoded"] == 0

    selftest_ok = report["overall_status"] == "PASS" and inv_ok and awgn_ok
    report["selftest_checks"] = {
        "suite_all_pass": report["overall_status"] == "PASS",
        "iq_sign_inversion_detected": inv_ok,
        "awgn_zero_false_crc24": awgn_ok,
        "ok": selftest_ok,
    }
    if not selftest_ok:
        report["overall_status"] = "FAIL"
    return report


# =====================================================================
# D02: Multi-Source BLE CFO/Drift Model & 12h Long-Term RX Engine
# =====================================================================


def _replace_file_with_retry(src: Path, dst: Path, *, max_attempts: int = 20) -> None:
    """Retry-safe atomic replace for Windows concurrent readers."""
    for attempt in range(max_attempts):
        try:
            os.replace(str(src), str(dst))
            return
        except PermissionError:
            if attempt + 1 >= max_attempts:
                raise
            time.sleep(min(0.25, 0.02 * (attempt + 1)))


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    _replace_file_with_retry(tmp, path)


def _iqr(values: Sequence[float]) -> float:
    if len(values) < 2:
        return 0.0
    s = sorted(float(v) for v in values)
    n = len(s)
    q1 = s[n // 4]
    q3 = s[(3 * n) // 4]
    return float(q3 - q1)


def _mad(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    med = _median(values)
    return _median([abs(float(v) - med) for v in values])


def _theil_sen_fit(
    xs: Sequence[float],
    ys: Sequence[float],
    *,
    max_points: int = 64,
) -> tuple[float, float, float, float]:
    """Pure-Python robust Theil-Sen line fit returning ``(slope, intercept, mad_resid, rmse_resid)``."""
    n = len(xs)
    if n < 2 or len(ys) != n:
        med_y = _median(ys) if ys else 0.0
        return 0.0, med_y, 0.0, 0.0

    if n > max_points:
        step = float(n - 1) / float(max_points - 1)
        idxs = sorted({int(round(i * step)) for i in range(max_points)})
    else:
        idxs = list(range(n))

    slopes: list[float] = []
    for a_pos in range(len(idxs)):
        i = idxs[a_pos]
        xi = float(xs[i])
        yi = float(ys[i])
        for b_pos in range(a_pos + 1, len(idxs)):
            j = idxs[b_pos]
            dx = float(xs[j]) - xi
            if abs(dx) > 1e-6:
                slopes.append((float(ys[j]) - yi) / dx)

    slope = _median(slopes) if slopes else 0.0
    intercept = _median([float(y) - slope * float(x) for x, y in zip(xs, ys)])
    resids = [float(y) - (slope * float(x) + intercept) for x, y in zip(xs, ys)]
    mad_resid = _mad(resids)
    rmse_resid = math.sqrt(sum(r * r for r in resids) / float(n))
    return slope, intercept, mad_resid, rmse_resid


def estimate_multi_source_ble_cfo_model(
    ble_packets: Sequence[dict[str, Any]],
    *,
    min_drift_span_s: float = 10.0,
    bootstrap_iters: int = 500,
    seed: int = 2027,
) -> dict[str, Any]:
    """Decompose multi-emitter BLE CFO observations into receiver XTAL offset vs TX spread.

    Groups packets strictly by redacted ``adva_hash`` (never raw MAC addresses).
    Each packet dict should provide ``adva_hash``, ``cfo_hz`` (and optional
    ``channel_freq_mhz`` / ``freq_mhz`` and ``t_s`` / ``burst_start_utc_epoch_s``).
    """
    by_emitter: dict[str, list[dict[str, float]]] = {}
    for pkt in ble_packets:
        h = str(pkt.get("adva_hash") or "").strip()
        if not h or "cfo_hz" not in pkt:
            continue
        cfo_hz = float(pkt["cfo_hz"])
        f0_mhz = float(pkt.get("channel_freq_mhz") or pkt.get("freq_mhz") or 2402.0)
        if f0_mhz <= 0.0:
            continue
        cfo_ppm = (cfo_hz / (f0_mhz * 1e6)) * 1e6
        t_s = float(pkt.get("t_s") if pkt.get("t_s") is not None else pkt.get("burst_start_utc_epoch_s", 0.0))
        by_emitter.setdefault(h, []).append({"t_s": t_s, "cfo_hz": cfo_hz, "cfo_ppm": cfo_ppm, "f0_mhz": f0_mhz})

    if not by_emitter:
        return {
            "schema": "fg-ble-multi-source-cfo-v1",
            "packet_count": 0,
            "emitter_count": 0,
            "total_outlier_packets": 0,
            "rx_xtal_offset_ppm_median": None,
            "rx_xtal_offset_ppm_iqr": None,
            "rx_xtal_offset_ppm_mad": None,
            "rx_xtal_offset_ppm_ci95": None,
            "between_emitter_spread_ppm": None,
            "within_emitter_residual_hz": None,
            "within_emitter_residual_ppm": None,
            "within_emitter_robust_residual_hz": None,
            "within_emitter_robust_residual_ppm": None,
            "emitters": [],
        }

    emitter_summaries: list[dict[str, Any]] = []
    emitter_medians_ppm: list[float] = []
    within_res_sq_hz: list[float] = []
    within_res_sq_ppm: list[float] = []
    within_robust_res_sq_hz: list[float] = []
    within_robust_res_sq_ppm: list[float] = []
    total_pkts = 0
    total_outliers = 0

    for h in sorted(by_emitter):
        pts = sorted(by_emitter[h], key=lambda x: x["t_s"])
        total_pkts += len(pts)
        cfos_hz = [p["cfo_hz"] for p in pts]
        cfos_ppm = [p["cfo_ppm"] for p in pts]
        ts = [p["t_s"] for p in pts]
        span_s = max(ts) - min(ts) if len(ts) >= 2 else 0.0
        med_ppm = _median(cfos_ppm)
        emitter_medians_ppm.append(med_ppm)

        # Robust inlier screening against sporadic demod outliers.
        if len(pts) >= 4:
            med_hz = _median(cfos_hz)
            mad_hz = _mad(cfos_hz)
            cutoff_hz = max(3.5 * 1.4826 * mad_hz, 2000.0)
            inliers = [p for p in pts if abs(p["cfo_hz"] - med_hz) <= cutoff_hz]
            if len(inliers) < 2:
                inliers = pts
            outlier_cnt = len(pts) - len(inliers)
        else:
            inliers = pts
            outlier_cnt = 0
        total_outliers += outlier_cnt

        drift_hz_s: float | None = None
        drift_ppm_min: float | None = None
        rmse_hz: float | None = None
        rmse_ppm: float | None = None
        if len(pts) >= 2 and span_s >= float(min_drift_span_s):
            t0 = ts[0]
            rel_t = [t - t0 for t in ts]
            slope_hz, _, rmse_hz_v = _linear_fit(rel_t, cfos_hz)
            slope_ppm, _, rmse_ppm_v = _linear_fit(rel_t, cfos_ppm)
            drift_hz_s = round(slope_hz, 4)
            drift_ppm_min = round(slope_ppm * 60.0, 6)
            rmse_hz = round(rmse_hz_v, 3)
            rmse_ppm = round(rmse_ppm_v, 6)
            for _ in pts:
                within_res_sq_hz.append(rmse_hz_v * rmse_hz_v)
                within_res_sq_ppm.append(rmse_ppm_v * rmse_ppm_v)
        elif len(pts) >= 2:
            m_hz = _mean(cfos_hz)
            m_ppm = _mean(cfos_ppm)
            rmse_hz_v = _std(cfos_hz)
            rmse_ppm_v = _std(cfos_ppm)
            rmse_hz = round(rmse_hz_v, 3)
            rmse_ppm = round(rmse_ppm_v, 6)
            for c_h, c_p in zip(cfos_hz, cfos_ppm):
                within_res_sq_hz.append((c_h - m_hz) ** 2)
                within_res_sq_ppm.append((c_p - m_ppm) ** 2)

        robust_drift_hz_s: float | None = None
        robust_drift_ppm_min: float | None = None
        robust_mad_hz: float | None = None
        robust_rmse_hz: float | None = None
        robust_rmse_ppm: float | None = None
        in_ts = [p["t_s"] for p in inliers]
        in_hz = [p["cfo_hz"] for p in inliers]
        in_ppm = [p["cfo_ppm"] for p in inliers]
        in_span_s = (max(in_ts) - min(in_ts)) if len(in_ts) >= 2 else 0.0
        if len(inliers) >= 2 and in_span_s >= float(min_drift_span_s):
            t0_in = in_ts[0]
            rel_t_in = [t - t0_in for t in in_ts]
            ts_slope_hz, _, ts_mad_hz, ts_rmse_hz = _theil_sen_fit(rel_t_in, in_hz)
            ts_slope_ppm, _, _, ts_rmse_ppm = _theil_sen_fit(rel_t_in, in_ppm)
            robust_drift_hz_s = round(ts_slope_hz, 4)
            robust_drift_ppm_min = round(ts_slope_ppm * 60.0, 6)
            robust_mad_hz = round(ts_mad_hz, 3)
            robust_rmse_hz = round(ts_rmse_hz, 3)
            robust_rmse_ppm = round(ts_rmse_ppm, 6)
            for _ in inliers:
                within_robust_res_sq_hz.append(ts_rmse_hz * ts_rmse_hz)
                within_robust_res_sq_ppm.append(ts_rmse_ppm * ts_rmse_ppm)
        elif len(inliers) >= 2:
            m_in_hz = _mean(in_hz)
            m_in_ppm = _mean(in_ppm)
            robust_mad_hz = round(_mad(in_hz), 3)
            robust_rmse_hz = round(_std(in_hz), 3)
            robust_rmse_ppm = round(_std(in_ppm), 6)
            for c_h, c_p in zip(in_hz, in_ppm):
                within_robust_res_sq_hz.append((c_h - m_in_hz) ** 2)
                within_robust_res_sq_ppm.append((c_p - m_in_ppm) ** 2)

        emitter_summaries.append({
            "adva_hash": h,
            "packet_count": len(pts),
            "inlier_count": len(inliers),
            "outlier_count": outlier_cnt,
            "span_s": round(span_s, 3),
            "cfo_hz_median": round(_median(cfos_hz), 3),
            "cfo_hz_mean": round(_mean(cfos_hz), 3),
            "cfo_hz_std": round(_std(cfos_hz), 3),
            "cfo_ppm_median": round(med_ppm, 5),
            "drift_hz_s": drift_hz_s,
            "drift_ppm_min": drift_ppm_min,
            "residual_rmse_hz": rmse_hz,
            "residual_rmse_ppm": rmse_ppm,
            "robust_drift_hz_s": robust_drift_hz_s,
            "robust_drift_ppm_min": robust_drift_ppm_min,
            "robust_residual_mad_hz": robust_mad_hz,
            "robust_residual_rmse_hz": robust_rmse_hz,
            "robust_residual_rmse_ppm": robust_rmse_ppm,
        })

    emitter_summaries.sort(key=lambda e: (-e["packet_count"], -e["span_s"], e["adva_hash"]))
    rx_med_ppm = _median(emitter_medians_ppm)
    between_std_ppm = _std(emitter_medians_ppm)
    within_rmse_hz = math.sqrt(_mean(within_res_sq_hz)) if within_res_sq_hz else None
    within_rmse_ppm = math.sqrt(_mean(within_res_sq_ppm)) if within_res_sq_ppm else None
    within_rob_rmse_hz = math.sqrt(_mean(within_robust_res_sq_hz)) if within_robust_res_sq_hz else None
    within_rob_rmse_ppm = math.sqrt(_mean(within_robust_res_sq_ppm)) if within_robust_res_sq_ppm else None

    # Deterministic emitter-level bootstrap 95% CI on median RX XTAL offset.
    rng = random.Random(seed)
    n_em = len(emitter_medians_ppm)
    if n_em >= 2 and bootstrap_iters > 0:
        boots = sorted(
            _median([emitter_medians_ppm[rng.randrange(n_em)] for _ in range(n_em)])
            for _ in range(bootstrap_iters)
        )
        ci_lo = round(boots[int(0.025 * (len(boots) - 1))], 5)
        ci_hi = round(boots[int(0.975 * (len(boots) - 1))], 5)
        ci95 = [ci_lo, ci_hi]
    else:
        ci95 = [round(rx_med_ppm, 5), round(rx_med_ppm, 5)]

    return {
        "schema": "fg-ble-multi-source-cfo-v1",
        "packet_count": total_pkts,
        "emitter_count": n_em,
        "repeated_emitter_count": sum(1 for e in emitter_summaries if e["packet_count"] >= 2),
        "total_outlier_packets": total_outliers,
        "rx_xtal_offset_ppm_median": round(rx_med_ppm, 5),
        "rx_xtal_offset_ppm_iqr": round(_iqr(emitter_medians_ppm), 5),
        "rx_xtal_offset_ppm_mad": round(_mad(emitter_medians_ppm), 5),
        "rx_xtal_offset_ppm_ci95": ci95,
        "between_emitter_spread_ppm": round(between_std_ppm, 5),
        "within_emitter_residual_hz": round(within_rmse_hz, 3) if within_rmse_hz is not None else None,
        "within_emitter_residual_ppm": round(within_rmse_ppm, 6) if within_rmse_ppm is not None else None,
        "within_emitter_robust_residual_hz": round(within_rob_rmse_hz, 3) if within_rob_rmse_hz is not None else None,
        "within_emitter_robust_residual_ppm": round(within_rob_rmse_ppm, 6) if within_rob_rmse_ppm is not None else None,
        "emitters": emitter_summaries,
    }


def _estimate_dir_bytes(root: Path) -> int:
    total = 0
    if not root.exists():
        return 0
    for p in root.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def run_long_term_receiver_campaign(
    *,
    source: str = "mock",
    out_dir: str | Path,
    port: str | None = None,
    transport: str = "usb_jtag",
    duration_s: float = 900.0,
    interval_s: float = 60.0,
    max_cycles: int | None = None,
    max_disk_mb: float = 2048.0,
    ble_freqs_mhz: Sequence[int] = (2402, 2426, 2480),
    sweep_freqs_mhz: Sequence[int] = (2140, 2278, 2402, 2655),
    ble_bursts_per_ch: int = 10,
    sweep_bursts_per_band: int = 4,
    samples: int = 16380,
    rate_msps: int = 16,
    save_raw_iq: bool = False,
    seed: int = 2027,
    capture_fn: Any = None,
    recover_fn: Any = None,
    max_retries_per_capture: int = 1,
    retry_backoff_s: float = 0.35,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Single-process long-term receiver characterization campaign (D02, up to 12 h / 43,200 s).

    Periodically measures multi-source/same-source BLE CFO, DC offset, noise
    floor across EU/S-band/ISM frequencies, 40 MHz harmonic spur stability, UTC
    clock residuals, CRC/gaps/USB abort counts, and S3 heap/lease health.
    """
    norm_src = str(source).strip().lower()
    if norm_src not in ("mock", "live"):
        raise ValueError(f"unsupported long-term campaign source: {source!r}")

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    lock_path = out_path / ".com_owner.lock"
    if norm_src == "live":
        if not port:
            raise ValueError("--port is required when source='live'")
        if lock_path.exists():
            raise RuntimeError(f"single-process lock already present: {lock_path}")
        lock_path.write_text(
            json.dumps({"pid": os.getpid(), "port": port, "started_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}),
            encoding="utf-8",
        )

    cap_fn = capture_fn if capture_fn is not None else s3cap.run_capture_session
    if norm_src == "live" and capture_fn is None:
        ok_ser, msg_ser = s3cap.check_pyserial_available()
        if not ok_ser:
            lock_path.unlink(missing_ok=True)
            raise RuntimeError(msg_ser)

    eff_samples = int(samples) if norm_src == "live" else min(int(samples), 8192)
    t_start_mono = time.monotonic()
    t_start_utc = dt.datetime.now(dt.timezone.utc)
    cycles: list[dict[str, Any]] = []
    all_ble_pkts: list[dict[str, Any]] = []
    all_probes: list[dict[str, Any]] = []
    band_stats: dict[str, list[dict[str, Any]]] = {}
    spur_tracks: dict[str, list[dict[str, Any]]] = {}
    usb_errors: list[dict[str, Any]] = []
    usb_retries_attempted = 0
    usb_retries_succeeded = 0
    total_bursts = 0
    total_crc_ok = 0
    total_cap_us = 0
    total_gap_us = 0
    stop_reason = "duration_budget_reached"
    max_bytes = int(max(1.0, float(max_disk_mb)) * 1024 * 1024)
    checkpoint_path = out_path / "long_term_rx_checkpoint.json"
    last_dev_state: dict[str, Any] = {}
    heap_min_seen: int | None = None
    rx_desc_drops_start: int | None = None
    rx_desc_drops_end: int | None = None

    def _run_mock_cap(freq_mhz: int, n_bursts: int, cyc_idx: int) -> dict[str, Any]:
        t_base = t_start_utc.timestamp() + cyc_idx * float(interval_s)
        bursts_meta: list[dict[str, Any]] = []
        raw_chunks: list[bytes] = []
        fs = float(rate_msps) * 1e6
        # Fixed mock emitter hashes for repeatable same-source drift test.
        emitters = [
            (bytes([0x10, 0x20, 0x30, 0x40, 0x50, 0x01]), -4.2, 22.0),
            (bytes([0x10, 0x20, 0x30, 0x40, 0x50, 0x02]), -3.8 + 0.002 * cyc_idx, 19.0),
        ]
        for b_i in range(n_bursts):
            if freq_mhz in (2402, 2426, 2480) and b_i == 0:
                adva, ppm_off, snr_db = emitters[cyc_idx % len(emitters)]
                ch_num = 37 if freq_mhz == 2402 else (38 if freq_mhz == 2426 else 39)
                syn = synthesize_ble_adv_iq16msps(
                    ch_num,
                    adva,
                    b"D02-MOCK",
                    cfo_hz=float(freq_mhz) * ppm_off,
                    snr_db=snr_db,
                    gain=48.0,
                    seed=seed + cyc_idx * 97 + freq_mhz + b_i,
                    use_numpy=use_numpy,
                )
                iq_arr = [v + complex(12.5, -12.0) for v in syn["iq"][:eff_samples]]
                while len(iq_arr) < eff_samples:
                    iq_arr.append(complex(12.5, -12.0))
            else:
                rng_b = random.Random(seed + cyc_idx * 1009 + freq_mhz + b_i)
                spur_bb = (round(freq_mhz / 40.0) * 40.0 - freq_mhz) * 1e6
                iq_arr = []
                for k in range(eff_samples):
                    v = complex(12.5 + rng_b.gauss(0.0, 4.0), -12.0 + rng_b.gauss(0.0, 4.0))
                    if abs(spur_bb) < fs * 0.45:
                        v += 2.5 * cmath.exp(1j * 2.0 * math.pi * (spur_bb / fs) * k)
                    iq_arr.append(v)
            raw_b = sdr.iq8_pack(iq_arr, negate_q=True, scale=1.0)
            off_b = sum(len(c) for c in raw_chunks)
            raw_chunks.append(raw_b)
            t_b = t_base + b_i * 0.091
            cap_us_b = int(round(1e6 * eff_samples / fs))
            bursts_meta.append({
                "seq": b_i,
                "byte_offset": off_b,
                "bytes": len(raw_b),
                "samples": eff_samples,
                "rate_msps": rate_msps,
                "freq_mhz": float(freq_mhz),
                "ts_us": int(round((t_b - t_start_utc.timestamp()) * 1e6)),
                "capture_us": cap_us_b,
                "gap_us": 0 if b_i == 0 else max(0, 91000 - cap_us_b),
                "gain_code": 40,
                "pll_in_window": True,
                "crc32": sdr.iq8_crc32_hex(raw_b),
                "crc_ok": True,
                "burst_start_utc_epoch_s": t_b,
                "burst_start_utc_iso": dt.datetime.fromtimestamp(t_b, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            })
        t_dev = cyc_idx * float(interval_s)
        probe = {
            "source": "UINFO",
            "device_time_s": t_dev,
            "host_t0_utc_s": t_base - 0.002,
            "host_t1_utc_s": t_base + 0.002,
            "boot_id": "mockboot",
        }
        return {
            "freq_mhz": float(freq_mhz),
            "rate_msps": rate_msps,
            "payload": b"".join(raw_chunks),
            "bursts": bursts_meta,
            "utc_clock_model": {"probes": [probe]},
            "final_device_state": {
                "boot_id": "mockboot",
                "rf_owner": "IDLE",
                "tx_armed": 0,
                "rf_uncertain": 0,
                "heap_int_min": 75540,
                "total_leases": (cyc_idx + 1) * 7,
                "cleanup_count": (cyc_idx + 1) * 7,
                "rx_desc_drops": 0,
            },
        }

    try:
        cyc_idx = 0
        while True:
            elapsed_s = time.monotonic() - t_start_mono
            if max_cycles is not None and cyc_idx >= int(max_cycles):
                stop_reason = "max_cycles_reached"
                break
            if cyc_idx > 0 and elapsed_s >= float(duration_s):
                stop_reason = "duration_budget_reached"
                break
            if _estimate_dir_bytes(out_path) >= max_bytes:
                stop_reason = "disk_budget_reached"
                break

            cyc_t0 = time.monotonic()
            cyc_ble_pkts = 0
            cyc_bursts = 0
            cyc_crc_ok = 0
            cyc_errors = 0
            cyc_bands: dict[str, dict[str, Any]] = {}

            unique_freqs: list[tuple[int, int, bool]] = []
            for f_m in sweep_freqs_mhz:
                is_ble = int(f_m) in (2402, 2426, 2480)
                unique_freqs.append((int(f_m), int(ble_bursts_per_ch if is_ble else sweep_bursts_per_band), is_ble))
            for f_m in ble_freqs_mhz:
                if int(f_m) not in {x[0] for x in unique_freqs}:
                    unique_freqs.append((int(f_m), int(ble_bursts_per_ch), True))

            for freq_mhz, n_b, is_ble in unique_freqs:
                cap: dict[str, Any] | None = None
                rec_fn = recover_fn if recover_fn is not None else (
                    s3cap.revert_baud_and_recover_idle
                    if norm_src == "live" and hasattr(s3cap, "revert_baud_and_recover_idle")
                    else None
                )
                first_err_rec: dict[str, Any] | None = None
                for attempt in range(max(0, int(max_retries_per_capture)) + 1):
                    try:
                        if norm_src == "mock":
                            if capture_fn is not None:
                                cap = capture_fn(
                                    port=port,
                                    freq_mhz=freq_mhz,
                                    samples=eff_samples,
                                    rate_msps=rate_msps,
                                    bursts=n_b,
                                    gain="auto",
                                    transport=transport,
                                    calibrate_utc_clock=True,
                                )
                            else:
                                cap = _run_mock_cap(freq_mhz, n_b, cyc_idx)
                        else:
                            cap = cap_fn(
                                port=port,
                                freq_mhz=freq_mhz,
                                samples=eff_samples,
                                rate_msps=rate_msps,
                                bursts=n_b,
                                gain="auto",
                                transport=transport,
                                calibrate_utc_clock=True,
                            )
                        if attempt > 0:
                            usb_retries_succeeded += 1
                            if first_err_rec is not None:
                                first_err_rec["recovered_via_retry"] = True
                        break
                    except Exception as exc:
                        cyc_errors += 1
                        recov = False
                        if rec_fn is not None:
                            try:
                                st = rec_fn(port, transport=transport)
                                if isinstance(st, dict):
                                    last_dev_state = st
                                    recov = bool(
                                        st.get("idle_recovered")
                                        if "idle_recovered" in st
                                        else (st.get("rf_owner") == "IDLE" and not st.get("tx_armed"))
                                    )
                            except Exception:
                                recov = False
                        can_retry = attempt < max(0, int(max_retries_per_capture)) and (recov or norm_src == "mock")
                        err_entry = {
                            "cycle": cyc_idx + 1,
                            "freq_mhz": freq_mhz,
                            "attempt": attempt + 1,
                            "error_type": type(exc).__name__,
                            "error": str(exc)[:200],
                            "idle_recovered": recov,
                            "will_retry": can_retry,
                            "recovered_via_retry": False,
                        }
                        usb_errors.append(err_entry)
                        if first_err_rec is None:
                            first_err_rec = err_entry
                        if can_retry:
                            usb_retries_attempted += 1
                            if norm_src == "live" and float(retry_backoff_s) > 0.0:
                                time.sleep(float(retry_backoff_s))
                            continue
                        cap = None
                        break
                if cap is None:
                    continue

                fds = dict(cap.get("final_device_state") or {})
                if fds:
                    last_dev_state = fds
                    if fds.get("heap_int_min") is not None:
                        hv = int(fds["heap_int_min"])
                        heap_min_seen = hv if heap_min_seen is None else min(heap_min_seen, hv)
                    if fds.get("rx_desc_drops") is not None:
                        dv = int(fds["rx_desc_drops"])
                        if rx_desc_drops_start is None:
                            rx_desc_drops_start = dv
                        rx_desc_drops_end = dv

                clk = cap.get("utc_clock_model")
                if isinstance(clk, dict) and isinstance(clk.get("probes"), list):
                    for pr in clk["probes"]:
                        if "device_time_s" in pr and "host_t0_utc_s" in pr and "host_t1_utc_s" in pr:
                            all_probes.append({
                                "source": pr.get("source", "UINFO"),
                                "device_time_s": pr["device_time_s"],
                                "host_t0_utc_s": pr["host_t0_utc_s"],
                                "host_t1_utc_s": pr["host_t1_utc_s"],
                                "boot_id": pr.get("boot_id"),
                            })

                raw_p = cap["payload"]
                if save_raw_iq and norm_src == "live" and _estimate_dir_bytes(out_path) + len(raw_p) < max_bytes:
                    rdir = out_path / "raw_iq" / f"cyc_{cyc_idx + 1:04d}"
                    meta_save = {k: v for k, v in cap.items() if k != "payload"}
                    sdr.save_iq8_capture(rdir / f"f{freq_mhz}mhz", raw_p, metadata=meta_save, bursts=cap["bursts"])

                nf_vals: list[float] = []
                dc_vals: list[float] = []
                harm_amp_vals: list[float] = []
                fs_hz = float(cap.get("rate_msps", rate_msps)) * 1e6
                harm_mhz = round(freq_mhz / 40.0) * 40.0
                harm_bb_hz = (harm_mhz - freq_mhz) * 1e6

                for b in cap["bursts"]:
                    cyc_bursts += 1
                    total_bursts += 1
                    c_ok = bool(b.get("crc_ok", True))
                    if c_ok:
                        cyc_crc_ok += 1
                        total_crc_ok += 1
                    total_cap_us += int(b.get("capture_us", 0))
                    total_gap_us += int(b.get("gap_us", 0))

                    off = int(b["byte_offset"])
                    nb = int(b["bytes"])
                    iq = sdr.iq8_unpack(raw_p[off : off + nb], negate_q=True)
                    if iq:
                        mi = sum(v.real for v in iq) / len(iq)
                        mq = sum(v.imag for v in iq) / len(iq)
                        dc_vals.append(math.hypot(mi, mq))
                        eff_fft = min(1024, sdr._prev_pow2(len(iq)))
                        sp = sdr.compute_spectrum(
                            iq,
                            fs_hz,
                            fft_size=eff_fft,
                            remove_dc=True,
                            normalize="power",
                            use_numpy=use_numpy,
                        )
                        psd_db = sp["psd_db"]
                        nf_b = _median(psd_db)
                        nf_vals.append(nf_b)
                        if abs(harm_bb_hz) < fs_hz * 0.45:
                            bin_i = int(round((harm_bb_hz / fs_hz) * eff_fft)) + eff_fft // 2
                            if 0 <= bin_i < len(psd_db):
                                harm_amp_vals.append(float(psd_db[bin_i]) - nf_b)

                        if is_ble:
                            ch_num = 37 if freq_mhz == 2402 else (38 if freq_mhz == 2426 else 39)
                            dec = decode_ble_1m_iq(
                                iq,
                                float(freq_mhz),
                                sample_rate_hz=fs_hz,
                                channels=(ch_num,),
                                use_numpy=use_numpy,
                            )
                            t_b_s = float(b.get("burst_start_utc_epoch_s", time.time()))
                            for p_d in dec["packets"]:
                                cyc_ble_pkts += 1
                                all_ble_pkts.append({
                                    "cycle": cyc_idx + 1,
                                    "t_s": t_b_s,
                                    "channel": ch_num,
                                    "channel_freq_mhz": float(freq_mhz),
                                    "adva_hash": p_d.get("adva_hash"),
                                    "cfo_hz": float(p_d["cfo_hz"]),
                                    "snr_db": float(p_d.get("snr_db", 0.0)),
                                })

                b_key = str(freq_mhz)
                b_rec = {
                    "cycle": cyc_idx + 1,
                    "elapsed_s": round(time.monotonic() - t_start_mono, 2),
                    "noise_floor_db": round(_median(nf_vals), 3) if nf_vals else None,
                    "dc_offset_lsb": round(_median(dc_vals), 3) if dc_vals else None,
                    "harmonic_mhz": harm_mhz,
                    "harmonic_snr_db": round(_median(harm_amp_vals), 3) if harm_amp_vals else None,
                    "bursts": len(cap["bursts"]),
                }
                cyc_bands[b_key] = b_rec
                band_stats.setdefault(b_key, []).append(b_rec)
                if harm_amp_vals:
                    spur_tracks.setdefault(f"{int(harm_mhz)}MHz_at_{freq_mhz}MHz", []).append({
                        "cycle": cyc_idx + 1,
                        "elapsed_s": b_rec["elapsed_s"],
                        "snr_db": b_rec["harmonic_snr_db"],
                    })

            cyc_idx += 1
            cyc_rec = {
                "cycle": cyc_idx,
                "elapsed_s": round(time.monotonic() - t_start_mono, 2),
                "bursts": cyc_bursts,
                "crc_ok": cyc_crc_ok,
                "ble_packets_decoded": cyc_ble_pkts,
                "errors": cyc_errors,
                "heap_int_min": last_dev_state.get("heap_int_min"),
                "rx_desc_drops": last_dev_state.get("rx_desc_drops"),
                "bands": cyc_bands,
            }
            cycles.append(cyc_rec)
            _write_json_atomic(
                checkpoint_path,
                {
                    "schema": "fg-d02-long-term-checkpoint-v1",
                    "source": norm_src,
                    "cycles_completed": cyc_idx,
                    "elapsed_s": cyc_rec["elapsed_s"],
                    "total_bursts": total_bursts,
                    "total_crc_ok": total_crc_ok,
                    "ble_packets_total": len(all_ble_pkts),
                    "usb_error_count": len(usb_errors),
                    "last_device_state": last_dev_state,
                },
            )

            if max_cycles is not None and cyc_idx >= int(max_cycles):
                stop_reason = "max_cycles_reached"
                break
            rem_s = float(duration_s) - (time.monotonic() - t_start_mono)
            if rem_s <= 0.5:
                stop_reason = "duration_budget_reached"
                break
            if norm_src == "live":
                wait_s = min(rem_s, max(0.0, float(interval_s) - (time.monotonic() - cyc_t0)))
                if wait_s > 0.0:
                    time.sleep(wait_s)
            elif max_cycles is None:
                # Mock mode completes immediately when testing duration budgets.
                break

        if all_probes:
            if hasattr(s3cap, "fit_windowed_device_utc_clock"):
                clk_fit = s3cap.fit_windowed_device_utc_clock(all_probes, window_s=900.0, step_s=450.0, min_span_s=5.0)
            else:
                clk_fit = s3cap.fit_device_utc_clock(all_probes, min_span_s=5.0)
        else:
            clk_fit = None
        cfo_model = estimate_multi_source_ble_cfo_model(all_ble_pkts)
        band_summary: dict[str, Any] = {}
        for fk, rows in sorted(band_stats.items()):
            nfs = [r["noise_floor_db"] for r in rows if r["noise_floor_db"] is not None]
            dcs = [r["dc_offset_lsb"] for r in rows if r["dc_offset_lsb"] is not None]
            ts_b = [float(r["elapsed_s"]) for r in rows if r["dc_offset_lsb"] is not None]
            dc_slope = _linear_fit(ts_b, dcs)[0] if len(dcs) >= 2 and (max(ts_b) - min(ts_b)) > 0 else 0.0
            band_summary[fk] = {
                "samples": len(rows),
                "noise_floor_db_median": round(_median(nfs), 3) if nfs else None,
                "noise_floor_db_std": round(_std(nfs), 3) if nfs else None,
                "dc_offset_lsb_median": round(_median(dcs), 3) if dcs else None,
                "dc_drift_lsb_per_s": round(dc_slope, 6),
            }
        eta_cap = (total_cap_us / max(total_cap_us + total_gap_us, 1)) if total_bursts else 0.0
        drops_delta = (
            (rx_desc_drops_end - rx_desc_drops_start)
            if (rx_desc_drops_start is not None and rx_desc_drops_end is not None)
            else 0
        )
        report: dict[str, Any] = {
            "schema": "fg-d02-long-term-rx-report-v1",
            "source": norm_src,
            "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "requested_duration_s": float(duration_s),
            "elapsed_s": round(time.monotonic() - t_start_mono, 2),
            "stop_reason": stop_reason,
            "cycles_completed": len(cycles),
            "total_bursts": total_bursts,
            "total_crc_ok": total_crc_ok,
            "eta_capture": round(eta_cap, 6),
            "usb_error_count": len(usb_errors),
            "usb_retries_attempted": usb_retries_attempted,
            "usb_retries_succeeded": usb_retries_succeeded,
            "usb_errors": usb_errors,
            "ble_multi_source_cfo_model": cfo_model,
            "utc_clock_model": clk_fit,
            "band_summary": band_summary,
            "spur_stability": {
                k: {
                    "samples": len(v),
                    "snr_db_median": round(_median([x["snr_db"] for x in v]), 3),
                    "snr_db_std": round(_std([x["snr_db"] for x in v]), 3),
                }
                for k, v in sorted(spur_tracks.items())
            },
            "device_health": {
                "heap_int_min_seen": heap_min_seen,
                "rx_desc_drops_delta": drops_delta,
                "last_device_state": last_dev_state,
            },
            "cycles": cycles,
        }
        _write_json_atomic(out_path / "long_term_rx_report.json", report)
        utc_line = "- UTC clock model: `unavailable`"
        if isinstance(clk_fit, dict):
            wf = clk_fit.get("windowed_fit")
            if isinstance(wf, dict):
                utc_line = (
                    f"- UTC clock model: global drift `{clk_fit.get('clock_drift_ppm')} ppm` (`rmse={clk_fit.get('residual_rmse_s')} s`), "
                    f"windowed steady drift `{wf.get('steady_drift_ppm_median')} ppm` (`local_rmse_med={wf.get('local_residual_rmse_median_s')} s`, "
                    f"`slew_detected={wf.get('slew_detected')}`, `windows={wf.get('window_count')}`)"
                )
            else:
                utc_line = f"- UTC clock model: drift `{clk_fit.get('clock_drift_ppm')} ppm` (`rmse={clk_fit.get('residual_rmse_s')} s`)"
        md_lines = [
            f"# D02 Long-Term Receiver Characterization (`{norm_src}`)",
            "",
            f"- Elapsed: `{report['elapsed_s']:.1f} s` / requested `{report['requested_duration_s']:.0f} s` (`stop_reason={stop_reason}`)",
            f"- Cycles: `{report['cycles_completed']}` | Bursts CRC32 OK: `{total_crc_ok}/{total_bursts}` | USB errors: `{len(usb_errors)}` (retries `{usb_retries_succeeded}/{usb_retries_attempted}`) | `eta_capture={eta_cap:.5f}`",
            f"- BLE multi-source model: `{cfo_model['packet_count']}` packets across `{cfo_model['emitter_count']}` redacted `adva_hash` emitters (`rx_xtal_offset_ppm_median={cfo_model['rx_xtal_offset_ppm_median']}`, CI95 `{cfo_model['rx_xtal_offset_ppm_ci95']}`, `within_res_hz={cfo_model['within_emitter_residual_hz']}`, `within_robust_res_hz={cfo_model['within_emitter_robust_residual_hz']}`, `outliers={cfo_model['total_outlier_packets']}`)",
            utc_line,
            f"- Device health: `heap_int_min_seen={heap_min_seen}`, `rx_desc_drops_delta={drops_delta}`, `rf_owner={last_dev_state.get('rf_owner')}`, `tx_armed={last_dev_state.get('tx_armed')}`",
            "",
            "| Freq (MHz) | Cycles | Noise Floor Median (dB) | Noise Std (dB) | DC Median (LSB) | DC Drift (LSB/s) |",
            "| ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for fk, bs in sorted(band_summary.items()):
            md_lines.append(
                f"| {fk} | {bs['samples']} | {bs['noise_floor_db_median']} | {bs['noise_floor_db_std']} | {bs['dc_offset_lsb_median']} | {bs['dc_drift_lsb_per_s']} |"
            )
        md_lines.append("")
        (out_path / "long_term_rx_report.md").write_text("\n".join(md_lines), encoding="utf-8")
        return report
    finally:
        if norm_src == "live":
            lock_path.unlink(missing_ok=True)


# =====================================================================
# D03: IQ8 -> FSB1 Conversion & External Cellular Black-Box Cross-Check
# =====================================================================


def convert_iq8_to_fsb1(
    iq8_path: str | Path,
    fsb1_out_path: str | Path,
    *,
    center_freq_mhz: float,
    samples_per_burst: int = 16380,
    gain_code: int = 60,
    rate_code: int = 4,
    burst_interval_s: float = 0.091,
    t0_epoch_s: float = 1798755000.0,
) -> dict[str, Any]:
    """Convert FlipperGotchi raw ``.iq8`` capture bytes to 4+4-bit ``FSB1`` container."""
    src = Path(iq8_path)
    dst = Path(fsb1_out_path)
    raw = src.read_bytes()
    n_samp = max(1, int(samples_per_burst))
    burst_bytes = n_samp * 2
    n_bursts = len(raw) // burst_bytes
    if n_bursts <= 0:
        raise ValueError(f"{src} ({len(raw)} B) smaller than one {n_samp}-sample IQ8 burst ({burst_bytes} B)")

    chunks: list[bytes] = []
    cycles_per_burst = int(round(burst_interval_s * 160_000_000.0))
    for b_idx in range(n_bursts):
        buf = raw[b_idx * burst_bytes : (b_idx + 1) * burst_bytes]
        vals = struct.unpack(f"<{burst_bytes}b", buf)
        i_v = vals[0::2]
        qn_v = vals[1::2]
        mi = sum(i_v) / float(n_samp)
        mqn = sum(qn_v) / float(n_samp)
        peak = max(max(abs(v - mi) for v in i_v), max(abs(v - mqn) for v in qn_v), 1.0)
        sc = 6.5 / peak
        p44 = bytearray(n_samp)
        for k in range(n_samp):
            iv = max(-8, min(7, int(round((i_v[k] - mi) * sc))))
            qnv = max(-8, min(7, int(round((qn_v[k] - mqn) * sc))))
            p44[k] = (iv & 0x0F) | ((qnv & 0x0F) << 4)
        hdr = struct.pack(
            "<4sIQQQHHBBBBQI",
            b"FSB1",
            b_idx,
            b_idx * cycles_per_burst,
            10_000,
            int(round(n_samp * 10.0)),
            n_samp,
            int(round(center_freq_mhz)),
            6,
            int(rate_code),
            0,
            int(gain_code),
            0,
            n_samp,
        )
        body = hdr + bytes(p44)
        crc = zlib.crc32(body) & 0xFFFFFFFF
        rec_payload = struct.pack("<d", t0_epoch_s + b_idx * burst_interval_s) + body + struct.pack("<I", crc)
        chunks.append(b"F" + struct.pack("<I", len(rec_payload)) + rec_payload)

    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(b"".join(chunks))
    return {
        "iq8_path": str(src),
        "fsb1_path": str(dst),
        "burst_count": n_bursts,
        "samples_per_burst": n_samp,
        "center_freq_mhz": float(center_freq_mhz),
        "fsb1_bytes": dst.stat().st_size,
    }


def crosscheck_cellular_with_space_observatory(
    iq8_path: str | Path,
    center_mhz: float,
    *,
    ppm: float = -4.5,
    samples_per_burst: int = 16380,
    nr_scs_khz: int = 15,
    upstream_dir: str | Path = DEFAULT_SPACE_OBS_DIR,
    timeout_s: float = 45.0,
) -> dict[str, Any]:
    """Black-box cellular cross-check against external ``esp32-space-observatory`` decoders (D03).

    Strictly clean-room: invokes compiled external binaries via ``subprocess.run``
    on temporary ``FSB1`` containers and returns ``status="skipped_upstream_absent"``
    when the external directory is absent. Never copies or imports GPL code.
    """
    up_path = Path(upstream_dir)
    iq_file = Path(iq8_path)
    base_res: dict[str, Any] = {
        "schema": "fg-d03-cellular-crosscheck-v1",
        "upstream_dir": str(up_path),
        "iq8_path": str(iq_file),
        "center_mhz": float(center_mhz),
        "ppm": float(ppm),
        "decoders": {},
    }
    if not up_path.is_dir():
        return {**base_res, "status": "skipped_upstream_absent"}
    if not iq_file.is_file():
        return {**base_res, "status": "error_input_missing"}

    dec_dir = up_path / "decoders"
    bins = {
        "c6_band_det_lte": dec_dir / "c6_band_det",
        "tower_sib1": dec_dir / "tower_sib1",
        "nr_sync": dec_dir / "nr_sync",
    }
    available = {k: p for k, p in bins.items() if p.is_file()}
    if not available:
        return {**base_res, "status": "skipped_cellular_cli_absent"}
    if os.name == "nt" and shutil.which("wsl") is None:
        return {**base_res, "status": "skipped_wsl_unavailable"}

    def _to_wsl(p: Path) -> str:
        s = str(p.resolve())
        if len(s) >= 2 and s[1] == ":":
            return f"/mnt/{s[0].lower()}{s[2:].replace(chr(92), '/')}"
        return s.replace("\\", "/")

    with tempfile.TemporaryDirectory(prefix="fg_cell_xcheck_") as td:
        raw_bytes = iq_file.read_bytes()
        if raw_bytes.startswith(b"F"):
            target_path = iq_file
            conv_info = {"reused_fsb1": True, "burst_count": None}
        else:
            fsb_path = Path(td) / "input.fsb1.bin"
            conv_info = convert_iq8_to_fsb1(
                iq_file,
                fsb_path,
                center_freq_mhz=center_mhz,
                samples_per_burst=samples_per_burst,
            )
            target_path = fsb_path

        bin_arg = _to_wsl(target_path) if os.name == "nt" else str(target_path)
        fc_str = str(int(round(center_mhz)))
        ppm_str = f"{float(ppm):.3f}"
        cmd_map = {
            "c6_band_det_lte": [
                *(["wsl"] if os.name == "nt" else []),
                _to_wsl(bins["c6_band_det_lte"]) if os.name == "nt" else str(bins["c6_band_det_lte"]),
                "lte", bin_arg, fc_str, ppm_str,
            ],
            "tower_sib1": [
                *(["wsl"] if os.name == "nt" else []),
                _to_wsl(bins["tower_sib1"]) if os.name == "nt" else str(bins["tower_sib1"]),
                bin_arg, fc_str, ppm_str,
            ],
            "nr_sync": [
                *(["wsl"] if os.name == "nt" else []),
                _to_wsl(bins["nr_sync"]) if os.name == "nt" else str(bins["nr_sync"]),
                bin_arg, fc_str, ppm_str, str(int(nr_scs_khz)),
            ],
        }
        out_decs: dict[str, Any] = {}
        for name in available:
            try:
                proc = subprocess.run(
                    cmd_map[name],
                    capture_output=True,
                    text=True,
                    timeout=timeout_s,
                    check=False,
                )
                parsed = None
                txt = (proc.stdout or "").strip()
                if txt:
                    try:
                        parsed = json.loads(txt)
                    except json.JSONDecodeError:
                        parsed = None
                out_decs[name] = {
                    "returncode": proc.returncode,
                    "parsed_json": parsed,
                    "stdout_excerpt": txt[:400] if parsed is None else None,
                    "stderr_excerpt": (proc.stderr or "").strip()[:240] or None,
                }
            except subprocess.TimeoutExpired:
                out_decs[name] = {"returncode": None, "status": "timeout"}

        return {
            **base_res,
            "status": "ok",
            "conversion": conv_info,
            "decoders": out_decs,
        }


if __name__ == "__main__":
    res = run_selftest()
    print(json.dumps({
        "overall_status": res["overall_status"],
        "pass_count": res["pass_count"],
        "fail_count": res["fail_count"],
        "selftest_checks": res["selftest_checks"],
    }, indent=2))
    raise SystemExit(0 if res["overall_status"] == "PASS" else 1)
