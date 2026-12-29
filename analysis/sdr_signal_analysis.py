#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Stage 3 host SDR signal analysis suite and Stage 4 FIR + wide-CFO LTE/NR decoders.

Original FlipperGotchi offline host DSP module (LicenseRef-MITNC-1.0). No radio
I/O, no third-party GPL/AGPL code. Works in stdlib-only Python (reusing
``analysis.esp_sdr_iq`` and ``analysis.{lte_pss,cell_nr,lte_mib,nr_mib}_vectors``)
and automatically accelerates inner numerical kernels with NumPy when installed.

Stage 3 host primitives:
- Spectrum (windowed averaged PSD + DC-centered frequency axis)
- Waterfall (time-frequency STFT / burst spectrogram matrix)
- Panorama (multi-center wideband stitching with edge tapering)
- IQ Explorer (time-domain, constellation, amplitude, phase, IQ-imbalance stats)
- Signal Detection (1D CA-CFAR + local-maximum peak and bandwidth detector)
- Frequency Correction (coarse + fine CFO estimator and frequency mixer)
- Noise / Spur / Clipping Analysis (saturation, DC spur, narrowband spurs, flatness)
- Capture Replay (``.iq8`` + JSON metadata sidecar writer, verifier, and replayer)

Stage 4 LTE/NR upgrades:
- Windowed-sinc Kaiser polyphase FIR rational decimation (``16 -> 1.92 MS/s``
  and ``16 -> 3.84 MS/s``) plus legacy boxcar decimation for controlled A/B tests
- Wide-range CFO search (``+/-60 kHz`` covering ``+/-30 ppm`` ESP32-S3 crystal
  error at EU Band 1 ``2140 MHz`` and Band 7 ``2655 MHz``) with split-symbol and
  inter-symbol fine CFO refinement wrapping the clean-room LTE/NR sync and MIB
  decoders.

Usage:
    python -B analysis/sdr_signal_analysis.py --selftest
"""

from __future__ import annotations

import argparse
import cmath
from dataclasses import dataclass
import json
import math
import random
import struct
import sys
import zlib
from pathlib import Path
from typing import Any, Sequence

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import cell_nr_vectors as cell_nr  # noqa: E402
import esp_sdr_iq as iq  # noqa: E402
import lte_mib_vectors as lte_mib  # noqa: E402
import lte_pss_vectors as lte_pss  # noqa: E402
import nr_mib_vectors as nr_mib  # noqa: E402

try:
    import numpy as _np  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - stdlib-only CI path
    _np = None

HAS_NUMPY: bool = _np is not None

DEFAULT_S3_RATE_HZ: float = 16_000_000.0
DEFAULT_S3_BURST_SAMPLES: int = 16_380
LTE_RATE_HZ: float = lte_pss.SAMPLE_RATE_HZ  # 1,920,000.0
NR_RATE_HZ: float = cell_nr.NR_SAMPLE_RATE_HZ  # 3,840,000.0

LTE_WIDE_PAPR_THRESHOLD_DB: float = 13.5
NR_WIDE_PAPR_THRESHOLD_DB: float = 13.5

# Cache for precomputed Kaiser polyphase FIR taps, reference PSS FFTs, and SSS matrices.
_FIR_CACHE: dict[tuple[int, int, int, float, float], tuple[list[list[float]], int]] = {}
_LTE_PSS_REF_CACHE: dict[int, list[list[complex]]] = {}
_NR_PSS_REF_CACHE: dict[int, list[list[complex]]] = {}
_LTE_SSS_TABLE_CACHE: dict[int, Any] = {}
_NR_SSS_TABLE_CACHE: dict[int, Any] = {}

# 3GPP TS 38.212 Table 5.3.1.1-1 input-bit interleaver Pi_IL(0..55) for K=56 (I_IL=1).
# Published standard integer table filtered from K_IL_max=164 to >=108 (shifted by -108);
# cross-checked against Apache-2.0 NVlabs/sionna.
NR_PI_IL_56: tuple[int, ...] = (
    0, 2, 3, 5, 7, 10, 11, 12, 14, 15, 18, 19, 21, 24, 26, 30, 31, 32,
    1, 4, 6, 8, 13, 16, 20, 22, 25, 27, 33, 9, 17, 23, 28, 34, 29,
    35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55,
)
_NR_TS38212_SFN_INDICES: tuple[int, ...] = (1, 2, 3, 4, 5, 6, 24, 25, 26, 27)
_NR_TS38212_OTHER_INDICES: tuple[int, ...] = (0,) + tuple(range(7, 24))


def _want_numpy(use_numpy: bool | None) -> bool:
    if use_numpy is None:
        return HAS_NUMPY
    return bool(use_numpy and HAS_NUMPY)


# =====================================================================
# Core IQ8 wire format, windows, and FFT helpers
# =====================================================================


def iq8_crc32_hex(payload: bytes) -> str:
    """Return lowercase 8-character CRC-32 hex matching ``esp_rom_crc32_le``."""
    return format(zlib.crc32(payload) & 0xFFFFFFFF, "08x")


def iq8_pack(
    samples: Sequence[complex],
    *,
    negate_q: bool = True,
    scale: float = 1.0,
) -> bytes:
    """Pack complex samples into signed 8-bit ``(I, -Q)`` wire bytes.

    Matches ``fg_dsp_pack_iq8`` (Q negated on the wire when ``negate_q=True``)
    and ``tools/espsdr_probe.decode_cap16``.
    """
    q_sign = -1.0 if negate_q else 1.0
    if HAS_NUMPY and len(samples) >= 256:
        arr = _np.asarray(samples, dtype=_np.complex128)
        iv = _np.clip(_np.rint(arr.real * scale), -128, 127).astype(_np.int8)
        qv = _np.clip(_np.rint(arr.imag * (scale * q_sign)), -128, 127).astype(_np.int8)
        inter = _np.empty(arr.size * 2, dtype=_np.int8)
        inter[0::2] = iv
        inter[1::2] = qv
        return inter.tobytes()
    out = bytearray(len(samples) * 2)
    for idx, z in enumerate(samples):
        iv = int(round(z.real * scale))
        qv = int(round(z.imag * scale * q_sign))
        if iv > 127:
            iv = 127
        elif iv < -128:
            iv = -128
        if qv > 127:
            qv = 127
        elif qv < -128:
            qv = -128
        out[2 * idx] = iv & 0xFF
        out[2 * idx + 1] = qv & 0xFF
    return bytes(out)


def iq8_unpack(payload: bytes, *, negate_q: bool = True) -> list[complex]:
    """Unpack signed 8-bit ``(I, -Q)`` wire bytes into standard ``I + jQ``."""
    if len(payload) % 2 != 0:
        raise ValueError("IQ8 payload length must be even")
    q_sign = -1.0 if negate_q else 1.0
    if HAS_NUMPY and len(payload) >= 512:
        raw = _np.frombuffer(payload, dtype=_np.int8).astype(_np.float64)
        z = raw[0::2] + (1j * q_sign) * raw[1::2]
        return z.tolist()
    n = len(payload) // 2
    vals = struct.unpack(f"<{len(payload)}b", payload)
    return [complex(float(vals[2 * k]), q_sign * float(vals[2 * k + 1])) for k in range(n)]


def make_window(n: int, window: str = "hann") -> list[float]:
    """Generate a length-``n`` analysis window (``hann``, ``hamming``, ``blackman``, ``rect``)."""
    if n <= 0:
        raise ValueError("window length must be positive")
    name = window.lower()
    if name == "rect":
        return [1.0] * n
    if n == 1:
        return [1.0]
    two_pi = 2.0 * math.pi / n
    if name == "hann":
        return [0.5 * (1.0 - math.cos(two_pi * i)) for i in range(n)]
    if name == "hamming":
        return [0.54 - 0.46 * math.cos(two_pi * i) for i in range(n)]
    if name == "blackman":
        return [
            0.42 - 0.5 * math.cos(two_pi * i) + 0.08 * math.cos(2.0 * two_pi * i)
            for i in range(n)
        ]
    raise ValueError(f"unsupported window {window!r}")


def _next_pow2(n: int) -> int:
    if n <= 1:
        return 1
    return 1 << (n - 1).bit_length()


def _prev_pow2(n: int) -> int:
    if n <= 1:
        return 1
    return 1 << (n.bit_length() - 1)


def fft_complex(samples: Sequence[complex], *, use_numpy: bool | None = None) -> list[complex]:
    """Compute forward complex FFT (reuses ``esp_sdr_iq.fft_radix2`` in stdlib mode)."""
    n = len(samples)
    if n == 0:
        return []
    if _want_numpy(use_numpy):
        arr = _np.fft.fft(_np.asarray(samples, dtype=_np.complex128))
        return [complex(v) for v in arr]
    if n & (n - 1) == 0:
        return iq.fft_radix2(list(samples))
    # Direct DFT fallback for non-power-of-two lengths in stdlib-only mode.
    out: list[complex] = []
    scale = -2.0 * math.pi / n
    for k in range(n):
        acc = 0j
        ang_k = scale * k
        for m, x in enumerate(samples):
            acc += x * cmath.exp(1j * (ang_k * m))
        out.append(acc)
    return out


def ifft_complex(spectrum: Sequence[complex], *, use_numpy: bool | None = None) -> list[complex]:
    """Compute inverse complex FFT."""
    n = len(spectrum)
    if n == 0:
        return []
    if _want_numpy(use_numpy):
        arr = _np.fft.ifft(_np.asarray(spectrum, dtype=_np.complex128))
        return [complex(v) for v in arr]
    if n & (n - 1) == 0:
        return lte_pss.ifft_radix2(list(spectrum))
    conj_out = fft_complex([x.conjugate() for x in spectrum], use_numpy=False)
    inv_n = 1.0 / n
    return [x.conjugate() * inv_n for x in conj_out]


def fft_shift(values: Sequence[Any]) -> list[Any]:
    """Shift zero-frequency component to the center of the spectrum."""
    n = len(values)
    mid = (n + 1) // 2
    return list(values[mid:]) + list(values[:mid])


def fft_freqs_shifted(n: int, sample_rate_hz: float, center_freq_hz: float = 0.0) -> list[float]:
    """Return DC-centered FFT frequency axis in Hz."""
    if n <= 0 or sample_rate_hz <= 0.0:
        raise ValueError("n and sample_rate_hz must be positive")
    bin_hz = sample_rate_hz / n
    half = n // 2
    return [center_freq_hz + (i - half) * bin_hz for i in range(n)]


def _median(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    m = len(s)
    mid = m // 2
    if m % 2 == 1:
        return float(s[mid])
    return 0.5 * (float(s[mid - 1]) + float(s[mid]))


def _percentile(sorted_vals: Sequence[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


# =====================================================================
# Stage 3 Primitive 1: Spectrum (windowed averaged PSD + frequency axis)
# =====================================================================


def compute_raw_fft_psd(
    samples: Sequence[complex],
    sample_rate_hz: float,
    *,
    remove_dc: bool = True,
    center_freq_hz: float = 0.0,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Compute unwindowed ``|FFT(x)|^2`` matching ``esp_sdr_iq.iq_burst_spectrum``.

    Preserves exact mathematical parity (``< 1e-10``) with
    ``analysis/esp_sdr_iq.py`` on power-of-two bursts.
    """
    n = len(samples)
    if n == 0 or (n & (n - 1)) != 0:
        raise ValueError("compute_raw_fft_psd requires a positive power-of-two length")
    if remove_dc:
        mean_i = sum(z.real for z in samples) / n
        mean_q = sum(z.imag for z in samples) / n
        x = [complex(z.real - mean_i, z.imag - mean_q) for z in samples]
    else:
        x = list(samples)
    spec = fft_complex(x, use_numpy=use_numpy)
    pwr_unshifted = [v.real * v.real + v.imag * v.imag for v in spec]
    pwr_shifted = fft_shift(pwr_unshifted)
    freqs_hz = fft_freqs_shifted(n, sample_rate_hz, center_freq_hz)
    psd_db = [10.0 * math.log10(v + 1e-18) for v in pwr_shifted]
    peak_bin = max(range(n), key=lambda k: pwr_shifted[k])
    noise_floor_db = _median(psd_db)
    return {
        "schema": "fg-sdr-raw-psd-v1",
        "fft_size": n,
        "sample_rate_hz": float(sample_rate_hz),
        "center_freq_hz": float(center_freq_hz),
        "freqs_hz": freqs_hz,
        "psd_linear_unshifted": pwr_unshifted,
        "psd_linear": pwr_shifted,
        "psd_db": psd_db,
        "peak_bin": peak_bin,
        "peak_freq_hz": freqs_hz[peak_bin],
        "peak_db": psd_db[peak_bin],
        "noise_floor_db": noise_floor_db,
        "snr_db": psd_db[peak_bin] - noise_floor_db,
    }


def compute_spectrum(
    samples: Sequence[complex],
    sample_rate_hz: float,
    *,
    fft_size: int | None = None,
    overlap: float = 0.5,
    window: str = "hann",
    center_freq_hz: float = 0.0,
    remove_dc: bool = True,
    normalize: str = "power",
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Compute windowed averaged Welch PSD and centered frequency axis.

    ``normalize`` accepts ``"power"`` (window-energy normalized spectrum,
    ``|FFT(w*x)|^2 / sum(w^2)``), ``"density"`` (per-Hz PSD dividing by
    ``sample_rate_hz * sum(w^2)``), or ``"raw_fft_power"`` (unnormalized
    ``|FFT(w*x)|^2`` matching ``esp_sdr_iq`` when ``window="rect"``).
    """
    n_total = len(samples)
    if n_total == 0:
        raise ValueError("samples must be non-empty")
    if sample_rate_hz <= 0.0:
        raise ValueError("sample_rate_hz must be positive")
    if not (0.0 <= overlap < 1.0):
        raise ValueError("overlap must lie in [0.0, 1.0)")

    if fft_size is None:
        fft_size = min(1024, _prev_pow2(n_total))
    if fft_size <= 0 or (fft_size & (fft_size - 1)) != 0:
        raise ValueError("fft_size must be a positive power of two")

    step = max(1, int(round(fft_size * (1.0 - overlap))))
    win = make_window(fft_size, window)
    win_sum = sum(win)
    win_sq = sum(w * w for w in win)
    enbw_hz = sample_rate_hz * win_sq / max(win_sum * win_sum, 1e-30)

    if normalize == "power":
        norm_div = max(win_sq, 1e-30)
    elif normalize == "density":
        norm_div = max(sample_rate_hz * win_sq, 1e-30)
    elif normalize == "raw_fft_power":
        norm_div = 1.0
    else:
        raise ValueError(f"unsupported normalize mode {normalize!r}")

    starts = list(range(0, max(1, n_total - fft_size + 1), step))
    if _want_numpy(use_numpy):
        arr = _np.asarray(samples, dtype=_np.complex128)
        if n_total < fft_size:
            pad = _np.zeros(fft_size, dtype=_np.complex128)
            pad[:n_total] = arr
            arr = pad
        w_arr = _np.asarray(win, dtype=_np.float64)
        acc = _np.zeros(fft_size, dtype=_np.float64)
        for st in starts:
            seg = arr[st : st + fft_size]
            if remove_dc:
                seg = seg - _np.mean(seg)
            spec = _np.fft.fft(seg * w_arr)
            acc += (spec.real * spec.real + spec.imag * spec.imag)
        acc /= (len(starts) * norm_div)
        psd_unshifted = [float(v) for v in acc]
    else:
        buf = list(samples)
        if n_total < fft_size:
            buf.extend([0j] * (fft_size - n_total))
        acc_list = [0.0] * fft_size
        for st in starts:
            seg = buf[st : st + fft_size]
            if remove_dc:
                mi = sum(z.real for z in seg) / fft_size
                mq = sum(z.imag for z in seg) / fft_size
                wseg = [complex((z.real - mi) * w, (z.imag - mq) * w) for z, w in zip(seg, win)]
            else:
                wseg = [complex(z.real * w, z.imag * w) for z, w in zip(seg, win)]
            spec = iq.fft_radix2(wseg)
            for k, v in enumerate(spec):
                acc_list[k] += v.real * v.real + v.imag * v.imag
        inv_den = 1.0 / (len(starts) * norm_div)
        psd_unshifted = [v * inv_den for v in acc_list]

    psd_shifted = fft_shift(psd_unshifted)
    freqs_hz = fft_freqs_shifted(fft_size, sample_rate_hz, center_freq_hz)
    psd_db = [10.0 * math.log10(v + 1e-18) for v in psd_shifted]
    peak_bin = max(range(fft_size), key=lambda k: psd_shifted[k])
    noise_floor_db = _median(psd_db)
    return {
        "schema": "fg-sdr-spectrum-v1",
        "sample_rate_hz": float(sample_rate_hz),
        "center_freq_hz": float(center_freq_hz),
        "fft_size": fft_size,
        "window": window.lower(),
        "normalize": normalize,
        "segments": len(starts),
        "enbw_hz": enbw_hz,
        "freqs_hz": freqs_hz,
        "psd_linear": psd_shifted,
        "psd_linear_unshifted": psd_unshifted,
        "psd_db": psd_db,
        "peak_bin": peak_bin,
        "peak_freq_hz": freqs_hz[peak_bin],
        "peak_db": psd_db[peak_bin],
        "noise_floor_db": noise_floor_db,
        "snr_db": psd_db[peak_bin] - noise_floor_db,
    }


# =====================================================================
# Stage 3 Primitive 2: Waterfall (time-frequency STFT matrix)
# =====================================================================


def compute_waterfall(
    samples: Sequence[complex],
    sample_rate_hz: float,
    *,
    fft_size: int = 256,
    hop_size: int | None = None,
    window: str = "hann",
    center_freq_hz: float = 0.0,
    remove_dc: bool = True,
    start_time_s: float = 0.0,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Compute a time-frequency spectrogram matrix over one continuous capture."""
    n_total = len(samples)
    if n_total == 0:
        raise ValueError("samples must be non-empty")
    if fft_size <= 0 or (fft_size & (fft_size - 1)) != 0:
        raise ValueError("fft_size must be a positive power of two")
    hop = (fft_size // 2) if hop_size is None else hop_size
    if hop <= 0:
        raise ValueError("hop_size must be positive")

    win = make_window(fft_size, window)
    win_sq = max(sum(w * w for w in win), 1e-30)
    starts = list(range(0, max(1, n_total - fft_size + 1), hop))
    freqs_hz = fft_freqs_shifted(fft_size, sample_rate_hz, center_freq_hz)
    times_s = [start_time_s + (st + 0.5 * fft_size) / sample_rate_hz for st in starts]

    rows: list[list[float]] = []
    if _want_numpy(use_numpy):
        arr = _np.asarray(samples, dtype=_np.complex128)
        if n_total < fft_size:
            pad = _np.zeros(fft_size, dtype=_np.complex128)
            pad[:n_total] = arr
            arr = pad
        w_arr = _np.asarray(win, dtype=_np.float64)
        for st in starts:
            seg = arr[st : st + fft_size]
            if remove_dc:
                seg = seg - _np.mean(seg)
            spec = _np.fft.fftshift(_np.fft.fft(seg * w_arr))
            pwr = (spec.real * spec.real + spec.imag * spec.imag) / win_sq
            rows.append([float(10.0 * math.log10(v + 1e-18)) for v in pwr])
    else:
        buf = list(samples)
        if n_total < fft_size:
            buf.extend([0j] * (fft_size - n_total))
        for st in starts:
            seg = buf[st : st + fft_size]
            if remove_dc:
                mi = sum(z.real for z in seg) / fft_size
                mq = sum(z.imag for z in seg) / fft_size
                wseg = [complex((z.real - mi) * w, (z.imag - mq) * w) for z, w in zip(seg, win)]
            else:
                wseg = [complex(z.real * w, z.imag * w) for z, w in zip(seg, win)]
            spec = fft_shift(iq.fft_radix2(wseg))
            rows.append([10.0 * math.log10(((v.real * v.real + v.imag * v.imag) / win_sq) + 1e-18) for v in spec])

    flat = [v for row in rows for v in row]
    return {
        "schema": "fg-sdr-waterfall-v1",
        "sample_rate_hz": float(sample_rate_hz),
        "center_freq_hz": float(center_freq_hz),
        "fft_size": fft_size,
        "hop_size": hop,
        "window": window.lower(),
        "frame_count": len(rows),
        "freqs_hz": freqs_hz,
        "times_s": times_s,
        "power_db": rows,
        "min_db": min(flat),
        "max_db": max(flat),
        "median_db": _median(flat),
    }


def compute_burst_waterfall(
    bursts: Sequence[Sequence[complex]],
    sample_rate_hz: float,
    *,
    timestamps_s: Sequence[float] | None = None,
    fft_size: int = 256,
    window: str = "hann",
    center_freq_hz: float = 0.0,
    remove_dc: bool = True,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Compute a waterfall matrix where each row is the averaged PSD of one burst."""
    if not bursts:
        raise ValueError("bursts must be non-empty")
    if timestamps_s is not None and len(timestamps_s) != len(bursts):
        raise ValueError("timestamps_s length must match bursts length")
    freqs_hz = fft_freqs_shifted(fft_size, sample_rate_hz, center_freq_hz)
    times_s = (
        [float(t) for t in timestamps_s]
        if timestamps_s is not None
        else [float(i) for i in range(len(bursts))]
    )
    rows: list[list[float]] = []
    for burst in bursts:
        sp = compute_spectrum(
            burst,
            sample_rate_hz,
            fft_size=fft_size,
            window=window,
            center_freq_hz=center_freq_hz,
            remove_dc=remove_dc,
            use_numpy=use_numpy,
        )
        rows.append(sp["psd_db"])
    flat = [v for row in rows for v in row]
    return {
        "schema": "fg-sdr-burst-waterfall-v1",
        "sample_rate_hz": float(sample_rate_hz),
        "center_freq_hz": float(center_freq_hz),
        "fft_size": fft_size,
        "window": window.lower(),
        "frame_count": len(rows),
        "freqs_hz": freqs_hz,
        "times_s": times_s,
        "power_db": rows,
        "min_db": min(flat),
        "max_db": max(flat),
        "median_db": _median(flat),
    }


# =====================================================================
# Stage 3 Primitive 3: Panorama (multi-center wideband stitching)
# =====================================================================


def stitch_panorama(
    captures: Sequence[dict[str, Any]],
    *,
    bin_hz: float | None = None,
    usable_bw_fraction: float = 0.75,
    fft_size: int = 256,
    window: str = "hann",
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Stitch multiple tuned captures into a continuous wideband spectrum panorama.

    Each entry in ``captures`` must provide ``center_freq_hz`` and
    ``sample_rate_hz``, plus either ``samples`` or precomputed ``freqs_hz`` +
    ``psd_linear``. Overlapping sub-bands are blended using raised-cosine edge
    weights across each capture's usable passband.
    """
    if not captures:
        raise ValueError("captures must be non-empty")
    if not (0.1 <= usable_bw_fraction <= 1.0):
        raise ValueError("usable_bw_fraction must lie in [0.1, 1.0]")

    spectra: list[dict[str, Any]] = []
    for cap in captures:
        cf = float(cap["center_freq_hz"])
        fs = float(cap["sample_rate_hz"])
        if "freqs_hz" in cap and "psd_linear" in cap:
            freqs = [float(f) for f in cap["freqs_hz"]]
            lin = [float(p) for p in cap["psd_linear"]]
        else:
            sp = compute_spectrum(
                cap["samples"],
                fs,
                fft_size=fft_size,
                window=window,
                center_freq_hz=cf,
                use_numpy=use_numpy,
            )
            freqs = sp["freqs_hz"]
            lin = sp["psd_linear"]
        half_usable = 0.5 * fs * usable_bw_fraction
        spectra.append({
            "center_freq_hz": cf,
            "sample_rate_hz": fs,
            "freqs_hz": freqs,
            "psd_linear": lin,
            "f_lo": cf - half_usable,
            "f_hi": cf + half_usable,
        })

    if bin_hz is None:
        spacings = [
            abs(s["freqs_hz"][1] - s["freqs_hz"][0])
            for s in spectra
            if len(s["freqs_hz"]) >= 2
        ]
        bin_hz = min(spacings) if spacings else 62_500.0
    if bin_hz <= 0.0:
        raise ValueError("bin_hz must be positive")

    f_min = min(s["f_lo"] for s in spectra)
    f_max = max(s["f_hi"] for s in spectra)
    n_bins = max(1, int(math.floor((f_max - f_min) / bin_hz)) + 1)
    grid_freqs = [f_min + i * bin_hz for i in range(n_bins)]
    num = [0.0] * n_bins
    den = [0.0] * n_bins
    cov = [0] * n_bins

    for s in spectra:
        cf = s["center_freq_hz"]
        half_usable = 0.5 * (s["f_hi"] - s["f_lo"])
        freqs = s["freqs_hz"]
        lin = s["psd_linear"]
        for f, p in zip(freqs, lin):
            dist = abs(f - cf)
            if dist > half_usable:
                continue
            idx = int(round((f - f_min) / bin_hz))
            if idx < 0 or idx >= n_bins:
                continue
            # Raised-cosine taper down to 0.1 at usable edge so overlaps blend smoothly.
            norm_d = dist / max(half_usable, 1e-9)
            weight = 0.1 + 0.9 * (0.5 * (1.0 + math.cos(math.pi * norm_d)))
            num[idx] += weight * p
            den[idx] += weight
            cov[idx] += 1

    psd_linear: list[float | None] = []
    psd_db: list[float | None] = []
    gaps_hz: list[tuple[float, float]] = []
    gap_start: float | None = None

    for i in range(n_bins):
        if den[i] > 0.0:
            val = num[i] / den[i]
            psd_linear.append(val)
            psd_db.append(10.0 * math.log10(val + 1e-18))
            if gap_start is not None:
                gaps_hz.append((gap_start, grid_freqs[i]))
                gap_start = None
        else:
            psd_linear.append(None)
            psd_db.append(None)
            if gap_start is None:
                gap_start = grid_freqs[i]
    if gap_start is not None:
        gaps_hz.append((gap_start, grid_freqs[-1]))

    return {
        "schema": "fg-sdr-panorama-v1",
        "center_freqs_hz": sorted(s["center_freq_hz"] for s in spectra),
        "usable_bw_fraction": usable_bw_fraction,
        "bin_hz": bin_hz,
        "start_freq_hz": grid_freqs[0],
        "stop_freq_hz": grid_freqs[-1],
        "span_hz": grid_freqs[-1] - grid_freqs[0],
        "freqs_hz": grid_freqs,
        "psd_linear": psd_linear,
        "psd_db": psd_db,
        "coverage_counts": cov,
        "gaps_hz": gaps_hz,
    }


# =====================================================================
# Stage 3 Primitive 4: IQ Explorer (time/constellation/amplitude/phase/IQ stats)
# =====================================================================


def analyze_iq_explorer(
    samples: Sequence[complex],
    sample_rate_hz: float = DEFAULT_S3_RATE_HZ,
    *,
    max_constellation_points: int = 512,
) -> dict[str, Any]:
    """Compute time-domain, amplitude, phase, constellation, and IQ-imbalance stats."""
    n = len(samples)
    if n == 0:
        raise ValueError("samples must be non-empty")

    i_vals = [z.real for z in samples]
    q_vals = [z.imag for z in samples]
    i_mean = sum(i_vals) / n
    q_mean = sum(q_vals) / n
    dc_mag = math.hypot(i_mean, q_mean)

    i_ac = [v - i_mean for v in i_vals]
    q_ac = [v - q_mean for v in q_vals]
    i_var = sum(v * v for v in i_ac) / n
    q_var = sum(v * v for v in q_ac) / n
    i_rms = math.sqrt(sum(v * v for v in i_vals) / n)
    q_rms = math.sqrt(sum(v * v for v in q_vals) / n)
    i_std = math.sqrt(i_var)
    q_std = math.sqrt(q_var)

    mags = [math.hypot(z.real, z.imag) for z in samples]
    powers = [z.real * z.real + z.imag * z.imag for z in samples]
    mean_power = sum(powers) / n
    rms_mag = math.sqrt(mean_power)
    peak_mag = max(mags)
    papr_db = 10.0 * math.log10((peak_mag * peak_mag) / max(mean_power, 1e-30)) if mean_power > 0.0 else 0.0

    mags_sorted = sorted(mags)
    phases = [math.atan2(z.imag, z.real) for z in samples]
    sin_sum = sum(math.sin(p) for p in phases)
    cos_sum = sum(math.cos(p) for p in phases)
    phase_mean_rad = math.atan2(sin_sum, cos_sum)
    r_circ = min(1.0, math.hypot(sin_sum, cos_sum) / n)
    phase_std_rad = math.sqrt(max(0.0, -2.0 * math.log(max(r_circ, 1e-12))))

    # Instantaneous frequency estimate from lag-1 conjugate product.
    if n >= 2:
        lag1 = sum(samples[k + 1] * samples[k].conjugate() for k in range(n - 1))
        mean_inst_freq_hz = (math.atan2(lag1.imag, lag1.real) * sample_rate_hz) / (2.0 * math.pi)
    else:
        mean_inst_freq_hz = 0.0

    # IQ gain imbalance and quadrature phase skew from centered I/Q covariance.
    if i_std > 1e-12 and q_std > 1e-12:
        gain_ratio = i_std / q_std
        gain_imb_db = 20.0 * math.log10(gain_ratio)
        cross = sum(a * b for a, b in zip(i_ac, q_ac)) / n
        rho = max(-1.0, min(1.0, cross / (i_std * q_std)))
        quad_err_rad = math.asin(rho)
        quad_err_deg = math.degrees(quad_err_rad)
        # Image rejection ratio (IRR) for gain mismatch g and phase error phi:
        # IRR = (1 + g^2 + 2 g cos(phi)) / (1 + g^2 - 2 g cos(phi)).
        num_irr = 1.0 + gain_ratio * gain_ratio + 2.0 * gain_ratio * math.cos(quad_err_rad)
        den_irr = max(1.0 + gain_ratio * gain_ratio - 2.0 * gain_ratio * math.cos(quad_err_rad), 1e-12)
        irr_db = min(120.0, 10.0 * math.log10(num_irr / den_irr))
    else:
        gain_imb_db = 0.0
        quad_err_deg = 0.0
        irr_db = 0.0

    stride = max(1, n // max(1, max_constellation_points))
    constellation = [
        [round(samples[k].real, 5), round(samples[k].imag, 5)]
        for k in range(0, n, stride)
    ][:max_constellation_points]

    return {
        "schema": "fg-sdr-iq-explorer-v1",
        "sample_count": n,
        "sample_rate_hz": float(sample_rate_hz),
        "i_mean": i_mean,
        "q_mean": q_mean,
        "dc_offset_mag": dc_mag,
        "i_std": i_std,
        "q_std": q_std,
        "i_rms": i_rms,
        "q_rms": q_rms,
        "rms_mag": rms_mag,
        "mean_power": mean_power,
        "peak_mag": peak_mag,
        "papr_db": papr_db,
        "amplitude_percentiles": {
            "p05": _percentile(mags_sorted, 5.0),
            "p50": _percentile(mags_sorted, 50.0),
            "p95": _percentile(mags_sorted, 95.0),
            "p99": _percentile(mags_sorted, 99.0),
        },
        "phase_mean_rad": phase_mean_rad,
        "phase_std_rad": phase_std_rad,
        "mean_inst_freq_hz": mean_inst_freq_hz,
        "iq_gain_imbalance_db": gain_imb_db,
        "iq_quadrature_error_deg": quad_err_deg,
        "image_rejection_est_db": irr_db,
        "constellation_points": constellation,
    }


# =====================================================================
# Stage 3 Primitive 5: Signal Detection (1D CA-CFAR + peak/BW detector)
# =====================================================================


def detect_signals_cfar(
    freqs_hz: Sequence[float],
    psd_linear: Sequence[float],
    *,
    num_train: int = 16,
    num_guard: int = 4,
    pfa: float = 1e-4,
    num_averages: int = 1,
    min_prominence_db: float = 6.0,
    min_separation_bins: int = 2,
) -> dict[str, Any]:
    """Run 1D Cell-Averaging CFAR and peak/bandwidth detection over a PSD."""
    n = len(psd_linear)
    if n == 0 or len(freqs_hz) != n:
        raise ValueError("freqs_hz and psd_linear must be non-empty and equal length")
    if num_train < 1 or num_guard < 0:
        raise ValueError("num_train must be >= 1 and num_guard >= 0")
    if not (0.0 < pfa < 1.0):
        raise ValueError("pfa must lie in (0, 1)")

    n_ref = 2 * num_train
    alpha_single = n_ref * (pfa ** (-1.0 / n_ref) - 1.0)
    # Multi-segment Welch averaging tightens variance by ~1/sqrt(K).
    alpha = 1.0 + (alpha_single - 1.0) / math.sqrt(max(1, num_averages))
    min_lin_ratio = 10.0 ** (min_prominence_db / 10.0)
    eff_alpha = max(alpha, min_lin_ratio)

    psd = [max(float(v), 1e-18) for v in psd_linear]
    psd_db = [10.0 * math.log10(v) for v in psd]
    thresh_lin = [0.0] * n
    thresh_db = [0.0] * n
    local_noise_db = [0.0] * n
    above = [False] * n

    for i in range(n):
        train_vals: list[float] = []
        for off in range(num_guard + 1, num_guard + num_train + 1):
            li = i - off
            ri = i + off
            if li >= 0:
                train_vals.append(psd[li])
            if ri < n:
                train_vals.append(psd[ri])
        noise_est = (sum(train_vals) / len(train_vals)) if train_vals else _median(psd)
        thr = max(noise_est * eff_alpha, 1e-18)
        thresh_lin[i] = thr
        thresh_db[i] = 10.0 * math.log10(thr)
        local_noise_db[i] = 10.0 * math.log10(max(noise_est, 1e-18))
        above[i] = psd[i] > thr

    bin_hz = abs(freqs_hz[1] - freqs_hz[0]) if n >= 2 else 0.0
    detections: list[dict[str, Any]] = []
    i = 0
    while i < n:
        if not above[i]:
            i += 1
            continue
        left = i
        while i + 1 < n and above[i + 1]:
            i += 1
        right = i
        peak_bin = max(range(left, right + 1), key=lambda k: psd[k])
        peak_db = psd_db[peak_bin]
        # Occupied width within 3 dB of peak or above CFAR threshold.
        bw_bins = right - left + 1
        det = {
            "bin_index": peak_bin,
            "freq_hz": float(freqs_hz[peak_bin]),
            "peak_db": peak_db,
            "threshold_db": thresh_db[peak_bin],
            "noise_db": local_noise_db[peak_bin],
            "snr_db": peak_db - local_noise_db[peak_bin],
            "left_bin": left,
            "right_bin": right,
            "bandwidth_hz": bw_bins * bin_hz,
        }
        if detections and (peak_bin - detections[-1]["bin_index"]) < min_separation_bins:
            if det["peak_db"] > detections[-1]["peak_db"]:
                detections[-1] = det
        else:
            detections.append(det)
        i += 1

    detections.sort(key=lambda d: d["peak_db"], reverse=True)
    return {
        "schema": "fg-sdr-cfar-v1",
        "num_train": num_train,
        "num_guard": num_guard,
        "pfa": pfa,
        "alpha": eff_alpha,
        "noise_floor_db": _median(psd_db),
        "threshold_db": thresh_db,
        "detections": detections,
    }


# =====================================================================
# Stage 3 Primitive 6: Frequency Correction (coarse + fine CFO)
# =====================================================================


def apply_cfo_correction(
    samples: Sequence[complex],
    cfo_hz: float,
    sample_rate_hz: float,
    *,
    phase0_rad: float = 0.0,
    use_numpy: bool | None = None,
) -> list[complex]:
    """Shift baseband signal by ``-cfo_hz`` (removing a ``+cfo_hz`` carrier offset)."""
    if not samples:
        return []
    if cfo_hz == 0.0 and phase0_rad == 0.0:
        return list(samples)
    if _want_numpy(use_numpy):
        arr = _np.asarray(samples, dtype=_np.complex128)
        n = _np.arange(arr.size, dtype=_np.float64)
        rot = _np.exp((-2j * math.pi * cfo_hz / sample_rate_hz) * n + 1j * phase0_rad)
        out = arr * rot
        return out.tolist()
    step = -2.0 * math.pi * cfo_hz / sample_rate_hz
    w = cmath.exp(1j * step)
    cur = cmath.exp(1j * phase0_rad)
    res: list[complex] = []
    for x in samples:
        res.append(x * cur)
        cur *= w
    return res


def estimate_cfo(
    samples: Sequence[complex],
    sample_rate_hz: float,
    *,
    mode: str = "tone",
    cp_fft_len: int = 128,
    cp_len: int = 9,
    fft_size: int | None = None,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Estimate carrier frequency offset using coarse + fine refinement.

    Modes:
    - ``"tone"``: Coarse FFT peak + quadratic log-spectrum interpolation +
      lag-1 phase-difference fine polish after coarse mixing.
    - ``"ofdm_cp"``: Cyclic-prefix autocorrelation fractional CFO estimator
      (unambiguous range ``+/- sample_rate_hz / (2 * cp_fft_len)``).
    """
    n = len(samples)
    if n < 8:
        raise ValueError("samples must contain at least 8 points")
    if sample_rate_hz <= 0.0:
        raise ValueError("sample_rate_hz must be positive")

    if mode == "ofdm_cp":
        if n <= cp_fft_len + cp_len:
            raise ValueError("samples too short for OFDM CP autocorrelation")
        best_mag = -1.0
        best_corr = 0j
        best_idx = 0
        for start in range(n - cp_fft_len - cp_len):
            acc = 0j
            for k in range(cp_len):
                acc += samples[start + cp_fft_len + k] * samples[start + k].conjugate()
            mag = abs(acc)
            if mag > best_mag:
                best_mag = mag
                best_corr = acc
                best_idx = start
        # Positive CFO gives +2*pi*cfo*(cp_fft_len / fs) phase advance.
        total_cfo = (math.atan2(best_corr.imag, best_corr.real) * sample_rate_hz) / (
            2.0 * math.pi * cp_fft_len
        )
        win_e = sum(abs(samples[best_idx + k]) ** 2 for k in range(cp_len))
        conf = min(1.0, best_mag / max(win_e, 1e-30))
        return {
            "schema": "fg-sdr-cfo-v1",
            "mode": "ofdm_cp",
            "coarse_cfo_hz": total_cfo,
            "fine_cfo_hz": 0.0,
            "total_cfo_hz": total_cfo,
            "cp_peak_index": best_idx,
            "confidence": conf,
        }

    if mode != "tone":
        raise ValueError(f"unsupported CFO estimation mode {mode!r}")

    n_fft = _prev_pow2(n) if fft_size is None else fft_size
    n_fft = max(16, min(n_fft, _prev_pow2(n)))
    sp = compute_spectrum(
        samples[:n_fft],
        sample_rate_hz,
        fft_size=n_fft,
        overlap=0.0,
        window="hann",
        remove_dc=False,
        use_numpy=use_numpy,
    )
    peak_bin = sp["peak_bin"]
    bin_hz = sample_rate_hz / n_fft
    coarse_cfo = sp["peak_freq_hz"]

    # Parabolic log-magnitude refinement around FFT peak.
    delta_bins = 0.0
    if 0 < peak_bin < n_fft - 1:
        y_m1 = sp["psd_db"][peak_bin - 1]
        y_0 = sp["psd_db"][peak_bin]
        y_p1 = sp["psd_db"][peak_bin + 1]
        denom = y_m1 - 2.0 * y_0 + y_p1
        if abs(denom) > 1e-12:
            delta_bins = max(-0.5, min(0.5, 0.5 * (y_m1 - y_p1) / denom))
    interp_cfo = coarse_cfo + delta_bins * bin_hz

    # Fine refinement: mix down by interp_cfo and measure multi-lag phase slope.
    shifted = apply_cfo_correction(samples, interp_cfo, sample_rate_hz, use_numpy=use_numpy)
    lag = max(1, min(n // 4, 64))
    acc = 0j
    for k in range(n - lag):
        acc += shifted[k + lag] * shifted[k].conjugate()
    fine_residual = (math.atan2(acc.imag, acc.real) * sample_rate_hz) / (2.0 * math.pi * lag)
    # Guard against phase wrap if SNR is very low.
    if abs(fine_residual) > bin_hz:
        fine_residual = 0.0
    total_cfo = interp_cfo + fine_residual
    return {
        "schema": "fg-sdr-cfo-v1",
        "mode": "tone",
        "coarse_cfo_hz": coarse_cfo,
        "fine_cfo_hz": total_cfo - coarse_cfo,
        "total_cfo_hz": total_cfo,
        "confidence": max(0.0, min(1.0, sp["snr_db"] / 25.0)),
    }


# =====================================================================
# Stage 3 Primitive 7: Noise / Spur / Clipping Analysis
# =====================================================================


def analyze_noise_spur_clipping(
    samples: Sequence[complex],
    sample_rate_hz: float,
    *,
    full_scale: float = 127.0,
    fft_size: int | None = None,
    spur_threshold_db: float = 10.0,
    center_freq_hz: float = 0.0,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Analyze ADC/IQ8 clipping, DC offset spur, narrowband spurs, and noise flatness."""
    n = len(samples)
    if n == 0:
        raise ValueError("samples must be non-empty")
    if full_scale <= 0.0:
        raise ValueError("full_scale must be positive")

    clip_thresh = full_scale - 0.5
    clipped_i = 0
    clipped_q = 0
    clipped_any = 0
    peak_i = 0.0
    peak_q = 0.0
    sum_i = 0.0
    sum_q = 0.0
    for z in samples:
        ai = abs(z.real)
        aq = abs(z.imag)
        if ai > peak_i:
            peak_i = ai
        if aq > peak_q:
            peak_q = aq
        ci = ai >= clip_thresh
        cq = aq >= clip_thresh
        if ci:
            clipped_i += 1
        if cq:
            clipped_q += 1
        if ci or cq:
            clipped_any += 1
        sum_i += z.real
        sum_q += z.imag

    peak_comp = max(peak_i, peak_q, 1e-12)
    headroom_db = 20.0 * math.log10(full_scale / peak_comp)
    dc_mag = math.hypot(sum_i / n, sum_q / n)

    n_fft = min(1024, _prev_pow2(n)) if fft_size is None else fft_size
    sp_dc = compute_spectrum(
        samples,
        sample_rate_hz,
        fft_size=n_fft,
        window="hann",
        center_freq_hz=center_freq_hz,
        remove_dc=False,
        use_numpy=use_numpy,
    )
    dc_bin = n_fft // 2
    psd_lin = sp_dc["psd_linear"]
    psd_db = sp_dc["psd_db"]
    freqs = sp_dc["freqs_hz"]

    non_dc_db = [psd_db[k] for k in range(n_fft) if abs(k - dc_bin) > 1]
    non_dc_lin = [max(psd_lin[k], 1e-18) for k in range(n_fft) if abs(k - dc_bin) > 1]
    med_db = _median(non_dc_db)
    mad_db = _median([abs(v - med_db) for v in non_dc_db])
    # Wiener spectral flatness = exp(mean(ln(P))) / mean(P) in [0, 1].
    geo_mean = math.exp(sum(math.log(v) for v in non_dc_lin) / max(1, len(non_dc_lin)))
    arith_mean = sum(non_dc_lin) / max(1, len(non_dc_lin))
    flatness = geo_mean / max(arith_mean, 1e-30)

    dc_power_db = psd_db[dc_bin]
    dc_prominence_db = dc_power_db - med_db

    # Detect narrowband spurs relative to local median excluding immediate neighbors.
    spurs: list[dict[str, Any]] = []
    half_win = min(16, max(4, n_fft // 16))
    for k in range(n_fft):
        if abs(k - dc_bin) <= 1:
            continue
        is_local_max = (k == 0 or psd_db[k] >= psd_db[k - 1]) and (
            k == n_fft - 1 or psd_db[k] >= psd_db[k + 1]
        )
        if not is_local_max:
            continue
        lo = max(0, k - half_win)
        hi = min(n_fft, k + half_win + 1)
        neigh = [psd_db[j] for j in range(lo, hi) if abs(j - k) > 2 and abs(j - dc_bin) > 1]
        local_med = _median(neigh) if neigh else med_db
        prom = psd_db[k] - local_med
        if prom >= spur_threshold_db:
            spurs.append({
                "bin_index": k,
                "freq_hz": freqs[k],
                "power_db": psd_db[k],
                "local_floor_db": local_med,
                "prominence_db": prom,
            })
    spurs.sort(key=lambda s: s["prominence_db"], reverse=True)

    return {
        "schema": "fg-sdr-noise-spur-clip-v1",
        "sample_count": n,
        "sample_rate_hz": float(sample_rate_hz),
        "full_scale": float(full_scale),
        "clipped_i": clipped_i,
        "clipped_q": clipped_q,
        "clipped_samples": clipped_any,
        "clipping_pct": (100.0 * clipped_any) / n,
        "peak_abs_i": peak_i,
        "peak_abs_q": peak_q,
        "headroom_db": headroom_db,
        "dc_offset_mag": dc_mag,
        "dc_power_db": dc_power_db,
        "dc_spur_prominence_db": dc_prominence_db,
        "noise_floor_median_db": med_db,
        "noise_floor_mad_db": mad_db,
        "spectral_flatness": flatness,
        "dynamic_range_db": max(psd_db) - med_db,
        "spur_count": len(spurs),
        "spurs": spurs,
    }


# =====================================================================
# Stage 3 Primitive 8: Gap-Aware Multi-Burst Model & Capture Replay
# =====================================================================

OBS_MODE_SINGLE_CONTIGUOUS: str = "single_contiguous_window"
OBS_MODE_MULTI_BURST_DISCONTINUOUS: str = "multi_burst_discontinuous"
OBS_MODE_CROSS_BURST_ACCUMULATION: str = "cross_burst_statistical_accumulation"
OBS_MODE_SYNCHRONIZED_TIMED: str = "synchronized_timed_observation"

OBSERVATION_MODES: tuple[str, ...] = (
    OBS_MODE_SINGLE_CONTIGUOUS,
    OBS_MODE_MULTI_BURST_DISCONTINUOUS,
    OBS_MODE_CROSS_BURST_ACCUMULATION,
    OBS_MODE_SYNCHRONIZED_TIMED,
)


class DiscontinuousBurstError(ValueError):
    """Raised when contiguous-waveform analysis is requested on discontinuous bursts."""


@dataclass
class BurstRecord:
    """Single contiguous IQ burst sliced strictly along hardware capture boundaries."""

    burst_idx: int
    seq: int
    ts_us: int
    capture_us: int
    gap_us: int
    samples: int
    crc32: str
    iq: list[complex]
    pll_in_window: bool = True
    clipped: int = 0
    byte_offset: int = 0
    bytes_len: int = 0
    freq_mhz: float | None = None
    rate_msps: float | None = None
    gain_mode: str = "auto"
    gain_code: int = -1
    heap_int_min: int | None = None
    crc32_ok: bool = True

    def to_metadata_dict(self) -> dict[str, Any]:
        """Return JSON-serializable burst metadata (excluding raw IQ sample list)."""
        out: dict[str, Any] = {
            "burst_idx": self.burst_idx,
            "seq": self.seq,
            "ts_us": self.ts_us,
            "capture_us": self.capture_us,
            "gap_us": self.gap_us,
            "samples": self.samples,
            "bytes": self.bytes_len or (self.samples * 2),
            "byte_offset": self.byte_offset,
            "crc32": self.crc32,
            "crc32_ok": self.crc32_ok,
            "pll_in_window": self.pll_in_window,
            "clipped": self.clipped,
            "gain_mode": self.gain_mode,
            "gain_code": self.gain_code,
        }
        if self.freq_mhz is not None:
            out["freq_mhz"] = self.freq_mhz
        if self.rate_msps is not None:
            out["rate_msps"] = self.rate_msps
        if self.heap_int_min is not None:
            out["heap_int_min"] = self.heap_int_min
        return out


def is_discontinuous_observation(
    bursts: Sequence[BurstRecord],
    *,
    metadata: dict[str, Any] | None = None,
) -> bool:
    """Return True when an observation contains multiple bursts or any non-zero inter-burst gap."""
    if len(bursts) > 1:
        return True
    if any(int(b.gap_us) > 0 for b in bursts):
        return True
    if metadata is not None:
        cm = str(metadata.get("capture_mode", "")).strip().lower()
        om = str(metadata.get("observation_mode", "")).strip().lower()
        if cm in ("multi_burst_discontinuous", OBS_MODE_MULTI_BURST_DISCONTINUOUS):
            return True
        if om == OBS_MODE_MULTI_BURST_DISCONTINUOUS:
            return True
    return False


def assert_contiguous_observation(
    bursts: Sequence[BurstRecord],
    *,
    metadata: dict[str, Any] | None = None,
    allow_discontinuous: bool = False,
) -> None:
    """Fail closed if a caller requests contiguous-waveform analysis on discontinuous bursts."""
    if allow_discontinuous:
        return
    if not bursts:
        raise ValueError("observation contains no bursts")
    if is_discontinuous_observation(bursts, metadata=metadata):
        max_gap = max((int(b.gap_us) for b in bursts), default=0)
        raise DiscontinuousBurstError(
            f"contiguous analysis forbidden on discontinuous observation "
            f"(bursts={len(bursts)}, max_gap_us={max_gap}); use per-burst analysis or "
            f"{OBS_MODE_CROSS_BURST_ACCUMULATION} instead"
        )


def require_contiguous_samples(capture: dict[str, Any]) -> list[complex]:
    """Return contiguous samples from a loaded capture, raising DiscontinuousBurstError otherwise."""
    bursts = capture.get("bursts")
    if bursts is not None:
        assert_contiguous_observation(bursts, metadata=capture.get("metadata"))
        return list(bursts[0].iq)
    if capture.get("is_discontinuous"):
        raise DiscontinuousBurstError(
            "contiguous analysis forbidden on discontinuous observation"
        )
    return list(capture["samples"])


def analyze_timed_observation(
    bursts: Sequence[BurstRecord],
    sample_rate_hz: float = DEFAULT_S3_RATE_HZ,
) -> dict[str, Any]:
    """Mode 4 (``synchronized_timed_observation``): duty cycle, gap stats, and timeline audit."""
    if not bursts:
        raise ValueError("bursts must be non-empty")
    if sample_rate_hz <= 0.0:
        raise ValueError("sample_rate_hz must be positive")

    n = len(bursts)
    eff_cap_us: list[int] = []
    for b in bursts:
        if b.capture_us > 0:
            eff_cap_us.append(int(b.capture_us))
        else:
            eff_cap_us.append(max(1, int(round((b.samples * 1_000_000.0) / sample_rate_hz))))

    ts_present = all(int(b.ts_us) > 0 for b in bursts)
    timeline: list[dict[str, Any]] = []
    t_starts_us: list[int] = []
    t_ends_us: list[int] = []

    if ts_present:
        origin_us = int(bursts[0].ts_us) - eff_cap_us[0]
        for idx, b in enumerate(bursts):
            t_end = int(b.ts_us)
            t_start = t_end - eff_cap_us[idx]
            t_starts_us.append(t_start)
            t_ends_us.append(t_end)
            timeline.append({
                "burst_idx": int(b.burst_idx),
                "seq": int(b.seq),
                "t_start_s": (t_start - origin_us) / 1_000_000.0,
                "t_end_s": (t_end - origin_us) / 1_000_000.0,
                "duration_s": eff_cap_us[idx] / 1_000_000.0,
                "capture_us": eff_cap_us[idx],
                "gap_us": int(b.gap_us),
                "ts_us": int(b.ts_us),
            })
    else:
        cursor_us = 0
        for idx, b in enumerate(bursts):
            if idx > 0 or int(b.gap_us) > 0:
                cursor_us += max(0, int(b.gap_us))
            t_start = cursor_us
            t_end = t_start + eff_cap_us[idx]
            cursor_us = t_end
            t_starts_us.append(t_start)
            t_ends_us.append(t_end)
            timeline.append({
                "burst_idx": int(b.burst_idx),
                "seq": int(b.seq),
                "t_start_s": t_start / 1_000_000.0,
                "t_end_s": t_end / 1_000_000.0,
                "duration_s": eff_cap_us[idx] / 1_000_000.0,
                "capture_us": eff_cap_us[idx],
                "gap_us": int(b.gap_us),
                "ts_us": int(b.ts_us),
            })

    capture_us_total = sum(eff_cap_us)
    inter_gaps = [int(b.gap_us) for b in bursts[1:]]
    gap_us_total = sum(inter_gaps) if n > 1 else max(0, int(bursts[0].gap_us))
    sum_wall_us = capture_us_total + gap_us_total

    if n == 1:
        total_wall_us = max(capture_us_total, sum_wall_us)
    elif ts_present and t_ends_us[-1] > t_starts_us[0]:
        ts_wall_us = t_ends_us[-1] - t_starts_us[0]
        total_wall_us = max(ts_wall_us, capture_us_total)
    else:
        total_wall_us = max(sum_wall_us, capture_us_total)

    eta_capture = (
        min(1.0, max(0.0, float(capture_us_total) / float(total_wall_us)))
        if total_wall_us > 0
        else 0.0
    )

    if inter_gaps:
        sg = sorted(float(g) for g in inter_gaps)
        gap_stats_us: dict[str, Any] = {
            "count": len(inter_gaps),
            "min_us": sg[0],
            "median_us": _median(sg),
            "p95_us": _percentile(sg, 95.0),
            "max_us": sg[-1],
            "mean_us": sum(sg) / len(sg),
            "total_us": float(sum(inter_gaps)),
        }
    else:
        gap_stats_us = {
            "count": 0,
            "min_us": 0.0,
            "median_us": 0.0,
            "p95_us": 0.0,
            "max_us": 0.0,
            "mean_us": 0.0,
            "total_us": float(gap_us_total),
        }

    seq_gaps: list[dict[str, int]] = []
    overlap_count = 0
    ts_monotonic = True
    ts_gap_mismatch_count = 0
    for idx in range(1, n):
        prev_seq = int(bursts[idx - 1].seq)
        cur_seq = int(bursts[idx].seq)
        if cur_seq != prev_seq + 1:
            seq_gaps.append({
                "burst_idx": int(bursts[idx].burst_idx),
                "prev_seq": prev_seq,
                "seq": cur_seq,
                "missing_count": cur_seq - prev_seq - 1,
            })
        if ts_present:
            implied_gap = t_starts_us[idx] - t_ends_us[idx - 1]
            if implied_gap < 0:
                ts_monotonic = False
                overlap_count += 1
            reported_gap = int(bursts[idx].gap_us)
            tol = max(50, int(round(0.05 * max(reported_gap, 1))))
            if abs(implied_gap - reported_gap) > tol:
                ts_gap_mismatch_count += 1

    seq_monotonic = len(seq_gaps) == 0
    is_contiguous = (n == 1) and (int(bursts[0].gap_us) == 0)
    return {
        "schema": "fg-sdr-timed-observation-v1",
        "observation_mode": OBS_MODE_SYNCHRONIZED_TIMED,
        "burst_count": n,
        "sample_rate_hz": float(sample_rate_hz),
        "capture_us_total": int(capture_us_total),
        "gap_us_total": int(gap_us_total),
        "total_wall_us": int(total_wall_us),
        "eta_capture": round(eta_capture, 8),
        "duty_cycle_pct": round(eta_capture * 100.0, 6),
        "gap_stats_us": gap_stats_us,
        "continuity_audit": {
            "is_contiguous": is_contiguous,
            "has_gaps": not is_contiguous,
            "seq_monotonic": seq_monotonic,
            "seq_gaps": seq_gaps,
            "ts_present": ts_present,
            "ts_monotonic": ts_monotonic,
            "overlap_count": overlap_count,
            "ts_gap_mismatch_count": ts_gap_mismatch_count,
            "wall_vs_sum_delta_us": int(total_wall_us - sum_wall_us),
            "timeline_valid": seq_monotonic and ts_monotonic and (overlap_count == 0),
        },
        "timeline": timeline,
    }


def compute_gap_aware_waterfall(
    bursts: Sequence[BurstRecord],
    sample_rate_hz: float,
    *,
    fft_size: int = 256,
    window: str = "hann",
    center_freq_hz: float = 0.0,
    remove_dc: bool = True,
    per_burst_spectra: Sequence[dict[str, Any]] | None = None,
    timed_obs: dict[str, Any] | None = None,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Compute a gap-aware waterfall with exact ``t_start_s``, ``duration_s``, and ``gap_us`` per row.

    Every row is computed strictly from one individual burst without ever
    concatenating or interpolating across inter-burst gaps.
    """
    if not bursts:
        raise ValueError("bursts must be non-empty")
    if per_burst_spectra is not None and len(per_burst_spectra) != len(bursts):
        raise ValueError("per_burst_spectra length must match bursts length")

    timed = timed_obs if timed_obs is not None else analyze_timed_observation(bursts, sample_rate_hz)
    spectra = (
        list(per_burst_spectra)
        if per_burst_spectra is not None
        else [
            compute_spectrum(
                b.iq,
                sample_rate_hz,
                fft_size=fft_size,
                window=window,
                center_freq_hz=center_freq_hz,
                remove_dc=remove_dc,
                use_numpy=use_numpy,
            )
            for b in bursts
        ]
    )

    freqs_hz = list(spectra[0]["freqs_hz"])
    rows: list[list[float]] = []
    rows_meta: list[dict[str, Any]] = []
    t_starts: list[float] = []
    durations: list[float] = []
    gaps_us: list[int] = []

    for b, sp, tl in zip(bursts, spectra, timed["timeline"]):
        rows.append(list(sp["psd_db"]))
        t_s = float(tl["t_start_s"])
        dur_s = float(tl["duration_s"])
        g_us = int(tl["gap_us"])
        t_starts.append(t_s)
        durations.append(dur_s)
        gaps_us.append(g_us)
        rows_meta.append({
            "burst_idx": int(b.burst_idx),
            "seq": int(b.seq),
            "t_start_s": t_s,
            "duration_s": dur_s,
            "gap_us": g_us,
            "peak_freq_hz": float(sp["peak_freq_hz"]),
            "peak_db": float(sp["peak_db"]),
            "noise_floor_db": float(sp["noise_floor_db"]),
        })

    flat = [v for row in rows for v in row]
    return {
        "schema": "fg-sdr-gap-aware-waterfall-v1",
        "observation_mode": OBS_MODE_CROSS_BURST_ACCUMULATION,
        "sample_rate_hz": float(sample_rate_hz),
        "center_freq_hz": float(center_freq_hz),
        "fft_size": int(spectra[0]["fft_size"]),
        "window": str(spectra[0]["window"]),
        "frame_count": len(rows),
        "freqs_hz": freqs_hz,
        "times_s": t_starts,
        "t_start_s": t_starts,
        "duration_s": durations,
        "gap_us": gaps_us,
        "rows_meta": rows_meta,
        "power_db": rows,
        "min_db": min(flat),
        "max_db": max(flat),
        "median_db": _median(flat),
    }


def aggregate_cellular_observations(
    per_burst_results: Sequence[dict[str, Any]],
    *,
    rat: str = "lte",
    center_freq_hz: float = 0.0,
) -> dict[str, Any]:
    """Aggregate per-burst PCI/MIB/CFO decode results across discontinuous bursts."""
    total = len(per_burst_results)
    groups: dict[int, list[tuple[int, dict[str, Any]]]] = {}
    bursts_detected = 0
    bursts_mib_decoded = 0

    for idx, res in enumerate(per_burst_results):
        if res.get("detected") and res.get("pci") is not None:
            bursts_detected += 1
            if res.get("mib_decoded"):
                bursts_mib_decoded += 1
            pci_val = int(res["pci"])
            groups.setdefault(pci_val, []).append((idx, res))

    table: list[dict[str, Any]] = []
    fc_mhz = center_freq_hz / 1_000_000.0 if center_freq_hz > 0.0 else 0.0
    for pci_val, entries in groups.items():
        cfos = [float(r.get("cfo_hz", 0.0)) for _, r in entries]
        paprs = [float(r.get("pss_papr_db", 0.0)) for _, r in entries]
        sss_scores = [float(r.get("sss_score", 0.0)) for _, r in entries]
        cfo_med = _median(cfos)
        cfo_mean = sum(cfos) / len(cfos)
        cfo_var = max(0.0, (sum((c - cfo_mean) ** 2 for c in cfos) / len(cfos)))
        cfo_std = math.sqrt(cfo_var)

        mib_entries = [r["mib"] for _, r in entries if r.get("mib_decoded") and r.get("mib")]
        consensus_mib: dict[str, Any] | None = None
        sfn_values: list[int] = []
        if mib_entries:
            sfn_values = [int(m["sfn"]) for m in mib_entries if "sfn" in m]
            counts: dict[str, tuple[int, dict[str, Any]]] = {}
            for m in mib_entries:
                key_obj = {k: v for k, v in m.items() if k != "sfn"}
                key = json.dumps(key_obj, sort_keys=True)
                prev_cnt, prev_m = counts.get(key, (0, m))
                counts[key] = (prev_cnt + 1, prev_m)
            consensus_mib = max(counts.values(), key=lambda kv: kv[0])[1]

        table.append({
            "pci": pci_val,
            "hit_count": len(entries),
            "burst_count": total,
            "hit_rate": round(len(entries) / max(1, total), 6),
            "burst_indices": [i for i, _ in entries],
            "mib_decoded_count": len(mib_entries),
            "mib_hit_rate": round(len(mib_entries) / max(1, total), 6),
            "consensus_mib": consensus_mib,
            "sfn_values": sfn_values,
            "cfo_hz_median": round(cfo_med, 3),
            "cfo_hz_mean": round(cfo_mean, 3),
            "cfo_hz_min": round(min(cfos), 3),
            "cfo_hz_max": round(max(cfos), 3),
            "cfo_hz_std": round(cfo_std, 3),
            "cfo_ppm_median": round(cfo_med / fc_mhz, 4) if fc_mhz > 0.0 else None,
            "pss_papr_db_median": round(_median(paprs), 4),
            "sss_score_median": round(_median(sss_scores), 6),
        })

    table.sort(
        key=lambda row: (row["hit_count"], row["mib_decoded_count"], row["pss_papr_db_median"]),
        reverse=True,
    )
    return {
        "schema": "fg-sdr-cell-aggregation-v1",
        "rat": rat,
        "bursts_analyzed": total,
        "bursts_detected": bursts_detected,
        "bursts_mib_decoded": bursts_mib_decoded,
        "unique_pcis": len(table),
        "dominant_pci": table[0]["pci"] if table else None,
        "table": table,
    }


def accumulate_cross_burst_statistics(
    bursts: Sequence[BurstRecord],
    sample_rate_hz: float,
    *,
    fft_size: int = 256,
    window: str = "hann",
    center_freq_hz: float = 0.0,
    remove_dc: bool = True,
    per_burst_spectra: Sequence[dict[str, Any]] | None = None,
    per_burst_lte: Sequence[dict[str, Any]] | None = None,
    per_burst_nr: Sequence[dict[str, Any]] | None = None,
    timed_obs: dict[str, Any] | None = None,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Mode 3 (``cross_burst_statistical_accumulation``): non-coherent PSD, waterfall, PCI/MIB/CFO."""
    if not bursts:
        raise ValueError("bursts must be non-empty")

    spectra = (
        list(per_burst_spectra)
        if per_burst_spectra is not None
        else [
            compute_spectrum(
                b.iq,
                sample_rate_hz,
                fft_size=fft_size,
                window=window,
                center_freq_hz=center_freq_hz,
                remove_dc=remove_dc,
                use_numpy=use_numpy,
            )
            for b in bursts
        ]
    )

    n_bursts = len(spectra)
    n_bins = len(spectra[0]["psd_linear"])
    freqs_hz = list(spectra[0]["freqs_hz"])
    total_segments = sum(int(sp["segments"]) for sp in spectra)

    avg_lin = [0.0] * n_bins
    max_db = [-1e9] * n_bins
    min_db = [1e9] * n_bins
    for sp in spectra:
        lin = sp["psd_linear"]
        dbs = sp["psd_db"]
        for k in range(n_bins):
            avg_lin[k] += float(lin[k])
            if dbs[k] > max_db[k]:
                max_db[k] = float(dbs[k])
            if dbs[k] < min_db[k]:
                min_db[k] = float(dbs[k])

    avg_lin = [v / n_bursts for v in avg_lin]
    avg_db = [10.0 * math.log10(v + 1e-18) for v in avg_lin]
    std_db = []
    for k in range(n_bins):
        col = [float(sp["psd_db"][k]) for sp in spectra]
        mean_k = sum(col) / n_bursts
        var_k = max(0.0, sum((v - mean_k) ** 2 for v in col) / n_bursts)
        std_db.append(math.sqrt(var_k))

    peak_bin = max(range(n_bins), key=lambda k: avg_lin[k])
    noise_floor_db = _median(avg_db)

    noncoherent_psd = {
        "schema": "fg-sdr-noncoherent-psd-v1",
        "method": "noncoherent_cross_burst_average",
        "burst_count": n_bursts,
        "segments_total": total_segments,
        "fft_size": int(spectra[0]["fft_size"]),
        "window": str(spectra[0]["window"]),
        "sample_rate_hz": float(sample_rate_hz),
        "center_freq_hz": float(center_freq_hz),
        "freqs_hz": freqs_hz,
        "psd_linear": avg_lin,
        "psd_db": avg_db,
        "psd_max_hold_db": max_db,
        "psd_min_hold_db": min_db,
        "psd_std_db": std_db,
        "peak_bin": peak_bin,
        "peak_freq_hz": freqs_hz[peak_bin],
        "peak_db": avg_db[peak_bin],
        "noise_floor_db": noise_floor_db,
        "snr_db": avg_db[peak_bin] - noise_floor_db,
    }

    waterfall = compute_gap_aware_waterfall(
        bursts,
        sample_rate_hz,
        fft_size=fft_size,
        window=window,
        center_freq_hz=center_freq_hz,
        remove_dc=remove_dc,
        per_burst_spectra=spectra,
        timed_obs=timed_obs,
        use_numpy=use_numpy,
    )
    cfar = detect_signals_cfar(freqs_hz, avg_lin, num_averages=total_segments)

    out: dict[str, Any] = {
        "schema": "fg-sdr-cross-burst-accum-v1",
        "observation_mode": OBS_MODE_CROSS_BURST_ACCUMULATION,
        "burst_count": n_bursts,
        "noncoherent_psd": noncoherent_psd,
        "gap_aware_waterfall": waterfall,
        "cfar_detections": cfar["detections"][:10],
    }
    if per_burst_lte is not None:
        out["lte_aggregation"] = aggregate_cellular_observations(
            per_burst_lte, rat="lte", center_freq_hz=center_freq_hz
        )
    if per_burst_nr is not None:
        out["nr_aggregation"] = aggregate_cellular_observations(
            per_burst_nr, rat="nr", center_freq_hz=center_freq_hz
        )
    return out


def analyze_multiburst_discontinuous(
    bursts: Sequence[BurstRecord],
    sample_rate_hz: float,
    *,
    fft_size: int = 256,
    window: str = "hann",
    center_freq_hz: float = 0.0,
    run_lte: bool = False,
    run_nr: bool = False,
    max_cfo_hz: float = 60_000.0,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Mode 2 (``multi_burst_discontinuous``): strictly per-burst analysis with zero stitching."""
    if not bursts:
        raise ValueError("bursts must be non-empty")

    timed_obs = analyze_timed_observation(bursts, sample_rate_hz)
    per_burst_spectra: list[dict[str, Any]] = []
    per_burst_lte: list[dict[str, Any]] = []
    per_burst_nr: list[dict[str, Any]] = []
    per_burst_entries: list[dict[str, Any]] = []

    for b in bursts:
        sp = compute_spectrum(
            b.iq,
            sample_rate_hz,
            fft_size=fft_size,
            window=window,
            center_freq_hz=center_freq_hz,
            use_numpy=use_numpy,
        )
        iq_stats = analyze_iq_explorer(b.iq, sample_rate_hz)
        health = analyze_noise_spur_clipping(
            b.iq,
            sample_rate_hz,
            fft_size=fft_size,
            center_freq_hz=center_freq_hz,
            use_numpy=use_numpy,
        )
        cfar = detect_signals_cfar(sp["freqs_hz"], sp["psd_linear"], num_averages=sp["segments"])
        per_burst_spectra.append(sp)

        entry: dict[str, Any] = {
            "burst_idx": int(b.burst_idx),
            "seq": int(b.seq),
            "ts_us": int(b.ts_us),
            "capture_us": int(b.capture_us),
            "gap_us": int(b.gap_us),
            "samples": int(b.samples),
            "crc32": b.crc32,
            "pll_in_window": bool(b.pll_in_window),
            "clipped": int(b.clipped),
            "spectrum_summary": {
                "peak_freq_hz": sp["peak_freq_hz"],
                "peak_db": sp["peak_db"],
                "noise_floor_db": sp["noise_floor_db"],
                "snr_db": sp["snr_db"],
                "segments": sp["segments"],
            },
            "iq_explorer": {
                k: iq_stats[k]
                for k in (
                    "dc_offset_mag",
                    "rms_mag",
                    "papr_db",
                    "iq_gain_imbalance_db",
                    "iq_quadrature_error_deg",
                    "image_rejection_est_db",
                )
            },
            "noise_spur_clipping": {
                "clipping_pct": health["clipping_pct"],
                "headroom_db": health["headroom_db"],
                "dc_spur_prominence_db": health["dc_spur_prominence_db"],
                "spectral_flatness": health["spectral_flatness"],
                "spur_count": health["spur_count"],
                "clipped_samples": health["clipped_samples"],
            },
            "cfar_detections": cfar["detections"][:10],
        }
        if run_lte:
            lte_r = detect_lte_wide_cfo(
                b.iq, sample_rate_hz=sample_rate_hz, max_cfo_hz=max_cfo_hz, use_numpy=use_numpy
            )
            per_burst_lte.append(lte_r)
            entry["lte"] = lte_r
        if run_nr:
            nr_r = detect_nr_wide_cfo(
                b.iq, sample_rate_hz=sample_rate_hz, max_cfo_hz=max_cfo_hz, use_numpy=use_numpy
            )
            per_burst_nr.append(nr_r)
            entry["nr"] = nr_r
        per_burst_entries.append(entry)

    accum = accumulate_cross_burst_statistics(
        bursts,
        sample_rate_hz,
        fft_size=fft_size,
        window=window,
        center_freq_hz=center_freq_hz,
        per_burst_spectra=per_burst_spectra,
        per_burst_lte=per_burst_lte if run_lte else None,
        per_burst_nr=per_burst_nr if run_nr else None,
        timed_obs=timed_obs,
        use_numpy=use_numpy,
    )
    return {
        "schema": "fg-sdr-multiburst-discontinuous-v1",
        "observation_mode": OBS_MODE_MULTI_BURST_DISCONTINUOUS,
        "burst_count": len(bursts),
        "sample_rate_hz": float(sample_rate_hz),
        "center_freq_hz": float(center_freq_hz),
        "per_burst": per_burst_entries,
        "cross_burst_accumulation": accum,
        "timed_observation": timed_obs,
    }


def save_iq8_capture(
    base_path: str | Path,
    samples_or_bytes: Sequence[complex] | bytes,
    metadata: dict[str, Any] | None = None,
    *,
    negate_q: bool = True,
    scale: float = 1.0,
    bursts: Sequence[dict[str, Any]] | None = None,
) -> tuple[Path, Path]:
    """Write a verified ``.iq8`` capture file and matching ``.json`` metadata sidecar."""
    base = Path(base_path)
    if base.suffix in (".iq8", ".json"):
        iq_path = base.with_suffix(".iq8")
        meta_path = base.with_suffix(".json")
    else:
        iq_path = Path(str(base) + ".iq8")
        meta_path = Path(str(base) + ".json")

    if isinstance(samples_or_bytes, (bytes, bytearray)):
        payload = bytes(samples_or_bytes)
        if len(payload) % 2 != 0:
            raise ValueError("IQ8 payload must have even byte length")
    else:
        payload = iq8_pack(samples_or_bytes, negate_q=negate_q, scale=scale)

    crc = iq8_crc32_hex(payload)
    n_samples = len(payload) // 2
    meta = dict(metadata or {})
    meta.setdefault("schema", "fg-usdr-cap-v1")
    meta.setdefault("iq_fmt", "iq8_qneg" if negate_q else "iq8")
    meta["samples"] = n_samples
    meta["payload_bytes"] = len(payload)
    meta["crc32"] = crc
    meta["iq_file"] = iq_path.name
    if bursts is not None:
        meta["bursts"] = list(bursts)
        meta["bursts_captured"] = len(meta["bursts"])
        meta["total_samples"] = n_samples
        meta["total_bytes"] = len(payload)
        meta["overall_crc32"] = crc
        discont = len(meta["bursts"]) > 1 or any(int(b.get("gap_us", 0)) > 0 for b in meta["bursts"])
        meta.setdefault(
            "capture_mode",
            "multi_burst_discontinuous" if discont else "single_contiguous",
        )
        meta.setdefault(
            "observation_mode",
            OBS_MODE_MULTI_BURST_DISCONTINUOUS if discont else OBS_MODE_SINGLE_CONTIGUOUS,
        )

    iq_path.parent.mkdir(parents=True, exist_ok=True)
    iq_path.write_bytes(payload)
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return iq_path, meta_path


def load_iq8_capture(path: str | Path, *, verify_crc: bool = True) -> dict[str, Any]:
    """Load, CRC-verify, and per-burst slice a FlipperGotchi ``.iq8`` + ``.json`` capture pair."""
    p = Path(path)
    if p.suffix == ".json":
        meta_path = p
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        iq_path = meta_path.parent / meta.get("iq_file", meta_path.with_suffix(".iq8").name)
    elif p.suffix == ".iq8":
        iq_path = p
        meta_path = p.with_suffix(".json")
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    else:
        iq_path = Path(str(p) + ".iq8")
        meta_path = Path(str(p) + ".json")
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}

    payload = iq_path.read_bytes()
    actual_crc = iq8_crc32_hex(payload)
    raw_crc = meta.get("crc32")
    if raw_crc in (None, ""):
        raw_crc = meta.get("overall_crc32", "")
    expected_crc = str(raw_crc).lower()
    crc_ok = (not expected_crc) or (actual_crc == expected_crc)
    if verify_crc and expected_crc and not crc_ok:
        raise ValueError(f"IQ8 CRC32 mismatch: expected {expected_crc}, got {actual_crc}")

    iq_fmt = str(meta.get("iq_fmt", "iq8_qneg")).lower()
    negate_q = iq_fmt in ("iq8_qneg", "cap16", "iq8_mirrored")
    samples = iq8_unpack(payload, negate_q=negate_q)
    expected_samples = meta.get("samples")
    if expected_samples is None:
        expected_samples = meta.get("total_samples")
    if expected_samples is not None and int(expected_samples) != len(samples):
        raise ValueError(f"IQ8 sample count mismatch: expected {expected_samples}, got {len(samples)}")

    rate_hz = float(
        meta.get("sample_rate_hz")
        or (float(meta["rate_msps"]) * 1e6 if "rate_msps" in meta else DEFAULT_S3_RATE_HZ)
    )
    center_hz = float(
        meta.get("center_freq_hz")
        or (float(meta["freq_mhz"]) * 1e6 if "freq_mhz" in meta else 0.0)
    )

    bursts: list[BurstRecord] = []
    meta_bursts = meta.get("bursts")
    if isinstance(meta_bursts, list) and len(meta_bursts) > 0:
        cursor_bytes = 0
        for idx, b in enumerate(meta_bursts):
            b_samples = int(b.get("samples", 0))
            b_bytes = int(b.get("bytes", b_samples * 2))
            if b_samples <= 0 or b_bytes != b_samples * 2:
                raise ValueError(
                    f"burst {idx} invalid samples/bytes ({b_samples}/{b_bytes})"
                )
            off = int(b["byte_offset"]) if "byte_offset" in b else cursor_bytes
            end = off + b_bytes
            if off < 0 or end > len(payload):
                raise ValueError(
                    f"burst {idx} byte range [{off}:{end}] exceeds payload size {len(payload)}"
                )
            chunk = payload[off:end]
            chunk_crc = iq8_crc32_hex(chunk)
            exp_b_crc = str(b.get("crc32", "")).lower()
            b_crc_ok = (not exp_b_crc) or (chunk_crc == exp_b_crc)
            if verify_crc and exp_b_crc and not b_crc_ok:
                raise ValueError(
                    f"burst {idx} (seq={b.get('seq', idx)}) CRC32 mismatch: "
                    f"expected {exp_b_crc}, got {chunk_crc}"
                )
            s_off = off // 2
            b_iq = samples[s_off : s_off + b_samples]
            cap_us = int(
                b.get("capture_us", max(1, int(round((b_samples * 1_000_000.0) / rate_hz))))
            )
            bursts.append(
                BurstRecord(
                    burst_idx=int(b.get("burst_idx", idx)),
                    seq=int(b.get("seq", idx)),
                    ts_us=int(b.get("ts_us", 0)),
                    capture_us=cap_us,
                    gap_us=int(b.get("gap_us", 0)),
                    samples=b_samples,
                    crc32=chunk_crc,
                    iq=b_iq,
                    pll_in_window=bool(b.get("pll_in_window", True)),
                    clipped=int(b.get("clipped", 0)),
                    byte_offset=off,
                    bytes_len=b_bytes,
                    freq_mhz=float(b["freq_mhz"]) if "freq_mhz" in b else (center_hz / 1e6 if center_hz else None),
                    rate_msps=float(b["rate_msps"]) if "rate_msps" in b else (rate_hz / 1e6),
                    gain_mode=str(b.get("gain_mode", meta.get("gain_mode", "auto"))),
                    gain_code=int(b.get("gain_code", meta.get("gain_code", -1))),
                    heap_int_min=int(b["heap_int_min"]) if b.get("heap_int_min") is not None else None,
                    crc32_ok=b_crc_ok,
                )
            )
            cursor_bytes = end
        if sum(b.samples for b in bursts) != len(samples):
            raise ValueError(
                f"sum of burst samples ({sum(b.samples for b in bursts)}) != total samples ({len(samples)})"
            )
    else:
        default_cap_us = max(1, int(round((len(samples) * 1_000_000.0) / rate_hz))) if samples else 0
        bursts.append(
            BurstRecord(
                burst_idx=0,
                seq=int(meta.get("seq", 0)),
                ts_us=int(meta.get("ts_us", 0)),
                capture_us=int(meta.get("capture_us", default_cap_us)),
                gap_us=int(meta.get("gap_us", 0)),
                samples=len(samples),
                crc32=actual_crc,
                iq=list(samples),
                pll_in_window=bool(meta.get("pll_in_window", True)),
                clipped=int(meta.get("clipped", 0)),
                byte_offset=0,
                bytes_len=len(payload),
                freq_mhz=(center_hz / 1e6) if center_hz else None,
                rate_msps=rate_hz / 1e6,
                gain_mode=str(meta.get("gain_mode", "auto")),
                gain_code=int(meta.get("gain_code", -1)),
                heap_int_min=int(meta["heap_int_min"]) if meta.get("heap_int_min") is not None else None,
                crc32_ok=crc_ok,
            )
        )

    discontinuous = is_discontinuous_observation(bursts, metadata=meta)
    obs_mode = OBS_MODE_MULTI_BURST_DISCONTINUOUS if discontinuous else OBS_MODE_SINGLE_CONTIGUOUS
    return {
        "iq_path": str(iq_path),
        "meta_path": str(meta_path) if meta_path.is_file() else None,
        "metadata": meta,
        "samples": samples,
        "bursts": bursts,
        "burst_count": len(bursts),
        "is_discontinuous": discontinuous,
        "observation_mode": obs_mode,
        "sample_rate_hz": rate_hz,
        "center_freq_hz": center_hz,
        "crc32": actual_crc,
        "crc32_ok": crc_ok,
        "iq_fmt": iq_fmt,
    }


def _aggregate_cellular_replay_summary(
    agg: dict[str, Any],
    per_burst_cell: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Build backwards-compatible top-level ``lte``/``nr`` summary from per-burst decodes."""
    table = agg["table"]
    if not table:
        first = per_burst_cell[0] if per_burst_cell else {}
        return {
            "detected": False,
            "pss_detected": any(bool(r.get("pss_detected")) for r in per_burst_cell),
            "sss_detected": any(bool(r.get("sss_detected")) for r in per_burst_cell),
            "mib_decoded": False,
            "pci": None,
            "cfo_hz": float(first.get("cfo_hz", 0.0)),
            "mib": None,
            "bursts_analyzed": agg["bursts_analyzed"],
            "bursts_detected": 0,
            "bursts_mib_decoded": 0,
            "aggregation": agg,
            "per_burst": list(per_burst_cell),
        }
    top = table[0]
    return {
        "detected": True,
        "pss_detected": True,
        "sss_detected": True,
        "mib_decoded": top["mib_decoded_count"] > 0,
        "pci": top["pci"],
        "cfo_hz": top["cfo_hz_median"],
        "cfo_ppm": top["cfo_ppm_median"],
        "mib": top["consensus_mib"],
        "bursts_analyzed": agg["bursts_analyzed"],
        "bursts_detected": agg["bursts_detected"],
        "bursts_mib_decoded": agg["bursts_mib_decoded"],
        "aggregation": agg,
        "per_burst": list(per_burst_cell),
    }


def replay_iq8_capture(
    path: str | Path,
    *,
    fft_size: int = 256,
    run_lte: bool = False,
    run_nr: bool = False,
    max_cfo_hz: float = 60_000.0,
    observation_mode: str | None = None,
    require_contiguous: bool = False,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Replay a saved ``.iq8`` capture with strict per-burst discontinuity enforcement.

    Single-burst contiguous captures (``len(bursts) == 1`` and ``gap_us == 0``)
    run exact single-window Stage 3/4 analysis. Multi-burst or gapped captures
    (``len(bursts) > 1`` or ``gap_us > 0``) NEVER concatenate bursts into a
    single continuous FFT, time-domain waveform, or PSS/SSS search; instead each
    burst is analyzed independently and combined via non-coherent cross-burst
    statistical accumulation. Requesting ``require_contiguous=True`` or
    ``observation_mode="single_contiguous_window"`` on discontinuous data raises
    ``DiscontinuousBurstError``.
    """
    if observation_mode is not None and observation_mode not in OBSERVATION_MODES:
        raise ValueError(
            f"unsupported observation_mode {observation_mode!r}; expected one of {OBSERVATION_MODES}"
        )

    cap = load_iq8_capture(path, verify_crc=True)
    bursts: list[BurstRecord] = cap["bursts"]
    fs = cap["sample_rate_hz"]
    fc = cap["center_freq_hz"]
    discontinuous = bool(cap["is_discontinuous"])

    if require_contiguous or observation_mode == OBS_MODE_SINGLE_CONTIGUOUS:
        assert_contiguous_observation(bursts, metadata=cap["metadata"])

    if discontinuous:
        mb = analyze_multiburst_discontinuous(
            bursts,
            fs,
            fft_size=fft_size,
            center_freq_hz=fc,
            run_lte=run_lte,
            run_nr=run_nr,
            max_cfo_hz=max_cfo_hz,
            use_numpy=use_numpy,
        )
        accum = mb["cross_burst_accumulation"]
        nc_psd = accum["noncoherent_psd"]
        per_burst = mb["per_burst"]

        # Aggregate per-burst IQ & health summaries without crossing burst boundaries.
        n_b = len(per_burst)
        total_samples = sum(int(b.samples) for b in bursts)
        total_clipped = sum(int(p["noise_spur_clipping"]["clipped_samples"]) for p in per_burst)
        iq_agg = {
            k: sum(float(p["iq_explorer"][k]) for p in per_burst) / n_b
            for k in (
                "dc_offset_mag",
                "rms_mag",
                "papr_db",
                "iq_gain_imbalance_db",
                "iq_quadrature_error_deg",
                "image_rejection_est_db",
            )
        }
        health_agg = {
            "clipping_pct": (100.0 * total_clipped) / max(1, total_samples),
            "headroom_db": min(float(p["noise_spur_clipping"]["headroom_db"]) for p in per_burst),
            "dc_spur_prominence_db": _median(
                [float(p["noise_spur_clipping"]["dc_spur_prominence_db"]) for p in per_burst]
            ),
            "spectral_flatness": _median(
                [float(p["noise_spur_clipping"]["spectral_flatness"]) for p in per_burst]
            ),
            "spur_count": max(int(p["noise_spur_clipping"]["spur_count"]) for p in per_burst),
        }

        eff_mode = observation_mode or OBS_MODE_MULTI_BURST_DISCONTINUOUS
        out: dict[str, Any] = {
            "schema": "fg-sdr-replay-v1",
            "observation_mode": eff_mode,
            "is_discontinuous": True,
            "contiguous_analysis_allowed": False,
            "discontinuity_warning": (
                f"Discontinuous observation ({len(bursts)} burst(s), "
                f"max_gap_us={max((b.gap_us for b in bursts), default=0)}): "
                "bursts analyzed strictly per-burst and combined via non-coherent accumulation; "
                "contiguous cross-burst stitching disabled."
            ),
            "burst_count": len(bursts),
            "crc32": cap["crc32"],
            "crc32_ok": cap["crc32_ok"],
            "samples": total_samples,
            "sample_rate_hz": fs,
            "center_freq_hz": fc,
            "metadata": cap["metadata"],
            "spectrum_summary": {
                "method": "noncoherent_cross_burst_average",
                "peak_freq_hz": nc_psd["peak_freq_hz"],
                "peak_db": nc_psd["peak_db"],
                "noise_floor_db": nc_psd["noise_floor_db"],
                "snr_db": nc_psd["snr_db"],
                "segments": nc_psd["segments_total"],
            },
            "iq_explorer": iq_agg,
            "noise_spur_clipping": health_agg,
            "cfar_detections": accum["cfar_detections"],
            "per_burst": per_burst,
            "cross_burst_accumulation": accum,
            "timed_observation": mb["timed_observation"],
        }
        if run_lte:
            out["lte"] = _aggregate_cellular_replay_summary(
                accum["lte_aggregation"], [p["lte"] for p in per_burst]
            )
        if run_nr:
            out["nr"] = _aggregate_cellular_replay_summary(
                accum["nr_aggregation"], [p["nr"] for p in per_burst]
            )
        return out

    # Single contiguous burst path (100% backwards-compatible).
    b0 = bursts[0]
    samples = b0.iq
    timed_obs = analyze_timed_observation(bursts, fs)
    spec = compute_spectrum(samples, fs, fft_size=fft_size, center_freq_hz=fc, use_numpy=use_numpy)
    iq_stats = analyze_iq_explorer(samples, fs)
    health = analyze_noise_spur_clipping(samples, fs, fft_size=fft_size, center_freq_hz=fc, use_numpy=use_numpy)
    cfar = detect_signals_cfar(spec["freqs_hz"], spec["psd_linear"], num_averages=spec["segments"])

    spec_summary = {
        "peak_freq_hz": spec["peak_freq_hz"],
        "peak_db": spec["peak_db"],
        "noise_floor_db": spec["noise_floor_db"],
        "snr_db": spec["snr_db"],
        "segments": spec["segments"],
    }
    iq_summary = {
        k: iq_stats[k]
        for k in (
            "dc_offset_mag",
            "rms_mag",
            "papr_db",
            "iq_gain_imbalance_db",
            "iq_quadrature_error_deg",
            "image_rejection_est_db",
        )
    }
    health_summary = {
        "clipping_pct": health["clipping_pct"],
        "headroom_db": health["headroom_db"],
        "dc_spur_prominence_db": health["dc_spur_prominence_db"],
        "spectral_flatness": health["spectral_flatness"],
        "spur_count": health["spur_count"],
    }
    per_burst_entry: dict[str, Any] = {
        "burst_idx": int(b0.burst_idx),
        "seq": int(b0.seq),
        "ts_us": int(b0.ts_us),
        "capture_us": int(b0.capture_us),
        "gap_us": int(b0.gap_us),
        "samples": int(b0.samples),
        "crc32": b0.crc32,
        "pll_in_window": bool(b0.pll_in_window),
        "clipped": int(b0.clipped),
        "spectrum_summary": spec_summary,
        "iq_explorer": iq_summary,
        "noise_spur_clipping": health_summary,
        "cfar_detections": cfar["detections"][:10],
    }

    out = {
        "schema": "fg-sdr-replay-v1",
        "observation_mode": observation_mode or OBS_MODE_SINGLE_CONTIGUOUS,
        "is_discontinuous": False,
        "contiguous_analysis_allowed": True,
        "burst_count": 1,
        "crc32": cap["crc32"],
        "crc32_ok": cap["crc32_ok"],
        "samples": len(samples),
        "sample_rate_hz": fs,
        "center_freq_hz": fc,
        "metadata": cap["metadata"],
        "spectrum_summary": spec_summary,
        "iq_explorer": iq_summary,
        "noise_spur_clipping": health_summary,
        "cfar_detections": cfar["detections"][:10],
        "per_burst": [per_burst_entry],
        "timed_observation": timed_obs,
    }
    if run_lte:
        lte_res = detect_lte_wide_cfo(
            samples, sample_rate_hz=fs, max_cfo_hz=max_cfo_hz, use_numpy=use_numpy
        )
        out["lte"] = lte_res
        per_burst_entry["lte"] = lte_res
    if run_nr:
        nr_res = detect_nr_wide_cfo(
            samples, sample_rate_hz=fs, max_cfo_hz=max_cfo_hz, use_numpy=use_numpy
        )
        out["nr"] = nr_res
        per_burst_entry["nr"] = nr_res
    if observation_mode == OBS_MODE_CROSS_BURST_ACCUMULATION:
        out["cross_burst_accumulation"] = accumulate_cross_burst_statistics(
            bursts,
            fs,
            fft_size=fft_size,
            center_freq_hz=fc,
            per_burst_spectra=[spec],
            per_burst_lte=[out["lte"]] if run_lte else None,
            per_burst_nr=[out["nr"]] if run_nr else None,
            timed_obs=timed_obs,
            use_numpy=use_numpy,
        )
    return out


# =====================================================================
# Stage 4 Upgrade 1: Legacy Boxcar & Windowed-Sinc Polyphase FIR Decimators
# =====================================================================


def boxcar_decimate(
    samples: Sequence[complex],
    ratio_num: int,
    ratio_den: int,
    *,
    max_out: int | None = None,
) -> list[complex]:
    """Legacy rational boxcar decimator matching ``app_main.c:681-695``.

    ``25/3`` decimates ``16.0 -> 1.92 MS/s``; ``25/6`` decimates ``16.0 -> 3.84 MS/s``.
    """
    n_in = len(samples)
    if ratio_num <= 0 or ratio_den <= 0:
        raise ValueError("ratio_num and ratio_den must be positive")
    n_out = (n_in * ratio_den) // ratio_num
    if max_out is not None:
        n_out = min(n_out, max_out)
    out: list[complex] = []
    for j in range(n_out):
        i0 = (j * ratio_num) // ratio_den
        i1 = min(n_in, ((j + 1) * ratio_num) // ratio_den)
        if i0 >= i1:
            break
        sr = 0.0
        si = 0.0
        cnt = i1 - i0
        for k in range(i0, i1):
            z = samples[k]
            sr += z.real
            si += z.imag
        out.append(complex(sr / cnt, si / cnt))
    return out


def _bessel_i0(x: float) -> float:
    """Modified Bessel function of the first kind I_0(x) via power series."""
    ax = abs(x)
    half_x_sq = 0.25 * ax * ax
    term = 1.0
    total = 1.0
    for k in range(1, 32):
        term *= half_x_sq / (k * k)
        total += term
        if term < 1e-16 * total:
            break
    return total


def design_lowpass_fir(
    num_taps: int,
    cutoff_norm: float,
    *,
    kaiser_beta: float = 6.5,
) -> list[float]:
    """Design a symmetric linear-phase Kaiser-windowed-sinc lowpass FIR filter.

    ``cutoff_norm`` is the -6 dB cutoff frequency in cycles/sample (``0 < fc < 0.5``).
    Returns unity-DC-gain taps.
    """
    if num_taps < 3 or num_taps % 2 == 0:
        raise ValueError("num_taps must be an odd integer >= 3")
    if not (0.0 < cutoff_norm < 0.5):
        raise ValueError("cutoff_norm must lie in (0, 0.5)")
    mid = (num_taps - 1) / 2.0
    inv_i0 = 1.0 / _bessel_i0(kaiser_beta)
    taps: list[float] = []
    for i in range(num_taps):
        m = i - mid
        if m == 0.0:
            h = 2.0 * cutoff_norm
        else:
            h = math.sin(2.0 * math.pi * cutoff_norm * m) / (math.pi * m)
        r = m / mid if mid > 0.0 else 0.0
        arg = max(0.0, 1.0 - r * r)
        w = _bessel_i0(kaiser_beta * math.sqrt(arg)) * inv_i0
        taps.append(h * w)
    dc = sum(taps)
    return [t / dc for t in taps]


def _get_polyphase_bank(
    up: int,
    down: int,
    half_lobes: int,
    cutoff_ratio: float,
    kaiser_beta: float,
) -> tuple[list[list[float]], int]:
    key = (up, down, half_lobes, round(cutoff_ratio, 6), round(kaiser_beta, 4))
    cached = _FIR_CACHE.get(key)
    if cached is not None:
        return cached
    max_rate = max(up, down)
    half_len_up = half_lobes * max_rate
    num_taps = 2 * half_len_up + 1
    cutoff_norm = 0.5 * cutoff_ratio / max_rate
    proto = design_lowpass_fir(num_taps, cutoff_norm, kaiser_beta=kaiser_beta)
    # Scale by `up` so rational resampling preserves passband signal amplitude 1:1.
    scaled = [t * up for t in proto]
    # Center tap is at upsampled index half_len_up.
    # For output sample m at exact input time t = m * down / up:
    # Let n0 = floor(m * down / up), phase p = (m * down) % up.
    # Input sample x[k] maps to upsampled index k * up; output wants upsampled index m * down = n0*up + p.
    # Contribution of x[n0 + d] uses prototype tap at index: half_len_up + (p - d * up).
    # Choose d range so 0 <= half_len_up + p - d*up < num_taps.
    d_min = -(half_len_up // up)
    d_max = (half_len_up + up - 1) // up
    taps_per_phase = d_max - d_min + 1
    bank: list[list[float]] = []
    for p in range(up):
        row = [0.0] * taps_per_phase
        for idx, d in enumerate(range(d_min, d_max + 1)):
            tap_i = half_len_up + p - d * up
            if 0 <= tap_i < num_taps:
                row[idx] = scaled[tap_i]
        # Normalize each polyphase branch to exact unity DC gain to suppress ripple.
        s = sum(row)
        if abs(s) > 1e-12:
            row = [v / s for v in row]
        bank.append(row)
    result = (bank, d_min)
    _FIR_CACHE[key] = result
    return result


def fir_resample_rational(
    samples: Sequence[complex],
    up: int,
    down: int,
    *,
    half_lobes: int = 10,
    cutoff_ratio: float = 0.88,
    kaiser_beta: float = 6.5,
    use_numpy: bool | None = None,
) -> list[complex]:
    """Zero-phase-centered Kaiser polyphase FIR rational resampler (rate ``* up / down``)."""
    n_in = len(samples)
    if n_in == 0:
        return []
    if up <= 0 or down <= 0:
        raise ValueError("up and down must be positive")
    g = math.gcd(up, down)
    up //= g
    down //= g
    if up == 1 and down == 1:
        return list(samples)

    bank, d_min = _get_polyphase_bank(up, down, half_lobes, cutoff_ratio, kaiser_beta)
    k_len = len(bank[0])
    n_out = (n_in * up) // down
    if n_out == 0:
        return []

    if _want_numpy(use_numpy):
        x = _np.asarray(samples, dtype=_np.complex128)
        pad_left = max(0, -d_min)
        pad_right = max(0, (n_out * down) // up + d_min + k_len - n_in + 2)
        xp = _np.pad(x, (pad_left, pad_right), mode="constant")
        bank_arr = _np.asarray(bank, dtype=_np.float64)
        m_idx = _np.arange(n_out, dtype=_np.int64)
        num_idx = m_idx * down
        n0 = num_idx // up
        phases = num_idx % up
        # Vectorized gather of shape (n_out, k_len).
        offsets = _np.arange(k_len, dtype=_np.int64) + (d_min + pad_left)
        idx_mat = n0[:, None] + offsets[None, :]
        win_x = xp[idx_mat]
        weights = bank_arr[phases]
        y = _np.sum(win_x * weights, axis=1)
        return y.tolist()

    out: list[complex] = [0j] * n_out
    for m in range(n_out):
        num_idx = m * down
        n0 = num_idx // up
        row = bank[num_idx % up]
        sr = 0.0
        si = 0.0
        base = n0 + d_min
        k_start = 0 if base >= 0 else -base
        k_end = k_len if base + k_len <= n_in else (n_in - base)
        for k in range(k_start, k_end):
            w = row[k]
            z = samples[base + k]
            sr += z.real * w
            si += z.imag * w
        out[m] = complex(sr, si)
    return out


def fir_decimate_16_to_192(
    samples: Sequence[complex],
    *,
    half_lobes: int = 10,
    cutoff_ratio: float = 0.88,
    kaiser_beta: float = 6.5,
    use_numpy: bool | None = None,
) -> list[complex]:
    """Anti-aliased Kaiser polyphase FIR decimation from ``16.0 MS/s`` to ``1.92 MS/s`` (``3/25``)."""
    return fir_resample_rational(
        samples,
        3,
        25,
        half_lobes=half_lobes,
        cutoff_ratio=cutoff_ratio,
        kaiser_beta=kaiser_beta,
        use_numpy=use_numpy,
    )


def fir_decimate_16_to_384(
    samples: Sequence[complex],
    *,
    half_lobes: int = 14,
    cutoff_ratio: float = 0.94,
    kaiser_beta: float = 5.5,
    use_numpy: bool | None = None,
) -> list[complex]:
    """Anti-aliased Kaiser polyphase FIR decimation from ``16.0 MS/s`` to ``3.84 MS/s`` (``6/25``)."""
    return fir_resample_rational(
        samples,
        6,
        25,
        half_lobes=half_lobes,
        cutoff_ratio=cutoff_ratio,
        kaiser_beta=kaiser_beta,
        use_numpy=use_numpy,
    )


# =====================================================================
# Clean-room LTE & NR OFDM PBCH mapping + 16 MS/s burst synthesizers
# =====================================================================


def _lte_pbch_bin(k_idx: int) -> int:
    k = (k_idx - 36) if k_idx < 36 else (k_idx - 35)
    return (lte_pss.FFT_LEN + k) if k < 0 else k


def _lte_crs_seq(slot: int, sym_in_slot: int, pci: int, n_rb: int = 6) -> list[complex]:
    """3GPP TS 36.211 §6.10.1.1 Port-0 CRS sequence for central ``n_rb`` RBs (normal CP)."""
    c_init = (1 << 10) * (7 * (slot + 1) + sym_in_slot + 1) * (2 * pci + 1) + 2 * pci + 1
    # Standard max-RB offset: 110 RBs -> central n_rb starts at m_prime = 110 - n_rb.
    m_start = 110 - n_rb
    m_count = 2 * n_rb
    c = lte_mib.gold_sequence(c_init, 2 * (m_start + m_count))
    inv_s2 = 1.0 / math.sqrt(2.0)
    return [
        complex(
            (1 - 2 * c[2 * (m_start + m)]) * inv_s2,
            (1 - 2 * c[2 * (m_start + m) + 1]) * inv_s2,
        )
        for m in range(m_count)
    ]


def synthesize_lte_ofdm_192(
    pci: int,
    *,
    subframe: int = 0,
    include_pbch: bool = True,
    include_crs: bool = False,
    dl_bw_mhz: float = 10.0,
    phich_duration: int = 0,
    phich_resource: int = 0,
    sfn: int = 348,
    num_tx_ports: int = 1,
    total_len: int = 1965,
    sss_offset: int = 240,
    phase_rad: float = 0.0,
) -> dict[str, Any]:
    """Synthesize a clean 1.92 MS/s LTE OFDM segment with SSS, PSS, optional PBCH and Port-0 CRS."""
    if not (0 <= pci <= 503):
        raise ValueError(f"pci must be in 0..503, got {pci!r}")
    nid1 = pci // 3
    nid2 = pci % 3
    buf = [0j] * total_len

    sss_sym = cell_nr.lte_sss_time_symbol(nid1, nid2, subframe, cp_len=lte_pss.NORMAL_CP_LEN)
    pss_sym = lte_pss.pss_time_symbol(nid2, fft_len=lte_pss.FFT_LEN, cp_len=lte_pss.NORMAL_CP_LEN)
    pss_cp_off = sss_offset + cell_nr.LTE_SYM_LEN
    pss_useful_idx = pss_cp_off + lte_pss.NORMAL_CP_LEN

    need_end = pss_useful_idx + lte_pss.FFT_LEN
    if include_pbch and subframe == 0:
        need_end = pss_useful_idx + lte_pss.FFT_LEN + 10 + 3 * cell_nr.LTE_SYM_LEN + lte_pss.FFT_LEN
    if sss_offset < 0 or need_end > total_len:
        raise ValueError(f"LTE symbols (need end {need_end}) do not fit in total_len={total_len}")

    for i, v in enumerate(sss_sym):
        buf[sss_offset + i] = v
    for i, v in enumerate(pss_sym):
        buf[pss_cp_off + i] = v

    # Optional slot 0 symbol 4 Port-0 CRS immediately preceding SSS (sym 5).
    slot0 = 2 * subframe
    if include_crs and sss_offset >= cell_nr.LTE_SYM_LEN:
        bins = [0j] * lte_pss.FFT_LEN
        crs = _lte_crs_seq(slot0, 4, pci, n_rb=6)
        v_shift = (pci + 3) % 6
        for m, val in enumerate(crs):
            k_idx = 6 * m + v_shift
            if k_idx < 72:
                bins[_lte_pbch_bin(k_idx)] = val
        useful = lte_pss.ifft_radix2(bins)
        sym4 = useful[-9:] + useful
        off4 = sss_offset - cell_nr.LTE_SYM_LEN
        for i, v in enumerate(sym4):
            buf[off4 + i] = v

    tti_phase = sfn & 0x3
    sfn_msb8 = (sfn >> 2) & 0xFF
    if include_pbch and subframe == 0:
        enc = lte_mib.encode_pbch(
            dl_bw_mhz, phich_duration, phich_resource, sfn_msb8, num_tx_ports, pci
        )
        frame_syms = enc["symbols"][tti_phase * 240 : (tti_phase + 1) * 240]
        in_pos = 0
        cur_off = pss_useful_idx + lte_pss.FFT_LEN
        slot1 = slot0 + 1
        for s in range(4):
            cp = 10 if s == 0 else 9
            bins = [0j] * lte_pss.FFT_LEN
            if include_crs and s == 0:
                crs0 = _lte_crs_seq(slot1, 0, pci, n_rb=6)
                v0 = pci % 6
                for m, val in enumerate(crs0):
                    k_idx = 6 * m + v0
                    if k_idx < 72:
                        bins[_lte_pbch_bin(k_idx)] = val
            for k_idx in range(72):
                if s < 2 and (k_idx % 3) == (pci % 3):
                    continue
                bins[_lte_pbch_bin(k_idx)] = frame_syms[in_pos]
                in_pos += 1
            useful = lte_pss.ifft_radix2(bins)
            sym = useful[-cp:] + useful
            for i, v in enumerate(sym):
                buf[cur_off + i] = v
            cur_off += len(sym)
        if include_crs and cur_off + cell_nr.LTE_SYM_LEN <= total_len:
            bins = [0j] * lte_pss.FFT_LEN
            crs4 = _lte_crs_seq(slot1, 4, pci, n_rb=6)
            v4 = (pci + 3) % 6
            for m, val in enumerate(crs4):
                k_idx = 6 * m + v4
                if k_idx < 72:
                    bins[_lte_pbch_bin(k_idx)] = val
            useful = lte_pss.ifft_radix2(bins)
            sym14 = useful[-9:] + useful
            for i, v in enumerate(sym14):
                buf[cur_off + i] = v

    if phase_rad != 0.0:
        rot = cmath.exp(1j * phase_rad)
        buf = [x * rot for x in buf]

    sig_power = sum(abs(v) ** 2 for v in pss_sym) / len(pss_sym)
    return {
        "samples": buf,
        "pci": pci,
        "nid1": nid1,
        "nid2": nid2,
        "subframe": subframe,
        "sfn": sfn,
        "dl_bw_mhz": dl_bw_mhz,
        "num_tx_ports": num_tx_ports,
        "sss_offset": sss_offset,
        "pss_useful_index": pss_useful_idx,
        "sig_power": sig_power,
    }


def synthesize_lte_burst_16msps(
    pci: int | None,
    *,
    total_samples: int = DEFAULT_S3_BURST_SAMPLES,
    sss_offset_192: int | None = None,
    snr_db: float | None = 10.0,
    cfo_hz: float = 0.0,
    subframe: int = 0,
    include_pbch: bool = True,
    include_crs: bool = False,
    dl_bw_mhz: float = 10.0,
    sfn: int = 348,
    num_tx_ports: int = 1,
    seed: int = 0,
    quantize_iq8: bool = True,
    spur_hz: float | None = None,
    spur_snr_db: float | None = None,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Synthesize a ``16,380``-sample ``16 MS/s`` LTE burst (or negative-control burst).

    ``snr_db`` is defined as the in-band SNR inside the ``1.92 MHz`` LTE
    channel bandwidth while AWGN spans the full ``16 MHz`` Nyquist bandwidth
    (so full-band noise power is ``16 / 1.92 = 8.333x`` larger than in-band
    noise power). This faithfully tests anti-aliasing rejection of boxcar vs FIR.
    """
    rng = random.Random(seed)
    n_192 = (total_samples * 3) // 25 + 8

    if pci is not None:
        if sss_offset_192 is None:
            min_off = cell_nr.LTE_SYM_LEN + 16 if include_crs else 40
            max_off = max(min_off, n_192 - 960)
            sss_offset_192 = rng.randint(min_off, max_off)
        phase_rad = rng.uniform(-math.pi, math.pi)
        base = synthesize_lte_ofdm_192(
            pci,
            subframe=subframe,
            include_pbch=include_pbch,
            include_crs=include_crs,
            dl_bw_mhz=dl_bw_mhz,
            sfn=sfn,
            num_tx_ports=num_tx_ports,
            total_len=n_192,
            sss_offset=sss_offset_192,
            phase_rad=phase_rad,
        )
        up_sig = fir_resample_rational(
            base["samples"],
            25,
            3,
            half_lobes=10,
            cutoff_ratio=0.90,
            kaiser_beta=6.5,
            use_numpy=use_numpy,
        )[:total_samples]
        if len(up_sig) < total_samples:
            up_sig.extend([0j] * (total_samples - len(up_sig)))
        sig_power = base["sig_power"]
        expected_pss_192 = base["pss_useful_index"]
    else:
        up_sig = [0j] * total_samples
        sig_power = 1.0
        expected_pss_192 = None

    if cfo_hz != 0.0 and pci is not None:
        up_sig = apply_cfo_correction(up_sig, -cfo_hz, DEFAULT_S3_RATE_HZ, use_numpy=use_numpy)

    # Wideband AWGN calibrated to in-band (1.92 MHz) SNR.
    noise_power_inband = sig_power if pci is None else (
        0.0 if snr_db is None else sig_power / (10.0 ** (snr_db / 10.0))
    )
    noise_power_full = noise_power_inband * (DEFAULT_S3_RATE_HZ / LTE_RATE_HZ)

    if _want_numpy(use_numpy):
        np_rng = _np.random.default_rng(seed + 100_003)
        arr = _np.asarray(up_sig, dtype=_np.complex128)
        if noise_power_full > 0.0:
            sigma = math.sqrt(noise_power_full / 2.0)
            arr = arr + (np_rng.normal(0.0, sigma, total_samples) + 1j * np_rng.normal(0.0, sigma, total_samples))
        if spur_hz is not None and spur_snr_db is not None:
            spur_pwr = max(noise_power_inband, 1e-12) * (10.0 ** (spur_snr_db / 10.0))
            amp = math.sqrt(spur_pwr)
            n_idx = _np.arange(total_samples, dtype=_np.float64)
            arr = arr + amp * _np.exp(2j * math.pi * (spur_hz / DEFAULT_S3_RATE_HZ) * n_idx)
        samples_f = arr.tolist()
    else:
        samples_f = list(up_sig)
        if noise_power_full > 0.0:
            sigma = math.sqrt(noise_power_full / 2.0)
            samples_f = [
                x + complex(rng.gauss(0.0, sigma), rng.gauss(0.0, sigma))
                for x in samples_f
            ]
        if spur_hz is not None and spur_snr_db is not None:
            spur_pwr = max(noise_power_inband, 1e-12) * (10.0 ** (spur_snr_db / 10.0))
            amp = math.sqrt(spur_pwr)
            step = 2.0 * math.pi * spur_hz / DEFAULT_S3_RATE_HZ
            for k in range(total_samples):
                samples_f[k] += amp * cmath.exp(1j * step * k)

    iq8_bytes: bytes | None = None
    if quantize_iq8:
        peak = max((max(abs(z.real), abs(z.imag)) for z in samples_f), default=1.0)
        scale = 96.0 / max(peak, 1e-12)
        iq8_bytes = iq8_pack(samples_f, negate_q=True, scale=scale)
        samples_out = iq8_unpack(iq8_bytes, negate_q=True)
    else:
        samples_out = samples_f

    return {
        "samples": samples_out,
        "iq8_bytes": iq8_bytes,
        "sample_rate_hz": DEFAULT_S3_RATE_HZ,
        "pci": pci,
        "subframe": subframe if pci is not None else None,
        "sfn": sfn if (pci is not None and include_pbch and subframe == 0) else None,
        "dl_bw_mhz": dl_bw_mhz if (pci is not None and include_pbch and subframe == 0) else None,
        "snr_db": snr_db,
        "cfo_hz": cfo_hz,
        "sss_offset_192": sss_offset_192,
        "expected_pss_192": expected_pss_192,
    }


def _nr_pbch_bin(k_idx: int, *, k_center: int = 120) -> int:
    return (k_idx - k_center) % cell_nr.NR_FFT_LEN


def encode_nr_pbch_3gpp(
    sfn: int,
    scs_common_khz: int,
    k_ssb: int,
    dmrs_type_a_pos: int,
    pdcch_cfg_sib1: int,
    pci: int,
    *,
    cell_barred: bool = False,
    intra_freq_reselection: int = 0,
    half_frame: int = 0,
    i_bar_ssb: int = 0,
    l_max: int = 4,
) -> list[complex]:
    """Encode 432 QPSK symbols using standard 3GPP TS 38.212 §7.1 + Table 5.3.1.1-1 (I_IL=1)."""
    a = [0] * 32
    sfn_msb6 = (sfn >> 4) & 0x3F
    sfn_lsb4 = sfn & 0x0F
    a[0] = 0  # BCCH-BCH-MessageType choice = mib
    for i in range(6):
        a[1 + i] = (sfn_msb6 >> (5 - i)) & 1
    a[7] = 1 if scs_common_khz == 30 else 0
    for i in range(4):
        a[8 + i] = (k_ssb >> (3 - i)) & 1
    a[12] = 1 if dmrs_type_a_pos == 3 else 0
    for i in range(8):
        a[13 + i] = (pdcch_cfg_sib1 >> (7 - i)) & 1
    a[21] = 0 if cell_barred else 1  # TS 38.331: 0=barred, 1=notBarred
    a[22] = intra_freq_reselection & 1
    a[23] = 0
    for i in range(4):
        a[24 + i] = (sfn_lsb4 >> (3 - i)) & 1
    a[28] = half_frame & 1
    a[29], a[30], a[31] = 0, 0, 0

    g_bar = nr_mib.G_BAR
    a_bar = [0] * 32
    for k, a_idx in enumerate(_NR_TS38212_SFN_INDICES):
        a_bar[g_bar[k]] = a[a_idx]
    a_bar[g_bar[10]] = a[28]
    a_bar[g_bar[11]], a_bar[g_bar[12]], a_bar[g_bar[13]] = a[29], a[30], a[31]
    for k, a_idx in enumerate(_NR_TS38212_OTHER_INDICES):
        a_bar[g_bar[14 + k]] = a[a_idx]

    skip_set = {g_bar[7], g_bar[8], g_bar[10]} if l_max <= 8 else {
        g_bar[7], g_bar[8], g_bar[10], g_bar[11], g_bar[12], g_bar[13]
    }
    nu = (a_bar[g_bar[7]] << 1) | a_bar[g_bar[8]]
    m_len = 32 - len(skip_set)
    c1 = nr_mib.gold_sequence(pci, (nu + 1) * m_len)
    a_prime = list(a_bar)
    j = 0
    for i in range(32):
        if i not in skip_set:
            a_prime[i] ^= c1[nu * m_len + j]
            j += 1

    bits56 = nr_mib.attach_crc24c(a_prime)
    bits56_il = _nr_interleave_il56(bits56)
    d512 = nr_mib.polar_encode_512(bits56_il)
    e864 = nr_mib.rate_match_512_to_864(d512)
    v_idx = (i_bar_ssb & 3) if l_max <= 4 else (i_bar_ssb & 7)
    c2 = nr_mib.gold_sequence(pci, (v_idx + 1) * nr_mib.PBCH_RATE_MATCH_BITS)
    off2 = v_idx * nr_mib.PBCH_RATE_MATCH_BITS
    scr2 = [e864[i] ^ c2[off2 + i] for i in range(nr_mib.PBCH_RATE_MATCH_BITS)]
    return nr_mib.qpsk_modulate(scr2)


def synthesize_nr_ssb_3gpp_384(
    pci: int,
    *,
    sfn: int = 266,
    scs_common_khz: int = 15,
    k_ssb: int = 0,
    dmrs_type_a_pos: int = 3,
    pdcch_cfg_sib1: int = 100,
    i_bar_ssb: int = 0,
    total_len: int = 3931,
    pss_offset: int = 400,
    phase_rad: float = 0.0,
    carrier_freq_hz: float = 0.0,
) -> dict[str, Any]:
    """Synthesize a strict 3GPP TS 38.211 Table 7.4.3.1-1 NR SSB with PBCH DMRS and I_IL=1.

    When ``carrier_freq_hz > 0``, applies the 3GPP TS 38.211 §5.4 per-symbol
    phase pre-compensation ``exp(-j 2 pi f_0 t_start_l)`` across SSB symbols
    ``l = 0..3``.
    """
    if not (0 <= pci <= 1007):
        raise ValueError(f"pci must be in 0..1007, got {pci!r}")
    nid1 = pci // 3
    nid2 = pci % 3
    stride = cell_nr.NR_SYM_LEN
    if pss_offset < 0 or pss_offset + 4 * stride > total_len:
        raise ValueError("NR SSB does not fit in total_len at pss_offset")

    buf = [0j] * total_len
    pss_seq = cell_nr.nr_pss_freq_sequence(nid2)
    sss_seq = cell_nr.nr_sss_freq_sequence(nid1, nid2)
    pbch_syms = encode_nr_pbch_3gpp(
        sfn, scs_common_khz, k_ssb, dmrs_type_a_pos, pdcch_cfg_sib1, pci, i_bar_ssb=i_bar_ssb
    )
    dmrs_syms = _nr_pbch_dmrs_seq(pci, i_bar_ssb)

    # TS 38.211 Table 7.4.3.1-1: k_idx 0..239 centered at k=120 -> PSS/SSS at k_idx 56..182 (-64..+62).
    bins0 = [0j] * cell_nr.NR_FFT_LEN
    for n_sc in range(127):
        bins0[_nr_pbch_bin(56 + n_sc, k_center=120)] = complex(pss_seq[n_sc])
    u0 = lte_pss.ifft_radix2(bins0)
    sym0 = u0[-cell_nr.NR_CP_LEN :] + u0
    for i, v in enumerate(sym0):
        buf[pss_offset + i] = v

    in_pbch = 0
    in_dmrs = 0
    for sym_idx in (1, 2, 3):
        bins = [0j] * cell_nr.NR_FFT_LEN
        if sym_idx == 2:
            for n_sc in range(127):
                bins[_nr_pbch_bin(56 + n_sc, k_center=120)] = complex(sss_seq[n_sc])
        for k_idx in range(240):
            if sym_idx == 2 and 48 <= k_idx < 192:
                continue
            b = _nr_pbch_bin(k_idx, k_center=120)
            if (k_idx % 4) == (pci % 4):
                bins[b] = dmrs_syms[in_dmrs]
                in_dmrs += 1
            else:
                bins[b] = pbch_syms[in_pbch]
                in_pbch += 1
        u = lte_pss.ifft_radix2(bins)
        sym_t = u[-cell_nr.NR_CP_LEN :] + u
        if carrier_freq_hz != 0.0:
            # TS 38.211 §5.4 phase pre-compensation for symbol l relative to symbol 0.
            dt_l = (sym_idx * stride) / NR_RATE_HZ
            sym_rot = cmath.exp(-2j * math.pi * ((carrier_freq_hz * dt_l) % 1.0))
            sym_t = [v * sym_rot for v in sym_t]
        base_off = pss_offset + sym_idx * stride
        for i, v in enumerate(sym_t):
            buf[base_off + i] = v

    if phase_rad != 0.0:
        rot = cmath.exp(1j * phase_rad)
        buf = [x * rot for x in buf]

    sig_power = sum(abs(v) ** 2 for v in sym0) / len(sym0)
    return {
        "samples": buf,
        "pci": pci,
        "sfn": sfn,
        "i_bar_ssb": i_bar_ssb,
        "pss_useful_index": pss_offset + cell_nr.NR_CP_LEN,
        "sig_power": sig_power,
    }


def synthesize_nr_ofdm_384(
    pci: int,
    *,
    include_pbch: bool = True,
    sfn: int = 266,
    scs_common_khz: int = 15,
    ssb_idx: int = 0,
    total_len: int = 3931,
    pss_offset: int = 400,
    phase_rad: float = 0.0,
) -> dict[str, Any]:
    """Synthesize a clean 3.84 MS/s 5G NR 4-symbol SSB matching ``fg_nr_sync.c``."""
    if not (0 <= pci <= 1007):
        raise ValueError(f"pci must be in 0..1007, got {pci!r}")
    nid1 = pci // 3
    nid2 = pci % 3
    stride = cell_nr.NR_SYM_LEN  # 274
    if pss_offset < 0 or pss_offset + 4 * stride > total_len:
        raise ValueError("NR SSB does not fit in total_len at pss_offset")

    buf = [0j] * total_len
    pss_sym = cell_nr.nr_time_symbol(cell_nr.nr_pss_freq_sequence(nid2), cp_len=cell_nr.NR_CP_LEN)
    for i, v in enumerate(pss_sym):
        buf[pss_offset + i] = v

    sss_seq = cell_nr.nr_sss_freq_sequence(nid1, nid2)
    if include_pbch:
        enc = nr_mib.encode_nr_pbch(
            sfn, scs_common_khz, 0, 2, 0, 0, 0, 0, ssb_idx, pci
        )
        pbch_syms = enc["symbols"]
        in_pos = 0
        for sym_idx in (1, 2, 3):
            bins = [0j] * cell_nr.NR_FFT_LEN
            if sym_idx == 2:
                for n_sc in range(127):
                    bins[(n_sc - 63) % cell_nr.NR_FFT_LEN] = complex(sss_seq[n_sc])
            for k_idx in range(240):
                if sym_idx == 2 and 48 <= k_idx < 192:
                    continue
                if (k_idx % 4) == (pci % 4):
                    continue
                bins[_nr_pbch_bin(k_idx, k_center=120)] = pbch_syms[in_pos]
                in_pos += 1
            useful = lte_pss.ifft_radix2(bins)
            sym_t = useful[-cell_nr.NR_CP_LEN :] + useful
            base_off = pss_offset + sym_idx * stride
            for i, v in enumerate(sym_t):
                buf[base_off + i] = v
    else:
        sss_sym = cell_nr.nr_time_symbol(sss_seq, cp_len=cell_nr.NR_CP_LEN)
        for i, v in enumerate(sss_sym):
            buf[pss_offset + 2 * stride + i] = v

    if phase_rad != 0.0:
        rot = cmath.exp(1j * phase_rad)
        buf = [x * rot for x in buf]

    sig_power = sum(abs(v) ** 2 for v in pss_sym) / len(pss_sym)
    return {
        "samples": buf,
        "pci": pci,
        "nid1": nid1,
        "nid2": nid2,
        "sfn": sfn,
        "scs_common_khz": scs_common_khz,
        "ssb_idx": ssb_idx,
        "pss_offset": pss_offset,
        "pss_useful_index": pss_offset + cell_nr.NR_CP_LEN,
        "sig_power": sig_power,
    }


def synthesize_nr_burst_16msps(
    pci: int | None,
    *,
    total_samples: int = DEFAULT_S3_BURST_SAMPLES,
    pss_offset_384: int | None = None,
    snr_db: float | None = 10.0,
    cfo_hz: float = 0.0,
    include_pbch: bool = True,
    sfn: int = 266,
    scs_common_khz: int = 15,
    ssb_idx: int = 0,
    seed: int = 0,
    quantize_iq8: bool = True,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Synthesize a ``16,380``-sample ``16 MS/s`` 5G NR SSB burst (or AWGN negative control)."""
    rng = random.Random(seed)
    n_384 = (total_samples * 6) // 25 + 16
    if pci is not None:
        if pss_offset_384 is None:
            max_off = max(60, n_384 - 4 * cell_nr.NR_SYM_LEN - 60)
            pss_offset_384 = rng.randint(60, max_off)
        phase_rad = rng.uniform(-math.pi, math.pi)
        base = synthesize_nr_ofdm_384(
            pci,
            include_pbch=include_pbch,
            sfn=sfn,
            scs_common_khz=scs_common_khz,
            ssb_idx=ssb_idx,
            total_len=n_384,
            pss_offset=pss_offset_384,
            phase_rad=phase_rad,
        )
        up_sig = fir_resample_rational(
            base["samples"],
            25,
            6,
            half_lobes=14,
            cutoff_ratio=0.94,
            kaiser_beta=5.5,
            use_numpy=use_numpy,
        )[:total_samples]
        if len(up_sig) < total_samples:
            up_sig.extend([0j] * (total_samples - len(up_sig)))
        sig_power = base["sig_power"]
        expected_pss_384 = base["pss_useful_index"]
    else:
        up_sig = [0j] * total_samples
        sig_power = 1.0
        expected_pss_384 = None

    if cfo_hz != 0.0 and pci is not None:
        up_sig = apply_cfo_correction(up_sig, -cfo_hz, DEFAULT_S3_RATE_HZ, use_numpy=use_numpy)

    noise_power_inband = sig_power if pci is None else (
        0.0 if snr_db is None else sig_power / (10.0 ** (snr_db / 10.0))
    )
    noise_power_full = noise_power_inband * (DEFAULT_S3_RATE_HZ / NR_RATE_HZ)

    if _want_numpy(use_numpy):
        np_rng = _np.random.default_rng(seed + 200_003)
        arr = _np.asarray(up_sig, dtype=_np.complex128)
        if noise_power_full > 0.0:
            sigma = math.sqrt(noise_power_full / 2.0)
            arr = arr + (np_rng.normal(0.0, sigma, total_samples) + 1j * np_rng.normal(0.0, sigma, total_samples))
        samples_f = arr.tolist()
    else:
        samples_f = list(up_sig)
        if noise_power_full > 0.0:
            sigma = math.sqrt(noise_power_full / 2.0)
            samples_f = [
                x + complex(rng.gauss(0.0, sigma), rng.gauss(0.0, sigma))
                for x in samples_f
            ]

    iq8_bytes: bytes | None = None
    if quantize_iq8:
        peak = max((max(abs(z.real), abs(z.imag)) for z in samples_f), default=1.0)
        scale = 96.0 / max(peak, 1e-12)
        iq8_bytes = iq8_pack(samples_f, negate_q=True, scale=scale)
        samples_out = iq8_unpack(iq8_bytes, negate_q=True)
    else:
        samples_out = samples_f

    return {
        "samples": samples_out,
        "iq8_bytes": iq8_bytes,
        "sample_rate_hz": DEFAULT_S3_RATE_HZ,
        "pci": pci,
        "sfn": sfn if (pci is not None and include_pbch) else None,
        "snr_db": snr_db,
        "cfo_hz": cfo_hz,
        "pss_offset_384": pss_offset_384,
        "expected_pss_384": expected_pss_384,
    }


# =====================================================================
# Stage 4 Upgrade 2: Wide-CFO (+/-60 kHz) LTE & 5G NR Decoders
# =====================================================================


def _get_lte_pss_ref_ffts(n_fft: int) -> list[list[complex]]:
    cached = _LTE_PSS_REF_CACHE.get(n_fft)
    if cached is not None:
        return cached
    out: list[list[complex]] = []
    for nid2 in (0, 1, 2):
        ref = lte_pss.pss_time_symbol(nid2, fft_len=lte_pss.FFT_LEN, cp_len=0, unit_energy=True)
        padded = list(ref) + [0j] * (n_fft - len(ref))
        # Conjugated FFT implements sliding cross-correlation: IFFT(X * conj(R))[lag] = sum x[lag+k]*conj(r[k]).
        out.append([v.conjugate() for v in fft_complex(padded)])
    _LTE_PSS_REF_CACHE[n_fft] = out
    return out


def _get_nr_pss_ref_ffts(n_fft: int) -> list[list[complex]]:
    cached = _NR_PSS_REF_CACHE.get(n_fft)
    if cached is not None:
        return cached
    out: list[list[complex]] = []
    for nid2 in (0, 1, 2):
        ref = cell_nr.nr_time_symbol(
            cell_nr.nr_pss_freq_sequence(nid2), cp_len=0, unit_energy=True
        )
        padded = list(ref) + [0j] * (n_fft - len(ref))
        out.append([v.conjugate() for v in fft_complex(padded)])
    _NR_PSS_REF_CACHE[n_fft] = out
    return out


def _get_lte_sss_table(nid2: int, *, use_numpy: bool) -> Any:
    key = nid2 if not use_numpy else (nid2 + 10)
    cached = _LTE_SSS_TABLE_CACHE.get(key)
    if cached is not None:
        return cached
    rows: list[list[int]] = []
    meta: list[tuple[int, int]] = []
    for nid1 in range(168):
        for sf in (0, 5):
            rows.append(cell_nr.lte_sss_freq_sequence(nid1, nid2, sf))
            meta.append((nid1, sf))
    val = (_np.asarray(rows, dtype=_np.float64), meta) if use_numpy else (rows, meta)
    _LTE_SSS_TABLE_CACHE[key] = val
    return val


def _get_nr_sss_table(nid2: int, *, use_numpy: bool) -> Any:
    key = nid2 if not use_numpy else (nid2 + 10)
    cached = _NR_SSS_TABLE_CACHE.get(key)
    if cached is not None:
        return cached
    rows = [cell_nr.nr_sss_freq_sequence(nid1, nid2) for nid1 in range(336)]
    val = _np.asarray(rows, dtype=_np.float64) if use_numpy else rows
    _NR_SSS_TABLE_CACHE[key] = val
    return val


def _wide_cfo_pss_search(
    samples: Sequence[complex],
    *,
    sample_rate_hz: float,
    sym_len: int,
    ref_time_fn: Any,
    ref_fft_fn: Any,
    max_cfo_hz: float,
    cfo_step_hz: float,
    top_k: int = 1,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """FFT-domain circular-shift wide-CFO matched-filter PSS search.

    Evaluates all lags ``0 .. len(samples) - sym_len`` across all 3 roots and
    all coarse CFO shifts in ``[-max_cfo_hz, +max_cfo_hz]`` using a single
    forward FFT of ``samples``. When ``top_k > 1``, also returns distinct-CFO
    candidate peaks separated by at least ``10 kHz`` to disambiguate Zadoff-Chu
    integer-SCS range-Doppler coupling via SSS.
    """
    n_sig = len(samples)
    if n_sig < sym_len:
        raise ValueError(f"samples must have at least {sym_len} points")
    num_lags = n_sig - sym_len + 1
    # For valid lags 0..n_sig-sym_len, max index is (n_sig - sym_len) + (sym_len - 1) = n_sig - 1 < n_fft,
    # so n_fft = next_pow2(n_sig) yields exact zero-wraparound linear cross-correlation.
    n_fft = _next_pow2(n_sig)
    bin_hz = sample_rate_hz / n_fft

    if max_cfo_hz <= 0.0:
        bin_shifts = [0]
    else:
        step_bins = max(1, int(round(cfo_step_hz / bin_hz)))
        max_bins = int(math.ceil(max_cfo_hz / bin_hz))
        bin_shifts = list(range(-max_bins, max_bins + 1, step_bins))
        if 0 not in bin_shifts:
            bin_shifts.append(0)
            bin_shifts.sort()

    ref_ffts = ref_fft_fn(n_fft)
    per_shift_best: list[tuple[float, int, int, int, float]] = []

    if _want_numpy(use_numpy):
        x = _np.asarray(samples, dtype=_np.complex128)
        e_arr = x.real * x.real + x.imag * x.imag
        e_pref = _np.empty(n_sig + 1, dtype=_np.float64)
        e_pref[0] = 0.0
        _np.cumsum(e_arr, out=e_pref[1:])
        raw_win_e = e_pref[sym_len:] - e_pref[:-sym_len]
        e_floor = max(float(_np.max(raw_win_e)) * 1e-12, 1e-30)
        valid_e = raw_win_e > e_floor
        inv_win_e = _np.where(valid_e, 1.0 / _np.maximum(raw_win_e, e_floor), 0.0)

        x_pad = _np.zeros(n_fft, dtype=_np.complex128)
        x_pad[:n_sig] = x
        x_fft = _np.fft.fft(x_pad)
        r_stack = _np.asarray(ref_ffts, dtype=_np.complex128)  # (3, n_fft)

        # Build shifted spectra matrix (n_shifts, n_fft) and run batched 3-root IFFT.
        n_sh = len(bin_shifts)
        base_idx = _np.arange(n_fft, dtype=_np.int64)
        sh_arr = _np.asarray(bin_shifts, dtype=_np.int64)
        xs_mat = x_fft[(base_idx[None, :] + sh_arr[:, None]) % n_fft]  # (n_sh, n_fft)
        best_sh_pwr = _np.full(n_sh, -1.0, dtype=_np.float64)
        best_sh_nid2 = _np.zeros(n_sh, dtype=_np.int64)
        best_sh_lag = _np.zeros(n_sh, dtype=_np.int64)
        best_sh_papr = _np.zeros(n_sh, dtype=_np.float64)

        for nid2 in (0, 1, 2):
            corr = _np.fft.ifft(xs_mat * r_stack[nid2][None, :], axis=1)[:, :num_lags]
            pwr = (corr.real * corr.real + corr.imag * corr.imag) * inv_win_e[None, :]
            lags = _np.argmax(pwr, axis=1)
            pks = pwr[_np.arange(n_sh), lags]
            means = _np.mean(pwr, axis=1)
            better = pks > best_sh_pwr
            if _np.any(better):
                best_sh_pwr = _np.where(better, pks, best_sh_pwr)
                best_sh_nid2 = _np.where(better, nid2, best_sh_nid2)
                best_sh_lag = _np.where(better, lags, best_sh_lag)
                paprs = 10.0 * _np.log10(_np.maximum(pks, 1e-30) / _np.maximum(means, 1e-30))
                best_sh_papr = _np.where(better, paprs, best_sh_papr)

        for i, sh in enumerate(bin_shifts):
            per_shift_best.append((
                float(best_sh_pwr[i]),
                int(best_sh_nid2[i]),
                int(best_sh_lag[i]),
                int(sh),
                float(best_sh_papr[i]),
            ))
    else:
        e_pref = [0.0] * (n_sig + 1)
        for i, s in enumerate(samples):
            e_pref[i + 1] = e_pref[i] + (s.real * s.real + s.imag * s.imag)
        raw_win_e = [e_pref[lag + sym_len] - e_pref[lag] for lag in range(num_lags)]
        e_floor = max(max(raw_win_e) * 1e-12, 1e-30)
        inv_win_e = [(1.0 / we) if we > e_floor else 0.0 for we in raw_win_e]
        x_pad = list(samples) + [0j] * (n_fft - n_sig)
        x_fft = iq.fft_radix2(x_pad)

        for sh in bin_shifts:
            if sh == 0:
                xs = x_fft
            else:
                off = sh % n_fft
                xs = x_fft[off:] + x_fft[:off]
            sh_best_p = -1.0
            sh_best_nid2 = 0
            sh_best_lag = 0
            sh_best_papr = 0.0
            for nid2 in (0, 1, 2):
                rf = ref_ffts[nid2]
                prod = [xs[k] * rf[k] for k in range(n_fft)]
                corr = lte_pss.ifft_radix2(prod)[:num_lags]
                sum_p = 0.0
                loc_best_p = -1.0
                loc_best_lag = 0
                for lag, c in enumerate(corr):
                    p = (c.real * c.real + c.imag * c.imag) * inv_win_e[lag]
                    sum_p += p
                    if p > loc_best_p:
                        loc_best_p = p
                        loc_best_lag = lag
                if loc_best_p > sh_best_p:
                    mean_p = sum_p / num_lags
                    sh_best_p = loc_best_p
                    sh_best_nid2 = nid2
                    sh_best_lag = loc_best_lag
                    sh_best_papr = 10.0 * math.log10(max(loc_best_p, 1e-30) / max(mean_p, 1e-30))
            per_shift_best.append((sh_best_p, sh_best_nid2, sh_best_lag, sh, sh_best_papr))

    # Select top-K peaks separated by >= 10 kHz in CFO (prevents adjacent bin duplicates).
    per_shift_best.sort(key=lambda t: t[0], reverse=True)
    selected_raw: list[tuple[float, int, int, int, float]] = []
    for item in per_shift_best:
        cfo_i = item[3] * bin_hz
        if all(abs(cfo_i - prev[3] * bin_hz) >= 10_000.0 for prev in selected_raw):
            selected_raw.append(item)
            if len(selected_raw) >= max(1, top_k):
                break

    def _refine_candidate(item: tuple[float, int, int, int, float]) -> dict[str, Any]:
        best_pwr, best_nid2, best_lag, best_shift, best_papr = item
        coarse_cfo_hz = best_shift * bin_hz
        ref_time = ref_time_fn(best_nid2)
        seg = list(samples[best_lag : best_lag + sym_len])
        seg_e = max(sum(s.real * s.real + s.imag * s.imag for s in seg), 1e-30)

        def _corr_at_cfo(df_hz: float) -> float:
            step = -2.0 * math.pi * df_hz / sample_rate_hz
            acc = 0j
            for k in range(sym_len):
                acc += seg[k] * cmath.exp(1j * (step * k)) * ref_time[k].conjugate()
            return (acc.real * acc.real + acc.imag * acc.imag) / seg_e

        refined_cfo = coarse_cfo_hz
        if max_cfo_hz > 0.0:
            half = sym_len // 2
            seg_coarse = apply_cfo_correction(seg, coarse_cfo_hz, sample_rate_hz, use_numpy=False)
            c1 = sum(seg_coarse[k] * ref_time[k].conjugate() for k in range(half))
            c2 = sum(seg_coarse[k] * ref_time[k].conjugate() for k in range(half, sym_len))
            prod12 = c2 * c1.conjugate()
            df_split = (math.atan2(prod12.imag, prod12.real) * sample_rate_hz) / (2.0 * math.pi * half)
            if abs(df_split) <= max(cfo_step_hz, 3_500.0):
                cand_cfo = coarse_cfo_hz + df_split
                if _corr_at_cfo(cand_cfo) >= _corr_at_cfo(refined_cfo):
                    refined_cfo = cand_cfo
            best_local_cfo = refined_cfo
            best_local_p = _corr_at_cfo(refined_cfo)
            for step_hz in (500.0, 125.0, 31.25):
                center = best_local_cfo
                for m in (-2, -1, 1, 2):
                    cf = center + m * step_hz
                    p = _corr_at_cfo(cf)
                    if p > best_local_p:
                        best_local_p = p
                        best_local_cfo = cf
            refined_cfo = best_local_cfo
            refined_mag = math.sqrt(best_local_p)
        else:
            refined_mag = math.sqrt(max(best_pwr, 0.0))

        return {
            "nid2": best_nid2,
            "peak_index": best_lag,
            "coarse_cfo_hz": coarse_cfo_hz,
            "cfo_hz": refined_cfo,
            "corr_mag": refined_mag,
            "grid_corr_mag": math.sqrt(max(best_pwr, 0.0)),
            "papr_db": best_papr,
            "cfo_hypotheses": len(bin_shifts),
        }

    candidates = [_refine_candidate(item) for item in selected_raw]
    primary = dict(candidates[0])
    primary["candidates"] = candidates
    return primary


def _extract_lte_pbch_ofdm(
    samples_192: Sequence[complex],
    pss_idx: int,
    pci: int,
) -> tuple[list[complex], float] | None:
    """Extract and 1-tap equalize 240 QPSK LTE PBCH symbols from slot 1 syms 0..3."""
    sym_offs = (
        pss_idx + lte_pss.FFT_LEN + 10,
        pss_idx + lte_pss.FFT_LEN + 10 + cell_nr.LTE_SYM_LEN,
        pss_idx + lte_pss.FFT_LEN + 10 + 2 * cell_nr.LTE_SYM_LEN,
        pss_idx + lte_pss.FFT_LEN + 10 + 3 * cell_nr.LTE_SYM_LEN,
    )
    if pss_idx < 0 or sym_offs[3] + lte_pss.FFT_LEN > len(samples_192):
        return None

    nid2 = pci % 3
    y_pss_fft = iq.fft_radix2(list(samples_192[pss_idx : pss_idx + lte_pss.FFT_LEN]))
    y_pss = cell_nr._extract_lte_62_from_fft(y_pss_fft, lte_pss.FFT_LEN)
    d_pss = lte_pss.pss_freq_sequence(nid2)
    h_pss = [y_pss[k] * d_pss[k].conjugate() for k in range(62)]

    # Estimate per-subcarrier phase slope (handles fractional sample timing offset).
    slope_acc = 0j
    for k in range(61):
        if k == 30:  # skip DC gap
            continue
        slope_acc += h_pss[k + 1] * h_pss[k].conjugate()
    dphi = math.atan2(slope_acc.imag, slope_acc.real)

    # Map 62 PSS channel estimates onto 72 PBCH REs with phase-consistent edge extrapolation.
    h_72: list[complex] = []
    for k_idx in range(72):
        if k_idx < 5:
            h_72.append(h_pss[0] * cmath.exp(1j * dphi * (k_idx - 5)))
        elif k_idx >= 67:
            h_72.append(h_pss[61] * cmath.exp(1j * dphi * (k_idx - 66)))
        else:
            h_72.append(h_pss[k_idx - 5])

    # Estimate AWGN variance normalized to unit symbol energy via 2nd differences.
    h_pow = sum(abs(v) ** 2 for v in h_pss) / 62.0
    diff_sum = 0.0
    for k in range(1, 61):
        err = h_pss[k] - 0.5 * (h_pss[k - 1] + h_pss[k + 1])
        diff_sum += err.real * err.real + err.imag * err.imag
    nvar = (diff_sum / (60.0 * 1.5)) / max(h_pow, 1e-12)
    nvar = max(0.01, min(10.0, nvar))

    eq_syms: list[complex] = []
    for s in range(4):
        y_fft = iq.fft_radix2(list(samples_192[sym_offs[s] : sym_offs[s] + lte_pss.FFT_LEN]))
        for k_idx in range(72):
            if s < 2 and (k_idx % 3) == (pci % 3):
                continue
            y_val = y_fft[_lte_pbch_bin(k_idx)]
            h_val = h_72[k_idx]
            den = max(h_val.real * h_val.real + h_val.imag * h_val.imag, 1e-12)
            eq_syms.append((y_val * h_val.conjugate()) / den)

    if len(eq_syms) != 240:
        return None
    return eq_syms, nvar


def detect_lte_wide_cfo(
    samples: Sequence[complex],
    *,
    sample_rate_hz: float = DEFAULT_S3_RATE_HZ,
    center_offset_hz: float = 0.0,
    max_cfo_hz: float = 60_000.0,
    cfo_step_hz: float | None = None,
    decimator: str = "fir",
    decode_mib: bool = True,
    papr_threshold_db: float | None = None,
    min_corr: float = lte_pss.DEFAULT_MIN_CORR,
    sss_min_score: float = 0.35,
    remove_dc: bool = True,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Stage 4 LTE PSS + SSS + PBCH/MIB decoder with FIR decimation and +/-60 kHz CFO search."""
    eff_step_hz = (3_750.0 if _want_numpy(use_numpy) else 5_000.0) if cfo_step_hz is None else cfo_step_hz
    work = list(samples)
    if remove_dc and work:
        mean_val = sum(work) / len(work)
        work = [z - mean_val for z in work]
    if center_offset_hz != 0.0:
        work = apply_cfo_correction(work, center_offset_hz, sample_rate_hz, use_numpy=use_numpy)

    if decimator == "none" or abs(sample_rate_hz - LTE_RATE_HZ) < 1.0:
        sig_192 = work
    elif decimator == "fir":
        if abs(sample_rate_hz - DEFAULT_S3_RATE_HZ) < 1.0:
            sig_192 = fir_decimate_16_to_192(work, use_numpy=use_numpy)
        else:
            raise ValueError(f"FIR LTE decimator expects 16 MS/s or 1.92 MS/s, got {sample_rate_hz}")
    elif decimator == "boxcar":
        if abs(sample_rate_hz - DEFAULT_S3_RATE_HZ) < 1.0:
            sig_192 = boxcar_decimate(work, 25, 3)
        else:
            raise ValueError(f"boxcar LTE decimator expects 16 MS/s or 1.92 MS/s, got {sample_rate_hz}")
    else:
        raise ValueError(f"unsupported decimator {decimator!r}")

    if papr_threshold_db is None:
        papr_thr = LTE_WIDE_PAPR_THRESHOLD_DB if max_cfo_hz > 0.0 else lte_pss.DEFAULT_PAPR_THRESHOLD_DB
    else:
        papr_thr = papr_threshold_db

    if len(sig_192) < lte_pss.FFT_LEN:
        return {
            "detected": False,
            "pss_detected": False,
            "sss_detected": False,
            "mib_decoded": False,
            "pci": None,
            "nid1": None,
            "nid2": None,
            "subframe": None,
            "cfo_hz": 0.0,
            "decimator": decimator,
            "max_cfo_hz": max_cfo_hz,
            "mib": None,
        }

    top_k = 3 if max_cfo_hz >= 15_000.0 else 1
    pss = _wide_cfo_pss_search(
        sig_192,
        sample_rate_hz=LTE_RATE_HZ,
        sym_len=lte_pss.FFT_LEN,
        ref_time_fn=lambda nid2: lte_pss.pss_time_symbol(
            nid2, fft_len=lte_pss.FFT_LEN, cp_len=0, unit_energy=True
        ),
        ref_fft_fn=_get_lte_pss_ref_ffts,
        max_cfo_hz=max_cfo_hz,
        cfo_step_hz=eff_step_hz,
        top_k=top_k,
        use_numpy=use_numpy,
    )
    pss_ok = (pss["papr_db"] >= papr_thr) and (pss["corr_mag"] >= min_corr)
    result: dict[str, Any] = {
        "detected": False,
        "pss_detected": pss_ok,
        "sss_detected": False,
        "mib_decoded": False,
        "pci": None,
        "nid1": None,
        "nid2": pss["nid2"],
        "subframe": None,
        "peak_index": pss["peak_index"],
        "cfo_hz": round(pss["cfo_hz"], 3),
        "coarse_cfo_hz": round(pss["coarse_cfo_hz"], 3),
        "pss_corr_mag": round(pss["corr_mag"], 6),
        "pss_papr_db": round(pss["papr_db"], 4),
        "sss_score": 0.0,
        "decimator": decimator,
        "max_cfo_hz": max_cfo_hz,
        "cfo_hypotheses": pss["cfo_hypotheses"],
        "num_tx_ports": None,
        "mib": None,
    }
    if not pss_ok:
        return result

    want_np = _want_numpy(use_numpy)

    def _eval_sss_candidate(cand_pss: dict[str, Any]) -> tuple[float, int, int, complex, list[complex]] | None:
        pss_idx = cand_pss["peak_index"]
        sss_idx = pss_idx - cell_nr.LTE_SYM_LEN
        if sss_idx < 0 or pss_idx + lte_pss.FFT_LEN > len(sig_192):
            return None
        cfo_e = cand_pss["cfo_hz"]
        sig_c = (
            apply_cfo_correction(sig_192, cfo_e, LTE_RATE_HZ, use_numpy=use_numpy)
            if cfo_e != 0.0
            else sig_192
        )
        nid2_c = int(cand_pss["nid2"])
        y_pss = cell_nr._extract_lte_62_from_fft(
            iq.fft_radix2(sig_c[pss_idx : pss_idx + lte_pss.FFT_LEN])
        )
        y_sss = cell_nr._extract_lte_62_from_fft(
            iq.fft_radix2(sig_c[sss_idx : sss_idx + lte_pss.FFT_LEN])
        )
        d_pss = lte_pss.pss_freq_sequence(nid2_c)
        eq_sss = [y_sss[k] * (y_pss[k] * d_pss[k].conjugate()).conjugate() for k in range(62)]
        eq_norm = math.sqrt(sum(abs(v) ** 2 for v in eq_sss)) * math.sqrt(62.0)

        tbl, meta = _get_lte_sss_table(nid2_c, use_numpy=want_np)
        if want_np:
            eq_arr = _np.asarray(eq_sss, dtype=_np.complex128)
            z_all = tbl @ eq_arr
            best_i = int(_np.argmax(z_all.real))
            best_z = complex(z_all[best_i])
            best_nid1, best_sf = meta[best_i]
        else:
            best_real = -1e30
            best_z = 0j
            best_nid1 = 0
            best_sf = 0
            for row, (nid1_i, sf_i) in zip(tbl, meta):
                z_sum = sum(eq_sss[k] * row[k] for k in range(62))
                if z_sum.real > best_real:
                    best_real = z_sum.real
                    best_z = z_sum
                    best_nid1 = nid1_i
                    best_sf = sf_i
        score = best_z.real / max(eq_norm, 1e-30)
        return (score, best_nid1, best_sf, best_z, sig_c)

    # Check primary PSS peak first; if ZC chirp ghosting degraded SSS, check distinct-CFO runners-up.
    chosen_pss = pss
    best_eval = _eval_sss_candidate(pss)
    if top_k > 1:
        for alt in pss.get("candidates", [])[1:]:
            if alt["papr_db"] < (papr_thr - 1.0) or alt["corr_mag"] < (min_corr * 0.85):
                continue
            alt_eval = _eval_sss_candidate(alt)
            if alt_eval is not None and (best_eval is None or alt_eval[0] > best_eval[0] + 0.08):
                best_eval = alt_eval
                chosen_pss = alt

    if best_eval is None:
        return result

    sss_score, best_nid1, best_sf, best_z, sig_corr = best_eval
    nid2 = int(chosen_pss["nid2"])
    pss_idx = int(chosen_pss["peak_index"])
    cfo_est = float(chosen_pss["cfo_hz"])
    result["nid2"] = nid2
    result["peak_index"] = pss_idx
    result["cfo_hz"] = round(cfo_est, 3)
    result["coarse_cfo_hz"] = round(chosen_pss["coarse_cfo_hz"], 3)
    result["pss_corr_mag"] = round(chosen_pss["corr_mag"], 6)
    result["pss_papr_db"] = round(chosen_pss["papr_db"], 4)
    result["sss_score"] = round(sss_score, 6)

    sss_ok = sss_score >= sss_min_score
    result["sss_detected"] = sss_ok
    if not sss_ok:
        return result

    pci = 3 * best_nid1 + nid2
    result["detected"] = True
    result["pci"] = pci
    result["nid1"] = best_nid1
    result["subframe"] = best_sf

    # Stage 2 fine CFO polish from PSS->SSS inter-symbol residual phase (when wide CFO enabled).
    if max_cfo_hz > 0.0 and best_z.real > 0.0:
        phi_res = math.atan2(best_z.imag, best_z.real)
        df_res = -phi_res * LTE_RATE_HZ / (2.0 * math.pi * cell_nr.LTE_SYM_LEN)
        if abs(df_res) <= 3_000.0:
            cfo_est += df_res
            result["cfo_hz"] = round(cfo_est, 3)
            sig_corr = apply_cfo_correction(sig_192, cfo_est, LTE_RATE_HZ, use_numpy=use_numpy)

    if decode_mib and best_sf == 0:
        extracted = _extract_lte_pbch_ofdm(sig_corr, pss_idx, pci)
        if extracted is not None:
            eq_syms, nvar = extracted
            mib_res = lte_mib.decode_pbch(eq_syms, pci, noise_var=nvar)
            if mib_res["decoded"]:
                result["mib_decoded"] = True
                result["num_tx_ports"] = mib_res["num_tx_ports"]
                result["tti_phase"] = mib_res["tti_phase"]
                result["mib"] = mib_res["mib"]
    return result


def _nr_pbch_dmrs_seq(pci: int, i_bar_ssb: int) -> list[complex]:
    """3GPP TS 38.211 §7.4.1.4.1 PBCH DMRS length-144 QPSK sequence."""
    c_init = (
        (1 << 11) * (i_bar_ssb + 1) * ((pci // 4) + 1)
        + (1 << 6) * (i_bar_ssb + 1)
        + (pci % 4)
    )
    c = nr_mib.gold_sequence(c_init, 288)
    inv_s2 = 1.0 / math.sqrt(2.0)
    return [
        complex((1 - 2 * c[2 * m]) * inv_s2, (1 - 2 * c[2 * m + 1]) * inv_s2)
        for m in range(144)
    ]


def _nr_deinterleave_il56(bits56: Sequence[int]) -> list[int]:
    """Invert 3GPP TS 38.212 Table 5.3.1.1-1 input-bit interleaver for K=56."""
    out = [0] * nr_mib.POLAR_K
    for i, orig_idx in enumerate(NR_PI_IL_56):
        out[orig_idx] = int(bits56[i]) & 1
    return out


def _nr_interleave_il56(bits56: Sequence[int]) -> list[int]:
    """Apply 3GPP TS 38.212 Table 5.3.1.1-1 input-bit interleaver for K=56."""
    return [int(bits56[orig_idx]) & 1 for orig_idx in NR_PI_IL_56]


def _polar_scl_decode_512_il(
    llrs512: list[float],
    *,
    list_size: int = 8,
) -> dict[str, Any]:
    """CA-SCL Polar decoder (N=512, K=56) with TS 38.212 I_IL=1 CRC-24C de-interleaving."""
    if len(llrs512) != nr_mib.POLAR_N:
        raise ValueError(f"Expected {nr_mib.POLAR_N} LLRs")

    # Reuse nr_mib's exact min-sum butterfly helpers while checking CRC-24C after Pi_IL^-1.
    def _new_path() -> nr_mib._SclPath:
        llrs = [[0.0] * (1 << lvl) for lvl in range(nr_mib.POLAR_N_LOG2 + 1)]
        llrs[nr_mib.POLAR_N_LOG2] = list(llrs512)
        bits = [[0] * nr_mib.POLAR_N for _ in range(nr_mib.POLAR_N_LOG2 + 1)]
        return nr_mib._SclPath(llrs, bits, 0.0, [])

    def _descend_llr(path: nr_mib._SclPath, leaf: int) -> float:
        if leaf == 0:
            for lvl in range(nr_mib.POLAR_N_LOG2 - 1, -1, -1):
                half = 1 << lvl
                parent = path.llrs[lvl + 1]
                child = path.llrs[lvl]
                for i in range(half):
                    child[i] = nr_mib._f_minsum(parent[i], parent[i + half])
            return path.llrs[0][0]
        tz = (leaf & -leaf).bit_length() - 1
        half = 1 << tz
        parent = path.llrs[tz + 1]
        child = path.llrs[tz]
        left_start = leaf - half
        left_bits = path.bits[tz]
        for i in range(half):
            child[i] = nr_mib._g_fn(parent[i], parent[i + half], left_bits[left_start + i])
        for lvl in range(tz - 1, -1, -1):
            half = 1 << lvl
            parent = path.llrs[lvl + 1]
            child = path.llrs[lvl]
            for i in range(half):
                child[i] = nr_mib._f_minsum(parent[i], parent[i + half])
        return path.llrs[0][0]

    def _assign_bit(path: nr_mib._SclPath, leaf: int, bit: int) -> None:
        path.bits[0][leaf] = bit
        lvl = 0
        idx = leaf
        while (idx & 1) == 1 and lvl < nr_mib.POLAR_N_LOG2:
            half = 1 << lvl
            right_start = idx * half
            left_start = right_start - half
            cur_b = path.bits[lvl]
            nxt_b = path.bits[lvl + 1]
            for i in range(half):
                nxt_b[left_start + i] = cur_b[left_start + i] ^ cur_b[right_start + i]
                nxt_b[right_start + i] = cur_b[right_start + i]
            lvl += 1
            idx >>= 1

    paths: list[nr_mib._SclPath] = [_new_path()]
    for leaf in range(nr_mib.POLAR_N):
        if not nr_mib.IS_INFO_512[leaf]:
            for p in paths:
                l_val = _descend_llr(p, leaf)
                if l_val < 0.0:
                    p.pm += -l_val
                _assign_bit(p, leaf, 0)
        else:
            candidates: list[nr_mib._SclPath] = []
            for p in paths:
                l_val = _descend_llr(p, leaf)
                p0 = p.clone()
                if l_val < 0.0:
                    p0.pm += -l_val
                p0.info.append(0)
                _assign_bit(p0, leaf, 0)
                candidates.append(p0)

                p1 = p
                if l_val >= 0.0:
                    p1.pm += l_val
                p1.info.append(1)
                _assign_bit(p1, leaf, 1)
                candidates.append(p1)
            candidates.sort(key=lambda c: c.pm)
            paths = candidates[:list_size]

    paths.sort(key=lambda c: c.pm)
    for rank, p in enumerate(paths):
        de_bits = _nr_deinterleave_il56(p.info)
        if nr_mib.check_crc24c(de_bits):
            return {
                "crc_ok": True,
                "bits56": de_bits,
                "path_rank": rank,
                "pm": round(p.pm, 4),
            }
    return {"crc_ok": False, "bits56": _nr_deinterleave_il56(paths[0].info), "path_rank": None, "pm": round(paths[0].pm, 4)}


def _decode_nr_pbch_3gpp_scrambling(
    symbols: list[complex],
    pci: int,
    i_bar_ssb: int,
    *,
    noise_var: float = 0.25,
    l_max: int = 4,
    list_size: int = 8,
) -> dict[str, Any]:
    """Decode standard 3GPP TS 38.212 §7.1 / TS 38.211 §7.3.3.1 NR PBCH symbols.

    Applies second scrambling at offset ``v * 864``, Polar CA-SCL with
    Table 5.3.1.1-1 input de-interleaving (``I_IL = 1``), TS 38.212 §7.1.2
    selective first descrambling (skipping SFN 2nd/3rd LSBs and half-frame
    bit), and Table 7.1.1-1 ``G_bar`` payload de-interleaving.
    """
    v_idx = (i_bar_ssb & 3) if l_max <= 4 else (i_bar_ssb & 7)
    raw_llrs = nr_mib.qpsk_demap_llr(symbols, noise_var=noise_var)
    c2 = nr_mib.gold_sequence(pci, (v_idx + 1) * nr_mib.PBCH_RATE_MATCH_BITS)
    off2 = v_idx * nr_mib.PBCH_RATE_MATCH_BITS
    llrs864 = [-raw_llrs[i] if c2[off2 + i] else raw_llrs[i] for i in range(nr_mib.PBCH_RATE_MATCH_BITS)]
    llrs512 = nr_mib.rate_dematch_864_to_512(llrs864)
    scl = _polar_scl_decode_512_il(llrs512, list_size=list_size)
    if not scl["crc_ok"]:
        return {"decoded": False, "mib": None}

    a_prime = scl["bits56"][: nr_mib.PBCH_PAYLOAD_BITS]
    g_bar = nr_mib.G_BAR
    skip_set = {g_bar[7], g_bar[8], g_bar[10]} if l_max <= 8 else {
        g_bar[7], g_bar[8], g_bar[10], g_bar[11], g_bar[12], g_bar[13]
    }
    nu = (a_prime[g_bar[7]] << 1) | a_prime[g_bar[8]]
    m_len = 32 - len(skip_set)
    c1 = nr_mib.gold_sequence(pci, (nu + 1) * m_len)
    a_bar = list(a_prime)
    j = 0
    for i in range(32):
        if i not in skip_set:
            a_bar[i] ^= c1[nu * m_len + j]
            j += 1

    a = [0] * 32
    for k, a_idx in enumerate(_NR_TS38212_SFN_INDICES):
        a[a_idx] = a_bar[g_bar[k]]
    a[28] = a_bar[g_bar[10]]
    a[29], a[30], a[31] = a_bar[g_bar[11]], a_bar[g_bar[12]], a_bar[g_bar[13]]
    for k, a_idx in enumerate(_NR_TS38212_OTHER_INDICES):
        a[a_idx] = a_bar[g_bar[14 + k]]

    mib24 = 0
    for b in a[:24]:
        mib24 = (mib24 << 1) | b
    sfn = 0
    for a_idx in _NR_TS38212_SFN_INDICES:
        sfn = (sfn << 1) | a[a_idx]
    pdcch_sib1 = (mib24 >> 3) & 0xFF
    return {
        "decoded": True,
        "mib": {
            "sfn": sfn,
            "scs_common_khz": 30 if a[7] else 15,
            "ssb_subcarrier_offset": (mib24 >> 12) & 0x0F,
            "dmrs_type_a_pos": 3 if a[12] else 2,
            "pdcch_cfg_sib1": pdcch_sib1,
            "control_resource_set_zero": (pdcch_sib1 >> 4) & 0x0F,
            "search_space_zero": pdcch_sib1 & 0x0F,
            "cell_barred": (a[21] == 0),  # TS 38.331: 0=barred, 1=notBarred
            "cell_barred_bit": a[21],
            "intra_freq_reselection": a[22],
            "half_frame": a[28],
            "ssb_idx": i_bar_ssb,
            "mib_hex": f"{mib24:06x}",
            "standard_3gpp_layout": True,
        },
    }


def _extract_and_decode_nr_pbch(
    samples_384: Sequence[complex],
    pss_idx: int,
    pci: int,
) -> dict[str, Any] | None:
    """Extract and decode 432 QPSK NR PBCH symbols (supports both fg_nr_sync and 3GPP DMRS SSB)."""
    stride = cell_nr.NR_SYM_LEN  # 274
    if pss_idx < 0 or pss_idx + 3 * stride + cell_nr.NR_FFT_LEN > len(samples_384):
        return None

    y_syms = {
        s: iq.fft_radix2(list(samples_384[pss_idx + s * stride : pss_idx + s * stride + cell_nr.NR_FFT_LEN]))
        for s in (0, 1, 2, 3)
    }

    # First select the best (k_center, i_bar_ssb) by normalized DMRS correlation (avoids redundant SCL runs).
    best_dmrs: tuple[float, int, int] = (0.0, 120, 0)
    for k_center in (119, 120):
        dmrs_obs: list[complex] = []
        pbch_obs: list[complex] = []
        for s in (1, 2, 3):
            ys = y_syms[s]
            for k_idx in range(240):
                if s == 2 and 48 <= k_idx < 192:
                    continue
                val = ys[_nr_pbch_bin(k_idx, k_center=k_center)]
                if (k_idx % 4) == (pci % 4):
                    dmrs_obs.append(val)
                else:
                    pbch_obs.append(val)
        dmrs_pwr = sum(abs(v) ** 2 for v in dmrs_obs) / max(1, len(dmrs_obs))
        pbch_pwr = sum(abs(v) ** 2 for v in pbch_obs) / max(1, len(pbch_obs))
        if dmrs_pwr <= 0.25 * max(pbch_pwr, 1e-12):
            continue
        obs_norm = sum(abs(v) for v in dmrs_obs)
        for i_ssb in range(8):
            ref_d = _nr_pbch_dmrs_seq(pci, i_ssb)
            c1 = sum(dmrs_obs[m] * ref_d[m].conjugate() for m in range(60))
            c2 = sum(dmrs_obs[m] * ref_d[m].conjugate() for m in range(60, 84))
            c3 = sum(dmrs_obs[m] * ref_d[m].conjugate() for m in range(84, 144))
            sc = (abs(c1) + abs(c2) + abs(c3)) / max(obs_norm, 1e-12)
            if sc > best_dmrs[0]:
                best_dmrs = (sc, k_center, i_ssb)

    if best_dmrs[0] >= 0.40:
        _, k_center, best_i_ssb = best_dmrs
        ref_d = _nr_pbch_dmrs_seq(pci, best_i_ssb)
        eq_syms: list[complex] = []
        dmrs_pos = 0
        for s in (1, 2, 3):
            ys = y_syms[s]
            sym_h: dict[int, complex] = {}
            for k_idx in range(240):
                if s == 2 and 48 <= k_idx < 192:
                    continue
                if (k_idx % 4) == (pci % 4):
                    sym_h[k_idx] = ys[_nr_pbch_bin(k_idx, k_center=k_center)] * ref_d[dmrs_pos].conjugate()
                    dmrs_pos += 1
            pilot_ks = sorted(sym_h)
            for k_idx in range(240):
                if s == 2 and 48 <= k_idx < 192:
                    continue
                if (k_idx % 4) == (pci % 4):
                    continue
                nearest_k = min(pilot_ks, key=lambda pk: abs(pk - k_idx))
                h_val = sym_h[nearest_k]
                den = max(h_val.real * h_val.real + h_val.imag * h_val.imag, 1e-12)
                eq_syms.append((ys[_nr_pbch_bin(k_idx, k_center=k_center)] * h_val.conjugate()) / den)

        dec3 = _decode_nr_pbch_3gpp_scrambling(eq_syms, pci, best_i_ssb, noise_var=0.25)
        if dec3["decoded"]:
            return dec3
        dec_fg = nr_mib.decode_nr_pbch(eq_syms, pci, noise_var=0.25)
        if dec_fg["decoded"]:
            return dec_fg

    # Fallback: PSS-aided equalization matching fg_nr_sync.c (no DMRS pilots).
    nid2 = pci % 3
    y_pss = cell_nr._extract_nr_127_from_fft(y_syms[0], cell_nr.NR_FFT_LEN)
    d_pss = cell_nr.nr_pss_freq_sequence(nid2)
    h_pss = [y_pss[n] * d_pss[n] for n in range(127)]
    h_pow = sum(abs(v) ** 2 for v in h_pss) / 127.0
    diff_sum = sum(
        abs(h_pss[n] - 0.5 * (h_pss[n - 1] + h_pss[n + 1])) ** 2 for n in range(1, 126)
    )
    nvar = max(0.01, min(10.0, (diff_sum / (125.0 * 1.5)) / max(h_pow, 1e-12)))

    eq_syms = []
    for s in (1, 2, 3):
        ys = y_syms[s]
        for k_idx in range(240):
            if s == 2 and 48 <= k_idx < 192:
                continue
            if (k_idx % 4) == (pci % 4):
                continue
            h_n = 0 if k_idx < 57 else (126 if k_idx > 183 else k_idx - 57)
            h_val = h_pss[h_n]
            den = max(h_val.real * h_val.real + h_val.imag * h_val.imag, 1e-12)
            eq_syms.append((ys[_nr_pbch_bin(k_idx, k_center=120)] * h_val.conjugate()) / den)
    return nr_mib.decode_nr_pbch(eq_syms, pci, noise_var=nvar)


def detect_nr_wide_cfo(
    samples: Sequence[complex],
    *,
    sample_rate_hz: float = DEFAULT_S3_RATE_HZ,
    center_offset_hz: float = 0.0,
    max_cfo_hz: float = 60_000.0,
    cfo_step_hz: float | None = None,
    decimator: str = "fir",
    decode_mib: bool = True,
    papr_threshold_db: float | None = None,
    min_corr: float = cell_nr.NR_DEFAULT_MIN_CORR,
    sss_min_score: float = 0.35,
    allow_inter_symbol_phase: bool = True,
    remove_dc: bool = True,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Stage 4 5G NR PSS + SSS + PBCH/MIB decoder with FIR decimation and +/-60 kHz CFO search."""
    eff_step_hz = (3_750.0 if _want_numpy(use_numpy) else 5_000.0) if cfo_step_hz is None else cfo_step_hz
    work = list(samples)
    if remove_dc and work:
        mean_val = sum(work) / len(work)
        work = [z - mean_val for z in work]
    if center_offset_hz != 0.0:
        work = apply_cfo_correction(work, center_offset_hz, sample_rate_hz, use_numpy=use_numpy)

    if decimator == "none" or abs(sample_rate_hz - NR_RATE_HZ) < 1.0:
        sig_384 = work
    elif decimator == "fir":
        if abs(sample_rate_hz - DEFAULT_S3_RATE_HZ) < 1.0:
            sig_384 = fir_decimate_16_to_384(work, use_numpy=use_numpy)
        else:
            raise ValueError(f"FIR NR decimator expects 16 MS/s or 3.84 MS/s, got {sample_rate_hz}")
    elif decimator == "boxcar":
        if abs(sample_rate_hz - DEFAULT_S3_RATE_HZ) < 1.0:
            sig_384 = boxcar_decimate(work, 25, 6)
        else:
            raise ValueError(f"boxcar NR decimator expects 16 MS/s or 3.84 MS/s, got {sample_rate_hz}")
    else:
        raise ValueError(f"unsupported decimator {decimator!r}")

    if papr_threshold_db is None:
        papr_thr = NR_WIDE_PAPR_THRESHOLD_DB if max_cfo_hz > 0.0 else cell_nr.NR_DEFAULT_PAPR_DB
    else:
        papr_thr = papr_threshold_db

    if len(sig_384) < cell_nr.NR_FFT_LEN:
        return {
            "detected": False,
            "pss_detected": False,
            "sss_detected": False,
            "mib_decoded": False,
            "pci": None,
            "nid1": None,
            "nid2": None,
            "cfo_hz": 0.0,
            "decimator": decimator,
            "max_cfo_hz": max_cfo_hz,
            "mib": None,
        }

    pss = _wide_cfo_pss_search(
        sig_384,
        sample_rate_hz=NR_RATE_HZ,
        sym_len=cell_nr.NR_FFT_LEN,
        ref_time_fn=lambda nid2: cell_nr.nr_time_symbol(
            cell_nr.nr_pss_freq_sequence(nid2), cp_len=0, unit_energy=True
        ),
        ref_fft_fn=_get_nr_pss_ref_ffts,
        max_cfo_hz=max_cfo_hz,
        cfo_step_hz=eff_step_hz,
        use_numpy=use_numpy,
    )
    pss_ok = (pss["papr_db"] >= papr_thr) and (pss["corr_mag"] >= min_corr)
    result: dict[str, Any] = {
        "detected": False,
        "pss_detected": pss_ok,
        "sss_detected": False,
        "mib_decoded": False,
        "pci": None,
        "nid1": None,
        "nid2": pss["nid2"],
        "peak_index": pss["peak_index"],
        "cfo_hz": round(pss["cfo_hz"], 3),
        "coarse_cfo_hz": round(pss["coarse_cfo_hz"], 3),
        "pss_corr_mag": round(pss["corr_mag"], 6),
        "pss_papr_db": round(pss["papr_db"], 4),
        "sss_score": 0.0,
        "decimator": decimator,
        "max_cfo_hz": max_cfo_hz,
        "cfo_hypotheses": pss["cfo_hypotheses"],
        "mib": None,
    }
    if not pss_ok:
        return result

    cfo_est = pss["cfo_hz"]
    sig_corr = (
        apply_cfo_correction(sig_384, cfo_est, NR_RATE_HZ, use_numpy=use_numpy)
        if cfo_est != 0.0
        else sig_384
    )

    pss_idx = pss["peak_index"]
    sss_idx = pss_idx + 2 * cell_nr.NR_SYM_LEN
    if sss_idx + cell_nr.NR_FFT_LEN > len(sig_corr):
        return result

    nid2 = int(pss["nid2"])
    y_pss = cell_nr._extract_nr_127_from_fft(
        iq.fft_radix2(sig_corr[pss_idx : pss_idx + cell_nr.NR_FFT_LEN])
    )
    y_sss = cell_nr._extract_nr_127_from_fft(
        iq.fft_radix2(sig_corr[sss_idx : sss_idx + cell_nr.NR_FFT_LEN])
    )
    d_pss = cell_nr.nr_pss_freq_sequence(nid2)
    eq_sss = [y_sss[k] * (y_pss[k] * d_pss[k]).conjugate() for k in range(127)]
    eq_norm = math.sqrt(sum(abs(v) ** 2 for v in eq_sss)) * math.sqrt(127.0)

    want_np = _want_numpy(use_numpy)
    nr_tbl = _get_nr_sss_table(nid2, use_numpy=want_np)
    if want_np:
        eq_arr = _np.asarray(eq_sss, dtype=_np.complex128)
        z_all = nr_tbl @ eq_arr
        metrics = _np.abs(z_all) if allow_inter_symbol_phase else z_all.real
        best_nid1 = int(_np.argmax(metrics))
        best_metric = float(metrics[best_nid1])
        best_z = complex(z_all[best_nid1])
    else:
        best_metric = -1e30
        best_z = 0j
        best_nid1 = 0
        for nid1, cand in enumerate(nr_tbl):
            z_sum = sum(eq_sss[k] * cand[k] for k in range(127))
            metric = abs(z_sum) if allow_inter_symbol_phase else z_sum.real
            if metric > best_metric:
                best_metric = metric
                best_z = z_sum
                best_nid1 = nid1

    sss_score = best_metric / max(eq_norm, 1e-30)
    sss_ok = sss_score >= sss_min_score
    result["sss_score"] = round(sss_score, 6)
    result["sss_detected"] = sss_ok
    if not sss_ok:
        return result

    pci = 3 * best_nid1 + nid2
    result["detected"] = True
    result["pci"] = pci
    result["nid1"] = best_nid1

    # Stage 2 fine CFO polish when inter-symbol phase is small (coherent baseband).
    if max_cfo_hz > 0.0 and best_z.real > 0.0 and abs(best_z.imag) < best_z.real:
        phi_res = math.atan2(best_z.imag, best_z.real)
        df_res = phi_res * NR_RATE_HZ / (2.0 * math.pi * 2 * cell_nr.NR_SYM_LEN)
        if abs(df_res) <= 1_500.0:
            cfo_est += df_res
            result["cfo_hz"] = round(cfo_est, 3)
            sig_corr = apply_cfo_correction(sig_384, cfo_est, NR_RATE_HZ, use_numpy=use_numpy)

    if decode_mib:
        mib_res = _extract_and_decode_nr_pbch(sig_corr, pss_idx, pci)
        if mib_res is not None and mib_res["decoded"]:
            result["mib_decoded"] = True
            result["mib"] = mib_res["mib"]
    return result


# =====================================================================
# Deterministic offline self-test CLI
# =====================================================================


def run_selftest() -> dict[str, Any]:
    """Run deterministic Stage 3 + Stage 4 offline self-tests."""
    cases: list[dict[str, Any]] = []

    # 1. Stage 3 spectrum + IQ8 Q-sign parity on +1 MHz tone @ 16 MS/s.
    n_tone = 1024
    tone = [
        100.0 * cmath.exp(2j * math.pi * (1_000_000.0 / DEFAULT_S3_RATE_HZ) * k)
        for k in range(n_tone)
    ]
    packed = iq8_pack(tone, negate_q=True)
    unpacked = iq8_unpack(packed, negate_q=True)
    sp = compute_raw_fft_psd(unpacked, DEFAULT_S3_RATE_HZ)
    cases.append({
        "case": "iq8_qneg_plus1mhz_tone",
        "ok": abs(sp["peak_freq_hz"] - 1_000_000.0) < 1.0 and sp["snr_db"] > 40.0,
        "peak_freq_hz": sp["peak_freq_hz"],
        "snr_db": round(sp["snr_db"], 2),
    })

    # 2. Stage 3 waterfall + panorama + CFAR + CFO + IQ explorer + noise/spur/clip.
    wf = compute_waterfall(unpacked, DEFAULT_S3_RATE_HZ, fft_size=256)
    cfar = detect_signals_cfar(sp["freqs_hz"], sp["psd_linear"])
    cfo = estimate_cfo(unpacked, DEFAULT_S3_RATE_HZ, mode="tone")
    iqe = analyze_iq_explorer(unpacked, DEFAULT_S3_RATE_HZ)
    nsc = analyze_noise_spur_clipping(unpacked, DEFAULT_S3_RATE_HZ, fft_size=256)
    pano = stitch_panorama([
        {"center_freq_hz": 2_136e6, "sample_rate_hz": 16e6, "samples": unpacked},
        {"center_freq_hz": 2_144e6, "sample_rate_hz": 16e6, "samples": unpacked},
    ])
    cases.append({
        "case": "stage3_primitives_smoke",
        "ok": (
            wf["frame_count"] >= 4
            and len(cfar["detections"]) >= 1
            and abs(cfar["detections"][0]["freq_hz"] - 1_000_000.0) < 1.0
            and abs(cfo["total_cfo_hz"] - 1_000_000.0) < 50.0
            and abs(iqe["iq_gain_imbalance_db"]) < 0.2
            and nsc["clipping_pct"] == 0.0
            and pano["span_hz"] > 18e6
        ),
        "wf_frames": wf["frame_count"],
        "cfar_hits": len(cfar["detections"]),
        "cfo_est_hz": round(cfo["total_cfo_hz"], 2),
        "pano_span_mhz": round(pano["span_hz"] / 1e6, 2),
    })

    # 3. Stage 4 LTE wide-CFO (+45 kHz, 10 dB in-band SNR, 16,380 samples) FIR vs boxcar+0CFO.
    burst_lte = synthesize_lte_burst_16msps(
        149, snr_db=10.0, cfo_hz=45_000.0, sfn=348, dl_bw_mhz=10.0, seed=11
    )
    leg_lte = detect_lte_wide_cfo(burst_lte["samples"], decimator="boxcar", max_cfo_hz=0.0)
    new_lte = detect_lte_wide_cfo(burst_lte["samples"], decimator="fir", max_cfo_hz=60_000.0)
    cases.append({
        "case": "stage4_lte_45khz_cfo_fir_vs_legacy",
        "ok": (
            (leg_lte["pci"] != 149)
            and (not leg_lte["mib_decoded"])
            and new_lte["detected"]
            and new_lte["pci"] == 149
            and new_lte["mib_decoded"]
            and new_lte["mib"]["sfn"] == 348
            and new_lte["mib"]["dl_bw_mhz"] == 10.0
            and abs(new_lte["cfo_hz"] - 45_000.0) < 500.0
        ),
        "legacy_detected": leg_lte["detected"],
        "legacy_pci": leg_lte["pci"],
        "new_pci": new_lte["pci"],
        "new_sfn": new_lte["mib"]["sfn"] if new_lte["mib"] else None,
        "new_cfo_hz": new_lte["cfo_hz"],
    })

    # 4. Stage 4 NR wide-CFO (-45 kHz, 10 dB in-band SNR, 16,380 samples).
    burst_nr = synthesize_nr_burst_16msps(
        507, snr_db=10.0, cfo_hz=-45_000.0, sfn=612, seed=17
    )
    new_nr = detect_nr_wide_cfo(burst_nr["samples"], decimator="fir", max_cfo_hz=60_000.0)
    cases.append({
        "case": "stage4_nr_m45khz_cfo_fir",
        "ok": (
            new_nr["detected"]
            and new_nr["pci"] == 507
            and new_nr["mib_decoded"]
            and new_nr["mib"]["sfn"] == 612
            and abs(new_nr["cfo_hz"] - (-45_000.0)) < 500.0
        ),
        "new_pci": new_nr["pci"],
        "new_sfn": new_nr["mib"]["sfn"] if new_nr["mib"] else None,
        "new_cfo_hz": new_nr["cfo_hz"],
    })

    # 5. Negative control (pure AWGN at 16 MS/s).
    awgn = synthesize_lte_burst_16msps(None, seed=99)
    neg = detect_lte_wide_cfo(awgn["samples"], decimator="fir", max_cfo_hz=60_000.0)
    cases.append({
        "case": "stage4_awgn_negative_control",
        "ok": (not neg["pss_detected"]) and (not neg["mib_decoded"]),
        "pss_detected": neg["pss_detected"],
        "pss_papr_db": neg["pss_papr_db"],
    })

    return {
        "schema": "fg-sdr-signal-analysis-selftest-v1",
        "has_numpy": HAS_NUMPY,
        "passed": all(c["ok"] for c in cases),
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="Run deterministic Stage 3 + Stage 4 self-test and emit JSON",
    )
    args = parser.parse_args(argv)
    if args.selftest:
        report = run_selftest()
        print(json.dumps(report, indent=2))
        return 0 if report["passed"] else 1
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
