#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Clean-room offline benchmark harness (B1-B4) for Stage 3/4 SDR DSP vs Space Observatory.

Original FlipperGotchi benchmark runner (LicenseRef-MITNC-1.0). Zero GPLv3 code
is copied or imported into this repository: when an external read-only checkout
of ``Keven-Crick/esp32-space-observatory`` exists at ``--space-obs-dir``
(default ``C:\\fg\\space-observatory``), its compiled decoders are invoked
strictly as black-box subprocesses on sample files, and binary ``FSB1`` test
fixtures are exchanged exclusively through the publicly documented container
format in ``samples/README.md``.

When ``--space-obs-dir`` is absent (for example in CI or on a clean clone),
upstream comparison steps in B1 and B4 skip gracefully with an explicit status
notice instead of failing.

Usage:
    python -B tools/run_space_obs_benchmark.py --json-out tmp/space_obs_bench.json
    python -B tools/run_space_obs_benchmark.py --quick
"""

from __future__ import annotations

import argparse
import cmath
import json
import math
import os
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_DIR = REPO_ROOT / "analysis"
TOOLS_DIR = REPO_ROOT / "tools"
for _p in (str(ANALYSIS_DIR), str(TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import cell_nr_vectors as cell_nr  # noqa: E402
import esp_sdr_iq as iq  # noqa: E402
import espsdr_probe as probe  # noqa: E402
import lte_mib_vectors as lte_mib  # noqa: E402
import lte_pss_vectors as lte_pss  # noqa: E402
import nr_mib_vectors as nr_mib  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402

try:
    import numpy as _np  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - stdlib-only CI path
    _np = None

EXPECTED_UPSTREAM_SHA = "98ee134872ca3ba3571f590fac893993c30dae36"
DEFAULT_SPACE_OBS_DIR = Path(r"C:\fg\space-observatory")

B3_SNRS_DB: tuple[float, ...] = (-6.0, -3.0, 0.0, 3.0, 6.0, 10.0, 20.0)
B3_CFOS_HZ: tuple[float, ...] = (
    0.0,
    -1_500.0,
    1_500.0,
    -5_000.0,
    5_000.0,
    -15_000.0,
    15_000.0,
    -30_000.0,
    30_000.0,
    -60_000.0,
    60_000.0,
)
B3_NR_CFOS_HZ: tuple[float, ...] = (
    0.0,
    -5_000.0,
    5_000.0,
    -15_000.0,
    15_000.0,
    -30_000.0,
    30_000.0,
    -60_000.0,
    60_000.0,
)


# =====================================================================
# Clean-room FSB1 black-box container reader / writer (from samples/README.md)
# =====================================================================


def unpack_fsb1_nibbles(payload: bytes) -> list[complex]:
    """Unpack 4-bit signed ``(I_low, -Q_high)`` mirrored bytes into ``I + jQ``."""
    if _np is not None:
        b = _np.frombuffer(payload, dtype=_np.uint8)
        i4 = (b & 0x0F).astype(_np.int8)
        i4 = _np.where(i4 >= 8, i4 - 16, i4).astype(_np.float64)
        q4 = ((b >> 4) & 0x0F).astype(_np.int8)
        q4 = _np.where(q4 >= 8, q4 - 16, q4).astype(_np.float64)
        z = i4 - 1j * q4
        return z.tolist()
    out: list[complex] = []
    for byte in payload:
        i_val = byte & 0x0F
        if i_val >= 8:
            i_val -= 16
        q_val = (byte >> 4) & 0x0F
        if q_val >= 8:
            q_val -= 16
        out.append(complex(float(i_val), float(-q_val)))
    return out


def pack_fsb1_nibbles(samples: Sequence[complex], *, scale: float | None = None) -> bytes:
    """Pack complex samples into 4-bit signed ``(I_low, -Q_high)`` mirrored bytes."""
    if _np is not None:
        arr = _np.asarray(samples, dtype=_np.complex128)
        if scale is None:
            peak = float(max(_np.max(_np.abs(arr.real)), _np.max(_np.abs(arr.imag)), 1e-12))
            scale = 6.0 / peak
        iv = _np.clip(_np.rint(arr.real * scale), -8, 7).astype(_np.int16) & 0x0F
        nqv = _np.clip(_np.rint(-arr.imag * scale), -8, 7).astype(_np.int16) & 0x0F
        return (iv | (nqv << 4)).astype(_np.uint8).tobytes()
    if scale is None:
        peak = max((max(abs(z.real), abs(z.imag)) for z in samples), default=1.0)
        scale = 6.0 / max(peak, 1e-12)
    out = bytearray(len(samples))
    for idx, z in enumerate(samples):
        iv = int(round(z.real * scale))
        nqv = int(round(-z.imag * scale))
        iv = max(-8, min(7, iv))
        nqv = max(-8, min(7, nqv))
        out[idx] = (iv & 0x0F) | ((nqv & 0x0F) << 4)
    return bytes(out)


def read_fsb1_file(path: Path, *, max_snapshots: int | None = None) -> list[dict[str, Any]]:
    """Parse an ``FSB1`` snapshot recording per the format documented in ``samples/README.md``."""
    raw = path.read_bytes()
    pos = 0
    snaps: list[dict[str, Any]] = []
    while pos < len(raw):
        if raw[pos : pos + 1] != b"F":
            raise ValueError(f"Expected 'F' record marker at offset {pos} in {path}")
        rec_len = struct.unpack_from("<I", raw, pos + 1)[0]
        host_ts = struct.unpack_from("<d", raw, pos + 5)[0]
        frame = raw[pos + 13 : pos + 5 + rec_len]
        if frame[:4] != b"FSB1" or len(frame) < 56:
            raise ValueError(f"Invalid FSB1 frame at offset {pos} in {path}")
        crc_rx = struct.unpack_from("<I", frame, len(frame) - 4)[0]
        crc_calc = zlib.crc32(frame[:-4]) & 0xFFFFFFFF
        if crc_rx != crc_calc:
            raise ValueError(f"FSB1 CRC32 mismatch at snap {len(snaps)}")
        seq = struct.unpack_from("<I", frame, 4)[0]
        cycles_160m = struct.unpack_from("<Q", frame, 8)[0]
        time_us = struct.unpack_from("<Q", frame, 16)[0]
        samples_n, lo_mhz = struct.unpack_from("<HH", frame, 32)
        payload = frame[52:-4]
        snaps.append({
            "seq": seq,
            "host_ts": host_ts,
            "cycles_160m": cycles_160m,
            "time_us": time_us,
            "samples_count": samples_n,
            "lo_mhz": lo_mhz,
            "samples": unpack_fsb1_nibbles(payload),
        })
        pos += 5 + rec_len
        if max_snapshots is not None and len(snaps) >= max_snapshots:
            break
    return snaps


def write_fsb1_file(
    path: Path,
    snapshots: Sequence[dict[str, Any]],
    *,
    lo_mhz: int = 2140,
    gain: int = 75,
) -> Path:
    """Write a synthetic ``FSB1`` snapshot recording per ``samples/README.md`` for B4 testing."""
    buf = bytearray()
    for idx, snap in enumerate(snapshots):
        payload = snap["payload"]
        n_samp = len(payload)
        time_us = int(snap["time_us"])
        cycles_160m = int(snap.get("cycles_160m", time_us * 160))
        host_ts = float(snap.get("host_ts", 1_893_456_000.0 + time_us * 1e-6))
        hdr = struct.pack(
            "<4sIQQIIHHBBBB8sI",
            b"FSB1",
            idx,
            cycles_160m,
            time_us,
            163_840,
            idx,
            n_samp,
            lo_mhz,
            6,  # 16 MS/s rate code
            4,  # 4-bit signed components
            0,
            gain,
            b"\x00" * 8,
            n_samp,
        )
        assert len(hdr) == 52
        body = hdr + payload
        crc = struct.pack("<I", zlib.crc32(body) & 0xFFFFFFFF)
        frame = body + crc
        rec_len = 8 + len(frame)
        buf.extend(b"F")
        buf.extend(struct.pack("<Id", rec_len, host_ts))
        buf.extend(frame)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(buf))
    return path


# =====================================================================
# Black-box upstream subprocess runner (graceful skip when absent)
# =====================================================================


def _win_to_wsl_path(p: Path) -> str:
    s = str(p.resolve())
    if len(s) >= 2 and s[1] == ":":
        drive = s[0].lower()
        rest = s[2:].replace("\\", "/")
        return f"/mnt/{drive}{rest}"
    return s.replace("\\", "/")


def _run_upstream_cmd(
    space_obs_dir: Path,
    rel_cmd: list[str],
    *,
    timeout_s: float = 90.0,
) -> dict[str, Any]:
    """Run an upstream decoder CLI as a read-only black-box subprocess."""
    decoders_dir = space_obs_dir / "decoders"
    if not decoders_dir.is_dir():
        return {"ok": False, "error": f"decoders directory missing under {space_obs_dir}"}

    # Prefer native execution on POSIX; on Windows use WSL if compiled Linux binaries exist.
    use_wsl = os.name == "nt"
    if use_wsl:
        if shutil.which("wsl") is None:
            return {"ok": False, "error": "wsl not available on Windows host to run upstream C decoders"}
        wsl_cwd = _win_to_wsl_path(decoders_dir)
        quoted = " ".join(_sh_quote(arg) for arg in rel_cmd)
        full_cmd = ["wsl", "bash", "-lc", f"cd {_sh_quote(wsl_cwd)} && {quoted}"]
    else:
        full_cmd = rel_cmd

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            full_cmd,
            cwd=None if use_wsl else str(decoders_dir),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except Exception as exc:  # pragma: no cover
        return {"ok": False, "error": str(exc)}

    elapsed = time.perf_counter() - t0
    stdout = proc.stdout.strip()
    parsed_json: Any = None
    if stdout:
        # Upstream CLIs emit one JSON object per stdout line (or single object).
        try:
            parsed_json = json.loads(stdout)
        except json.JSONDecodeError:
            for line in reversed(stdout.splitlines()):
                line = line.strip()
                if line.startswith("{") and line.endswith("}"):
                    try:
                        parsed_json = json.loads(line)
                        break
                    except json.JSONDecodeError:
                        continue
    return {
        "ok": proc.returncode == 0 and parsed_json is not None,
        "returncode": proc.returncode,
        "elapsed_s": round(elapsed, 3),
        "json": parsed_json,
        "stderr": proc.stderr.strip()[:400],
    }


def _sh_quote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


def _check_upstream_checkout(space_obs_dir: Path | None) -> dict[str, Any]:
    if space_obs_dir is None or not space_obs_dir.is_dir():
        return {
            "available": False,
            "status": "skipped_upstream_absent",
            "reason": f"external checkout not present at {space_obs_dir}",
        }
    sha = None
    try:
        proc = subprocess.run(
            ["git", "-C", str(space_obs_dir), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        sha = proc.stdout.strip()
    except Exception:
        sha = None
    return {
        "available": True,
        "status": "available",
        "dir": str(space_obs_dir),
        "head_sha": sha,
        "pinned_sha_match": (sha == EXPECTED_UPSTREAM_SHA),
    }


# =====================================================================
# B1: Baseline parity (own 4 vector selftests + upstream sample fixtures)
# =====================================================================


def run_b1(space_obs_dir: Path | None) -> dict[str, Any]:
    """Run B1 baseline parity: own 4 clean-room vector suites + upstream sample fixtures."""
    own_suites: dict[str, Any] = {}
    for name, mod in (
        ("lte_pss_vectors", lte_pss),
        ("cell_nr_vectors", cell_nr),
        ("lte_mib_vectors", lte_mib),
        ("nr_mib_vectors", nr_mib),
        ("sdr_signal_analysis", sdr),
    ):
        rep = mod.run_selftest()
        cases = rep.get("cases", [])
        own_suites[name] = {
            "schema": rep.get("schema"),
            "passed": bool(rep.get("passed")),
            "cases_passed": sum(1 for c in cases if c.get("ok")),
            "cases_total": len(cases),
        }

    up_info = _check_upstream_checkout(space_obs_dir)
    upstream_results: dict[str, Any] = {"checkout": up_info, "fixtures": {}}
    if not up_info["available"]:
        upstream_results["status"] = "skipped_upstream_absent"
        return {
            "stage": "B1",
            "own_selftests": own_suites,
            "own_all_passed": all(v["passed"] for v in own_suites.values()),
            "upstream": upstream_results,
        }

    assert space_obs_dir is not None
    # Run black-box upstream CLIs documented in decoders/README.md.
    runs = {
        "d2c_1997": ["./c6_live_det", "../samples/d2c_1997.bin", "2.5"],
        "lte_2140_band_det": ["./c6_band_det", "lte", "../samples/lte_2140.bin", "2140", "2.5"],
        "lte_2140_tower_sib1": ["./tower_sib1", "../samples/lte_2140.bin", "2140", "2.5"],
        "nr_2140_sync": ["./nr_sync", "../samples/nr_2140.bin", "2140", "2.5", "15"],
        "nr_2140_decode": [
            "python3",
            "nr/nr_decode.py",
            "../samples/nr_2140.bin",
            "2141.05",
            "15",
            "123",
            "--ppm",
            "2.5",
        ],
        "ble_2404": ["./c6_band_det", "ble", "../samples/ble_2404.bin", "2404", "37"],
    }
    for key, cmd in runs.items():
        res = _run_upstream_cmd(space_obs_dir, cmd)
        summary: dict[str, Any] = {
            "ok": res["ok"],
            "elapsed_s": res.get("elapsed_s"),
        }
        j = res.get("json")
        if isinstance(j, dict):
            summary["snapshots"] = j.get("snapshots")
            if key == "d2c_1997":
                summary["ppm"] = j.get("ppm")
                summary["cells"] = [
                    {
                        "pci": c.get("pci"),
                        "sfn": c.get("frame_number"),
                        "rb": c.get("rb"),
                        "bw_mhz": round((c.get("rb") or 0) * 0.2, 1),
                        "ports": c.get("ports"),
                        "doppler_hz": c.get("doppler_hz"),
                        "drift_hz_s": c.get("drift_hz_s"),
                        "pss_sigma": c.get("pss_sigma"),
                        "mib_sigma": c.get("mib_sigma"),
                    }
                    for c in j.get("cells", [])
                ]
            elif key == "lte_2140_band_det":
                summary["cells"] = [
                    {
                        "fc_mhz": c.get("fc_mhz"),
                        "pci": c.get("pci"),
                        "sfn": c.get("frame_number"),
                        "bw_mhz": c.get("bw_mhz"),
                        "rb": c.get("rb"),
                        "ports": c.get("ports"),
                        "clock_ppm": c.get("clock_ppm"),
                        "snr_db": c.get("snr_db"),
                        "pss_sigma": c.get("pss_sigma"),
                        "mib_sigma": c.get("mib_sigma"),
                        "looks": c.get("looks"),
                    }
                    for c in j.get("cells", [])
                ]
            elif key == "lte_2140_tower_sib1":
                summary["cells"] = [
                    {
                        "fc_mhz": c.get("fc_mhz"),
                        "pci": c.get("pci"),
                        "bw_mhz": c.get("bw_mhz"),
                        "ports": c.get("ports"),
                        "clock_ppm": c.get("clock_ppm"),
                        "mib_sigma": c.get("mib_sigma"),
                        "plmns": c.get("plmns"),
                        "tac": c.get("tac"),
                        "enb_id": c.get("enb_id"),
                    }
                    for c in j.get("cells", [])
                ]
            elif key == "nr_2140_sync":
                summary["cells"] = [
                    {
                        "fc_mhz": c.get("fc_mhz"),
                        "pci": c.get("pci"),
                        "scs_khz": c.get("scs_khz"),
                        "snr_db": c.get("snr_db"),
                        "sss_sigma": c.get("sss_sigma"),
                        "pss_looks": c.get("pss_looks"),
                    }
                    for c in j.get("cells", [])
                ]
            elif key == "nr_2140_decode":
                summary["cells"] = [
                    {
                        "pci": c.get("pci"),
                        "mib_blocks": c.get("mib_blocks"),
                        "snr_db": c.get("snr_db"),
                        "mib": c.get("mib"),
                    }
                    for c in j.get("cells", [])
                ]
            elif key == "ble_2404":
                summary["channel"] = j.get("channel")
                summary["sync"] = j.get("sync")
                summary["crc_ok"] = j.get("crc_ok")
        else:
            summary["error"] = res.get("error") or res.get("stderr")
        upstream_results["fixtures"][key] = summary

    upstream_results["status"] = (
        "passed" if all(v.get("ok") for v in upstream_results["fixtures"].values()) else "partial"
    )
    return {
        "stage": "B1",
        "own_selftests": own_suites,
        "own_all_passed": all(v["passed"] for v in own_suites.values()),
        "upstream": upstream_results,
    }


# =====================================================================
# B2: IQ8 (I, -Q) Q-sign & PSD parity (< 1e-10) check on +1 MHz tone
# =====================================================================


def run_b2(space_obs_dir: Path | None) -> dict[str, Any]:
    """Verify IQ8 (I, -Q) Q-sign polarity and < 1e-10 PSD parity vs ``esp_sdr_iq.py``."""
    fs = sdr.DEFAULT_S3_RATE_HZ
    tone_hz = 1_000_000.0
    n_fft = 4096
    tone = [
        100.0 * cmath.exp(2j * math.pi * (tone_hz / fs) * k)
        for k in range(n_fft)
    ]

    # 1. Pack using FlipperGotchi fg_dsp_pack_iq8 convention: signed int8 (I, -Q).
    wire_bytes = sdr.iq8_pack(tone, negate_q=True)
    # 2. Decode through tools/espsdr_probe.decode_cap16 AND sdr.iq8_unpack.
    cap16_pairs = probe.decode_cap16(wire_bytes)
    unpacked_sdr = sdr.iq8_unpack(wire_bytes, negate_q=True)
    pair_exact_match = all(
        (int(z.real) == p[0] and int(z.imag) == p[1])
        for z, p in zip(unpacked_sdr, cap16_pairs)
    )

    # 3. Direct PSD parity between esp_sdr_iq.fft_radix2 and sdr.compute_raw_fft_psd / compute_spectrum.
    mean_i = sum(i for i, _ in cap16_pairs) / n_fft
    mean_q = sum(q for _, q in cap16_pairs) / n_fft
    ref_fft = iq.fft_radix2([(i - mean_i) + 1j * (q - mean_q) for i, q in cap16_pairs])
    ref_pwr_unshifted = [abs(x) ** 2 for x in ref_fft]
    ref_db_unshifted = [10.0 * math.log10(v + 1e-9) for v in ref_pwr_unshifted]

    raw_psd = sdr.compute_raw_fft_psd(unpacked_sdr, fs, remove_dc=True, use_numpy=False)
    spec_rect = sdr.compute_spectrum(
        unpacked_sdr,
        fs,
        fft_size=n_fft,
        overlap=0.0,
        window="rect",
        remove_dc=True,
        normalize="raw_fft_power",
        use_numpy=False,
    )
    raw_db = [10.0 * math.log10(v + 1e-9) for v in raw_psd["psd_linear_unshifted"]]
    rect_db = [10.0 * math.log10(v + 1e-9) for v in spec_rect["psd_linear_unshifted"]]

    max_diff_raw_stdlib = max(abs(a - b) for a, b in zip(ref_db_unshifted, raw_db))
    max_diff_rect_stdlib = max(abs(a - b) for a, b in zip(ref_db_unshifted, rect_db))

    max_diff_numpy_db: float | None = None
    max_rel_linear_numpy: float | None = None
    if sdr.HAS_NUMPY:
        raw_psd_np = sdr.compute_raw_fft_psd(unpacked_sdr, fs, remove_dc=True, use_numpy=True)
        np_lin = raw_psd_np["psd_linear_unshifted"]
        peak_ref = max(ref_pwr_unshifted)
        max_rel_linear_numpy = max(
            abs(a - b) / max(peak_ref, 1e-30) for a, b in zip(ref_pwr_unshifted, np_lin)
        )
        np_db = [10.0 * math.log10(v + 1e-9) for v in np_lin]
        max_diff_numpy_db = max(abs(a - b) for a, b in zip(ref_db_unshifted, np_db))

    # Also check esp_sdr_iq.iq_burst_spectrum band contrast parity on same decoded tone.
    iq_stats = iq.iq_burst_spectrum(
        [cap16_pairs], fs, passband_mhz=2.0, stopband_low_mhz=4.0, stopband_high_mhz=7.0
    )

    # 4. Check FSB1 4-bit (I, -Q) mirrored nibble round-trip on same +1 MHz tone.
    fsb1_bytes = pack_fsb1_nibbles(tone)
    fsb1_unpacked = unpack_fsb1_nibbles(fsb1_bytes)
    fsb1_psd = sdr.compute_raw_fft_psd(fsb1_unpacked, fs, remove_dc=True)

    # 5. Check negative polarity proof: failing to negate Q flips +1 MHz -> -1 MHz.
    wrong_q = sdr.iq8_unpack(wire_bytes, negate_q=False)
    wrong_psd = sdr.compute_raw_fft_psd(wrong_q, fs, remove_dc=True)

    # 6. Optional upstream fixture spectral polarity check if checkout is present.
    upstream_polarity: dict[str, Any] = {"status": "skipped_upstream_absent"}
    if space_obs_dir is not None and (space_obs_dir / "samples" / "d2c_1997.bin").is_file():
        d2c_snaps = read_fsb1_file(space_obs_dir / "samples" / "d2c_1997.bin", max_snapshots=20)
        psd_acc = [0.0] * 1024
        for sn in d2c_snaps:
            sp = sdr.compute_spectrum(sn["samples"], fs, fft_size=1024, window="hann")
            for k, v in enumerate(sp["psd_linear"]):
                psd_acc[k] += v / len(d2c_snaps)
        freqs_1k = sdr.fft_freqs_shifted(1024, fs)
        p_neg = statistics.fmean(psd_acc[k] for k, f in enumerate(freqs_1k) if -5.5e6 <= f <= -3.5e6)
        p_pos = statistics.fmean(psd_acc[k] for k, f in enumerate(freqs_1k) if 3.5e6 <= f <= 5.5e6)
        upstream_polarity = {
            "status": "checked",
            "fixture": "d2c_1997.bin",
            "expected_carrier_offset_mhz": -4.5,
            "band_power_neg4p5_minus_pos4p5_db": round(10.0 * math.log10(p_neg / max(p_pos, 1e-18)), 3),
            "polarity_ok": p_neg > p_pos,
        }

    psd_parity_max = max(
        max_diff_raw_stdlib,
        max_diff_rect_stdlib,
        0.0 if max_rel_linear_numpy is None else max_rel_linear_numpy,
    )
    passed = (
        pair_exact_match
        and abs(raw_psd["peak_freq_hz"] - tone_hz) < 1.0
        and abs(fsb1_psd["peak_freq_hz"] - tone_hz) < 1.0
        and abs(wrong_psd["peak_freq_hz"] - (-tone_hz)) < 1.0
        and psd_parity_max < 1e-10
        and (upstream_polarity.get("polarity_ok", True))
    )
    return {
        "stage": "B2",
        "passed": passed,
        "tone_hz": tone_hz,
        "sample_rate_hz": fs,
        "fft_size": n_fft,
        "cap16_unpack_exact_match": pair_exact_match,
        "iq8_qneg_peak_freq_hz": raw_psd["peak_freq_hz"],
        "iq8_wrong_sign_peak_freq_hz": wrong_psd["peak_freq_hz"],
        "fsb1_4bit_peak_freq_hz": fsb1_psd["peak_freq_hz"],
        "fsb1_4bit_snr_db": round(fsb1_psd["snr_db"], 2),
        "psd_parity_max_diff_db_stdlib": max_diff_raw_stdlib,
        "psd_parity_max_diff_db_rect": max_diff_rect_stdlib,
        "psd_parity_max_rel_linear_numpy": max_rel_linear_numpy,
        "psd_parity_max_diff_db_numpy_zero_floor": max_diff_numpy_db,
        "psd_parity_threshold": 1e-10,
        "esp_sdr_iq_contrast_db": iq_stats["snr_contrast_db"],
        "upstream_polarity": upstream_polarity,
    }


# =====================================================================
# B3: Controlled 16,380-sample 16 MS/s sweep + AWGN/CW negative controls
# =====================================================================


def run_b3(
    *,
    trials_per_cell: int = 3,
    nr_trials_per_cell: int = 2,
    neg_trials: int = 200,
    quick: bool = False,
) -> dict[str, Any]:
    """Run controlled B3 sweep on identical 16,380-sample 16 MS/s IQ8 bursts."""
    snrs = (-3.0, 10.0) if quick else B3_SNRS_DB
    cfos = (0.0, 15_000.0, 60_000.0) if quick else B3_CFOS_HZ
    nr_snrs = (0.0, 10.0) if quick else B3_SNRS_DB
    nr_cfos = (0.0, 30_000.0, 60_000.0) if quick else B3_NR_CFOS_HZ
    if quick:
        trials_per_cell = 1
        nr_trials_per_cell = 1
        neg_trials = 10

    modes = (
        ("legacy_boxcar_0cfo", "boxcar", 0.0),
        ("boxcar_wide_cfo", "boxcar", 60_000.0),
        ("fir_0cfo", "fir", 0.0),
        ("fir_wide_cfo", "fir", 60_000.0),
    )

    lte_cells: list[dict[str, Any]] = []
    agg_lte: dict[str, dict[str, Any]] = {
        name: {
            "total": 0,
            "pss_hits": 0,
            "pci_ok": 0,
            "mib_ok": 0,
            "cfo_errs_hz": [],
            "by_snr": {str(s): {"total": 0, "pss": 0, "pci": 0, "mib": 0} for s in snrs},
            "by_abs_cfo": {},
        }
        for name, _, _ in modes
    }

    t0 = time.perf_counter()
    trial_idx = 0
    for snr_db in snrs:
        for cfo_hz in cfos:
            abs_cfo_key = str(int(abs(cfo_hz)))
            for name, _, _ in modes:
                agg_lte[name]["by_abs_cfo"].setdefault(
                    abs_cfo_key, {"total": 0, "pss": 0, "pci": 0, "mib": 0}
                )
            cell_rec: dict[str, Any] = {
                "snr_db": snr_db,
                "cfo_hz": cfo_hz,
                "trials": trials_per_cell,
                "modes": {},
            }
            mode_counts = {name: {"pss": 0, "pci": 0, "mib": 0, "cfo_errs": []} for name, _, _ in modes}

            for rep in range(trials_per_cell):
                trial_idx += 1
                pci = (149 + 37 * trial_idx) % 504
                sfn = (348 + 4 * trial_idx + (trial_idx % 4)) % 1024
                bw = (5.0, 10.0, 15.0, 20.0)[trial_idx % 4]
                burst = sdr.synthesize_lte_burst_16msps(
                    pci,
                    total_samples=sdr.DEFAULT_S3_BURST_SAMPLES,
                    snr_db=snr_db,
                    cfo_hz=cfo_hz,
                    subframe=0,
                    include_pbch=True,
                    dl_bw_mhz=bw,
                    sfn=sfn,
                    num_tx_ports=1,
                    seed=10_000 + trial_idx,
                    quantize_iq8=True,
                )
                samples = burst["samples"]
                dec_cache = {
                    "boxcar": sdr.boxcar_decimate(samples, 25, 3),
                    "fir": sdr.fir_decimate_16_to_192(samples),
                }
                for name, dec_kind, max_cfo in modes:
                    res = sdr.detect_lte_wide_cfo(
                        dec_cache[dec_kind],
                        sample_rate_hz=sdr.LTE_RATE_HZ,
                        max_cfo_hz=max_cfo,
                        decimator="none",
                        decode_mib=True,
                    )
                    pss_hit = bool(res["pss_detected"])
                    pci_hit = bool(res["detected"] and res["pci"] == pci and res["subframe"] == 0)
                    mib_hit = bool(
                        pci_hit
                        and res["mib_decoded"]
                        and res["mib"] is not None
                        and res["mib"]["sfn"] == sfn
                        and res["mib"]["dl_bw_mhz"] == bw
                    )
                    mc = mode_counts[name]
                    a = agg_lte[name]
                    a["total"] += 1
                    a["by_snr"][str(snr_db)]["total"] += 1
                    a["by_abs_cfo"][abs_cfo_key]["total"] += 1
                    if pss_hit:
                        mc["pss"] += 1
                        a["pss_hits"] += 1
                        a["by_snr"][str(snr_db)]["pss"] += 1
                        a["by_abs_cfo"][abs_cfo_key]["pss"] += 1
                    if pci_hit:
                        mc["pci"] += 1
                        a["pci_ok"] += 1
                        a["by_snr"][str(snr_db)]["pci"] += 1
                        a["by_abs_cfo"][abs_cfo_key]["pci"] += 1
                        err = abs(float(res["cfo_hz"]) - cfo_hz)
                        mc["cfo_errs"].append(err)
                        a["cfo_errs_hz"].append(err)
                    if mib_hit:
                        mc["mib"] += 1
                        a["mib_ok"] += 1
                        a["by_snr"][str(snr_db)]["mib"] += 1
                        a["by_abs_cfo"][abs_cfo_key]["mib"] += 1

            for name, _, _ in modes:
                mc = mode_counts[name]
                cell_rec["modes"][name] = {
                    "pss_rate": round(mc["pss"] / trials_per_cell, 4),
                    "pci_rate": round(mc["pci"] / trials_per_cell, 4),
                    "mib_rate": round(mc["mib"] / trials_per_cell, 4),
                    "median_cfo_err_hz": round(statistics.median(mc["cfo_errs"]), 2)
                    if mc["cfo_errs"]
                    else None,
                }
            lte_cells.append(cell_rec)

    lte_summary: dict[str, Any] = {}
    for name, _, _ in modes:
        a = agg_lte[name]
        tot = max(1, a["total"])
        errs = a["cfo_errs_hz"]
        lte_summary[name] = {
            "total_bursts": a["total"],
            "pss_rate": round(a["pss_hits"] / tot, 4),
            "pci_rate": round(a["pci_ok"] / tot, 4),
            "mib_rate": round(a["mib_ok"] / tot, 4),
            "median_cfo_err_hz": round(statistics.median(errs), 2) if errs else None,
            "p95_cfo_err_hz": round(sorted(errs)[int(0.95 * (len(errs) - 1))], 2) if errs else None,
            "by_snr": {
                k: {
                    "total": v["total"],
                    "pss_rate": round(v["pss"] / max(1, v["total"]), 4),
                    "pci_rate": round(v["pci"] / max(1, v["total"]), 4),
                    "mib_rate": round(v["mib"] / max(1, v["total"]), 4),
                }
                for k, v in a["by_snr"].items()
            },
            "by_abs_cfo": {
                k: {
                    "total": v["total"],
                    "pss_rate": round(v["pss"] / max(1, v["total"]), 4),
                    "pci_rate": round(v["pci"] / max(1, v["total"]), 4),
                    "mib_rate": round(v["mib"] / max(1, v["total"]), 4),
                }
                for k, v in sorted(a["by_abs_cfo"].items(), key=lambda kv: int(kv[0]))
            },
        }

    print(f"[bench]   B3 LTE done in {time.perf_counter() - t0:.1f}s; running NR...", file=sys.stderr, flush=True)
    # 5G NR SSB sweep: legacy boxcar+0CFO vs upgraded FIR+wide-CFO.
    nr_modes = (("legacy_boxcar_0cfo", "boxcar", 0.0), ("fir_wide_cfo", "fir", 60_000.0))
    agg_nr: dict[str, dict[str, Any]] = {
        name: {
            "total": 0,
            "pss_hits": 0,
            "pci_ok": 0,
            "mib_ok": 0,
            "cfo_errs_hz": [],
            "by_snr": {str(s): {"total": 0, "pss": 0, "pci": 0, "mib": 0} for s in nr_snrs},
            "by_abs_cfo": {},
        }
        for name, _, _ in nr_modes
    }
    nr_idx = 0
    for snr_db in nr_snrs:
        for cfo_hz in nr_cfos:
            abs_key = str(int(abs(cfo_hz)))
            for name, _, _ in nr_modes:
                agg_nr[name]["by_abs_cfo"].setdefault(
                    abs_key, {"total": 0, "pss": 0, "pci": 0, "mib": 0}
                )
            for _ in range(nr_trials_per_cell):
                nr_idx += 1
                pci = (507 + 71 * nr_idx) % 1008
                sfn = (266 + 13 * nr_idx) % 1024
                burst = sdr.synthesize_nr_burst_16msps(
                    pci,
                    total_samples=sdr.DEFAULT_S3_BURST_SAMPLES,
                    snr_db=snr_db,
                    cfo_hz=cfo_hz,
                    include_pbch=True,
                    sfn=sfn,
                    seed=20_000 + nr_idx,
                    quantize_iq8=True,
                )
                samples = burst["samples"]
                for name, dec_kind, max_cfo in nr_modes:
                    res = sdr.detect_nr_wide_cfo(
                        samples,
                        sample_rate_hz=sdr.DEFAULT_S3_RATE_HZ,
                        max_cfo_hz=max_cfo,
                        decimator=dec_kind,
                        decode_mib=True,
                    )
                    a = agg_nr[name]
                    a["total"] += 1
                    a["by_snr"][str(snr_db)]["total"] += 1
                    a["by_abs_cfo"][abs_key]["total"] += 1
                    if res["pss_detected"]:
                        a["pss_hits"] += 1
                        a["by_snr"][str(snr_db)]["pss"] += 1
                        a["by_abs_cfo"][abs_key]["pss"] += 1
                    if res["detected"] and res["pci"] == pci:
                        a["pci_ok"] += 1
                        a["by_snr"][str(snr_db)]["pci"] += 1
                        a["by_abs_cfo"][abs_key]["pci"] += 1
                        a["cfo_errs_hz"].append(abs(float(res["cfo_hz"]) - cfo_hz))
                    if (
                        res["detected"]
                        and res["pci"] == pci
                        and res["mib_decoded"]
                        and res["mib"] is not None
                        and res["mib"]["sfn"] == sfn
                    ):
                        a["mib_ok"] += 1
                        a["by_snr"][str(snr_db)]["mib"] += 1
                        a["by_abs_cfo"][abs_key]["mib"] += 1

    nr_summary: dict[str, Any] = {}
    for name, _, _ in nr_modes:
        a = agg_nr[name]
        tot = max(1, a["total"])
        errs = a["cfo_errs_hz"]
        nr_summary[name] = {
            "total_bursts": a["total"],
            "pss_rate": round(a["pss_hits"] / tot, 4),
            "pci_rate": round(a["pci_ok"] / tot, 4),
            "mib_rate": round(a["mib_ok"] / tot, 4),
            "median_cfo_err_hz": round(statistics.median(errs), 2) if errs else None,
            "by_snr": {
                k: {
                    "total": v["total"],
                    "pss_rate": round(v["pss"] / max(1, v["total"]), 4),
                    "pci_rate": round(v["pci"] / max(1, v["total"]), 4),
                    "mib_rate": round(v["mib"] / max(1, v["total"]), 4),
                }
                for k, v in a["by_snr"].items()
            },
            "by_abs_cfo": {
                k: {
                    "total": v["total"],
                    "pss_rate": round(v["pss"] / max(1, v["total"]), 4),
                    "pci_rate": round(v["pci"] / max(1, v["total"]), 4),
                    "mib_rate": round(v["mib"] / max(1, v["total"]), 4),
                }
                for k, v in sorted(a["by_abs_cfo"].items(), key=lambda kv: int(kv[0]))
            },
        }

    print(f"[bench]   B3 NR done in {time.perf_counter() - t0:.1f}s; running {neg_trials}x2 negative controls...", file=sys.stderr, flush=True)
    # Negative controls: pure AWGN and CW-spur + AWGN bursts on Stage 4 FIR + wide-CFO.
    awgn_lte_pss_fa = 0
    awgn_lte_mib_fp = 0
    awgn_nr_pss_fa = 0
    awgn_nr_mib_fp = 0
    for k in range(neg_trials):
        burst = sdr.synthesize_lte_burst_16msps(None, seed=50_000 + k, quantize_iq8=True)
        rl = sdr.detect_lte_wide_cfo(burst["samples"], decimator="fir", max_cfo_hz=60_000.0, decode_mib=True)
        if rl["pss_detected"]:
            awgn_lte_pss_fa += 1
        if rl["mib_decoded"]:
            awgn_lte_mib_fp += 1
        rn = sdr.detect_nr_wide_cfo(burst["samples"], decimator="fir", max_cfo_hz=60_000.0, decode_mib=True)
        if rn["pss_detected"]:
            awgn_nr_pss_fa += 1
        if rn["mib_decoded"]:
            awgn_nr_mib_fp += 1

    spur_freqs = (-3_500_000.0, -1_200_000.0, -300_000.0, 250_000.0, 800_000.0, 2_700_000.0)
    spur_levels = (6.0, 15.0, 25.0)
    spur_lte_pss_fa = 0
    spur_lte_mib_fp = 0
    spur_nr_pss_fa = 0
    spur_nr_mib_fp = 0
    for k in range(neg_trials):
        sf = spur_freqs[k % len(spur_freqs)]
        sl = spur_levels[(k // len(spur_freqs)) % len(spur_levels)]
        burst = sdr.synthesize_lte_burst_16msps(
            None, spur_hz=sf, spur_snr_db=sl, seed=60_000 + k, quantize_iq8=True
        )
        rl = sdr.detect_lte_wide_cfo(burst["samples"], decimator="fir", max_cfo_hz=60_000.0, decode_mib=True)
        if rl["pss_detected"]:
            spur_lte_pss_fa += 1
        if rl["mib_decoded"]:
            spur_lte_mib_fp += 1
        rn = sdr.detect_nr_wide_cfo(burst["samples"], decimator="fir", max_cfo_hz=60_000.0, decode_mib=True)
        if rn["pss_detected"]:
            spur_nr_pss_fa += 1
        if rn["mib_decoded"]:
            spur_nr_mib_fp += 1

    neg_controls = {
        "awgn": {
            "trials": neg_trials,
            "lte_pss_fa_count": awgn_lte_pss_fa,
            "lte_pss_fa_rate": round(awgn_lte_pss_fa / max(1, neg_trials), 5),
            "lte_mib_fp_count": awgn_lte_mib_fp,
            "nr_pss_fa_count": awgn_nr_pss_fa,
            "nr_pss_fa_rate": round(awgn_nr_pss_fa / max(1, neg_trials), 5),
            "nr_mib_fp_count": awgn_nr_mib_fp,
        },
        "cw_spur": {
            "trials": neg_trials,
            "lte_pss_fa_count": spur_lte_pss_fa,
            "lte_pss_fa_rate": round(spur_lte_pss_fa / max(1, neg_trials), 5),
            "lte_mib_fp_count": spur_lte_mib_fp,
            "nr_pss_fa_count": spur_nr_pss_fa,
            "nr_pss_fa_rate": round(spur_nr_pss_fa / max(1, neg_trials), 5),
            "nr_mib_fp_count": spur_nr_mib_fp,
        },
    }
    neg_gate_ok = (
        neg_controls["awgn"]["lte_mib_fp_count"] == 0
        and neg_controls["awgn"]["nr_mib_fp_count"] == 0
        and neg_controls["cw_spur"]["lte_mib_fp_count"] == 0
        and neg_controls["cw_spur"]["nr_mib_fp_count"] == 0
        and neg_controls["awgn"]["lte_pss_fa_rate"] < 0.01
        and neg_controls["awgn"]["nr_pss_fa_rate"] < 0.01
        and neg_controls["cw_spur"]["lte_pss_fa_rate"] < 0.01
        and neg_controls["cw_spur"]["nr_pss_fa_rate"] < 0.01
    )
    return {
        "stage": "B3",
        "elapsed_s": round(time.perf_counter() - t0, 2),
        "snr_definition": "in_band_channel_snr_db_with_16mhz_wideband_awgn",
        "burst_samples": sdr.DEFAULT_S3_BURST_SAMPLES,
        "sample_rate_hz": sdr.DEFAULT_S3_RATE_HZ,
        "lte_snrs_db": list(snrs),
        "lte_cfos_hz": list(cfos),
        "lte_trials_per_cell": trials_per_cell,
        "lte_summary": lte_summary,
        "lte_cells": lte_cells,
        "nr_snrs_db": list(nr_snrs),
        "nr_cfos_hz": list(nr_cfos),
        "nr_trials_per_cell": nr_trials_per_cell,
        "nr_summary": nr_summary,
        "negative_controls": neg_controls,
        "negative_controls_passed": neg_gate_ok,
    }


# =====================================================================
# B4: Cross-format black-box interoperability (both directions)
# =====================================================================


def run_b4(space_obs_dir: Path | None, *, quick: bool = False) -> dict[str, Any]:
    """Run B4 cross-format black-box interoperability in both directions."""
    up_info = _check_upstream_checkout(space_obs_dir)
    if not up_info["available"]:
        return {
            "stage": "B4",
            "status": "skipped_upstream_absent",
            "checkout": up_info,
        }
    assert space_obs_dir is not None
    samples_dir = space_obs_dir / "samples"
    t0 = time.perf_counter()

    # --- Direction 1: Space Observatory fixtures -> FlipperGotchi Stage 4 host decoder ---
    dir1: dict[str, Any] = {}

    # 1a. lte_2140.bin (LO=2140 MHz, tower at 2142.0 MHz -> +2.0 MHz, 2.5 ppm -> -5.355 kHz)
    lte_snaps = read_fsb1_file(samples_dir / "lte_2140.bin", max_snapshots=25 if quick else None)
    lte_leg = {"pss": 0, "pci150": 0, "mib": 0}
    lte_new = {"pss": 0, "pci150": 0, "mib": 0, "cfos": [], "sfns": [], "bws": set(), "ports": set()}
    for sn in lte_snaps:
        rl = sdr.detect_lte_wide_cfo(
            sn["samples"], center_offset_hz=2_000_000.0, decimator="boxcar", max_cfo_hz=0.0
        )
        if rl["pss_detected"]:
            lte_leg["pss"] += 1
        if rl["pci"] == 150:
            lte_leg["pci150"] += 1
        if rl["mib_decoded"] and rl["pci"] == 150:
            lte_leg["mib"] += 1

        rn = sdr.detect_lte_wide_cfo(
            sn["samples"], center_offset_hz=2_000_000.0, decimator="fir", max_cfo_hz=60_000.0
        )
        if rn["pss_detected"]:
            lte_new["pss"] += 1
        if rn["pci"] == 150:
            lte_new["pci150"] += 1
            lte_new["cfos"].append(rn["cfo_hz"])
        if rn["mib_decoded"] and rn["pci"] == 150 and rn["mib"] is not None:
            lte_new["mib"] += 1
            lte_new["sfns"].append(rn["mib"]["sfn"])
            lte_new["bws"].add(rn["mib"]["dl_bw_mhz"])
            lte_new["ports"].add(rn["num_tx_ports"])
    dir1["lte_2140"] = {
        "snapshots_evaluated": len(lte_snaps),
        "expected": {"pci": 150, "bw_mhz": 10.0, "ports": 1, "first_sfn": 531, "cfo_2p5ppm_hz": -5355.0},
        "legacy_boxcar_0cfo": lte_leg,
        "upgraded_fir_wide_cfo": {
            "pss_hits": lte_new["pss"],
            "pci150_hits": lte_new["pci150"],
            "mib_hits": lte_new["mib"],
            "mean_cfo_hz": round(statistics.fmean(lte_new["cfos"]), 2) if lte_new["cfos"] else None,
            "sfns": lte_new["sfns"],
            "bws_mhz": sorted(lte_new["bws"]),
            "ports": sorted(p for p in lte_new["ports"] if p is not None),
        },
    }

    # 1b. nr_2140.bin (LO=2140 MHz, NR SSB at 2141.05 MHz -> +1.05 MHz, 2.5 ppm -> -5.353 kHz)
    nr_snaps = read_fsb1_file(samples_dir / "nr_2140.bin", max_snapshots=10 if quick else None)
    nr_leg = {"pss": 0, "pci123": 0, "mib": 0}
    nr_new = {"pss": 0, "pci123": 0, "mib": 0, "cfos": [], "sfns": [], "mib_hexes": set(), "dmrs_pos": set()}
    for sn in nr_snaps:
        rl = sdr.detect_nr_wide_cfo(
            sn["samples"], center_offset_hz=1_050_000.0, decimator="boxcar", max_cfo_hz=0.0
        )
        if rl["pss_detected"]:
            nr_leg["pss"] += 1
        if rl["pci"] == 123:
            nr_leg["pci123"] += 1
        if rl["mib_decoded"] and rl["pci"] == 123:
            nr_leg["mib"] += 1

        rn = sdr.detect_nr_wide_cfo(
            sn["samples"], center_offset_hz=1_050_000.0, decimator="fir", max_cfo_hz=60_000.0
        )
        if rn["pss_detected"]:
            nr_new["pss"] += 1
        if rn["pci"] == 123:
            nr_new["pci123"] += 1
            # Add +15 kHz SCS alignment offset (TS 38.211 Table 7.4.3.1-1 k=56..182 vs -63..+63).
            nr_new["cfos"].append(rn["cfo_hz"] + 15_000.0)
        if rn["mib_decoded"] and rn["pci"] == 123 and rn["mib"] is not None:
            nr_new["mib"] += 1
            nr_new["sfns"].append(rn["mib"]["sfn"])
            if "mib_hex" in rn["mib"]:
                nr_new["mib_hexes"].add(rn["mib"]["mib_hex"])
            nr_new["dmrs_pos"].add(rn["mib"]["dmrs_type_a_pos"])
    dir1["nr_2140"] = {
        "snapshots_evaluated": len(nr_snaps),
        "expected": {"pci": 123, "first_sfn": 266, "mib_hex": "200b24", "dmrs_type_a_pos": 3, "cfo_2p5ppm_hz": -5352.6},
        "legacy_boxcar_0cfo": nr_leg,
        "upgraded_fir_wide_cfo": {
            "pss_hits": nr_new["pss"],
            "pci123_hits": nr_new["pci123"],
            "mib_hits": nr_new["mib"],
            "mean_cfo_hz_sc_aligned": round(statistics.fmean(nr_new["cfos"]), 2) if nr_new["cfos"] else None,
            "sfns": nr_new["sfns"],
            "mib_hexes": sorted(nr_new["mib_hexes"]),
            "dmrs_type_a_pos": sorted(nr_new["dmrs_pos"]),
        },
    }

    # 1c. d2c_1997.bin (LO=1997 MHz, 3 satellite cells at 1992.5 MHz -> -4.5 MHz)
    d2c_snaps = read_fsb1_file(samples_dir / "d2c_1997.bin", max_snapshots=30 if quick else None)
    d2c_cells: dict[int, dict[str, Any]] = {}
    for sn in d2c_snaps:
        rn = sdr.detect_lte_wide_cfo(
            sn["samples"], center_offset_hz=-4_500_000.0, decimator="fir", max_cfo_hz=60_000.0
        )
        if rn["detected"] and rn["pci"] is not None:
            p = int(rn["pci"])
            rec = d2c_cells.setdefault(p, {"pci_hits": 0, "mib_hits": 0, "cfos": [], "bws": set()})
            rec["pci_hits"] += 1
            rec["cfos"].append(rn["cfo_hz"])
            if rn["mib_decoded"] and rn["mib"] is not None:
                rec["mib_hits"] += 1
                rec["bws"].add(rn["mib"]["dl_bw_mhz"])
    dir1["d2c_1997"] = {
        "snapshots_evaluated": len(d2c_snaps),
        "expected_pcis": [87, 211, 340],
        "expected_bw_mhz": 5.0,
        "detected_cells": {
            str(p): {
                "pci_hits": rec["pci_hits"],
                "mib_hits": rec["mib_hits"],
                "mean_cfo_hz": round(statistics.fmean(rec["cfos"]), 1),
                "bws_mhz": sorted(rec["bws"]),
            }
            for p, rec in sorted(d2c_cells.items())
            if rec["pci_hits"] >= 2 or p in (87, 211, 340)
        },
    }

    # --- Direction 2: FlipperGotchi synthetic 16 MS/s bursts -> Space Observatory decoders ---
    dir2: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="fg_b4_cross_") as tmp:
        tmp_dir = Path(tmp)

        # 2a. FlipperGotchi synthetic LTE burst stream (PCI=150, BW=10 MHz, 1-TX, +2.0 MHz, 2.5 ppm).
        # Build 40 snapshots at 10 ms cadence (exact subframe 0 alignment) with Port-0 CRS + PSS + SSS + PBCH.
        n_lte_snaps = 20 if quick else 40
        lte_fsb_snaps: list[dict[str, Any]] = []
        base_sfn = 348
        # Clock error +2.5 ppm at 2142 MHz -> baseband shifted by -5355 Hz.
        clk_cfo_lte = -2.5e-6 * 2_142_000_000.0
        for idx in range(n_lte_snaps):
            sfn_i = (base_sfn + idx) % 1024
            # Subframe 0 PSS/SSS+PBCH positioned consistently at sss_offset_192=300;
            # apply exact time-continuous phase across snapshots + carrier offset +2.0 MHz.
            b = sdr.synthesize_lte_burst_16msps(
                150,
                total_samples=sdr.DEFAULT_S3_BURST_SAMPLES,
                sss_offset_192=300,
                snr_db=14.0,
                cfo_hz=2_000_000.0 + clk_cfo_lte,
                subframe=0,
                include_pbch=True,
                include_crs=True,
                dl_bw_mhz=10.0,
                sfn=sfn_i,
                num_tx_ports=1,
                seed=70_000 + idx,
                quantize_iq8=True,
            )
            lte_fsb_snaps.append({
                "time_us": 10_000 + idx * 10_000,
                "payload": pack_fsb1_nibbles(b["samples"]),
            })
        lte_bin = write_fsb1_file(tmp_dir / "fg_synth_lte_2140.bin", lte_fsb_snaps, lo_mhz=2140)
        lte_bin_arg = _win_to_wsl_path(lte_bin) if os.name == "nt" else str(lte_bin)
        up_lte_res = _run_upstream_cmd(
            space_obs_dir, ["./c6_band_det", "lte", lte_bin_arg, "2140", "2.5"]
        )
        dir2["fg_lte_to_upstream_band_det"] = {
            "input": {
                "pci": 150,
                "bw_mhz": 10.0,
                "ports": 1,
                "base_sfn": base_sfn,
                "carrier_mhz": 2142.0,
                "lo_mhz": 2140,
                "clock_ppm": 2.5,
                "snapshots": n_lte_snaps,
                "source_quantization": "iq8_qneg_then_fsb1_4bit",
            },
            "ok": up_lte_res["ok"],
            "elapsed_s": up_lte_res.get("elapsed_s"),
            "upstream_json": up_lte_res.get("json"),
            "stderr": up_lte_res.get("stderr") if not up_lte_res["ok"] else "",
        }

        # 2b. FlipperGotchi synthetic 3GPP NR SSB stream (PCI=123, SCS=15 kHz, SFN=266.., +1.05 MHz, 2.5 ppm).
        # Interleave SSB-bearing and noise-only snapshots (40 total = 20 SSB + 20 noise, matching nr_2140.bin cadence)
        # with TS 38.211 §5.4 carrier phase pre-compensation at 2141.05 MHz.
        n_nr_snaps = 20 if quick else 40
        nr_fsb_snaps: list[dict[str, Any]] = []
        clk_cfo_nr = -2.5e-6 * 2_141_050_000.0
        ssb_count = 0
        for idx in range(n_nr_snaps):
            has_ssb = (idx % 2 == 0)
            if has_ssb:
                sfn_i = (266 + 4 * ssb_count) % 1024
                ssb_count += 1
                ssb = sdr.synthesize_nr_ssb_3gpp_384(
                    123,
                    sfn=sfn_i,
                    scs_common_khz=15,
                    k_ssb=0,
                    dmrs_type_a_pos=3,
                    pdcch_cfg_sib1=100,
                    i_bar_ssb=0,
                    total_len=3936,
                    pss_offset=732,
                    phase_rad=0.0,
                    carrier_freq_hz=2_141_050_000.0,
                )
                up_sig = sdr.fir_resample_rational(
                    ssb["samples"], 25, 6, half_lobes=14, cutoff_ratio=0.94, kaiser_beta=5.5
                )[: sdr.DEFAULT_S3_BURST_SAMPLES]
                shifted = sdr.apply_cfo_correction(
                    up_sig, -(1_050_000.0 + clk_cfo_nr), sdr.DEFAULT_S3_RATE_HZ
                )
                sig_pwr = ssb["sig_power"]
            else:
                shifted = [0j] * sdr.DEFAULT_S3_BURST_SAMPLES
                sig_pwr = 127.0 / (256.0 * 256.0)
            # Add realistic 14 dB in-band AWGN and pass through IQ8 (I, -Q) before 4-bit FSB1 packing.
            n_full = (sig_pwr / (10.0 ** 1.4)) * (sdr.DEFAULT_S3_RATE_HZ / sdr.NR_RATE_HZ)
            sigma = math.sqrt(n_full / 2.0)
            if _np is not None:
                rng_np = _np.random.default_rng(80_000 + idx)
                arr = _np.asarray(shifted, dtype=_np.complex128)
                arr = arr + rng_np.normal(0.0, sigma, len(shifted)) + 1j * rng_np.normal(0.0, sigma, len(shifted))
                noisy = [complex(v) for v in arr]
            else:
                import random as _r

                rr = _r.Random(80_000 + idx)
                noisy = [x + complex(rr.gauss(0.0, sigma), rr.gauss(0.0, sigma)) for x in shifted]
            peak = max(max(abs(z.real), abs(z.imag)) for z in noisy)
            iq8_raw = sdr.iq8_pack(noisy, negate_q=True, scale=96.0 / max(peak, 1e-12))
            iq8_dec = sdr.iq8_unpack(iq8_raw, negate_q=True)
            nr_fsb_snaps.append({
                "time_us": 100_000 + idx * 10_000,
                "payload": pack_fsb1_nibbles(iq8_dec),
            })
        nr_bin = write_fsb1_file(tmp_dir / "fg_synth_nr_2140.bin", nr_fsb_snaps, lo_mhz=2140)
        nr_bin_arg = _win_to_wsl_path(nr_bin) if os.name == "nt" else str(nr_bin)
        up_nr_sync = _run_upstream_cmd(
            space_obs_dir, ["./nr_sync", nr_bin_arg, "2140", "2.5", "15"]
        )
        up_nr_dec = _run_upstream_cmd(
            space_obs_dir,
            ["python3", "nr/nr_decode.py", nr_bin_arg, "2141.05", "15", "123", "--ppm", "2.5"],
        )
        dir2["fg_nr_to_upstream_sync_and_decode"] = {
            "input": {
                "pci": 123,
                "scs_khz": 15,
                "base_sfn": 266,
                "k_ssb": 0,
                "dmrs_type_a_pos": 3,
                "carrier_mhz": 2141.05,
                "lo_mhz": 2140,
                "clock_ppm": 2.5,
                "snapshots": n_nr_snaps,
                "source_quantization": "iq8_qneg_then_fsb1_4bit",
            },
            "nr_sync_ok": up_nr_sync["ok"],
            "nr_sync_json": up_nr_sync.get("json"),
            "nr_decode_ok": up_nr_dec["ok"],
            "nr_decode_json": up_nr_dec.get("json"),
        }

    return {
        "stage": "B4",
        "status": "completed",
        "elapsed_s": round(time.perf_counter() - t0, 2),
        "checkout": up_info,
        "upstream_to_flippergotchi": dir1,
        "flippergotchi_to_upstream": dir2,
    }


# =====================================================================
# Main entry point
# =====================================================================


def run_benchmark(
    *,
    space_obs_dir: Path | None = DEFAULT_SPACE_OBS_DIR,
    stages: Sequence[str] = ("B1", "B2", "B3", "B4"),
    trials_per_cell: int = 3,
    nr_trials_per_cell: int = 2,
    neg_trials: int = 200,
    quick: bool = False,
) -> dict[str, Any]:
    """Execute requested B1-B4 clean-room benchmark stages and return JSON report."""
    stage_set = {s.strip().upper() for s in stages}
    t_start = time.perf_counter()
    report: dict[str, Any] = {
        "schema": "fg-space-obs-cleanroom-benchmark-v1",
        "has_numpy": sdr.HAS_NUMPY,
        "quick_mode": quick,
        "stages_requested": sorted(stage_set),
    }
    if "B1" in stage_set:
        print("[bench] running B1...", file=sys.stderr, flush=True)
        report["B1"] = run_b1(space_obs_dir)
    if "B2" in stage_set:
        print("[bench] running B2...", file=sys.stderr, flush=True)
        report["B2"] = run_b2(space_obs_dir)
    if "B3" in stage_set:
        print("[bench] running B3...", file=sys.stderr, flush=True)
        report["B3"] = run_b3(
            trials_per_cell=trials_per_cell,
            nr_trials_per_cell=nr_trials_per_cell,
            neg_trials=neg_trials,
            quick=quick,
        )
    if "B4" in stage_set:
        print("[bench] running B4...", file=sys.stderr, flush=True)
        report["B4"] = run_b4(space_obs_dir, quick=quick)

    report["total_elapsed_s"] = round(time.perf_counter() - t_start, 2)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--space-obs-dir",
        type=Path,
        default=DEFAULT_SPACE_OBS_DIR,
        help="External read-only Space Observatory checkout path (skipped gracefully if absent)",
    )
    parser.add_argument(
        "--stages",
        default="B1,B2,B3,B4",
        help="Comma-separated stages to execute (subset of B1,B2,B3,B4)",
    )
    parser.add_argument(
        "--trials",
        type=int,
        default=3,
        help="LTE bursts per (SNR, CFO) cell in B3 (default: 3)",
    )
    parser.add_argument(
        "--nr-trials",
        type=int,
        default=2,
        help="5G NR bursts per (SNR, CFO) cell in B3 (default: 2)",
    )
    parser.add_argument(
        "--neg-trials",
        type=int,
        default=100,
        help="Number of AWGN and CW-spur negative-control bursts each in B3 (default: 100)",
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Run reduced smoke grid for fast validation",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional output path to write full JSON benchmark report",
    )
    args = parser.parse_args(argv)

    stages = [s.strip() for s in args.stages.split(",") if s.strip()]
    report = run_benchmark(
        space_obs_dir=args.space_obs_dir,
        stages=stages,
        trials_per_cell=args.trials,
        nr_trials_per_cell=args.nr_trials,
        neg_trials=args.neg_trials,
        quick=args.quick,
    )
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    # Compact stdout summary without dumping huge per-cell lists.
    summary = {k: v for k, v in report.items() if k != "B3"}
    if "B3" in report:
        summary["B3"] = {k: v for k, v in report["B3"].items() if k != "lte_cells"}
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
