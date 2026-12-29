#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""FlipperGotchi Local Radio Observatory UI & JSON REST API server.

Local-only (127.0.0.1 by default), 100% offline stdlib ``http.server`` web
application powering an HTML5 Canvas/SVG observatory dashboard across six tabs:

1. Spectrum    — Calibrated relative PSD, noise floor, CA-CFAR markers, spurs.
2. Waterfall   — Gap-aware time-frequency spectrogram honoring ``ts_us``/``gap_us``.
3. IQ Explorer — Time-domain I/Q trace, amplitude/phase histograms, constellation,
                 DC offset, clipping %, and I/Q gain/phase imbalance.
4. Cellular    — Per-burst LTE/NR broadcast decode table (PCI, SFN, BW, CFO,
                 XTAL ppm, SNR, PSS/SSS/MIB, honest ``no_indoor_decode``) +
                 on-demand decode trigger.
5. Sky         — Clean-room satellite pass & Doppler predictor backed by
                 ``analysis/sky_ephemeris.py``.
6. Sessions    — Built-in synthetic demos, ``.iq8`` + ``.json`` capture replay,
                 Walk Survey export bundles, and ``examples/rc1_sample_session/``.

All DSP primitives directly reuse ``analysis/sdr_signal_analysis.py`` (no
duplicate DSP implementation). Zero third-party web frameworks or external CDNs.

Usage:
    python -B tools/radio_observatory_ui.py --self-check
    python -B tools/radio_observatory_ui.py --port 8765 --sessions-dir private/iq
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import re
import statistics
import sys
import threading
import time
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_DIR = REPO_ROOT / "analysis"
TOOLS_DIR = REPO_ROOT / "tools"
STATIC_DIR = TOOLS_DIR / "observatory_ui_static"
EXAMPLE_SESSION_DIR = REPO_ROOT / "examples" / "rc1_sample_session"

for _p in (str(ANALYSIS_DIR), str(TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import analyze_flippergotchi as fg_analysis  # noqa: E402
import analyze_walk_survey as walk_analysis  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402
import sky_ephemeris as sky  # noqa: E402
import verify_walk_manifest as walk_manifest_verify  # noqa: E402

SCHEMA_VERSION = "fg-observatory-ui-v1"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

SAFE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
ALLOWED_WINDOWS = frozenset({"hann", "hamming", "blackman", "rect"})
ALLOWED_FFT_SIZES = frozenset({64, 128, 256, 512, 1024, 2048})
ALLOWED_DECIMATORS = frozenset({"fir", "boxcar"})
ALLOWED_STANDARDS = frozenset({"both", "lte", "nr"})

CONTENT_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


class PathTraversalError(ValueError):
    """Raised when a path or session identifier attempts directory traversal."""


class SessionNotFoundError(KeyError):
    """Raised when a valid session identifier is not present in the catalog."""


def validate_bind_host(host: str, *, allow_remote: bool = False) -> str:
    """Enforce localhost-only binding by default unless ``allow_remote=True``."""
    clean = host.strip()
    if not clean:
        return DEFAULT_HOST
    if not allow_remote and clean.lower() not in LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing non-local bind host {clean!r} by default "
            "(allowed loopback hosts: 127.0.0.1, localhost, ::1; "
            "pass --allow-remote only on a trusted isolated network)"
        )
    return clean


def _contains_traversal_tokens(raw_text: str) -> bool:
    """Detect raw, percent-encoded, or double-encoded path traversal sequences."""
    candidates = [raw_text]
    once = urllib.parse.unquote(raw_text)
    candidates.append(once)
    candidates.append(urllib.parse.unquote(once))
    for text in candidates:
        lowered = text.lower()
        if "\x00" in text or "%00" in lowered:
            return True
        if ".." in text or "%2e%2e" in lowered or "%2e." in lowered or ".%2e" in lowered:
            return True
        if "\\" in text or "%5c" in lowered:
            return True
    return False


def resolve_confined_path(root: Path, rel_path: str) -> Path:
    """Resolve ``rel_path`` strictly inside ``root`` or raise ``PathTraversalError``."""
    if not rel_path or _contains_traversal_tokens(rel_path):
        raise PathTraversalError(f"path traversal rejected: {rel_path!r}")
    decoded = urllib.parse.unquote(rel_path)
    if _contains_traversal_tokens(decoded):
        raise PathTraversalError(f"encoded path traversal rejected: {rel_path!r}")
    # Reject absolute paths or Windows drive prefixes (e.g. C:\...).
    p_rel = Path(decoded)
    if p_rel.is_absolute() or p_rel.drive or decoded.startswith(("/", "\\")):
        raise PathTraversalError(f"absolute path rejected: {rel_path!r}")
    if any(part in ("..", "") for part in p_rel.parts):
        raise PathTraversalError(f"invalid path segment rejected: {rel_path!r}")

    root_resolved = root.resolve()
    candidate = (root_resolved / p_rel).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise PathTraversalError(f"resolved path escapes root: {rel_path!r}")
    return candidate


def validate_session_id(raw_id: str) -> str:
    """Validate an API session ID against traversal and illegal characters."""
    if not raw_id or _contains_traversal_tokens(raw_id) or "/" in raw_id or "%2f" in raw_id.lower():
        raise PathTraversalError(f"unsafe session id rejected: {raw_id!r}")
    decoded = urllib.parse.unquote(raw_id)
    if (
        _contains_traversal_tokens(decoded)
        or "/" in decoded
        or "\\" in decoded
        or not SAFE_SESSION_ID_RE.match(decoded)
    ):
        raise PathTraversalError(f"invalid session id rejected: {raw_id!r}")
    return decoded


def _slugify(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", text.strip()).strip("-._")
    return slug[:80] if slug else "session"


def _sha256_lf(path: Path) -> str:
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


# =====================================================================
# Built-in Synthetic Demo Session Generators (reusing sdr_signal_analysis)
# =====================================================================


def _build_demo_lte_multiburst() -> dict[str, Any]:
    """Build 4-burst discontinuous EU Band 1 LTE + clock-spur + no-decode demo."""
    fs = sdr.DEFAULT_S3_RATE_HZ
    fc = 2_140_000_000.0
    n_samp = sdr.DEFAULT_S3_BURST_SAMPLES  # 16,380 samples (~1.024 ms each)
    cap_us = int(round((n_samp / fs) * 1_000_000.0))

    specs = [
        {"kind": "lte", "pci": 149, "sfn": 348, "cfo": 42_000.0, "snr": 12.0, "seed": 410,
         "gap_us": 0, "spur_hz": 3_000_000.0, "spur_snr_db": 18.0, "dc": complex(16.0, -10.0), "clip": False},
        {"kind": "lte", "pci": 149, "sfn": 352, "cfo": 42_120.0, "snr": 11.0, "seed": 411,
         "gap_us": 14_500, "spur_hz": 3_000_000.0, "spur_snr_db": 18.0, "dc": complex(15.0, -9.0), "clip": False},
        {"kind": "awgn_spur", "pci": None, "sfn": None, "cfo": 0.0, "snr": None, "seed": 412,
         "gap_us": 15_200, "spur_hz": -4_000_000.0, "spur_snr_db": 20.0, "dc": complex(34.0, -19.0), "clip": False},
        {"kind": "lte", "pci": 149, "sfn": 356, "cfo": 41_920.0, "snr": 12.0, "seed": 413,
         "gap_us": 14_800, "spur_hz": 3_000_000.0, "spur_snr_db": 17.0, "dc": complex(18.0, -11.0), "clip": True},
    ]

    bursts: list[dict[str, Any]] = []
    ts_us = 1_000_000
    for idx, sp in enumerate(specs):
        if idx > 0:
            ts_us += cap_us + sp["gap_us"]
        syn = sdr.synthesize_lte_burst_16msps(
            sp["pci"],
            total_samples=n_samp,
            snr_db=sp["snr"],
            cfo_hz=sp["cfo"],
            subframe=0,
            include_pbch=True,
            dl_bw_mhz=10.0,
            sfn=sp["sfn"] if sp["sfn"] is not None else 348,
            seed=sp["seed"],
            quantize_iq8=False,
            spur_hz=sp["spur_hz"],
            spur_snr_db=sp["spur_snr_db"],
        )
        raw_samps = syn["samples"]
        peak = max((max(abs(z.real), abs(z.imag)) for z in raw_samps), default=1.0)
        gain_scale = (118.0 if sp["clip"] else 78.0) / max(peak, 1e-12)
        dc = sp["dc"]
        # Apply mild realistic I/Q gain skew (~0.4 dB) on burst 3 for IQ Explorer display.
        i_gain = 1.045 if sp["clip"] else 1.01
        scaled = [complex(z.real * gain_scale * i_gain + dc.real, z.imag * gain_scale + dc.imag) for z in raw_samps]
        wire = sdr.iq8_pack(scaled, negate_q=True, scale=1.0)
        unpacked = sdr.iq8_unpack(wire, negate_q=True)
        clipped_cnt = sum(1 for z in unpacked if abs(z.real) >= 126.5 or abs(z.imag) >= 126.5)
        bursts.append({
            "seq": idx,
            "ts_us": ts_us,
            "capture_us": cap_us,
            "gap_us": sp["gap_us"],
            "samples": unpacked,
            "sample_count": len(unpacked),
            "sample_rate_hz": fs,
            "center_freq_hz": fc,
            "crc32": sdr.iq8_crc32_hex(wire),
            "crc32_ok": True,
            "pll_in_window": True,
            "gain_mode": "auto",
            "gain_code": 44,
            "clipped": clipped_cnt,
            "iq_fmt": "iq8_qneg",
            "note": (
                "Synthetic LTE PCI 149 + +3 MHz spur"
                if sp["pci"] is not None
                else "Synthetic indoor AWGN + -4 MHz clock harmonic spur (no cell)"
            ),
        })

    return {
        "id": "demo-lte-band1-multiburst",
        "title": "Demo: EU Band 1 LTE Multi-Burst + Clock Spur (4 Bursts, Gap-Aware)",
        "kind": "demo_iq",
        "source": "builtin:synthetic_demo",
        "description": (
            "Four discontinuous 16,380-sample (1.024 ms) IQ8 bursts at 2140 MHz / 16 MS/s "
            "separated by 14.5-15.2 ms inter-burst gaps. Bursts 0, 1, 3 contain synthetic "
            "LTE PCI 149 (+42 kHz CFO, 10 MHz BW) with a +3 MHz spur; burst 2 is AWGN + "
            "DC offset + -4 MHz spur to demonstrate honest no_indoor_decode."
        ),
        "sample_rate_hz": fs,
        "center_freq_hz": fc,
        "has_iq": True,
        "has_walk_telemetry": False,
        "bursts": bursts,
        "metadata": {
            "schema": "fg-demo-session-v1",
            "provenance": "synthetic-offline-demo",
            "sdr_calibrated": False,
            "band": "EU Band 1 (2140 MHz)",
        },
        "tags": ["demo", "lte", "multi-burst", "gaps", "spur"],
    }


def _build_demo_nr_single() -> dict[str, Any]:
    """Build single-burst 5G NR Band 7 SSB demo."""
    fs = sdr.DEFAULT_S3_RATE_HZ
    fc = 2_655_000_000.0
    n_samp = sdr.DEFAULT_S3_BURST_SAMPLES
    cap_us = int(round((n_samp / fs) * 1_000_000.0))
    syn = sdr.synthesize_nr_burst_16msps(
        507,
        total_samples=n_samp,
        snr_db=12.0,
        cfo_hz=-38_000.0,
        include_pbch=True,
        sfn=612,
        scs_common_khz=15,
        seed=520,
        quantize_iq8=True,
    )
    wire = syn["iq8_bytes"]
    assert wire is not None
    unpacked = syn["samples"]
    clipped_cnt = sum(1 for z in unpacked if abs(z.real) >= 126.5 or abs(z.imag) >= 126.5)
    burst = {
        "seq": 0,
        "ts_us": 2_000_000,
        "capture_us": cap_us,
        "gap_us": 0,
        "samples": unpacked,
        "sample_count": len(unpacked),
        "sample_rate_hz": fs,
        "center_freq_hz": fc,
        "crc32": sdr.iq8_crc32_hex(wire),
        "crc32_ok": True,
        "pll_in_window": True,
        "gain_mode": "auto",
        "gain_code": 42,
        "clipped": clipped_cnt,
        "iq_fmt": "iq8_qneg",
        "note": "Synthetic 5G NR SSB PCI 507, SFN 612, -38 kHz CFO",
    }
    return {
        "id": "demo-nr-band7-single",
        "title": "Demo: EU Band 7 5G NR SSB Single-Burst (2655 MHz)",
        "kind": "demo_iq",
        "source": "builtin:synthetic_demo",
        "description": (
            "Single continuous 16,380-sample (1.024 ms) IQ8 capture at 2655 MHz / 16 MS/s "
            "containing synthetic 5G NR SSB PCI 507, SFN 612, and -38 kHz (-14.3 ppm) CFO."
        ),
        "sample_rate_hz": fs,
        "center_freq_hz": fc,
        "has_iq": True,
        "has_walk_telemetry": False,
        "bursts": [burst],
        "metadata": {
            "schema": "fg-demo-session-v1",
            "provenance": "synthetic-offline-demo",
            "sdr_calibrated": False,
            "band": "EU Band 7 (2655 MHz)",
        },
        "tags": ["demo", "5g-nr", "single-burst", "continuous"],
    }


def _build_demo_spur_nodecode() -> dict[str, Any]:
    """Build 2-burst indoor DC-offset + clock-spur negative-control demo."""
    fs = sdr.DEFAULT_S3_RATE_HZ
    fc = 2_140_000_000.0
    n_samp = 4096
    cap_us = int(round((n_samp / fs) * 1_000_000.0))
    bursts: list[dict[str, Any]] = []
    ts_us = 3_000_000
    for idx, (gap_us, spur_hz, dc) in enumerate((
        (0, -2_500_000.0, complex(44.0, -22.0)),
        (22_000, 4_000_000.0, complex(42.0, -21.0)),
    )):
        if idx > 0:
            ts_us += cap_us + gap_us
        syn = sdr.synthesize_lte_burst_16msps(
            None,
            total_samples=n_samp,
            seed=610 + idx,
            quantize_iq8=False,
            spur_hz=spur_hz,
            spur_snr_db=22.0,
        )
        # Add second harmonic spur as well to enrich spur indicator table.
        second_hz = 2_000_000.0 if idx == 0 else -3_500_000.0
        raw_samps = syn["samples"]
        peak = max((max(abs(z.real), abs(z.imag)) for z in raw_samps), default=1.0)
        sc = 50.0 / max(peak, 1e-12)
        combined = [
            complex(
                z.real * sc + dc.real + 10.0 * math.cos(2.0 * math.pi * (second_hz / fs) * k),
                z.imag * sc + dc.imag + 10.0 * math.sin(2.0 * math.pi * (second_hz / fs) * k),
            )
            for k, z in enumerate(raw_samps)
        ]
        wire = sdr.iq8_pack(combined, negate_q=True, scale=1.0)
        unpacked = sdr.iq8_unpack(wire, negate_q=True)
        bursts.append({
            "seq": idx,
            "ts_us": ts_us,
            "capture_us": cap_us,
            "gap_us": gap_us,
            "samples": unpacked,
            "sample_count": len(unpacked),
            "sample_rate_hz": fs,
            "center_freq_hz": fc,
            "crc32": sdr.iq8_crc32_hex(wire),
            "crc32_ok": True,
            "pll_in_window": True,
            "gain_mode": "auto",
            "gain_code": 52,
            "clipped": 0,
            "iq_fmt": "iq8_qneg",
            "note": "Indoor DC-offset + clock-harmonic spur negative control",
        })
    return {
        "id": "demo-spur-indoor-nodecode",
        "title": "Demo: Indoor Band 1 DC Offset & Clock Spurs (Honest no_indoor_decode)",
        "kind": "demo_iq",
        "source": "builtin:synthetic_demo",
        "description": (
            "Two discontinuous 4,096-sample IQ8 bursts with realistic direct-conversion "
            "DC offset (~48 LSB) and internal clock harmonic spurs, demonstrating honest "
            "no_indoor_decode cellular reporting and CFAR/spur separation."
        ),
        "sample_rate_hz": fs,
        "center_freq_hz": fc,
        "has_iq": True,
        "has_walk_telemetry": False,
        "bursts": bursts,
        "metadata": {
            "schema": "fg-demo-session-v1",
            "provenance": "synthetic-offline-demo",
            "sdr_calibrated": False,
            "band": "EU Band 1 Indoor Control (2140 MHz)",
        },
        "tags": ["demo", "spur", "dc-offset", "no-indoor-decode", "gaps"],
    }


# =====================================================================
# Disk Loaders: .iq8 + .json Captures, Walk Surveys, RC1 Example Session
# =====================================================================


def _load_iq8_session_from_disk(
    session_id: str,
    meta_or_iq_path: Path,
    allowed_root: Path,
) -> dict[str, Any]:
    """Load single-burst or multi-burst ``.iq8`` + ``.json`` capture defensively."""
    path = meta_or_iq_path.resolve()
    if not path.is_relative_to(allowed_root.resolve()):
        raise PathTraversalError("capture path escapes allowed root")

    meta: dict[str, Any] = {}
    if path.suffix.lower() == ".json":
        meta_path: Path | None = path
        meta = json.loads(path.read_text(encoding="utf-8"))
        iq_rel = str(meta.get("iq_file") or path.with_suffix(".iq8").name)
        iq_path = resolve_confined_path(path.parent, iq_rel)
    else:
        iq_path = path
        cand_meta = path.with_suffix(".json")
        meta_path = cand_meta if cand_meta.is_file() else None
        if meta_path is not None:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))

    raw_payload = iq_path.read_bytes()
    overall_crc = sdr.iq8_crc32_hex(raw_payload)
    iq_fmt = str(meta.get("iq_fmt", "iq8_qneg")).lower()
    negate_q = iq_fmt in ("iq8_qneg", "cap16", "iq8_mirrored")

    default_fs = float(
        meta.get("sample_rate_hz")
        or (float(meta["rate_msps"]) * 1e6 if "rate_msps" in meta else sdr.DEFAULT_S3_RATE_HZ)
    )
    default_fc = float(
        meta.get("center_freq_hz")
        or (float(meta["freq_mhz"]) * 1e6 if "freq_mhz" in meta else 0.0)
    )

    bursts: list[dict[str, Any]] = []
    meta_bursts = meta.get("bursts")
    if isinstance(meta_bursts, list) and meta_bursts:
        # Multi-burst sidecar: slice every burst strictly by its own byte offset & sample count.
        running_off = 0
        for idx, bmeta in enumerate(meta_bursts):
            if not isinstance(bmeta, dict):
                continue
            b_samples = int(bmeta.get("samples") or meta.get("samples_per_burst") or 0)
            b_bytes = int(bmeta.get("bytes") or (b_samples * 2))
            b_off = int(bmeta["byte_offset"]) if "byte_offset" in bmeta else running_off
            running_off = b_off + b_bytes
            chunk = raw_payload[b_off : b_off + b_bytes]
            if len(chunk) % 2 != 0:
                chunk = chunk[:-1]
            unpacked = sdr.iq8_unpack(chunk, negate_q=negate_q) if chunk else []
            actual_crc = sdr.iq8_crc32_hex(chunk)
            exp_crc = str(bmeta.get("crc32") or "").lower()
            crc_ok = (not exp_crc) or (actual_crc == exp_crc)
            b_fs = float(
                bmeta.get("sample_rate_hz")
                or (float(bmeta["rate_msps"]) * 1e6 if "rate_msps" in bmeta else default_fs)
            )
            b_fc = float(
                bmeta.get("center_freq_hz")
                or (float(bmeta["freq_mhz"]) * 1e6 if "freq_mhz" in bmeta else default_fc)
            )
            cap_us = int(
                bmeta.get("capture_us")
                or round((len(unpacked) / max(b_fs, 1.0)) * 1_000_000.0)
            )
            bursts.append({
                "seq": int(bmeta.get("seq", idx)),
                "ts_us": int(bmeta.get("ts_us", idx * cap_us)),
                "capture_us": cap_us,
                "gap_us": int(bmeta.get("gap_us", 0)),
                "samples": unpacked,
                "sample_count": len(unpacked),
                "sample_rate_hz": b_fs,
                "center_freq_hz": b_fc,
                "crc32": actual_crc,
                "crc32_ok": crc_ok,
                "pll_in_window": bool(bmeta.get("pll_in_window", True)),
                "gain_mode": str(bmeta.get("gain_mode", meta.get("gain_mode", "unknown"))),
                "gain_code": bmeta.get("gain_code", meta.get("gain_code")),
                "clipped": int(bmeta.get("clipped", 0)),
                "iq_fmt": iq_fmt,
            })
    else:
        cap = sdr.load_iq8_capture(meta_path or iq_path, verify_crc=False)
        samps = cap["samples"]
        b_fs = float(cap["sample_rate_hz"])
        b_fc = float(cap["center_freq_hz"])
        cap_us = int(meta.get("capture_us") or round((len(samps) / max(b_fs, 1.0)) * 1_000_000.0))
        bursts.append({
            "seq": int(meta.get("seq", 0)),
            "ts_us": int(meta.get("ts_us", 0)),
            "capture_us": cap_us,
            "gap_us": int(meta.get("gap_us", 0)),
            "samples": samps,
            "sample_count": len(samps),
            "sample_rate_hz": b_fs,
            "center_freq_hz": b_fc,
            "crc32": cap["crc32"],
            "crc32_ok": bool(cap["crc32_ok"]),
            "pll_in_window": bool(meta.get("pll_in_window", True)),
            "gain_mode": str(meta.get("gain_mode", "unknown")),
            "gain_code": meta.get("gain_code"),
            "clipped": int(meta.get("clipped", 0)),
            "iq_fmt": cap["iq_fmt"],
        })

    exp_overall = str(meta.get("overall_crc32") or meta.get("crc32") or "").lower()
    overall_ok = ((not exp_overall) or (overall_crc == exp_overall)) and all(
        b["crc32_ok"] for b in bursts
    )
    rel_display = iq_path.relative_to(allowed_root.resolve()).as_posix()
    has_gaps = any(b["gap_us"] > 0 for b in bursts[1:]) if len(bursts) > 1 else False
    return {
        "id": session_id,
        "title": f"IQ8 Capture: {iq_path.stem} ({len(bursts)} burst{'s' if len(bursts) != 1 else ''})",
        "kind": "iq_capture",
        "source": rel_display,
        "description": (
            f"Disk IQ8 capture ({iq_path.name}, {len(raw_payload)} B, "
            f"{'CRC32 verified' if overall_ok else 'CRC32 MISMATCH'})."
        ),
        "sample_rate_hz": bursts[0]["sample_rate_hz"] if bursts else default_fs,
        "center_freq_hz": bursts[0]["center_freq_hz"] if bursts else default_fc,
        "has_iq": True,
        "has_walk_telemetry": False,
        "bursts": bursts,
        "overall_crc32": overall_crc,
        "overall_crc32_ok": overall_ok,
        "metadata": meta,
        "tags": ["iq8", "multi-burst" if len(bursts) > 1 else "single-burst"] + (["gaps"] if has_gaps else []),
    }


def _load_walk_or_telemetry_bundle(
    session_id: str,
    bundle_dir: Path,
    allowed_root: Path,
    *,
    is_rc1_example: bool = False,
) -> dict[str, Any]:
    """Load a Walk Survey export bundle or FlipperGotchi telemetry session."""
    bdir = bundle_dir.resolve()
    if not bdir.is_relative_to(allowed_root.resolve()):
        raise PathTraversalError("bundle path escapes allowed root")

    # 1. Inspect manifests (`walk_manifest.json`, `run_info.json`, `manifest.json`).
    manifest_data: dict[str, Any] = {}
    manifest_file: str | None = None
    manifest_status = "unavailable"
    manifest_errors: list[str] = []

    if (bdir / "walk_manifest.json").is_file():
        manifest_file = "walk_manifest.json"
        manifest_data = json.loads((bdir / "walk_manifest.json").read_text(encoding="utf-8"))
        checksums = manifest_data.get("artifact_sha256") or manifest_data.get("checksums") or {}
        if isinstance(checksums, dict) and checksums:
            bad: list[str] = []
            for rel, expected in checksums.items():
                try:
                    fp = resolve_confined_path(bdir, str(rel))
                    if not fp.is_file():
                        bad.append(f"missing: {rel}")
                    else:
                        actual = hashlib.sha256(fp.read_bytes()).hexdigest()
                        actual_lf = _sha256_lf(fp)
                        if expected not in (actual, actual_lf):
                            bad.append(f"checksum mismatch: {rel}")
                except PathTraversalError:
                    bad.append(f"unsafe path: {rel}")
            manifest_errors = bad
            manifest_status = "verified" if not bad else "failed"
        else:
            manifest_status = "present_no_checksums"
    elif (bdir / "run_info.json").is_file():
        manifest_file = "run_info.json"
        manifest_data = json.loads((bdir / "run_info.json").read_text(encoding="utf-8"))
        ok, errs = walk_manifest_verify.verify(bdir)
        if ok:
            manifest_status = "verified"
        elif errs == ["manifest has no artifact_sha256 entries"]:
            manifest_status = "unavailable"
            manifest_errors = errs
        else:
            manifest_status = "failed"
            manifest_errors = errs
    elif (bdir / "manifest.json").is_file():
        manifest_file = "manifest.json"
        manifest_data = json.loads((bdir / "manifest.json").read_text(encoding="utf-8"))
        lf_sums = manifest_data.get("checksums_sha256_lf") or {}
        if isinstance(lf_sums, dict) and lf_sums:
            bad = []
            for rel, expected in lf_sums.items():
                try:
                    fp = resolve_confined_path(bdir, str(rel))
                    if not fp.is_file():
                        bad.append(f"missing: {rel}")
                    elif _sha256_lf(fp) != str(expected):
                        bad.append(f"checksum mismatch: {rel}")
                except PathTraversalError:
                    bad.append(f"unsafe path: {rel}")
            manifest_errors = bad
            manifest_status = "verified" if not bad else "failed"

    # 2. Load precomputed summary JSON if present (`summary.json`, `expected_summary.json`, etc.).
    summary_data: dict[str, Any] = {}
    summary_file: str | None = None
    for cand_name in ("summary.json", "walk_bundle_report.json", "walk_report.json", "expected_summary.json"):
        cp = bdir / cand_name
        if cp.is_file():
            summary_file = cand_name
            try:
                summary_data = json.loads(cp.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                summary_data = {}
            break

    # 3. Extract Walk Survey analysis (if flippergotchi/ exists) or FlipperGotchi telemetry analysis.
    walk_report: dict[str, Any] | None = None
    fg_report: dict[str, Any] | None = None
    if (bdir / "flippergotchi").is_dir():
        try:
            walk_report = walk_analysis.analyse(bdir)
        except Exception:
            walk_report = None
    elif (bdir / "telemetry").is_dir() or (bdir / "modules").is_dir():
        try:
            fg_report = fg_analysis.analyze_inputs([bdir])
        except Exception:
            fg_report = None

    # 4. Assemble unified MARK timeline, rx_queue_peak reliability, discovery curve, and channels.
    marks: list[dict[str, Any]] = []
    reliability: dict[str, Any] = {}
    discovery_points: list[dict[str, Any]] = []
    unique_bssids = 0
    channel_rows: list[dict[str, Any]] = []
    csi_channels: list[dict[str, Any]] = []
    rf_segments: list[dict[str, Any]] = []

    if walk_report is not None:
        marks = list(walk_report.get("marks") or [])
        reliability = dict(walk_report.get("reliability") or {})
        disc = walk_report.get("discovery") or {}
        discovery_points = list(disc.get("points") or [])
        unique_bssids = int(disc.get("unique_bssids_total") or 0)
        rf_segments = list((walk_report.get("rf_context") or {}).get("segments") or [])
    if summary_data:
        # Support direct Walk summary.json schemas with marks / reliability / rx_queue_peak.
        if not marks and isinstance(summary_data.get("marks"), list):
            marks = list(summary_data["marks"])
        if not reliability:
            if isinstance(summary_data.get("reliability"), dict):
                reliability = dict(summary_data["reliability"])
            else:
                rel_keys = (
                    "rx_queue_peak_max",
                    "rx_queue_peak",
                    "queue_cap_bytes",
                    "uart_dropped_max_cumulative",
                    "uart_dropped",
                    "parser_errors_max",
                    "heap_free_bytes_min",
                    "radio_cleanup_logged",
                )
                extracted_rel = {k: summary_data[k] for k in rel_keys if k in summary_data}
                if "rx_queue_peak" in extracted_rel and "rx_queue_peak_max" not in extracted_rel:
                    extracted_rel["rx_queue_peak_max"] = extracted_rel["rx_queue_peak"]
                if "uart_dropped" in extracted_rel and "uart_dropped_max_cumulative" not in extracted_rel:
                    extracted_rel["uart_dropped_max_cumulative"] = extracted_rel["uart_dropped"]
                reliability = extracted_rel
        if not discovery_points and isinstance(summary_data.get("discovery"), dict):
            discovery_points = list(summary_data["discovery"].get("points") or [])
            unique_bssids = max(unique_bssids, int(summary_data["discovery"].get("unique_bssids_total") or 0))
        if unique_bssids == 0:
            totals = summary_data.get("totals") if isinstance(summary_data.get("totals"), dict) else {}
            unique_bssids = int(
                summary_data.get("unique_bssids")
                or totals.get("unique_aps")
                or 0
            )
        if isinstance(summary_data.get("channels"), list):
            channel_rows = list(summary_data["channels"])
        if isinstance(summary_data.get("csi_channels"), list):
            csi_channels = list(summary_data["csi_channels"])

    if fg_report is not None:
        if not channel_rows and isinstance(fg_report.get("channels"), list):
            channel_rows = list(fg_report["channels"])
        if not csi_channels and isinstance(fg_report.get("csi_channels"), list):
            csi_channels = list(fg_report["csi_channels"])
        if unique_bssids == 0:
            unique_bssids = int((fg_report.get("totals") or {}).get("unique_aps") or 0)
        # Inspect module JSONL for marks / rx_queue_peak / cleanup when not already extracted.
        mod_dir = bdir / "modules"
        if mod_dir.is_dir():
            rx_peaks: list[int] = []
            uart_drops: list[int] = []
            parser_errs: list[int] = []
            cleanup_events = 0
            for mp in sorted(mod_dir.glob("*.jsonl")):
                for line in mp.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(rec, dict):
                        continue
                    if rec.get("walk_event") == "mark" or rec.get("type") == "mark":
                        marks.append({
                            "tick": rec.get("tick", 0),
                            "elapsed_ms": rec.get("elapsed_ms", rec.get("tick", 0)),
                            "segment": rec.get("segment", rec.get("walk_segment", 0)),
                            "detail": rec.get("detail", ""),
                            "source": rec.get("source", "module_jsonl"),
                        })
                    if "rx_queue_peak" in rec and rec["rx_queue_peak"] is not None:
                        rx_peaks.append(int(rec["rx_queue_peak"]))
                    if "uart_dropped" in rec and rec["uart_dropped"] is not None:
                        uart_drops.append(int(rec["uart_dropped"]))
                    if "parser_errors" in rec and rec["parser_errors"] is not None:
                        parser_errs.append(int(rec["parser_errors"]))
                    if rec.get("type") == "radio_state" and rec.get("event") in ("stop-command", "worker-idle"):
                        cleanup_events += 1
            reliability.setdefault("rx_queue_peak_max", max(rx_peaks) if rx_peaks else 0)
            reliability.setdefault("uart_dropped_max_cumulative", max(uart_drops) if uart_drops else 0)
            reliability.setdefault("parser_errors_max", max(parser_errs) if parser_errs else 0)
            reliability.setdefault("radio_cleanup_logged", cleanup_events >= 2)
            reliability.setdefault("queue_cap_bytes", 4096)

    if manifest_data:
        if not marks and isinstance(manifest_data.get("marks"), list):
            marks = list(manifest_data["marks"])
        if "rx_queue_peak_max" not in reliability and "rx_queue_peak" in manifest_data:
            reliability["rx_queue_peak_max"] = manifest_data["rx_queue_peak"]
        if unique_bssids == 0 and "unique_bssids" in manifest_data:
            unique_bssids = int(manifest_data["unique_bssids"] or 0)

    # Ensure reliability always has canonical rx_queue_peak_max field for UI & tests.
    reliability.setdefault("rx_queue_peak_max", 0)
    reliability.setdefault("uart_dropped_max_cumulative", 0)
    reliability.setdefault("parser_errors_max", 0)
    reliability.setdefault("queue_cap_bytes", 4096)

    is_walk = bool(
        (bdir / "walk_manifest.json").is_file()
        or (bdir / "flippergotchi").is_dir()
        or manifest_data.get("mode") == "walk_survey"
        or summary_data.get("type") == "walk_survey_analysis"
        or marks
    )
    kind = "walk_survey" if (is_walk and not is_rc1_example) else "telemetry_session"
    title = (
        "Sanitized RC1 Sample Session (examples/rc1_sample_session)"
        if is_rc1_example
        else (f"Walk Survey: {bdir.name}" if kind == "walk_survey" else f"Telemetry Session: {bdir.name}")
    )
    try:
        rel_display = bdir.relative_to(allowed_root.resolve()).as_posix()
        if rel_display == ".":
            rel_display = bdir.name
    except ValueError:
        rel_display = bdir.name

    return {
        "id": session_id,
        "title": title,
        "kind": kind,
        "source": rel_display,
        "description": (
            manifest_data.get("description")
            or f"Offline {'Walk Survey' if kind == 'walk_survey' else 'FlipperGotchi telemetry'} bundle ({bdir.name})."
        ),
        "sample_rate_hz": None,
        "center_freq_hz": None,
        "has_iq": False,
        "has_walk_telemetry": True,
        "bursts": [],
        "metadata": {
            "manifest_file": manifest_file,
            "manifest_status": manifest_status,
            "manifest_errors": manifest_errors,
            "summary_file": summary_file,
            "manifest": manifest_data,
        },
        "walk_telemetry": {
            "manifest_file": manifest_file,
            "manifest_status": manifest_status,
            "manifest_errors": manifest_errors,
            "summary_file": summary_file,
            "unique_bssids": unique_bssids,
            "marks": marks,
            "mark_count": len(marks),
            "reliability": reliability,
            "discovery_curve": discovery_points,
            "rf_segments": rf_segments,
            "channels": channel_rows,
            "csi_channels": csi_channels,
            "totals": (fg_report or summary_data).get("totals", {}),
            "signal_model": (fg_report or summary_data).get("signal_model", {}),
        },
        "tags": (
            ["example", "rc1", "telemetry", "csi"]
            if is_rc1_example
            else (["walk-survey", "telemetry"] + (["marks"] if marks else []))
        ),
    }


# =====================================================================
# Observatory Session Catalog & Cached DSP Computation Store
# =====================================================================


class ObservatoryStore:
    """Thread-safe session registry and DSP cache backed by ``sdr_signal_analysis``."""

    def __init__(
        self,
        *,
        sessions_dirs: Sequence[Path] = (),
        include_example_session: bool = True,
        include_demos: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self.sessions_dirs: list[Path] = [Path(d).resolve() for d in sessions_dirs if Path(d).is_dir()]
        self.include_example_session = bool(include_example_session)
        self.include_demos = bool(include_demos)
        self._entries: dict[str, dict[str, Any]] = {}
        self._loaded_cache: dict[str, dict[str, Any]] = {}
        self._cellular_cache: dict[tuple[str, str, float, str, bool], dict[str, Any]] = {}
        self.refresh_catalog()

    def allowed_roots(self) -> list[Path]:
        roots = list(self.sessions_dirs)
        if self.include_example_session and EXAMPLE_SESSION_DIR.is_dir():
            roots.append(EXAMPLE_SESSION_DIR.resolve())
        return roots

    def refresh_catalog(self) -> None:
        """Discover built-in demos, disk IQ8 captures, Walk bundles, and RC1 example."""
        with self._lock:
            entries: dict[str, dict[str, Any]] = {}

            if self.include_demos:
                demo_specs = (
                    (
                        "demo-lte-band1-multiburst",
                        "Demo: EU Band 1 LTE Multi-Burst + Clock Spur (4 Bursts, Gap-Aware)",
                        "demo_iq",
                        "builtin:synthetic_demo",
                        4,
                        sdr.DEFAULT_S3_RATE_HZ,
                        2_140_000_000.0,
                        True,
                        False,
                        True,
                        ["demo", "lte", "multi-burst", "gaps", "spur"],
                        _build_demo_lte_multiburst,
                    ),
                    (
                        "demo-nr-band7-single",
                        "Demo: EU Band 7 5G NR SSB Single-Burst (2655 MHz)",
                        "demo_iq",
                        "builtin:synthetic_demo",
                        1,
                        sdr.DEFAULT_S3_RATE_HZ,
                        2_655_000_000.0,
                        True,
                        False,
                        False,
                        ["demo", "5g-nr", "single-burst", "continuous"],
                        _build_demo_nr_single,
                    ),
                    (
                        "demo-spur-indoor-nodecode",
                        "Demo: Indoor Band 1 DC Offset & Clock Spurs (Honest no_indoor_decode)",
                        "demo_iq",
                        "builtin:synthetic_demo",
                        2,
                        sdr.DEFAULT_S3_RATE_HZ,
                        2_140_000_000.0,
                        True,
                        False,
                        True,
                        ["demo", "spur", "dc-offset", "no-indoor-decode", "gaps"],
                        _build_demo_spur_nodecode,
                    ),
                )
                for (sid, title, kind, src, bcnt, fs, fc, has_iq, has_walk, has_gaps, tags, builder) in demo_specs:
                    entries[sid] = {
                        "id": sid,
                        "title": title,
                        "kind": kind,
                        "source": src,
                        "burst_count": bcnt,
                        "sample_rate_hz": fs,
                        "center_freq_hz": fc,
                        "has_iq": has_iq,
                        "has_walk_telemetry": has_walk,
                        "has_gaps": has_gaps,
                        "tags": tags,
                        "_loader": builder,
                    }

            if self.include_example_session and EXAMPLE_SESSION_DIR.is_dir():
                sid = "example-rc1-sample-session"
                ex_root = EXAMPLE_SESSION_DIR.resolve()
                entries[sid] = {
                    "id": sid,
                    "title": "Sanitized RC1 Sample Session (examples/rc1_sample_session)",
                    "kind": "telemetry_session",
                    "source": "examples/rc1_sample_session",
                    "burst_count": 0,
                    "sample_rate_hz": None,
                    "center_freq_hz": None,
                    "has_iq": False,
                    "has_walk_telemetry": True,
                    "has_gaps": False,
                    "tags": ["example", "rc1", "telemetry", "csi"],
                    "_loader": lambda _sid=sid, _d=ex_root: _load_walk_or_telemetry_bundle(
                        _sid, _d, _d, is_rc1_example=True
                    ),
                }

            for root in self.sessions_dirs:
                self._scan_sessions_dir(root, entries)

            self._entries = entries

    def _unique_id(self, base: str, entries: dict[str, dict[str, Any]]) -> str:
        clean = _slugify(base)
        if clean not in entries:
            return clean
        suffix = 2
        while f"{clean}-{suffix}" in entries:
            suffix += 1
        return f"{clean}-{suffix}"

    def _is_walk_or_telemetry_dir(self, d: Path) -> bool:
        if not d.is_dir():
            return False
        if (d / "walk_manifest.json").is_file():
            return True
        if (d / "run_info.json").is_file() and (
            (d / "flippergotchi").is_dir()
            or (d / "telemetry").is_dir()
            or (d / "modules").is_dir()
            or (d / "summary.json").is_file()
        ):
            return True
        if (d / "manifest.json").is_file() and (
            (d / "telemetry").is_dir() or (d / "expected_summary.json").is_file()
        ):
            return True
        if (d / "summary.json").is_file() and ((d / "telemetry").is_dir() or (d / "modules").is_dir()):
            return True
        return False

    def _scan_sessions_dir(self, root: Path, entries: dict[str, dict[str, Any]]) -> None:
        root_res = root.resolve()
        seen_iq_files: set[Path] = set()

        def _walk(cur: Path, depth: int) -> None:
            if depth > 3:
                return
            cur_res = cur.resolve()
            if not cur_res.is_relative_to(root_res):
                return

            if self._is_walk_or_telemetry_dir(cur_res):
                rel = cur_res.relative_to(root_res).as_posix()
                base_name = f"walk-{cur_res.name}" if rel == "." else f"walk-{rel.replace('/', '-')}"
                sid = self._unique_id(base_name, entries)
                entries[sid] = {
                    "id": sid,
                    "title": f"Walk / Telemetry Bundle: {cur_res.name}",
                    "kind": "walk_survey",
                    "source": rel if rel != "." else cur_res.name,
                    "burst_count": 0,
                    "sample_rate_hz": None,
                    "center_freq_hz": None,
                    "has_iq": False,
                    "has_walk_telemetry": True,
                    "has_gaps": False,
                    "tags": ["walk-survey", "telemetry"],
                    "_loader": lambda _sid=sid, _d=cur_res, _r=root_res: _load_walk_or_telemetry_bundle(
                        _sid, _d, _r
                    ),
                }

            try:
                children = sorted(cur_res.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                return

            # First pair .json sidecars with .iq8 payloads.
            for child in children:
                if child.is_file() and child.suffix.lower() == ".json":
                    try:
                        c_res = child.resolve()
                        if not c_res.is_relative_to(root_res):
                            continue
                        meta = json.loads(c_res.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        continue
                    if not isinstance(meta, dict):
                        continue
                    iq_cand_name = meta.get("iq_file")
                    if iq_cand_name:
                        try:
                            iq_cand = resolve_confined_path(c_res.parent, str(iq_cand_name))
                        except PathTraversalError:
                            continue
                    else:
                        iq_cand = c_res.with_suffix(".iq8")
                    if not iq_cand.is_file():
                        continue
                    seen_iq_files.add(iq_cand.resolve())
                    rel = c_res.relative_to(root_res).as_posix()
                    sid = self._unique_id(f"iq-{rel[:-5].replace('/', '-')}", entries)
                    bursts_meta = meta.get("bursts")
                    bcnt = len(bursts_meta) if isinstance(bursts_meta, list) and bursts_meta else 1
                    has_gaps = bool(
                        isinstance(bursts_meta, list)
                        and len(bursts_meta) > 1
                        and any(int(b.get("gap_us", 0)) > 0 for b in bursts_meta[1:] if isinstance(b, dict))
                    )
                    fs = float(
                        meta.get("sample_rate_hz")
                        or (float(meta["rate_msps"]) * 1e6 if "rate_msps" in meta else sdr.DEFAULT_S3_RATE_HZ)
                    )
                    fc = float(
                        meta.get("center_freq_hz")
                        or (float(meta["freq_mhz"]) * 1e6 if "freq_mhz" in meta else 0.0)
                    )
                    entries[sid] = {
                        "id": sid,
                        "title": f"IQ8 Capture: {c_res.stem} ({bcnt} burst{'s' if bcnt != 1 else ''})",
                        "kind": "iq_capture",
                        "source": rel,
                        "burst_count": bcnt,
                        "sample_rate_hz": fs,
                        "center_freq_hz": fc,
                        "has_iq": True,
                        "has_walk_telemetry": False,
                        "has_gaps": has_gaps,
                        "tags": ["iq8", "multi-burst" if bcnt > 1 else "single-burst"] + (["gaps"] if has_gaps else []),
                        "_loader": lambda _sid=sid, _p=c_res, _r=root_res: _load_iq8_session_from_disk(
                            _sid, _p, _r
                        ),
                    }

            # Then pick up any standalone .iq8 files without a sidecar.
            for child in children:
                if child.is_file() and child.suffix.lower() == ".iq8":
                    c_res = child.resolve()
                    if not c_res.is_relative_to(root_res) or c_res in seen_iq_files:
                        continue
                    rel = c_res.relative_to(root_res).as_posix()
                    sid = self._unique_id(f"iq-{rel[:-4].replace('/', '-')}", entries)
                    entries[sid] = {
                        "id": sid,
                        "title": f"IQ8 Capture: {c_res.stem} (1 burst)",
                        "kind": "iq_capture",
                        "source": rel,
                        "burst_count": 1,
                        "sample_rate_hz": sdr.DEFAULT_S3_RATE_HZ,
                        "center_freq_hz": 0.0,
                        "has_iq": True,
                        "has_walk_telemetry": False,
                        "has_gaps": False,
                        "tags": ["iq8", "single-burst"],
                        "_loader": lambda _sid=sid, _p=c_res, _r=root_res: _load_iq8_session_from_disk(
                            _sid, _p, _r
                        ),
                    }

            for child in children:
                if child.is_dir() and not child.name.startswith(".") and child.name != "flippergotchi":
                    _walk(child, depth + 1)

        _walk(root_res, 0)

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._lock:
            out: list[dict[str, Any]] = []
            for entry in self._entries.values():
                out.append({k: v for k, v in entry.items() if not k.startswith("_")})
            return out

    def get_session(self, raw_session_id: str) -> dict[str, Any]:
        sid = validate_session_id(raw_session_id)
        with self._lock:
            if sid in self._loaded_cache:
                return self._loaded_cache[sid]
            entry = self._entries.get(sid)
            if entry is None:
                raise SessionNotFoundError(f"session not found: {sid}")
            loader = entry["_loader"]
        loaded = loader()
        with self._lock:
            self._loaded_cache[sid] = loaded
            return loaded

    # -----------------------------------------------------------------
    # Tab 1: Overview & Sessions
    # -----------------------------------------------------------------
    def get_overview(self, raw_session_id: str) -> dict[str, Any]:
        sess = self.get_session(raw_session_id)
        bursts_summary: list[dict[str, Any]] = []
        total_cap_us = 0
        total_gap_us = 0
        for idx, b in enumerate(sess.get("bursts", [])):
            cap_us = int(b.get("capture_us", 0))
            gap_us = int(b.get("gap_us", 0)) if idx > 0 else 0
            total_cap_us += cap_us
            total_gap_us += gap_us
            bursts_summary.append({
                "burst_index": idx,
                "seq": b["seq"],
                "ts_us": b["ts_us"],
                "capture_us": cap_us,
                "gap_us": int(b.get("gap_us", 0)),
                "sample_count": b["sample_count"],
                "sample_rate_hz": b["sample_rate_hz"],
                "center_freq_hz": b["center_freq_hz"],
                "crc32": b["crc32"],
                "crc32_ok": b["crc32_ok"],
                "pll_in_window": b.get("pll_in_window", True),
                "gain_mode": b.get("gain_mode"),
                "gain_code": b.get("gain_code"),
                "clipped": b.get("clipped", 0),
                "note": b.get("note", ""),
            })
        total_span_us = total_cap_us + total_gap_us
        eta = (total_cap_us / total_span_us) if total_span_us > 0 else None
        out: dict[str, Any] = {
            "schema": "fg-observatory-overview-v1",
            "id": sess["id"],
            "title": sess["title"],
            "kind": sess["kind"],
            "source": sess["source"],
            "description": sess.get("description", ""),
            "has_iq": sess["has_iq"],
            "has_walk_telemetry": sess["has_walk_telemetry"],
            "sample_rate_hz": sess.get("sample_rate_hz"),
            "center_freq_hz": sess.get("center_freq_hz"),
            "burst_count": len(bursts_summary),
            "bursts": bursts_summary,
            "timing": {
                "total_capture_us": total_cap_us,
                "total_gap_us": total_gap_us,
                "total_span_us": total_span_us,
                "capture_duty_cycle": round(eta, 6) if eta is not None else None,
                "has_discontinuities": total_gap_us > 0,
            },
            "tags": sess.get("tags", []),
            "metadata": sess.get("metadata", {}),
        }
        if "walk_telemetry" in sess:
            out["walk_telemetry"] = sess["walk_telemetry"]
        return out

    # -----------------------------------------------------------------
    # Tab 2: Spectrum (reusing sdr.compute_spectrum + CFAR + Noise/Spur)
    # -----------------------------------------------------------------
    def get_spectrum(
        self,
        raw_session_id: str,
        *,
        burst_param: str = "all",
        fft_size: int = 512,
        window: str = "hann",
        remove_dc: bool = True,
    ) -> dict[str, Any]:
        sess = self.get_session(raw_session_id)
        if not sess["has_iq"] or not sess.get("bursts"):
            wt = sess.get("walk_telemetry", {})
            return {
                "schema": "fg-observatory-spectrum-v1",
                "session_id": sess["id"],
                "iq_available": False,
                "session_kind": sess["kind"],
                "reason": (
                    "Telemetry / Walk Survey session contains Wi-Fi channel telemetry "
                    "rather than raw IQ8 baseband samples."
                ),
                "freqs_hz": [],
                "freqs_mhz": [],
                "psd_db": [],
                "cfar_threshold_db": [],
                "cfar_detections": [],
                "spurs": [],
                "wifi_channels": wt.get("channels", []),
            }

        if window.lower() not in ALLOWED_WINDOWS:
            raise ValueError(f"unsupported window {window!r}; expected one of {sorted(ALLOWED_WINDOWS)}")
        if fft_size not in ALLOWED_FFT_SIZES:
            raise ValueError(f"unsupported fft_size {fft_size}; expected one of {sorted(ALLOWED_FFT_SIZES)}")

        bursts = sess["bursts"]
        if burst_param.lower() == "all":
            selected_indices = list(range(len(bursts)))
        else:
            b_idx = int(burst_param)
            if not (0 <= b_idx < len(bursts)):
                raise ValueError(f"burst index {b_idx} out of range [0, {len(bursts) - 1}]")
            selected_indices = [b_idx]

        # Compute spectrum strictly per burst (NEVER concatenating discontinuous bursts!).
        first_b = bursts[selected_indices[0]]
        fs = float(first_b["sample_rate_hz"])
        fc = float(first_b["center_freq_hz"])
        min_len = min(len(bursts[i]["samples"]) for i in selected_indices)
        eff_fft = min(fft_size, 1 << (max(64, min_len).bit_length() - 1))

        per_burst_spectra: list[dict[str, Any]] = []
        total_segments = 0
        for idx in selected_indices:
            b = bursts[idx]
            sp = sdr.compute_spectrum(
                b["samples"],
                float(b["sample_rate_hz"]),
                fft_size=eff_fft,
                window=window.lower(),
                center_freq_hz=float(b["center_freq_hz"]),
                remove_dc=remove_dc,
            )
            per_burst_spectra.append(sp)
            total_segments += int(sp["segments"])

        if len(per_burst_spectra) == 1:
            agg_lin = per_burst_spectra[0]["psd_linear"]
            freqs_hz = per_burst_spectra[0]["freqs_hz"]
            enbw_hz = per_burst_spectra[0]["enbw_hz"]
        else:
            freqs_hz = per_burst_spectra[0]["freqs_hz"]
            enbw_hz = per_burst_spectra[0]["enbw_hz"]
            n_bins = len(freqs_hz)
            inv_k = 1.0 / len(per_burst_spectra)
            agg_lin = [
                sum(sp["psd_linear"][k] for sp in per_burst_spectra) * inv_k
                for k in range(n_bins)
            ]

        psd_db = [round(10.0 * math.log10(max(v, 1e-18)), 3) for v in agg_lin]
        peak_bin = max(range(len(agg_lin)), key=lambda k: agg_lin[k])
        noise_floor_db = round(float(statistics.median(psd_db)), 3)
        peak_db = psd_db[peak_bin]

        cfar = sdr.detect_signals_cfar(
            freqs_hz,
            agg_lin,
            num_averages=max(1, total_segments),
        )
        # Spur & noise-floor diagnostics from primary selected burst via sdr_signal_analysis.
        nsc = sdr.analyze_noise_spur_clipping(
            first_b["samples"],
            fs,
            fft_size=eff_fft,
            center_freq_hz=fc,
        )

        cfar_out = [
            {
                "bin_index": d["bin_index"],
                "freq_hz": round(d["freq_hz"], 2),
                "freq_mhz": round(d["freq_hz"] / 1e6, 6),
                "offset_khz": round((d["freq_hz"] - fc) / 1e3, 2),
                "peak_db": round(d["peak_db"], 2),
                "threshold_db": round(d["threshold_db"], 2),
                "noise_db": round(d["noise_db"], 2),
                "snr_db": round(d["snr_db"], 2),
                "bandwidth_khz": round(d["bandwidth_hz"] / 1e3, 2),
            }
            for d in cfar["detections"][:32]
        ]
        spurs_out = [
            {
                "bin_index": s["bin_index"],
                "freq_hz": round(s["freq_hz"], 2),
                "freq_mhz": round(s["freq_hz"] / 1e6, 6),
                "offset_khz": round((s["freq_hz"] - fc) / 1e3, 2),
                "power_db": round(s["power_db"], 2),
                "local_floor_db": round(s["local_floor_db"], 2),
                "prominence_db": round(s["prominence_db"], 2),
            }
            for s in nsc["spurs"][:24]
        ]

        return {
            "schema": "fg-observatory-spectrum-v1",
            "session_id": sess["id"],
            "iq_available": True,
            "burst_selection": burst_param,
            "burst_count": len(bursts),
            "bursts_averaged": len(selected_indices),
            "gap_aware_averaging": len(selected_indices) > 1,
            "sample_rate_hz": fs,
            "center_freq_hz": fc,
            "center_freq_mhz": round(fc / 1e6, 6),
            "fft_size": eff_fft,
            "window": window.lower(),
            "remove_dc": remove_dc,
            "segments": total_segments,
            "enbw_hz": round(enbw_hz, 2),
            "freqs_hz": [round(f, 2) for f in freqs_hz],
            "freqs_mhz": [round(f / 1e6, 6) for f in freqs_hz],
            "psd_db": psd_db,
            "noise_floor_db": noise_floor_db,
            "cfar_threshold_db": [round(v, 3) for v in cfar["threshold_db"]],
            "peak_bin": peak_bin,
            "peak_freq_hz": round(freqs_hz[peak_bin], 2),
            "peak_freq_mhz": round(freqs_hz[peak_bin] / 1e6, 6),
            "peak_db": peak_db,
            "snr_db": round(peak_db - noise_floor_db, 3),
            "cfar_detections": cfar_out,
            "spurs": spurs_out,
            "spur_count": len(spurs_out),
            "dc_offset_mag": round(nsc["dc_offset_mag"], 3),
            "dc_spur_prominence_db": round(nsc["dc_spur_prominence_db"], 3),
            "spectral_flatness": round(nsc["spectral_flatness"], 5),
            "dynamic_range_db": round(nsc["dynamic_range_db"], 3),
            "clipping_pct": round(nsc["clipping_pct"], 4),
            "headroom_db": round(nsc["headroom_db"], 3),
            "calibration_note": (
                "Relative uncalibrated PSD in dB (sdr_calibrated=0; driver power readbacks "
                "are not externally calibrated dBm measurements)."
            ),
        }

    # -----------------------------------------------------------------
    # Tab 3: Gap-Aware Time-Frequency Waterfall
    # -----------------------------------------------------------------
    def get_waterfall(
        self,
        raw_session_id: str,
        *,
        fft_size: int = 256,
        window: str = "hann",
        remove_dc: bool = True,
        max_frames_per_burst: int = 24,
    ) -> dict[str, Any]:
        sess = self.get_session(raw_session_id)
        if not sess["has_iq"] or not sess.get("bursts"):
            return {
                "schema": "fg-observatory-waterfall-v1",
                "session_id": sess["id"],
                "iq_available": False,
                "session_kind": sess["kind"],
                "reason": "Telemetry / Walk Survey session has no raw IQ8 baseband bursts.",
                "freqs_hz": [],
                "freqs_mhz": [],
                "segments": [],
                "rows": [],
                "has_discontinuities": False,
            }

        if window.lower() not in ALLOWED_WINDOWS:
            raise ValueError(f"unsupported window {window!r}")
        if fft_size not in ALLOWED_FFT_SIZES:
            raise ValueError(f"unsupported fft_size {fft_size}")

        bursts = sess["bursts"]
        min_len = min(len(b["samples"]) for b in bursts)
        eff_fft = min(fft_size, 1 << (max(64, min_len).bit_length() - 1))
        fs0 = float(bursts[0]["sample_rate_hz"])
        fc0 = float(bursts[0]["center_freq_hz"])
        freqs_hz = sdr.fft_freqs_shifted(eff_fft, fs0, fc0)

        segments: list[dict[str, Any]] = []
        rows: list[dict[str, Any]] = []
        all_db: list[float] = []
        total_cap_us = 0
        total_gap_us = 0
        gap_count = 0
        prev_end_us: int | None = None

        for b_idx, b in enumerate(bursts):
            samps = b["samples"]
            fs = float(b["sample_rate_hz"])
            fc = float(b["center_freq_hz"])
            ts_us = int(b["ts_us"])
            cap_us = int(b["capture_us"] or round((len(samps) / max(fs, 1.0)) * 1_000_000.0))

            # Determine explicit inter-burst discontinuity from gap_us or ts_us jump.
            explicit_gap_us = 0
            if b_idx > 0:
                meta_gap = int(b.get("gap_us", 0))
                ts_gap = max(0, ts_us - prev_end_us) if prev_end_us is not None else 0
                explicit_gap_us = meta_gap if meta_gap > 0 else ts_gap

            if explicit_gap_us > 0:
                gap_start = prev_end_us if prev_end_us is not None else max(0, ts_us - explicit_gap_us)
                gap_end = gap_start + explicit_gap_us
                gap_label = f"GAP +{explicit_gap_us / 1000.0:.2f} ms (no IQ captured)"
                segments.append({
                    "kind": "gap",
                    "gap_index": gap_count,
                    "before_burst": b_idx - 1,
                    "after_burst": b_idx,
                    "start_us": gap_start,
                    "end_us": gap_end,
                    "duration_us": explicit_gap_us,
                    "label": gap_label,
                })
                rows.append({
                    "type": "gap",
                    "gap_index": gap_count,
                    "start_us": gap_start,
                    "end_us": gap_end,
                    "duration_us": explicit_gap_us,
                    "label": gap_label,
                })
                total_gap_us += explicit_gap_us
                gap_count += 1

            # Choose hop size to bound per-burst frames cleanly while covering the full burst.
            n_s = len(samps)
            if n_s <= eff_fft:
                hop = eff_fft
            else:
                hop = max(eff_fft // 2, int(math.ceil((n_s - eff_fft) / max(1, max_frames_per_burst - 1))))

            wf = sdr.compute_waterfall(
                samps,
                fs,
                fft_size=eff_fft,
                hop_size=hop,
                window=window.lower(),
                center_freq_hz=fc,
                remove_dc=remove_dc,
                start_time_s=ts_us / 1_000_000.0,
            )
            rounded_rows = [[round(v, 2) for v in row] for row in wf["power_db"]]
            times_us = [round(t_s * 1_000_000.0, 2) for t_s in wf["times_s"]]
            for r_i, (t_u, p_row) in enumerate(zip(times_us, rounded_rows)):
                all_db.extend(p_row)
                rows.append({
                    "type": "spectrum",
                    "burst_index": b_idx,
                    "seq": b["seq"],
                    "frame_in_burst": r_i,
                    "time_us": t_u,
                    "power_db": p_row,
                })

            segments.append({
                "kind": "burst",
                "burst_index": b_idx,
                "seq": b["seq"],
                "start_us": ts_us,
                "end_us": ts_us + cap_us,
                "capture_us": cap_us,
                "gap_us_before": explicit_gap_us,
                "sample_count": len(samps),
                "frame_count": len(rounded_rows),
                "times_us": times_us,
                "crc32": b["crc32"],
                "crc32_ok": b["crc32_ok"],
            })
            total_cap_us += cap_us
            prev_end_us = ts_us + cap_us

        total_span_us = total_cap_us + total_gap_us
        eta = (total_cap_us / total_span_us) if total_span_us > 0 else 1.0
        min_db = round(min(all_db), 2) if all_db else -100.0
        max_db = round(max(all_db), 2) if all_db else 0.0
        med_db = round(float(statistics.median(all_db)), 2) if all_db else -50.0

        return {
            "schema": "fg-observatory-waterfall-v1",
            "session_id": sess["id"],
            "iq_available": True,
            "sample_rate_hz": fs0,
            "center_freq_hz": fc0,
            "center_freq_mhz": round(fc0 / 1e6, 6),
            "fft_size": eff_fft,
            "window": window.lower(),
            "remove_dc": remove_dc,
            "burst_count": len(bursts),
            "gap_count": gap_count,
            "has_discontinuities": gap_count > 0,
            "continuity_mode": "discontinuous_multiburst" if gap_count > 0 else "continuous_single_burst",
            "total_capture_us": total_cap_us,
            "total_gap_us": total_gap_us,
            "total_span_us": total_span_us,
            "capture_duty_cycle": round(eta, 6),
            "continuity_honesty_note": (
                f"Discontinuous multi-burst capture: {len(bursts)} continuous windows separated by "
                f"{gap_count} explicit inter-burst gap(s) totaling {total_gap_us / 1000.0:.2f} ms "
                f"(duty cycle eta={eta * 100.0:.2f}%). Gaps are rendered explicitly and never interpolated."
                if gap_count > 0
                else "Single continuous capture window with zero inter-burst gaps."
            ),
            "freqs_hz": [round(f, 2) for f in freqs_hz],
            "freqs_mhz": [round(f / 1e6, 6) for f in freqs_hz],
            "min_db": min_db,
            "max_db": max_db,
            "median_db": med_db,
            "segments": segments,
            "rows": rows,
        }

    # -----------------------------------------------------------------
    # Tab 4: IQ Explorer (reusing sdr.analyze_iq_explorer & noise/spur/clip)
    # -----------------------------------------------------------------
    def get_iq(
        self,
        raw_session_id: str,
        *,
        burst_index: int = 0,
        max_points: int = 512,
    ) -> dict[str, Any]:
        sess = self.get_session(raw_session_id)
        if not sess["has_iq"] or not sess.get("bursts"):
            return {
                "schema": "fg-observatory-iq-v1",
                "session_id": sess["id"],
                "iq_available": False,
                "session_kind": sess["kind"],
                "reason": "Telemetry / Walk Survey session has no raw IQ8 samples.",
            }

        bursts = sess["bursts"]
        if not (0 <= burst_index < len(bursts)):
            raise ValueError(f"burst index {burst_index} out of range [0, {len(bursts) - 1}]")

        b = bursts[burst_index]
        samps = b["samples"]
        fs = float(b["sample_rate_hz"])
        fc = float(b["center_freq_hz"])
        n = len(samps)
        cap_pts = max(32, min(1024, int(max_points)))

        iq_stats = sdr.analyze_iq_explorer(samps, fs, max_constellation_points=cap_pts)
        nsc = sdr.analyze_noise_spur_clipping(samps, fs, center_freq_hz=fc)

        # Decimated time-domain trace for responsive canvas plotting.
        stride = max(1, n // cap_pts)
        trace_idx: list[int] = []
        trace_us: list[float] = []
        trace_i: list[float] = []
        trace_q: list[float] = []
        trace_mag: list[float] = []
        for k in range(0, n, stride):
            if len(trace_idx) >= cap_pts:
                break
            z = samps[k]
            trace_idx.append(k)
            trace_us.append(round((k / fs) * 1_000_000.0, 3))
            trace_i.append(round(z.real, 3))
            trace_q.append(round(z.imag, 3))
            trace_mag.append(round(math.hypot(z.real, z.imag), 3))

        # Amplitude distribution histogram (24 bins across [0, max_mag]).
        n_amp_bins = 24
        mags = [math.hypot(z.real, z.imag) for z in samps]
        max_m = max(max(mags), 1.0)
        amp_counts = [0] * n_amp_bins
        for m in mags:
            bi = min(n_amp_bins - 1, int((m / max_m) * n_amp_bins))
            amp_counts[bi] += 1
        amp_edges = [round((k * max_m) / n_amp_bins, 3) for k in range(n_amp_bins + 1)]

        # Phase distribution histogram (24 bins across [-180 deg, +180 deg]).
        n_ph_bins = 24
        ph_counts = [0] * n_ph_bins
        for z in samps:
            deg = math.degrees(math.atan2(z.imag, z.real))
            bi = min(n_ph_bins - 1, max(0, int(((deg + 180.0) / 360.0) * n_ph_bins)))
            ph_counts[bi] += 1
        ph_edges = [round(-180.0 + (360.0 * k) / n_ph_bins, 1) for k in range(n_ph_bins + 1)]

        return {
            "schema": "fg-observatory-iq-v1",
            "session_id": sess["id"],
            "iq_available": True,
            "burst_index": burst_index,
            "burst_count": len(bursts),
            "seq": b["seq"],
            "ts_us": b["ts_us"],
            "capture_us": b["capture_us"],
            "gap_us": b["gap_us"],
            "sample_count": n,
            "sample_rate_hz": fs,
            "center_freq_hz": fc,
            "crc32": b["crc32"],
            "crc32_ok": b["crc32_ok"],
            "metrics": {
                "i_mean": round(iq_stats["i_mean"], 4),
                "q_mean": round(iq_stats["q_mean"], 4),
                "dc_offset_mag": round(iq_stats["dc_offset_mag"], 4),
                "i_std": round(iq_stats["i_std"], 4),
                "q_std": round(iq_stats["q_std"], 4),
                "rms_mag": round(iq_stats["rms_mag"], 4),
                "peak_mag": round(iq_stats["peak_mag"], 4),
                "papr_db": round(iq_stats["papr_db"], 3),
                "amplitude_percentiles": {
                    k: round(v, 3) for k, v in iq_stats["amplitude_percentiles"].items()
                },
                "phase_mean_deg": round(math.degrees(iq_stats["phase_mean_rad"]), 3),
                "phase_std_deg": round(math.degrees(iq_stats["phase_std_rad"]), 3),
                "mean_inst_freq_hz": round(iq_stats["mean_inst_freq_hz"], 2),
                "iq_gain_imbalance_db": round(iq_stats["iq_gain_imbalance_db"], 4),
                "iq_quadrature_error_deg": round(iq_stats["iq_quadrature_error_deg"], 4),
                "image_rejection_est_db": round(iq_stats["image_rejection_est_db"], 3),
                "clipping_pct": round(nsc["clipping_pct"], 4),
                "clipped_samples": nsc["clipped_samples"],
                "clipped_i": nsc["clipped_i"],
                "clipped_q": nsc["clipped_q"],
                "headroom_db": round(nsc["headroom_db"], 3),
                "dc_spur_prominence_db": round(nsc["dc_spur_prominence_db"], 3),
                "spectral_flatness": round(nsc["spectral_flatness"], 5),
            },
            "time_trace": {
                "sample_indices": trace_idx,
                "time_us": trace_us,
                "i": trace_i,
                "q": trace_q,
                "mag": trace_mag,
            },
            "constellation_points": iq_stats["constellation_points"],
            "amplitude_histogram": {"bin_edges": amp_edges, "counts": amp_counts},
            "phase_histogram": {"bin_edges_deg": ph_edges, "counts": ph_counts},
        }

    # -----------------------------------------------------------------
    # Tab 5: Cellular Broadcast Decode (per-burst LTE + 5G NR, honest no_indoor_decode)
    # -----------------------------------------------------------------
    def get_cellular(
        self,
        raw_session_id: str,
        *,
        standard: str = "both",
        max_cfo_hz: float = 60_000.0,
        decimator: str = "fir",
        remove_dc: bool = True,
        force_rerun: bool = False,
    ) -> dict[str, Any]:
        sess = self.get_session(raw_session_id)
        std_clean = standard.lower()
        dec_clean = decimator.lower()
        if std_clean not in ALLOWED_STANDARDS:
            raise ValueError(f"unsupported standard {standard!r}; expected one of {sorted(ALLOWED_STANDARDS)}")
        if dec_clean not in ALLOWED_DECIMATORS:
            raise ValueError(f"unsupported decimator {decimator!r}; expected one of {sorted(ALLOWED_DECIMATORS)}")
        if not (0.0 <= max_cfo_hz <= 120_000.0):
            raise ValueError(f"max_cfo_hz out of range [0, 120000]: {max_cfo_hz}")

        if not sess["has_iq"] or not sess.get("bursts"):
            return {
                "schema": "fg-observatory-cellular-v1",
                "session_id": sess["id"],
                "iq_available": False,
                "session_kind": sess["kind"],
                "verdict": "not_applicable_telemetry_only",
                "reason": "Telemetry / Walk Survey session has no raw IQ8 baseband bursts for LTE/NR decoding.",
                "bursts": [],
                "summary": {
                    "burst_count": 0,
                    "decoded_bursts": 0,
                    "no_decode_bursts": 0,
                    "unique_pcis": [],
                    "median_xtal_ppm": None,
                },
            }

        cache_key = (sess["id"], std_clean, round(float(max_cfo_hz), 1), dec_clean, bool(remove_dc))
        if not force_rerun:
            with self._lock:
                cached = self._cellular_cache.get(cache_key)
                if cached is not None:
                    return cached

        t_start = time.monotonic()
        rows: list[dict[str, Any]] = []
        decoded_ppms: list[float] = []
        unique_pcis: list[str] = []

        for b_idx, b in enumerate(sess["bursts"]):
            samps = b["samples"]
            fs = float(b["sample_rate_hz"])
            fc = float(b["center_freq_hz"])
            fc_mhz = fc / 1_000_000.0

            sp = sdr.compute_spectrum(samps, fs, fft_size=min(256, 1 << (len(samps).bit_length() - 1)), remove_dc=True)
            nsc = sdr.analyze_noise_spur_clipping(samps, fs, fft_size=min(256, 1 << (len(samps).bit_length() - 1)))

            lte_res: dict[str, Any] | None = None
            nr_res: dict[str, Any] | None = None

            if std_clean in ("both", "lte"):
                if abs(fs - sdr.DEFAULT_S3_RATE_HZ) < 1.0 or abs(fs - sdr.LTE_RATE_HZ) < 1.0:
                    lte_raw = sdr.detect_lte_wide_cfo(
                        samps,
                        sample_rate_hz=fs,
                        max_cfo_hz=max_cfo_hz,
                        decimator=dec_clean,
                        decode_mib=True,
                        remove_dc=remove_dc,
                    )
                    lte_ppm = (
                        round(lte_raw["cfo_hz"] / fc_mhz, 3)
                        if (fc_mhz > 0.0 and lte_raw["detected"])
                        else None
                    )
                    mib = lte_raw.get("mib") or {}
                    lte_res = {
                        "detected": bool(lte_raw["detected"]),
                        "pss_detected": bool(lte_raw["pss_detected"]),
                        "sss_detected": bool(lte_raw["sss_detected"]),
                        "mib_decoded": bool(lte_raw["mib_decoded"]),
                        "pci": lte_raw["pci"],
                        "nid1": lte_raw["nid1"],
                        "nid2": lte_raw["nid2"],
                        "subframe": lte_raw["subframe"],
                        "sfn": mib.get("sfn"),
                        "dl_bw_mhz": mib.get("dl_bw_mhz"),
                        "num_tx_ports": lte_raw.get("num_tx_ports"),
                        "cfo_hz": lte_raw["cfo_hz"],
                        "xtal_ppm": lte_ppm,
                        "pss_papr_db": lte_raw["pss_papr_db"],
                        "pss_corr_mag": lte_raw["pss_corr_mag"],
                        "sss_score": lte_raw["sss_score"],
                        "verdict": (
                            "lte_mib_decoded"
                            if lte_raw["mib_decoded"]
                            else ("lte_cell_detected" if lte_raw["detected"] else "no_indoor_decode")
                        ),
                    }
                else:
                    lte_res = {
                        "detected": False,
                        "pss_detected": False,
                        "sss_detected": False,
                        "mib_decoded": False,
                        "pci": None,
                        "sfn": None,
                        "dl_bw_mhz": None,
                        "cfo_hz": 0.0,
                        "xtal_ppm": None,
                        "pss_papr_db": 0.0,
                        "pss_corr_mag": 0.0,
                        "sss_score": 0.0,
                        "verdict": "unsupported_sample_rate",
                    }

            if std_clean in ("both", "nr"):
                if abs(fs - sdr.DEFAULT_S3_RATE_HZ) < 1.0 or abs(fs - sdr.NR_RATE_HZ) < 1.0:
                    nr_raw = sdr.detect_nr_wide_cfo(
                        samps,
                        sample_rate_hz=fs,
                        max_cfo_hz=max_cfo_hz,
                        decimator=dec_clean,
                        decode_mib=True,
                        remove_dc=remove_dc,
                    )
                    nr_ppm = (
                        round(nr_raw["cfo_hz"] / fc_mhz, 3)
                        if (fc_mhz > 0.0 and nr_raw["detected"])
                        else None
                    )
                    mib = nr_raw.get("mib") or {}
                    nr_res = {
                        "detected": bool(nr_raw["detected"]),
                        "pss_detected": bool(nr_raw["pss_detected"]),
                        "sss_detected": bool(nr_raw["sss_detected"]),
                        "mib_decoded": bool(nr_raw["mib_decoded"]),
                        "pci": nr_raw["pci"],
                        "nid1": nr_raw["nid1"],
                        "nid2": nr_raw["nid2"],
                        "sfn": mib.get("sfn"),
                        "scs_common_khz": mib.get("scs_common_khz"),
                        "cfo_hz": nr_raw["cfo_hz"],
                        "xtal_ppm": nr_ppm,
                        "pss_papr_db": nr_raw["pss_papr_db"],
                        "pss_corr_mag": nr_raw["pss_corr_mag"],
                        "sss_score": nr_raw["sss_score"],
                        "verdict": (
                            "nr_mib_decoded"
                            if nr_raw["mib_decoded"]
                            else ("nr_cell_detected" if nr_raw["detected"] else "no_indoor_decode")
                        ),
                    }
                else:
                    nr_res = {
                        "detected": False,
                        "pss_detected": False,
                        "sss_detected": False,
                        "mib_decoded": False,
                        "pci": None,
                        "sfn": None,
                        "scs_common_khz": None,
                        "cfo_hz": 0.0,
                        "xtal_ppm": None,
                        "pss_papr_db": 0.0,
                        "pss_corr_mag": 0.0,
                        "sss_score": 0.0,
                        "verdict": "unsupported_sample_rate",
                    }

            # Choose primary decoded broadcast for table summary (prefer MIB-decoded, then cell-detected).
            chosen_std = "none"
            chosen: dict[str, Any] | None = None
            if lte_res and lte_res["mib_decoded"]:
                chosen_std, chosen = "LTE", lte_res
            elif nr_res and nr_res["mib_decoded"]:
                chosen_std, chosen = "NR", nr_res
            elif lte_res and lte_res["detected"]:
                chosen_std, chosen = "LTE", lte_res
            elif nr_res and nr_res["detected"]:
                chosen_std, chosen = "NR", nr_res

            if chosen is not None:
                verdict = chosen["verdict"]
                pci = chosen["pci"]
                sfn = chosen["sfn"]
                bw_mhz = chosen.get("dl_bw_mhz") if chosen_std == "LTE" else None
                cfo_hz = chosen["cfo_hz"]
                xtal_ppm = chosen["xtal_ppm"]
                pss_status = "OK"
                sss_status = f"OK ({chosen['sss_score']:.2f})"
                mib_status = "CRC OK" if chosen["mib_decoded"] else "NO MIB"
                tag = f"{chosen_std} PCI {pci}"
                if tag not in unique_pcis:
                    unique_pcis.append(tag)
                if xtal_ppm is not None:
                    decoded_ppms.append(xtal_ppm)
            else:
                verdict = "no_indoor_decode"
                pci = None
                sfn = None
                bw_mhz = None
                # Report best raw candidate metrics honestly without claiming decode.
                ref = lte_res or nr_res or {}
                cfo_hz = ref.get("cfo_hz")
                xtal_ppm = None
                pss_status = "PASS" if ref.get("pss_detected") else "MISS"
                sss_status = f"{ref.get('sss_score', 0.0):.2f}"
                mib_status = "NONE"

            rows.append({
                "burst_index": b_idx,
                "seq": b["seq"],
                "ts_us": b["ts_us"],
                "capture_us": b["capture_us"],
                "gap_us": b["gap_us"],
                "sample_count": b["sample_count"],
                "center_freq_mhz": round(fc_mhz, 3),
                "spectrum_snr_db": round(sp["snr_db"], 2),
                "dc_offset_mag": round(nsc["dc_offset_mag"], 2),
                "clipping_pct": round(nsc["clipping_pct"], 4),
                "standard": chosen_std,
                "pci": pci,
                "sfn": sfn,
                "bw_mhz": bw_mhz,
                "scs_common_khz": (nr_res.get("scs_common_khz") if chosen_std == "NR" and nr_res else None),
                "cfo_hz": cfo_hz,
                "xtal_ppm": xtal_ppm,
                "pss_status": pss_status,
                "sss_status": sss_status,
                "mib_status": mib_status,
                "verdict": verdict,
                "lte": lte_res,
                "nr": nr_res,
            })

        decoded_count = sum(1 for r in rows if r["verdict"] != "no_indoor_decode")
        no_decode_count = len(rows) - decoded_count
        elapsed_ms = round((time.monotonic() - t_start) * 1000.0, 2)
        overall_verdict = "decoded" if decoded_count > 0 else "no_indoor_decode"

        result = {
            "schema": "fg-observatory-cellular-v1",
            "session_id": sess["id"],
            "iq_available": True,
            "parameters": {
                "standard": std_clean,
                "max_cfo_hz": float(max_cfo_hz),
                "decimator": dec_clean,
                "remove_dc": bool(remove_dc),
            },
            "verdict": overall_verdict,
            "elapsed_ms": elapsed_ms,
            "rerun_triggered": bool(force_rerun),
            "honesty_note": (
                "Per-burst isolation enforced: each discontinuous burst is decoded independently "
                "using analysis/sdr_signal_analysis.py (never concatenated across inter-burst gaps). "
                "Bursts without verified PSS+SSS correlation are reported explicitly as no_indoor_decode."
            ),
            "summary": {
                "burst_count": len(rows),
                "decoded_bursts": decoded_count,
                "no_decode_bursts": no_decode_count,
                "unique_pcis": unique_pcis,
                "median_xtal_ppm": round(float(statistics.median(decoded_ppms)), 3) if decoded_ppms else None,
            },
            "bursts": rows,
        }
        with self._lock:
            self._cellular_cache[cache_key] = result
        return result


# =====================================================================
# HTTP Request Handler & Server Factory
# =====================================================================


def _parse_float_param(
    query: dict[str, list[str]],
    name: str,
    default: float | None,
    *,
    lo: float | None = None,
    hi: float | None = None,
) -> float | None:
    vals = query.get(name)
    if not vals or vals[0] == "":
        return default
    try:
        val = float(vals[0])
    except ValueError as exc:
        raise ValueError(f"invalid numeric parameter {name!r}: {vals[0]!r}") from exc
    if not math.isfinite(val):
        raise ValueError(f"non-finite parameter {name!r}")
    if lo is not None and val < lo:
        raise ValueError(f"parameter {name!r}={val} below minimum {lo}")
    if hi is not None and val > hi:
        raise ValueError(f"parameter {name!r}={val} above maximum {hi}")
    return val


def _parse_bool_param(query: dict[str, list[str]], name: str, default: bool) -> bool:
    vals = query.get(name)
    if not vals or vals[0] == "":
        return default
    raw = vals[0].strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"invalid boolean parameter {name!r}: {vals[0]!r}")


class RadioObservatoryServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        store: ObservatoryStore,
        quiet: bool = False,
    ) -> None:
        self.store = store
        self.quiet = quiet
        super().__init__(server_address, handler_cls)


class RadioObservatoryHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        if getattr(self.server, "quiet", False):
            return
        super().log_message(format, *args)

    def _send_bytes(
        self,
        status: int,
        payload: bytes,
        content_type: str,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'",
        )
        self.end_headers()
        self.wfile.write(payload)

    def _send_json(self, status: int, data: Any) -> None:
        body = (json.dumps(data, ensure_ascii=False) + "\n").encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _read_json_body(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValueError("invalid Content-Length") from exc
        if length <= 0:
            return {}
        if length > 262_144:
            raise ValueError("request body exceeds 256 KB limit")
        raw = self.rfile.read(length)
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("JSON body must be an object")
        return parsed

    def _serve_static(self, rel_name: str) -> None:
        try:
            target = resolve_confined_path(STATIC_DIR, rel_name)
        except PathTraversalError as exc:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc), "status": 403})
            return
        if not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "static asset not found", "status": 404})
            return
        ctype = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        self._send_bytes(HTTPStatus.OK, target.read_bytes(), ctype)

    def _handle_sky_passes(self, query: dict[str, list[str]], body: dict[str, Any] | None = None) -> None:
        obs_lat = _parse_float_param(query, "lat", sky.DEFAULT_OBSERVER_LAT, lo=-90.0, hi=90.0)
        obs_lon = _parse_float_param(query, "lon", sky.DEFAULT_OBSERVER_LON, lo=-180.0, hi=180.0)
        alt_m = _parse_float_param(query, "alt_m", sky.DEFAULT_OBSERVER_ALT_M, lo=-500.0, hi=100_000.0)
        hours = _parse_float_param(query, "hours", 12.0, lo=0.25, hi=168.0)
        min_el = _parse_float_param(query, "min_el", 5.0, lo=0.0, hi=89.0)
        freq_mhz = _parse_float_param(query, "freq_mhz", None, lo=1.0, hi=100_000.0)
        sat_filter = (query.get("sat", [""])[0] or "").strip()
        start_utc_str = (query.get("start_utc", [""])[0] or "").strip()

        if body:
            if "lat" in body and body["lat"] is not None:
                obs_lat = float(body["lat"])
            if "lon" in body and body["lon"] is not None:
                obs_lon = float(body["lon"])
            if "alt_m" in body and body["alt_m"] is not None:
                alt_m = float(body["alt_m"])
            if "hours" in body and body["hours"] is not None:
                hours = float(body["hours"])
            if "min_el" in body and body["min_el"] is not None:
                min_el = float(body["min_el"])
            if "freq_mhz" in body and body["freq_mhz"] not in (None, ""):
                freq_mhz = float(body["freq_mhz"])
            if "start_utc" in body and body["start_utc"]:
                start_utc_str = str(body["start_utc"]).strip()

        start_dt: dt.datetime | None = None
        if start_utc_str:
            norm = start_utc_str.replace("Z", "+00:00")
            try:
                start_dt = dt.datetime.fromisoformat(norm)
            except ValueError as exc:
                raise ValueError(f"invalid start_utc ISO timestamp: {start_utc_str!r}") from exc

        sats: list[sky.TLEElement]
        if body and body.get("tle_text"):
            sats = sky.parse_tle_text(
                str(body["tle_text"]),
                default_freq_mhz=freq_mhz if freq_mhz is not None else 145.800,
                verify_checksum=bool(body.get("verify_checksum", True)),
            )
        else:
            sats = sky.get_builtin_catalog()
            if sat_filter:
                low = sat_filter.lower()
                sats = [
                    s for s in sats
                    if low in s.name.lower() or low == str(s.norad_id)
                ]
                if not sats:
                    raise ValueError(f"no catalog satellite matches {sat_filter!r}")

        assert obs_lat is not None and obs_lon is not None and alt_m is not None
        assert hours is not None and min_el is not None
        res = sky.predict_passes(
            sats,
            obs_lat=obs_lat,
            obs_lon=obs_lon,
            alt_m=alt_m,
            start_utc=start_dt,
            hours=hours,
            min_elevation_deg=min_el,
            freq_mhz_override=freq_mhz,
        )
        self._send_json(HTTPStatus.OK, res)

    def _dispatch(self, method: str) -> None:
        raw_url = self.path
        parsed = urllib.parse.urlsplit(raw_url)
        raw_path = parsed.path
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)

        # Global early path-traversal barrier on raw request URI path & query path params.
        if _contains_traversal_tokens(raw_path):
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"error": "path traversal rejected", "status": 403},
            )
            return
        for qk in ("path", "file", "dir", "session", "id"):
            for qv in query.get(qk, ()):
                if _contains_traversal_tokens(qv):
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {"error": f"path traversal rejected in query parameter {qk!r}", "status": 403},
                    )
                    return

        store: ObservatoryStore = self.server.store  # type: ignore[attr-defined]
        srv_host, srv_port = self.server.server_address[:2]

        try:
            # Static dashboard files (GET only).
            if method == "GET" and raw_path in ("/", "/index.html"):
                self._serve_static("index.html")
                return
            if method == "GET" and raw_path.startswith("/static/"):
                self._serve_static(raw_path[len("/static/"):])
                return
            if method == "GET" and raw_path in ("/style.css", "/app.js"):
                self._serve_static(raw_path.lstrip("/"))
                return

            # Health & metadata API.
            if method == "GET" and raw_path == "/api/health":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "service": "flippergotchi-radio-observatory",
                        "schema_version": SCHEMA_VERSION,
                        "host": str(srv_host),
                        "port": int(srv_port),
                        "localhost_only": str(srv_host).lower() in LOOPBACK_HOSTS,
                        "offline_only": True,
                        "has_numpy": sdr.HAS_NUMPY,
                        "dsp_backend": "analysis/sdr_signal_analysis.py",
                        "ephemeris_backend": "analysis/sky_ephemeris.py",
                        "session_count": len(store.list_sessions()),
                    },
                )
                return

            # Sessions catalog API.
            if method == "GET" and raw_path == "/api/sessions":
                if _parse_bool_param(query, "refresh", False):
                    store.refresh_catalog()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "schema": "fg-observatory-sessions-v1",
                        "sessions": store.list_sessions(),
                        "allowed_root_count": len(store.allowed_roots()),
                    },
                )
                return

            # Sky ephemeris API.
            if raw_path == "/api/sky/catalog" and method == "GET":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "schema": "fg-sky-catalog-v1",
                        "default_observer": {
                            "name": sky.DEFAULT_OBSERVER_NAME,
                            "lat": sky.DEFAULT_OBSERVER_LAT,
                            "lon": sky.DEFAULT_OBSERVER_LON,
                            "alt_m": sky.DEFAULT_OBSERVER_ALT_M,
                        },
                        "catalog": [s.to_summary_dict() for s in sky.get_builtin_catalog()],
                    },
                )
                return

            if raw_path == "/api/sky/passes" and method in ("GET", "POST"):
                body = self._read_json_body() if method == "POST" else None
                self._handle_sky_passes(query, body=body)
                return

            # Session-scoped REST API: /api/session/<id>/<endpoint>
            if raw_path.startswith("/api/session/"):
                rest = raw_path[len("/api/session/"):]
                parts = rest.split("/")
                if len(parts) != 2 or not parts[0] or not parts[1]:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "malformed session endpoint path", "status": 400},
                    )
                    return
                raw_sid, endpoint = parts[0], parts[1]
                sid = validate_session_id(raw_sid)

                if endpoint == "overview" and method == "GET":
                    self._send_json(HTTPStatus.OK, store.get_overview(sid))
                    return

                if endpoint == "spectrum" and method == "GET":
                    burst_p = (query.get("burst", ["all"])[0] or "all").strip()
                    fft_v = int(_parse_float_param(query, "fft_size", 512.0, lo=64.0, hi=2048.0) or 512)
                    win_v = (query.get("window", ["hann"])[0] or "hann").strip()
                    rm_dc = _parse_bool_param(query, "remove_dc", True)
                    self._send_json(
                        HTTPStatus.OK,
                        store.get_spectrum(
                            sid,
                            burst_param=burst_p,
                            fft_size=fft_v,
                            window=win_v,
                            remove_dc=rm_dc,
                        ),
                    )
                    return

                if endpoint == "waterfall" and method == "GET":
                    fft_v = int(_parse_float_param(query, "fft_size", 256.0, lo=64.0, hi=2048.0) or 256)
                    win_v = (query.get("window", ["hann"])[0] or "hann").strip()
                    rm_dc = _parse_bool_param(query, "remove_dc", True)
                    self._send_json(
                        HTTPStatus.OK,
                        store.get_waterfall(sid, fft_size=fft_v, window=win_v, remove_dc=rm_dc),
                    )
                    return

                if endpoint == "iq" and method == "GET":
                    b_idx = int(_parse_float_param(query, "burst", 0.0, lo=0.0, hi=1024.0) or 0)
                    max_pts = int(_parse_float_param(query, "max_points", 512.0, lo=32.0, hi=1024.0) or 512)
                    self._send_json(
                        HTTPStatus.OK,
                        store.get_iq(sid, burst_index=b_idx, max_points=max_pts),
                    )
                    return

                if endpoint == "cellular" and method in ("GET", "POST"):
                    body = self._read_json_body() if method == "POST" else {}
                    std_v = str(body.get("standard") or (query.get("standard", ["both"])[0] or "both")).strip()
                    dec_v = str(body.get("decimator") or (query.get("decimator", ["fir"])[0] or "fir")).strip()
                    cfo_default = float(body["max_cfo_hz"]) if "max_cfo_hz" in body else 60_000.0
                    max_cfo = _parse_float_param(query, "max_cfo_hz", cfo_default, lo=0.0, hi=120_000.0)
                    rm_dc = (
                        bool(body["remove_dc"])
                        if "remove_dc" in body
                        else _parse_bool_param(query, "remove_dc", True)
                    )
                    force = (method == "POST") or _parse_bool_param(query, "run", False)
                    assert max_cfo is not None
                    self._send_json(
                        HTTPStatus.OK,
                        store.get_cellular(
                            sid,
                            standard=std_v,
                            max_cfo_hz=max_cfo,
                            decimator=dec_v,
                            remove_dc=rm_dc,
                            force_rerun=force,
                        ),
                    )
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown session endpoint {endpoint!r}", "status": 404})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"endpoint not found: {raw_path}", "status": 404})

        except PathTraversalError as exc:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc), "status": 403})
        except SessionNotFoundError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc), "status": 404})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc), "status": 400})
        except Exception as exc:  # pragma: no cover - defensive 500 handler
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"internal error: {type(exc).__name__}", "status": 500},
            )

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")


def create_server(
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    sessions_dirs: Sequence[Path] = (),
    include_example_session: bool = True,
    include_demos: bool = True,
    allow_remote: bool = False,
    quiet: bool = False,
) -> RadioObservatoryServer:
    """Create a configured local Radio Observatory HTTP server instance."""
    safe_host = validate_bind_host(host, allow_remote=allow_remote)
    store = ObservatoryStore(
        sessions_dirs=sessions_dirs,
        include_example_session=include_example_session,
        include_demos=include_demos,
    )
    return RadioObservatoryServer(
        (safe_host, int(port)),
        RadioObservatoryHandler,
        store=store,
        quiet=quiet,
    )


def run_self_check(sessions_dirs: Sequence[Path] = ()) -> dict[str, Any]:
    """Spin up an ephemeral-port localhost server and verify all 6 tabs, security, and offline HTML."""
    srv = create_server(
        host=DEFAULT_HOST,
        port=0,
        sessions_dirs=sessions_dirs,
        include_example_session=True,
        include_demos=True,
        quiet=True,
    )
    actual_host, actual_port = srv.server_address[:2]
    base_url = f"http://{actual_host}:{actual_port}"
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()

    def _get(path: str) -> tuple[int, bytes]:
        req = urllib.request.Request(base_url + path, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=20.0) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()

    checks: dict[str, Any] = {}
    try:
        st_idx, html_bytes = _get("/")
        html_text = html_bytes.decode("utf-8", errors="replace")
        ext_cdn = re.search(
            r"""<(?:script|link)\b[^>]*\b(?:src|href)\s*=\s*["']https?://""",
            html_text,
            re.I,
        )
        checks["index_html"] = {
            "status": st_idx,
            "bytes": len(html_bytes),
            "offline_no_external_cdn": ext_cdn is None,
            "ok": st_idx == 200 and ext_cdn is None and "FlipperGotchi" in html_text,
        }

        st_h, raw_h = _get("/api/health")
        health = json.loads(raw_h.decode("utf-8"))
        checks["health"] = {
            "status": st_h,
            "localhost_only": health.get("localhost_only"),
            "has_numpy": health.get("has_numpy"),
            "ok": st_h == 200 and health.get("status") == "ok" and bool(health.get("localhost_only")),
        }

        st_s, raw_s = _get("/api/sessions")
        sessions_doc = json.loads(raw_s.decode("utf-8"))
        sids = [s["id"] for s in sessions_doc.get("sessions", [])]
        checks["sessions"] = {
            "status": st_s,
            "count": len(sids),
            "ids": sids,
            "ok": st_s == 200 and "demo-lte-band1-multiburst" in sids,
        }

        demo_id = "demo-lte-band1-multiburst"
        st_ov, raw_ov = _get(f"/api/session/{demo_id}/overview")
        ov = json.loads(raw_ov.decode("utf-8"))
        checks["overview"] = {
            "status": st_ov,
            "burst_count": ov.get("burst_count"),
            "has_discontinuities": ov.get("timing", {}).get("has_discontinuities"),
            "ok": st_ov == 200 and ov.get("burst_count") == 4 and ov["timing"]["has_discontinuities"],
        }

        st_sp, raw_sp = _get(f"/api/session/{demo_id}/spectrum?fft_size=256")
        sp = json.loads(raw_sp.decode("utf-8"))
        checks["spectrum"] = {
            "status": st_sp,
            "snr_db": sp.get("snr_db"),
            "cfar_hits": len(sp.get("cfar_detections", [])),
            "spurs": sp.get("spur_count"),
            "ok": st_sp == 200 and sp.get("iq_available") is True and len(sp.get("psd_db", [])) == 256,
        }

        st_wf, raw_wf = _get(f"/api/session/{demo_id}/waterfall?fft_size=128")
        wf = json.loads(raw_wf.decode("utf-8"))
        checks["waterfall"] = {
            "status": st_wf,
            "gap_count": wf.get("gap_count"),
            "has_discontinuities": wf.get("has_discontinuities"),
            "capture_duty_cycle": wf.get("capture_duty_cycle"),
            "ok": st_wf == 200 and wf.get("gap_count") == 3 and wf.get("has_discontinuities") is True,
        }

        st_iq, raw_iq = _get(f"/api/session/{demo_id}/iq?burst=0")
        iq_doc = json.loads(raw_iq.decode("utf-8"))
        checks["iq_explorer"] = {
            "status": st_iq,
            "dc_offset_mag": iq_doc.get("metrics", {}).get("dc_offset_mag"),
            "clipping_pct": iq_doc.get("metrics", {}).get("clipping_pct"),
            "ok": st_iq == 200 and iq_doc.get("iq_available") is True and len(iq_doc.get("constellation_points", [])) > 0,
        }

        st_ce, raw_ce = _get(f"/api/session/{demo_id}/cellular?standard=lte&max_cfo_hz=60000")
        ce = json.loads(raw_ce.decode("utf-8"))
        burst_verdicts = [b["verdict"] for b in ce.get("bursts", [])]
        checks["cellular"] = {
            "status": st_ce,
            "decoded_bursts": ce.get("summary", {}).get("decoded_bursts"),
            "no_decode_bursts": ce.get("summary", {}).get("no_decode_bursts"),
            "unique_pcis": ce.get("summary", {}).get("unique_pcis"),
            "median_xtal_ppm": ce.get("summary", {}).get("median_xtal_ppm"),
            "verdicts": burst_verdicts,
            "ok": (
                st_ce == 200
                and ce.get("summary", {}).get("decoded_bursts", 0) >= 3
                and "no_indoor_decode" in burst_verdicts
            ),
        }

        st_sky, raw_sky = _get("/api/sky/passes?hours=12&min_el=5&freq_mhz=137.1")
        sky_doc = json.loads(raw_sky.decode("utf-8"))
        checks["sky"] = {
            "status": st_sky,
            "observer": sky_doc.get("observer"),
            "pass_count": sky_doc.get("pass_count"),
            "ok": st_sky == 200 and sky_doc.get("pass_count", 0) >= 1,
        }

        st_trav, _ = _get("/api/session/..%2F..%2FLICENSE/overview")
        checks["path_traversal_rejected"] = {
            "status": st_trav,
            "ok": st_trav in (400, 403, 404),
        }

        if "example-rc1-sample-session" in sids:
            st_ex, raw_ex = _get("/api/session/example-rc1-sample-session/overview")
            ex = json.loads(raw_ex.decode("utf-8"))
            checks["example_rc1_session"] = {
                "status": st_ex,
                "manifest_status": ex.get("walk_telemetry", {}).get("manifest_status"),
                "unique_bssids": ex.get("walk_telemetry", {}).get("unique_bssids"),
                "ok": st_ex == 200 and ex.get("walk_telemetry", {}).get("unique_bssids") == 3,
            }
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=2.0)

    passed = all(bool(item.get("ok")) for item in checks.values())
    return {
        "schema": "fg-observatory-self-check-v1",
        "bound_address": f"{actual_host}:{actual_port}",
        "passed": passed,
        "checks": checks,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"Bind address (default {DEFAULT_HOST}; non-loopback requires --allow-remote)",
    )
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="Explicitly allow binding to a non-loopback host address",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"HTTP port (default {DEFAULT_PORT}; 0 chooses an ephemeral port)",
    )
    parser.add_argument(
        "--sessions-dir",
        action="append",
        default=[],
        help="Additional local directory containing .iq8/.json captures or Walk Survey bundles",
    )
    parser.add_argument(
        "--no-example-session",
        action="store_true",
        help="Do not auto-load examples/rc1_sample_session",
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="Run ephemeral-port API/UI/security self-check and exit",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress per-request HTTP server log output",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    sessions_dirs = [Path(p) for p in args.sessions_dir]

    if args.self_check:
        report = run_self_check(sessions_dirs=sessions_dirs)
        print(json.dumps(report, indent=2))
        return 0 if report["passed"] else 1

    try:
        srv = create_server(
            host=args.host,
            port=args.port,
            sessions_dirs=sessions_dirs,
            include_example_session=not args.no_example_session,
            allow_remote=args.allow_remote,
            quiet=args.quiet,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    actual_host, actual_port = srv.server_address[:2]
    print(
        f"FlipperGotchi Local Radio Observatory listening at http://{actual_host}:{actual_port}/ "
        f"(offline-only, {len(srv.store.list_sessions())} session(s) indexed)"
    )
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
