#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Host capture, verification, and replay tool for ESP32-S3 unified USDR_CAP.

Connects to ESP32-S3 UART0 at 115200 baud, optionally switches to 1,000,000 baud
via ``UBAUD 1000000 <revert_s>`` for fast 16,380-sample IQ8 transfers, and ALWAYS
reverts both the S3 and host serial port back to 115200 baud in a ``finally``
block so Flipper Zero UART compatibility is never stranded.

Validates ``USDR_CAP_HDR`` / binary IQ8 ``(I, -Q)`` payload / ``USDR_CAP_END``
sample counts, IEEE CRC32, and guard status; unpacks signed 8-bit ``(I, -Q)``
wire pairs back to standard ``(I, Q)``; writes ``.iq8`` + metadata ``.json``
(and optional ``.npz``); and supports offline ``--mock`` and ``--replay`` modes.

Stdlib-only for offline/mock/replay operation; ``pyserial`` is imported lazily
only for live serial ports. Never touches COM ports in ``--mock``/``--replay``/
``--dry-run`` modes.

Usage:
    python -B tools/s3_iq_capture.py --dry-run
    python -B tools/s3_iq_capture.py --mock --freq 2140 --samples 16380 --baud 1000000 --out-prefix /tmp/cap --npz
    python -B tools/s3_iq_capture.py --replay /tmp/cap.json
    python -B tools/s3_iq_capture.py --port COM9 --freq 2140 --samples 16380 --rate 16 --gain auto --baud 1000000 --out-prefix private/iq/band1 --npz
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import math
import random
import struct
import sys
import time
import zipfile
import zlib
from pathlib import Path
from typing import Any, Callable, Iterable

SCHEMA_VERSION = "fg-s3-iq8-v1"
PHASE_DIAGNOSTICS_SCHEMA = "fg-phase-coverage-v1"
UTC_CLOCK_MODEL_SCHEMA = "fg-utc-clock-model-v1"
DEFAULT_INIT_BAUD = 115200
FAST_CAPTURE_BAUD = 1000000
ALLOWED_BAUDS = (DEFAULT_INIT_BAUD, FAST_CAPTURE_BAUD)
ESP32_S3_USB_JTAG_VID = 0x303A
ESP32_S3_USB_JTAG_PID = 0x1001
TRANSPORT_AUTO = "auto"
TRANSPORT_UART0 = "uart0"
TRANSPORT_USB_JTAG = "usb_jtag"
ALLOWED_TRANSPORTS = (TRANSPORT_AUTO, TRANSPORT_UART0, TRANSPORT_USB_JTAG)
PHASE_MODE_FIXED = "fixed"
PHASE_MODE_JITTER = "jitter"
ALLOWED_PHASE_MODES = (PHASE_MODE_FIXED, PHASE_MODE_JITTER)
DEFAULT_JITTER_MIN_MS = 0.0
DEFAULT_JITTER_MAX_MS = 20.0
DEFAULT_PHASE_PERIODS_US = (5_000, 10_000, 20_000)
USB_JTAG_ESTIMATED_BYTES_PER_S = 350_000.0
ALLOWED_RATES_MSPS = (16, 40, 80)
FREQ_MIN_MHZ = 1842
FREQ_MAX_MHZ = 2700
SAMPLES_MIN = 256
SAMPLES_MAX = 16380
GAIN_MAX = 82
BURSTS_MIN = 1
DEVICE_BURSTS_MAX = 100
BURSTS_MAX = DEVICE_BURSTS_MAX
BATCH_BURSTS_MAX = 10000
REVERT_MIN_S = 5
REVERT_MAX_S = 300
REVERT_DEFAULT_S = 30
CAPTURE_MODE_SINGLE = "single_contiguous"
CAPTURE_MODE_MULTI = "multi_burst_discontinuous"
OBS_MODE_SINGLE = "single_contiguous_window"
OBS_MODE_MULTI = "multi_burst_discontinuous"

REQUIRED_HDR_KEYS = (
    "seq",
    "ts_us",
    "freq_mhz",
    "rate_msps",
    "samples",
    "gain_mode",
    "gain_code",
    "iq_fmt",
    "clipped",
    "pll_in_window",
    "crc32",
    "capture_us",
    "gap_us",
)


class IqCaptureError(RuntimeError):
    """Raised when USDR_CAP framing, transport, or integrity checks fail."""

    def __init__(
        self,
        message: str,
        *,
        failures: list[dict[str, Any]] | None = None,
        final_device_state: dict[str, Any] | None = None,
        partial_result: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.failures = list(failures) if failures is not None else []
        self.final_device_state = dict(final_device_state) if final_device_state is not None else {}
        self.partial_result = partial_result


def estimate_capture_timeout_s(
    bursts: int,
    samples: int,
    baud: int = DEFAULT_INIT_BAUD,
    *,
    transport: str = TRANSPORT_UART0,
    phase_mode: str = PHASE_MODE_FIXED,
    jitter_max_ms: float = 0.0,
) -> float:
    """Compute a safe dynamic capture timeout in seconds from burst count, samples, baud, and transport.

    For ``uart0``, each IQ8 sample is 2 wire bytes framed at 10 UART bits/byte (8N1):
    ``wire_s = (bursts * samples * 2 * 10) / baud`` and
    ``timeout_s = max(30.0, wire_s * 1.8 + 15.0 + bursts * 0.15)``.

    For ``usb_jtag`` (ESP32-S3 native USB-Serial/JTAG FS, ~400-600 KB/s typical;
    conservatively budgeted at 350,000 B/s):
    ``wire_s = (bursts * samples * 2) / 350_000.0`` and
    ``timeout_s = max(30.0, wire_s * 1.8 + 15.0 + bursts * 0.10)``.
    """
    n_bursts = max(1, int(bursts))
    n_samples = max(1, int(samples))
    wire_bytes = n_bursts * n_samples * 2
    jitter_budget_s = 0.0
    if str(phase_mode).strip().lower() == PHASE_MODE_JITTER and n_bursts > 1 and jitter_max_ms > 0.0:
        jitter_budget_s = (n_bursts - 1) * (float(jitter_max_ms) / 1000.0) * 1.25
    if str(transport).strip().lower() == TRANSPORT_USB_JTAG:
        wire_s = float(wire_bytes) / USB_JTAG_ESTIMATED_BYTES_PER_S
        return max(30.0, wire_s * 1.8 + 15.0 + n_bursts * 0.10 + jitter_budget_s)
    eff_baud = max(1, int(baud))
    wire_s = (wire_bytes * 10.0) / float(eff_baud)
    return max(30.0, wire_s * 1.8 + 15.0 + n_bursts * 0.15 + jitter_budget_s)


def crc32_hex(data: bytes) -> str:
    """Return lowercase 8-character IEEE CRC32 hex digest (matches esp_rom_crc32_le)."""
    return f"{zlib.crc32(data) & 0xFFFFFFFF:08x}"


def _parse_kv_tokens(tokens: Iterable[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for tok in tokens:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def parse_usdr_cap_hdr(line: str) -> dict[str, Any]:
    """Parse and validate a ``USDR_CAP_HDR ...`` metadata line."""
    parts = line.strip().split()
    if not parts or parts[0] != "USDR_CAP_HDR":
        raise ValueError(f"not a USDR_CAP_HDR line: {line!r}")
    kv = _parse_kv_tokens(parts[1:])
    missing = [k for k in REQUIRED_HDR_KEYS if k not in kv]
    if missing:
        raise ValueError(f"USDR_CAP_HDR missing required field(s): {', '.join(missing)}")

    iq_fmt = kv["iq_fmt"]
    if iq_fmt != "iq8_qneg":
        raise ValueError(f"unsupported iq_fmt: {iq_fmt!r} (expected 'iq8_qneg')")

    samples = int(kv["samples"], 10)
    if samples < SAMPLES_MIN or samples > SAMPLES_MAX:
        raise ValueError(f"samples {samples} out of range [{SAMPLES_MIN}, {SAMPLES_MAX}]")

    rate_msps = int(kv["rate_msps"], 10)
    if rate_msps not in ALLOWED_RATES_MSPS:
        raise ValueError(f"unsupported rate_msps: {rate_msps}")

    nbytes = int(kv["bytes"], 10) if "bytes" in kv else samples * 2
    if nbytes != samples * 2:
        raise ValueError(f"header bytes={nbytes} != samples*2 ({samples * 2})")

    crc_hex = kv["crc32"].lower()
    if len(crc_hex) != 8 or any(ch not in "0123456789abcdef" for ch in crc_hex):
        raise ValueError(f"invalid crc32 hex: {kv['crc32']!r}")

    gain_mode = kv["gain_mode"]
    if gain_mode not in ("auto", "manual"):
        raise ValueError(f"invalid gain_mode: {gain_mode!r}")

    out: dict[str, Any] = {
        "seq": int(kv["seq"], 10),
        "ts_us": int(kv["ts_us"], 10),
        "freq_mhz": int(kv["freq_mhz"], 10),
        "rate_msps": rate_msps,
        "samples": samples,
        "bytes": nbytes,
        "gain_mode": gain_mode,
        "gain_code": int(kv["gain_code"], 10),
        "iq_fmt": iq_fmt,
        "clipped": int(kv["clipped"], 10),
        "pll_in_window": int(kv["pll_in_window"], 10) == 1,
        "crc32": crc_hex,
        "capture_us": int(kv["capture_us"], 10),
        "gap_us": int(kv["gap_us"], 10),
    }
    if "burst_idx" in kv:
        out["burst_idx"] = int(kv["burst_idx"], 10)
    if "burst_total" in kv:
        out["burst_total"] = int(kv["burst_total"], 10)
    if "heap_int_min" in kv:
        out["heap_int_min"] = int(kv["heap_int_min"], 10)
    return out


def parse_usdr_cap_end(line: str) -> dict[str, Any]:
    """Parse a ``USDR_CAP_END ...`` footer line."""
    parts = line.strip().split()
    if not parts or parts[0] != "USDR_CAP_END":
        raise ValueError(f"not a USDR_CAP_END line: {line!r}")
    kv = _parse_kv_tokens(parts[1:])
    for req in ("ok", "seq", "samples", "bytes", "crc32"):
        if req not in kv:
            raise ValueError(f"USDR_CAP_END missing {req!r}: {line!r}")
    out: dict[str, Any] = {
        "ok": int(kv["ok"], 10) == 1,
        "seq": int(kv["seq"], 10),
        "samples": int(kv["samples"], 10),
        "bytes": int(kv["bytes"], 10),
        "crc32": kv["crc32"].lower(),
        "guard_ok": int(kv.get("guard_ok", "1"), 10) == 1,
        "transport": kv.get("transport", "uart0"),
    }
    if "burst_idx" in kv:
        out["burst_idx"] = int(kv["burst_idx"], 10)
    if "burst_total" in kv:
        out["burst_total"] = int(kv["burst_total"], 10)
    if "aborted" in kv:
        out["aborted"] = int(kv["aborted"], 10) == 1
    if "reason" in kv:
        out["reason"] = kv["reason"]
    if "step" in kv:
        out["step"] = kv["step"]
    if "err" in kv:
        out["err"] = int(kv["err"], 10)
    return out


def parse_usdr_cap_abort(line: str) -> dict[str, Any]:
    """Parse a ``USDR_CAP_ABORT ...`` line emitted on mid-burst cancel or TX write error."""
    parts = line.strip().split()
    if not parts or parts[0] != "USDR_CAP_ABORT":
        raise ValueError(f"not a USDR_CAP_ABORT line: {line!r}")
    kv = _parse_kv_tokens(parts[1:])
    out: dict[str, Any] = {
        "reason": kv.get("reason", "unknown"),
        "rf_owner": kv.get("rf_owner", "UNKNOWN"),
    }
    for int_key in (
        "burst_idx",
        "burst_total",
        "seq",
        "bursts_completed",
        "bytes_sent",
        "bytes_expected",
        "err",
        "heap_int_min",
    ):
        if int_key in kv:
            out[int_key] = int(kv[int_key], 10)
    if "rf_uncertain" in kv:
        out["rf_uncertain"] = int(kv["rf_uncertain"], 10) == 1
    return out


def parse_usdr_cap_summary(line: str) -> dict[str, Any]:
    """Parse a ``USDR_CAP_SUMMARY ...`` or ``USDR_CAP_DONE ...`` line."""
    parts = line.strip().split()
    if not parts or parts[0] not in ("USDR_CAP_SUMMARY", "USDR_CAP_DONE"):
        raise ValueError(f"not a USDR_CAP_SUMMARY/DONE line: {line!r}")
    kv = _parse_kv_tokens(parts[1:])
    out: dict[str, Any] = {
        "kind": parts[0],
        "ok": int(kv.get("ok", "0"), 10) == 1,
        "aborted": int(kv.get("aborted", "0"), 10) == 1,
        "reason": kv.get("reason", "unknown"),
        "rf_owner": kv.get("rf_owner", "UNKNOWN"),
    }
    for int_key in (
        "bursts_completed",
        "burst_total",
        "total_samples",
        "total_bytes",
        "capture_us_sum",
        "gap_us_sum",
        "wall_us",
        "heap_int_min",
    ):
        if int_key in kv:
            out[int_key] = int(kv[int_key], 10)
    if "guard_ok" in kv:
        out["guard_ok"] = int(kv["guard_ok"], 10) == 1
    if "rf_uncertain" in kv:
        out["rf_uncertain"] = int(kv["rf_uncertain"], 10) == 1
    if "transport" in kv:
        out["transport"] = kv["transport"]
    return out


def parse_uinfo_reply(line: str) -> dict[str, Any]:
    """Parse an ESP32-S3 ``UINFO ...`` reply line including transport, uptime, and health counters."""
    parts = line.strip().split()
    if not parts or parts[0] != "UINFO":
        raise ValueError(f"not a UINFO line: {line!r}")
    kv = _parse_kv_tokens(parts[1:])
    out: dict[str, Any] = {}
    for str_key in (
        "fw",
        "profile",
        "target",
        "idf",
        "iq_tx",
        "console",
        "transport",
        "boot_reason",
        "boot_id",
        "stage",
        "prev_fault_svc",
        "prev_fault_stage",
    ):
        if str_key in kv:
            out[str_key] = kv[str_key]
    for int_key in (
        "baud",
        "uptime_ms",
        "rx_desc_drops",
        "teardown_faults",
        "sdr_max_samples",
        "gain_max",
        "prev_fault_uptime_ms",
        "prev_fault_lease",
        "prev_panic_seen",
    ):
        if int_key in kv:
            out[int_key] = int(kv[int_key], 10)
    for bool_key in (
        "usb_jtag",
        "rf_uncertain",
        "rx_only",
        "lab_tx",
        "sdr_tx",
        "auto_tx",
        "ble",
        "gatt",
        "wifi_ap",
        "espnow",
    ):
        if bool_key in kv:
            out[bool_key] = int(kv[bool_key], 10) == 1
    return out


def transport_from_device_reply(info: dict[str, Any]) -> str | None:
    """Resolve ``uart0`` vs ``usb_jtag`` from parsed ``UINFO``/``USTATUS``/``UBAUD`` fields."""
    for key in ("console", "transport", "iq_tx"):
        val = str(info.get(key, "")).strip().lower()
        if val == TRANSPORT_USB_JTAG:
            return TRANSPORT_USB_JTAG
        if val == TRANSPORT_UART0:
            return TRANSPORT_UART0
    return None


def parse_ustatus_reply(line: str) -> dict[str, Any]:
    """Parse a ``USTATUS owner=...`` reply line into normalized device state."""
    parts = line.strip().split()
    if not parts or parts[0] != "USTATUS":
        raise ValueError(f"not a USTATUS line: {line!r}")
    kv = _parse_kv_tokens(parts[1:])
    rf_owner = kv.get("owner", kv.get("rf_owner", "UNKNOWN"))
    out: dict[str, Any] = {"rf_owner": rf_owner}
    for int_key in (
        "lease_id",
        "total_leases",
        "fault_count",
        "cleanup_count",
        "teardown_faults",
        "uptime_ms",
    ):
        if int_key in kv:
            out[int_key] = int(kv[int_key], 10)
    for bool_key in ("guard_ok", "tx_armed", "rf_uncertain", "usb_jtag"):
        if bool_key in kv:
            out[bool_key] = int(kv[bool_key], 10) == 1
    for str_key in ("stage", "console", "iq_tx", "transport"):
        if str_key in kv:
            out[str_key] = kv[str_key]
    return out


def parse_ustop_reply(line: str) -> dict[str, Any]:
    """Parse a ``USTOP ok=1 rf_owner=...`` reply line."""
    parts = line.strip().split()
    if not parts or parts[0] != "USTOP":
        raise ValueError(f"not a USTOP line: {line!r}")
    kv = _parse_kv_tokens(parts[1:])
    return {
        "ok": int(kv.get("ok", "0"), 10) == 1,
        "rf_owner": kv.get("rf_owner", kv.get("owner", "UNKNOWN")),
        "tx_armed": int(kv.get("tx_armed", "0"), 10) == 1,
        "reason": kv.get("reason", "stop"),
    }


def parse_ubaud_reply(line: str) -> dict[str, Any]:
    """Parse a ``UBAUD ok=... baud=...`` reply line."""
    parts = line.strip().split()
    if not parts or parts[0] != "UBAUD":
        raise ValueError(f"not a UBAUD line: {line!r}")
    kv = _parse_kv_tokens(parts[1:])
    if "ok" not in kv or "baud" not in kv:
        raise ValueError(f"UBAUD reply missing ok/baud: {line!r}")
    out: dict[str, Any] = {
        "ok": int(kv["ok"], 10) == 1,
        "baud": int(kv["baud"], 10),
    }
    for key in ("prev_baud", "uart0_baud", "default", "revert_s", "remaining_s"):
        if key in kv:
            out[key] = int(kv[key], 10)
    for key in ("iq_tx", "console", "transport", "note"):
        if key in kv:
            out[key] = kv[key]
    if "usb_jtag" in kv:
        out["usb_jtag"] = int(kv["usb_jtag"], 10) == 1
    return out


def _clamp_i8(val: int) -> int:
    if val > 127:
        return 127
    if val < -128:
        return -128
    return val


def pack_iq8_qneg(samples: Iterable[tuple[int, int]]) -> bytes:
    """Pack standard ``(I, Q)`` integer pairs into S3 wire IQ8 ``(I, -Q)`` signed bytes."""
    buf = bytearray()
    for iv, qv in samples:
        buf.append(_clamp_i8(int(iv)) & 0xFF)
        buf.append(_clamp_i8(-int(qv)) & 0xFF)
    return bytes(buf)


def unpack_iq8_qneg(payload: bytes) -> list[tuple[int, int]]:
    """Unpack S3 wire IQ8 signed ``(I, -Q)`` bytes into standard ``(I, Q)`` pairs."""
    if len(payload) % 2 != 0:
        raise ValueError(f"IQ8 payload length {len(payload)} must be even")
    if not payload:
        return []
    vals = struct.unpack(f"<{len(payload)}b", payload)
    return [(vals[k], -vals[k + 1]) for k in range(0, len(vals), 2)]


def iq8_qneg_to_complex(payload: bytes) -> list[complex]:
    """Unpack S3 wire IQ8 signed ``(I, -Q)`` bytes into standard ``I + 1j*Q`` complex samples."""
    return [complex(iv, qv) for iv, qv in unpack_iq8_qneg(payload)]


def compute_iq_stats(pairs: list[tuple[int, int]]) -> dict[str, float]:
    """Compute basic time-domain IQ summary statistics from unpacked ``(I, Q)`` pairs."""
    n = len(pairs)
    if n == 0:
        return {
            "i_mean": 0.0,
            "q_mean": 0.0,
            "i_std": 0.0,
            "q_std": 0.0,
            "power_mean": 0.0,
            "dc_mag": 0.0,
            "i_min": 0.0,
            "i_max": 0.0,
            "q_min": 0.0,
            "q_max": 0.0,
        }
    sum_i = 0.0
    sum_q = 0.0
    sum_i2 = 0.0
    sum_q2 = 0.0
    i_min = pairs[0][0]
    i_max = pairs[0][0]
    q_min = pairs[0][1]
    q_max = pairs[0][1]
    for iv, qv in pairs:
        sum_i += iv
        sum_q += qv
        sum_i2 += iv * iv
        sum_q2 += qv * qv
        if iv < i_min:
            i_min = iv
        if iv > i_max:
            i_max = iv
        if qv < q_min:
            q_min = qv
        if qv > q_max:
            q_max = qv
    mi = sum_i / n
    mq = sum_q / n
    vi = max(0.0, (sum_i2 / n) - (mi * mi))
    vq = max(0.0, (sum_q2 / n) - (mq * mq))
    return {
        "i_mean": round(mi, 4),
        "q_mean": round(mq, 4),
        "i_std": round(math.sqrt(vi), 4),
        "q_std": round(math.sqrt(vq), 4),
        "power_mean": round((sum_i2 + sum_q2) / n, 4),
        "dc_mag": round(math.hypot(mi, mq), 4),
        "i_min": float(i_min),
        "i_max": float(i_max),
        "q_min": float(q_min),
        "q_max": float(q_max),
    }


def validate_iq8_burst(
    header: dict[str, Any],
    payload: bytes,
    footer: dict[str, Any] | None = None,
    *,
    compute_stats: bool = True,
) -> dict[str, Any]:
    """Validate sample count, CRC32, footer consistency, and IQ8 ``(I, -Q)`` unpacking."""
    expected_samples = int(header["samples"])
    expected_bytes = expected_samples * 2
    if len(payload) != expected_bytes:
        raise IqCaptureError(
            f"burst seq={header['seq']} payload length mismatch: got {len(payload)} B, expected {expected_bytes} B"
        )
    actual_crc = crc32_hex(payload)
    expected_crc = str(header["crc32"]).lower()
    if actual_crc != expected_crc:
        raise IqCaptureError(
            f"burst seq={header['seq']} CRC32 mismatch: got {actual_crc}, header expected {expected_crc}"
        )
    guard_ok = True
    transport = "uart0"
    if footer is not None:
        if not footer.get("ok", False):
            raise IqCaptureError(
                f"burst seq={header['seq']} footer reported ok=0 (step={footer.get('step', '?')}, err={footer.get('err', '?')})"
            )
        if int(footer["seq"]) != int(header["seq"]):
            raise IqCaptureError(
                f"burst seq mismatch between header ({header['seq']}) and footer ({footer['seq']})"
            )
        if int(footer["samples"]) != expected_samples or int(footer["bytes"]) != expected_bytes:
            raise IqCaptureError(
                f"burst seq={header['seq']} footer sample/byte count mismatch"
            )
        if str(footer["crc32"]).lower() != expected_crc:
            raise IqCaptureError(
                f"burst seq={header['seq']} footer crc32 ({footer['crc32']}) != header ({expected_crc})"
            )
        guard_ok = bool(footer.get("guard_ok", True))
        transport = str(footer.get("transport", "uart0"))

    stats: dict[str, float] | None
    if compute_stats:
        pairs = unpack_iq8_qneg(payload)
        if len(pairs) != expected_samples:
            raise IqCaptureError(
                f"unpacked sample count {len(pairs)} != expected {expected_samples}"
            )
        stats = compute_iq_stats(pairs)
    else:
        stats = None
    rec: dict[str, Any] = {
        "seq": int(header["seq"]),
        "ts_us": int(header["ts_us"]),
        "freq_mhz": int(header["freq_mhz"]),
        "rate_msps": int(header["rate_msps"]),
        "samples": expected_samples,
        "bytes": expected_bytes,
        "gain_mode": str(header["gain_mode"]),
        "gain_code": int(header["gain_code"]),
        "iq_fmt": str(header["iq_fmt"]),
        "clipped": int(header["clipped"]),
        "pll_in_window": bool(header["pll_in_window"]),
        "crc32": actual_crc,
        "crc_ok": True,
        "capture_us": int(header["capture_us"]),
        "gap_us": int(header["gap_us"]),
        "guard_ok": guard_ok,
        "transport": transport,
        "stats": stats,
    }
    if "burst_idx" in header:
        rec["burst_idx"] = int(header["burst_idx"])
    if "burst_total" in header:
        rec["burst_total"] = int(header["burst_total"])
    if "heap_int_min" in header:
        rec["heap_int_min"] = int(header["heap_int_min"])
    return rec


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _regularized_gamma_q(a: float, x: float) -> float:
    """Compute regularized upper incomplete gamma Q(a, x) using stdlib only."""
    if x <= 0.0:
        return 1.0
    if a <= 0.0:
        return 0.0
    gln = math.lgamma(a)
    if x < a + 1.0:
        # Series representation for P(a, x), then Q = 1 - P.
        ap = a
        term = 1.0 / a
        total = term
        for _ in range(200):
            ap += 1.0
            term *= x / ap
            total += term
            if abs(term) <= abs(total) * 1e-13:
                break
        log_pref = -x + a * math.log(x) - gln
        p_val = total * math.exp(log_pref) if log_pref > -700.0 else 0.0
        return max(0.0, min(1.0, 1.0 - p_val))
    # Lentz continued fraction for Q(a, x).
    fpmin = 1e-300
    b = x + 1.0 - a
    c = 1.0 / fpmin
    d = 1.0 / b if abs(b) > fpmin else 1.0 / fpmin
    h = d
    for i in range(1, 200):
        an = -float(i) * (float(i) - a)
        b += 2.0
        d = an * d + b
        if abs(d) < fpmin:
            d = fpmin
        c = b + an / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) <= 1e-13:
            break
    log_pref = -x + a * math.log(x) - gln
    q_val = math.exp(log_pref) * h if log_pref > -700.0 else 0.0
    return max(0.0, min(1.0, q_val))


def _chi2_survival_prob(chi2_stat: float, df: int) -> float:
    """Compute exact upper-tail chi-square p-value P(X >= chi2_stat) for integer df >= 1."""
    if df <= 0:
        return 1.0
    if chi2_stat <= 0.0:
        return 1.0
    return _regularized_gamma_q(0.5 * float(df), 0.5 * float(chi2_stat))


def _modulo_phase_histogram(
    values_us: list[int],
    period_us: int,
    *,
    num_bins: int = 10,
) -> dict[str, Any]:
    """Compute modulo phase histogram, bin occupancy, and chi-square uniformity score."""
    p = max(1, int(period_us))
    k = max(2, int(num_bins))
    bin_width = float(p) / float(k)
    edges = [round(i * bin_width, 3) for i in range(k + 1)]
    counts = [0] * k
    for v in values_us:
        rem = int(v) % p
        b_idx = min(k - 1, int((rem * k) // p))
        counts[b_idx] += 1

    n = len(values_us)
    occupied = sum(1 for c in counts if c > 0)
    occupancy = float(occupied) / float(k)
    if n <= 0:
        return {
            "period_us": p,
            "period_ms": round(p / 1000.0, 3),
            "num_bins": k,
            "bin_width_us": round(bin_width, 3),
            "bin_edges_us": edges,
            "sample_count": 0,
            "counts": counts,
            "occupied_bins": 0,
            "bin_occupancy": 0.0,
            "chi2_stat": 0.0,
            "chi2_df": k - 1,
            "chi2_p_value": 1.0,
            "uniformity_score": 0.0,
            "aliasing_risk": "insufficient_samples",
        }

    expected = float(n) / float(k)
    chi2 = sum(((float(c) - expected) ** 2) / expected for c in counts)
    chi2_max = float(n * (k - 1))
    uniformity = max(0.0, min(1.0, 1.0 - (chi2 / chi2_max))) if chi2_max > 0.0 else 0.0
    p_val = _chi2_survival_prob(chi2, k - 1)

    if n < 3:
        risk = "insufficient_samples"
    elif occupancy <= 0.3 or uniformity < 0.5:
        risk = "high"
    elif occupancy < 0.7 or uniformity < 0.8:
        risk = "moderate"
    else:
        risk = "low"

    return {
        "period_us": p,
        "period_ms": round(p / 1000.0, 3),
        "num_bins": k,
        "bin_width_us": round(bin_width, 3),
        "bin_edges_us": edges,
        "sample_count": n,
        "counts": counts,
        "occupied_bins": occupied,
        "bin_occupancy": round(occupancy, 6),
        "chi2_stat": round(chi2, 6),
        "chi2_df": k - 1,
        "chi2_p_value": round(p_val, 6),
        "uniformity_score": round(uniformity, 6),
        "aliasing_risk": risk,
    }


def compute_phase_coverage_diagnostics(
    burst_records: Iterable[dict[str, Any]],
    *,
    periods_us: Iterable[int] = DEFAULT_PHASE_PERIODS_US,
    num_bins: int = 10,
    phase_mode: str = PHASE_MODE_FIXED,
    jitter_min_ms: float = 0.0,
    jitter_max_ms: float = 0.0,
) -> dict[str, Any]:
    """Compute empirical ``gap_us`` distribution and modulo 5/10/20 ms phase-aliasing metrics."""
    records = list(burst_records)
    gaps_us = [int(b.get("gap_us", 0)) for b in records if int(b.get("gap_us", 0)) > 0]
    ts_starts_us: list[int] = []
    for b in records:
        ts_val = int(b.get("ts_us", 0))
        if ts_val > 0:
            cap_us = max(0, int(b.get("capture_us", 0)))
            ts_starts_us.append(max(0, ts_val - cap_us))

    if gaps_us:
        sg = sorted(float(g) for g in gaps_us)
        mean_g = sum(sg) / float(len(sg))
        var_g = sum((x - mean_g) ** 2 for x in sg) / float(len(sg))
        p25 = _percentile(sg, 25.0)
        p75 = _percentile(sg, 75.0)
        gap_dist = {
            "sample_count": len(gaps_us),
            "min_us": round(sg[0], 3),
            "p10_us": round(_percentile(sg, 10.0), 3),
            "p25_us": round(p25, 3),
            "median_us": round(_percentile(sg, 50.0), 3),
            "mean_us": round(mean_g, 3),
            "std_us": round(math.sqrt(max(0.0, var_g)), 3),
            "p75_us": round(p75, 3),
            "p90_us": round(_percentile(sg, 90.0), 3),
            "p95_us": round(_percentile(sg, 95.0), 3),
            "max_us": round(sg[-1], 3),
            "iqr_us": round(p75 - p25, 3),
        }
    else:
        gap_dist = {
            "sample_count": 0,
            "min_us": 0.0,
            "p10_us": 0.0,
            "p25_us": 0.0,
            "median_us": 0.0,
            "mean_us": 0.0,
            "std_us": 0.0,
            "p75_us": 0.0,
            "p90_us": 0.0,
            "p95_us": 0.0,
            "max_us": 0.0,
            "iqr_us": 0.0,
        }

    period_list = [int(p) for p in periods_us]
    gap_mod_hist: dict[str, dict[str, Any]] = {}
    ts_mod_hist: dict[str, dict[str, Any]] = {}
    for p in period_list:
        key = str(p)
        gap_mod_hist[key] = _modulo_phase_histogram(gaps_us, p, num_bins=num_bins)
        ts_mod_hist[key] = _modulo_phase_histogram(ts_starts_us, p, num_bins=num_bins)

    # Summarize worst aliasing risk across tracked cellular broadcast periods.
    risk_rank = {"insufficient_samples": 0, "low": 1, "moderate": 2, "high": 3}
    risks = [h["aliasing_risk"] for h in gap_mod_hist.values()]
    overall_risk = max(risks, key=lambda r: risk_rank.get(r, 0)) if risks else "insufficient_samples"

    return {
        "schema_version": PHASE_DIAGNOSTICS_SCHEMA,
        "phase_mode": str(phase_mode),
        "jitter_min_ms": round(float(jitter_min_ms), 4),
        "jitter_max_ms": round(float(jitter_max_ms), 4),
        "burst_count": len(records),
        "gap_us_distribution": gap_dist,
        "gap_mod_us": gap_mod_hist,
        "ts_start_mod_us": ts_mod_hist,
        "overall_aliasing_risk": overall_risk,
    }


def compute_capture_timing(
    burst_records: list[dict[str, Any]],
    *,
    rate_msps: int = 16,
) -> dict[str, Any]:
    """Compute exact capture duty cycle ``eta_capture``, gap statistics, and seq continuity."""
    n = len(burst_records)
    if n == 0:
        return {
            "capture_us_total": 0,
            "gap_us_total": 0,
            "total_wall_us": 0,
            "eta_capture": 0.0,
            "duty_cycle_pct": 0.0,
            "gap_us_min": 0.0,
            "gap_us_median": 0.0,
            "gap_us_p95": 0.0,
            "gap_us_max": 0.0,
            "seq_contiguous": True,
            "seq_gaps": [],
        }

    eff_caps: list[int] = []
    for b in burst_records:
        c = int(b.get("capture_us", 0))
        if c <= 0:
            c = max(1, int(round(int(b["samples"]) / max(float(b.get("rate_msps", rate_msps)), 1e-6))))
        eff_caps.append(c)

    cap_total = sum(eff_caps)
    inter_gaps = [int(b.get("gap_us", 0)) for b in burst_records[1:]]
    gap_total = sum(inter_gaps) if n > 1 else max(0, int(burst_records[0].get("gap_us", 0)))
    sum_wall = cap_total + gap_total

    ts_present = all(int(b.get("ts_us", 0)) > 0 for b in burst_records)
    if n == 1:
        total_wall = max(cap_total, sum_wall)
    elif ts_present:
        t0_start = int(burst_records[0]["ts_us"]) - eff_caps[0]
        t_last_end = int(burst_records[-1]["ts_us"])
        ts_wall = t_last_end - t0_start
        total_wall = max(ts_wall, cap_total) if ts_wall > 0 else max(sum_wall, cap_total)
    else:
        total_wall = max(sum_wall, cap_total)

    eta = min(1.0, max(0.0, float(cap_total) / float(total_wall))) if total_wall > 0 else 0.0
    if inter_gaps:
        sg = sorted(float(g) for g in inter_gaps)
        gap_min = sg[0]
        gap_med = _percentile(sg, 50.0)
        gap_p95 = _percentile(sg, 95.0)
        gap_max = sg[-1]
    else:
        gap_min = gap_med = gap_p95 = gap_max = 0.0

    seq_gaps: list[dict[str, int]] = []
    for idx in range(1, n):
        prev_seq = int(burst_records[idx - 1]["seq"])
        cur_seq = int(burst_records[idx]["seq"])
        if cur_seq != prev_seq + 1:
            seq_gaps.append({
                "burst_idx": int(burst_records[idx].get("burst_idx", idx)),
                "prev_seq": prev_seq,
                "seq": cur_seq,
                "missing_count": cur_seq - prev_seq - 1,
            })

    return {
        "capture_us_total": int(cap_total),
        "gap_us_total": int(gap_total),
        "total_wall_us": int(total_wall),
        "eta_capture": round(eta, 8),
        "duty_cycle_pct": round(eta * 100.0, 6),
        "gap_us_min": gap_min,
        "gap_us_median": gap_med,
        "gap_us_p95": gap_p95,
        "gap_us_max": gap_max,
        "seq_contiguous": len(seq_gaps) == 0,
        "seq_gaps": seq_gaps,
    }


def _utc_iso_from_epoch_s(epoch_s: float) -> str:
    return dt.datetime.fromtimestamp(float(epoch_s), tz=dt.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )


def fit_device_utc_clock(
    samples: Iterable[dict[str, Any]],
    *,
    min_span_s: float = 0.0,
    allow_mixed_boot: bool = False,
) -> dict[str, Any]:
    """Fit linear device-to-UTC clock mapping ``t_UTC = a * t_device + b`` from probe pairs.

    Each element in ``samples`` represents one host/device time probe (typically
    ``UINFO`` or ``USTATUS`` bracketing a capture session) and must provide:

    - Device time: ``device_time_s`` (seconds), OR ``device_uptime_ms`` / ``uptime_ms``
      (milliseconds), OR ``device_ts_us`` (microseconds).
    - Host UTC time: ``host_t0_utc_s`` and ``host_t1_utc_s`` (Unix epoch seconds before
      request and after reply), OR ``host_utc_s`` with optional ``rtt_s``.

    When ``len(samples) >= 2`` and the device time span exceeds ``max(1e-9, min_span_s)``,
    fits centered ordinary least squares to avoid float64 epoch cancellation and computes
    clock drift in ppm ``(a - 1) * 1e6``, residual RMSE, and median/max RTT half-width
    uncertainty ``sigma_t_s``. For a single sample or zero/sub-threshold span, falls back
    cleanly to ``offset_only`` (``a = 1.0``).
    """
    raw_samples = list(samples)
    if not raw_samples:
        raise ValueError("fit_device_utc_clock requires at least one clock probe sample")

    norm_probes: list[dict[str, Any]] = []
    boot_ids: list[str] = []
    for idx, s in enumerate(raw_samples):
        if s.get("device_time_s") is not None:
            t_dev = float(s["device_time_s"])
            default_res_s = 0.0
        elif s.get("device_uptime_ms") is not None:
            t_dev = float(s["device_uptime_ms"]) / 1000.0
            default_res_s = 0.001
        elif s.get("uptime_ms") is not None:
            t_dev = float(s["uptime_ms"]) / 1000.0
            default_res_s = 0.001
        elif s.get("device_ts_us") is not None:
            t_dev = float(s["device_ts_us"]) / 1_000_000.0
            default_res_s = 1e-6
        else:
            raise ValueError(
                f"clock probe[{idx}] missing device time (device_time_s, device_uptime_ms, uptime_ms, or device_ts_us)"
            )

        if s.get("host_t0_utc_s") is not None and s.get("host_t1_utc_s") is not None:
            t0 = float(s["host_t0_utc_s"])
            t1 = float(s["host_t1_utc_s"])
            if t1 < t0:
                raise ValueError(f"clock probe[{idx}] has host_t1_utc_s < host_t0_utc_s")
            t_utc = 0.5 * (t0 + t1)
            rtt_s = t1 - t0
        elif s.get("host_utc_s") is not None:
            t_utc = float(s["host_utc_s"])
            rtt_s = max(0.0, float(s.get("rtt_s", 0.0)))
            t0 = t_utc - 0.5 * rtt_s
            t1 = t_utc + 0.5 * rtt_s
        else:
            raise ValueError(
                f"clock probe[{idx}] missing host UTC time (host_t0_utc_s/host_t1_utc_s or host_utc_s)"
            )

        res_s = max(0.0, float(s.get("clock_resolution_s", default_res_s)))
        bid = s.get("boot_id")
        if bid not in (None, ""):
            boot_ids.append(str(bid))

        norm_probes.append({
            "source": str(s.get("source", "probe")),
            "device_time_s": t_dev,
            "host_t0_utc_s": t0,
            "host_t1_utc_s": t1,
            "host_utc_s": t_utc,
            "rtt_s": round(rtt_s, 6),
            "rtt_half_width_s": round(0.5 * rtt_s, 6),
            "clock_resolution_s": res_s,
            "boot_id": str(bid) if bid not in (None, "") else None,
        })

    unique_boots = sorted(set(boot_ids))
    boot_id_consistent = len(unique_boots) <= 1
    if not boot_id_consistent and not allow_mixed_boot:
        raise ValueError(f"mixed device boot_id values across clock probes: {unique_boots}")

    norm_probes.sort(key=lambda item: item["device_time_s"])
    xs = [p["device_time_s"] for p in norm_probes]
    ys = [p["host_utc_s"] for p in norm_probes]
    rtts = [float(p["rtt_s"]) for p in norm_probes]
    half_widths = [0.5 * r for r in rtts]
    sorted_hw = sorted(half_widths)
    median_hw = _percentile(sorted_hw, 50.0)
    max_hw = sorted_hw[-1]
    quant_hw = 0.5 * max(float(p["clock_resolution_s"]) for p in norm_probes)

    n = len(xs)
    x_min = xs[0]
    x_max = xs[-1]
    span_s = x_max - x_min
    x_mean = sum(xs) / float(n)
    y_mean = sum(ys) / float(n)

    if n >= 2 and span_s > max(1e-9, float(min_span_s)):
        dx = [x - x_mean for x in xs]
        dy = [y - y_mean for y in ys]
        sxx = sum(v * v for v in dx)
        if sxx > 1e-18:
            slope_a = sum(u * v for u, v in zip(dx, dy)) / sxx
            fit_mode = "linear_ols"
            slope_estimated = True
        else:
            slope_a = 1.0
            fit_mode = "offset_only"
            slope_estimated = False
    else:
        slope_a = 1.0
        fit_mode = "offset_only"
        slope_estimated = False

    intercept_b = y_mean - slope_a * x_mean
    residuals = [y - (y_mean + slope_a * (x - x_mean)) for x, y in zip(xs, ys)]
    residual_rmse_s = math.sqrt(sum(r * r for r in residuals) / float(n))
    residual_max_abs_s = max(abs(r) for r in residuals)
    clock_drift_ppm = (slope_a - 1.0) * 1_000_000.0

    sigma_t_s = math.hypot(median_hw, residual_rmse_s) + quant_hw
    max_sigma_t_s = math.hypot(max_hw, residual_rmse_s) + quant_hw

    if slope_estimated and span_s > 0.0:
        slope_uncertainty = min(1e-3, (2.0 * max(max_hw, residual_rmse_s, quant_hw)) / span_s)
    else:
        # Unmeasured crystal drift fallback bound (+/-100 ppm).
        slope_uncertainty = 100e-6

    return {
        "schema_version": UTC_CLOCK_MODEL_SCHEMA,
        "fit_mode": fit_mode,
        "slope_estimated": slope_estimated,
        "probe_count": n,
        "slope_a": slope_a,
        "intercept_b_s": intercept_b,
        "t_dev_ref_s": x_mean,
        "t_utc_ref_s": y_mean,
        "clock_drift_ppm": round(clock_drift_ppm, 6),
        "device_t_min_s": x_min,
        "device_t_max_s": x_max,
        "device_span_s": round(span_s, 6),
        "median_rtt_s": round(2.0 * median_hw, 6),
        "max_rtt_s": round(2.0 * max_hw, 6),
        "median_rtt_half_width_s": round(median_hw, 6),
        "max_rtt_half_width_s": round(max_hw, 6),
        "quant_half_width_s": round(quant_hw, 6),
        "residual_rmse_s": round(residual_rmse_s, 9),
        "residual_max_abs_s": round(residual_max_abs_s, 9),
        "sigma_t_s": round(sigma_t_s, 6),
        "max_sigma_t_s": round(max_sigma_t_s, 6),
        "slope_uncertainty": slope_uncertainty,
        "boot_id": unique_boots[0] if len(unique_boots) == 1 else None,
        "boot_id_consistent": boot_id_consistent,
        "probes": norm_probes,
    }


def fit_windowed_device_utc_clock(
    samples: Iterable[dict[str, Any]],
    *,
    window_s: float = 900.0,
    step_s: float = 450.0,
    slew_ppm_threshold: float = 15.0,
    slew_rmse_threshold_s: float = 0.010,
    min_span_s: float = 5.0,
    allow_mixed_boot: bool = False,
) -> dict[str, Any]:
    """Fit global and slew-aware sliding-window device-to-UTC clock models.

    Preserves every key of ``fit_device_utc_clock`` for backward compatibility
    and attaches a ``windowed_fit`` summary with compact per-window OLS fits.
    Host NTP slews over multi-hour campaigns corrupt a single global OLS line;
    ``map_device_time_to_utc`` automatically selects the local window when
    ``windowed_fit`` is present.
    """
    base = fit_device_utc_clock(
        samples,
        min_span_s=min_span_s,
        allow_mixed_boot=allow_mixed_boot,
    )
    probes = list(base["probes"])
    t_min = float(base["device_t_min_s"])
    t_max = float(base["device_t_max_s"])
    span_s = float(base["device_span_s"])
    win_len = max(10.0, float(window_s))
    win_step = max(5.0, float(step_s))

    def _compact_window(fit: dict[str, Any], w_start: float, w_end: float, idx: int) -> dict[str, Any]:
        return {
            "window_index": idx,
            "t_dev_start_s": round(w_start, 6),
            "t_dev_end_s": round(w_end, 6),
            "probe_count": int(fit["probe_count"]),
            "fit_mode": fit["fit_mode"],
            "slope_estimated": bool(fit["slope_estimated"]),
            "slope_a": float(fit["slope_a"]),
            "intercept_b_s": float(fit["intercept_b_s"]),
            "t_dev_ref_s": float(fit["t_dev_ref_s"]),
            "t_utc_ref_s": float(fit["t_utc_ref_s"]),
            "clock_drift_ppm": float(fit["clock_drift_ppm"]),
            "device_t_min_s": float(fit["device_t_min_s"]),
            "device_t_max_s": float(fit["device_t_max_s"]),
            "device_span_s": float(fit["device_span_s"]),
            "residual_rmse_s": float(fit["residual_rmse_s"]),
            "residual_max_abs_s": float(fit["residual_max_abs_s"]),
            "sigma_t_s": float(fit["sigma_t_s"]),
            "max_sigma_t_s": float(fit["max_sigma_t_s"]),
            "slope_uncertainty": float(fit["slope_uncertainty"]),
            "slew_flagged": False,
        }

    raw_windows: list[dict[str, Any]] = []
    if span_s <= win_len or len(probes) < 4:
        raw_windows.append(_compact_window(base, t_min, t_max, 0))
    else:
        cursor = t_min
        seen_ranges: set[tuple[int, int]] = set()
        while cursor < t_max:
            w_end = min(t_max, cursor + win_len)
            w_start = max(t_min, w_end - win_len) if w_end == t_max and (w_end - cursor) < win_len * 0.5 else cursor
            key = (int(round(w_start * 1000.0)), int(round(w_end * 1000.0)))
            if key not in seen_ranges:
                seen_ranges.add(key)
                w_probes = [p for p in probes if w_start <= float(p["device_time_s"]) <= w_end]
                if len(w_probes) >= 2:
                    w_fit = fit_device_utc_clock(
                        w_probes,
                        min_span_s=min_span_s,
                        allow_mixed_boot=allow_mixed_boot,
                    )
                    raw_windows.append(_compact_window(w_fit, w_start, w_end, len(raw_windows)))
            if w_end >= t_max:
                break
            cursor += win_step
        if not raw_windows:
            raw_windows.append(_compact_window(base, t_min, t_max, 0))

    slope_vals = sorted(w["clock_drift_ppm"] for w in raw_windows if w["slope_estimated"])
    steady_ppm = _percentile(slope_vals, 50.0) if slope_vals else float(base["clock_drift_ppm"])
    rmse_vals = sorted(w["residual_rmse_s"] for w in raw_windows)
    sigma_vals = sorted(w["sigma_t_s"] for w in raw_windows)
    local_rmse_med = _percentile(rmse_vals, 50.0)
    local_sigma_med = _percentile(sigma_vals, 50.0)

    slew_count = 0
    for w in raw_windows:
        is_slew = (
            (w["slope_estimated"] and abs(w["clock_drift_ppm"] - steady_ppm) > float(slew_ppm_threshold))
            or (w["residual_rmse_s"] > float(slew_rmse_threshold_s))
        )
        w["slew_flagged"] = bool(is_slew)
        if is_slew:
            slew_count += 1

    # Detrended host-UTC offset excursion using the steady-state oscillator drift.
    steady_slope = 1.0 + steady_ppm * 1e-6
    t_ref0 = raw_windows[0]["t_dev_ref_s"]
    u_ref0 = raw_windows[0]["t_utc_ref_s"]
    detrended_offsets = [
        (w["t_utc_ref_s"] - u_ref0) - steady_slope * (w["t_dev_ref_s"] - t_ref0)
        for w in raw_windows
    ]
    max_offset_shift_s = (max(detrended_offsets) - min(detrended_offsets)) if len(detrended_offsets) >= 2 else 0.0

    base["windowed_fit"] = {
        "schema_version": "fg-utc-windowed-fit-v1",
        "window_s": round(win_len, 3),
        "step_s": round(win_step, 3),
        "slew_ppm_threshold": round(float(slew_ppm_threshold), 3),
        "slew_rmse_threshold_s": round(float(slew_rmse_threshold_s), 6),
        "window_count": len(raw_windows),
        "steady_drift_ppm_median": round(steady_ppm, 6),
        "local_residual_rmse_median_s": round(local_rmse_med, 9),
        "local_sigma_t_median_s": round(local_sigma_med, 6),
        "slew_detected": slew_count > 0,
        "slew_window_count": slew_count,
        "max_window_offset_shift_s": round(max_offset_shift_s, 6),
        "windows": raw_windows,
    }
    return base


def map_device_time_to_utc(
    device_time_s: float,
    clock_model: dict[str, Any],
) -> dict[str, Any]:
    """Map a device monotonic timestamp (seconds) to UTC epoch/ISO and uncertainty bound."""
    t_dev = float(device_time_s)
    active_model: dict[str, Any] = clock_model
    mapping_mode = "global_linear"

    wf = clock_model.get("windowed_fit")
    if isinstance(wf, dict) and isinstance(wf.get("windows"), list) and wf["windows"]:
        wins = wf["windows"]
        containing = [
            w for w in wins
            if float(w.get("t_dev_start_s", w.get("device_t_min_s", t_dev))) <= t_dev
            <= float(w.get("t_dev_end_s", w.get("device_t_max_s", t_dev)))
        ]
        if containing:
            active_model = min(containing, key=lambda w: abs(t_dev - float(w["t_dev_ref_s"])))
        else:
            active_model = min(wins, key=lambda w: abs(t_dev - float(w["t_dev_ref_s"])))
        mapping_mode = "windowed_local"

    slope_a = float(active_model["slope_a"])
    if "t_dev_ref_s" in active_model and "t_utc_ref_s" in active_model:
        epoch_s = float(active_model["t_utc_ref_s"]) + slope_a * (
            t_dev - float(active_model["t_dev_ref_s"])
        )
    else:
        epoch_s = slope_a * t_dev + float(active_model["intercept_b_s"])

    t_min = float(active_model.get("device_t_min_s", t_dev))
    t_max = float(active_model.get("device_t_max_s", t_dev))
    if t_min <= t_dev <= t_max:
        extrap_s = 0.0
    else:
        extrap_s = min(abs(t_dev - t_min), abs(t_dev - t_max))

    base_unc_s = float(active_model.get("max_sigma_t_s", active_model.get("sigma_t_s", 0.0)))
    slope_unc = float(active_model.get("slope_uncertainty", 100e-6))
    unc_s = base_unc_s + extrap_s * slope_unc
    return {
        "utc_epoch_s": round(epoch_s, 6),
        "utc_iso": _utc_iso_from_epoch_s(epoch_s),
        "utc_uncertainty_s": round(unc_s, 6),
        "extrapolation_s": round(extrap_s, 6),
        "mapping_mode": mapping_mode,
    }


def annotate_bursts_with_utc(
    burst_records: list[dict[str, Any]],
    clock_model: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Annotate burst records in-place with ``burst_start_utc_*`` and ``utc_uncertainty_s``."""
    if clock_model is None:
        return burst_records
    for b in burst_records:
        ts_us = int(b.get("ts_us", 0))
        cap_us = max(0, int(b.get("capture_us", 0)))
        start_dev_s = max(0.0, float(ts_us - cap_us) / 1_000_000.0)
        mapped = map_device_time_to_utc(start_dev_s, clock_model)
        b["burst_start_utc_iso"] = mapped["utc_iso"]
        b["burst_start_utc_epoch_s"] = mapped["utc_epoch_s"]
        b["utc_uncertainty_s"] = mapped["utc_uncertainty_s"]
    return burst_records


def _encode_npy_v1(descr: str, shape: tuple[int, ...], raw_data: bytes) -> bytes:
    """Encode a C-contiguous little-endian NumPy ``.npy`` v1.0 array using stdlib only."""
    header_dict = f"{{'descr': '{descr}', 'fortran_order': False, 'shape': {shape!r}, }}"
    header_bytes = header_dict.encode("ascii")
    # Pad so total preamble (6 magic + 2 version + 2 header_len + len(header)) is 64-byte aligned.
    preamble_len = 10 + len(header_bytes) + 1
    pad = (-preamble_len) % 64
    header_padded = header_bytes + (b" " * pad) + b"\n"
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(header_padded)) + header_padded + raw_data


def write_npz_archive(
    npz_path: Path,
    payload: bytes,
    burst_records: list[dict[str, Any]],
) -> None:
    """Write a NumPy-compatible ``.npz`` archive with raw ``iq_raw`` and Q-corrected ``iq``."""
    pairs = unpack_iq8_qneg(payload)
    n_samples = len(pairs)

    # complex64 (<c8) = interleaved little-endian float32 (I, Q) with Q sign corrected.
    c64_buf = bytearray(n_samples * 8)
    for idx, (iv, qv) in enumerate(pairs):
        struct.pack_into("<ff", c64_buf, idx * 8, float(iv), float(qv))

    n_bursts = len(burst_records)
    freq_arr = struct.pack(f"<{n_bursts}i", *(int(b["freq_mhz"]) for b in burst_records))
    rate_arr = struct.pack(f"<{n_bursts}i", *(int(b["rate_msps"]) for b in burst_records))
    samp_arr = struct.pack(f"<{n_bursts}i", *(int(b["samples"]) for b in burst_records))
    ts_arr = struct.pack(f"<{n_bursts}q", *(int(b["ts_us"]) for b in burst_records))
    cap_arr = struct.pack(f"<{n_bursts}q", *(int(b["capture_us"]) for b in burst_records))
    gap_arr = struct.pack(f"<{n_bursts}q", *(int(b["gap_us"]) for b in burst_records))
    gain_arr = struct.pack(f"<{n_bursts}i", *(int(b["gain_code"]) for b in burst_records))
    clip_arr = struct.pack(f"<{n_bursts}i", *(int(b["clipped"]) for b in burst_records))
    pll_arr = struct.pack(f"<{n_bursts}b", *(1 if b["pll_in_window"] else 0 for b in burst_records))

    npz_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(npz_path, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("iq_raw.npy", _encode_npy_v1("|i1", (n_samples, 2), payload))
        zf.writestr("iq.npy", _encode_npy_v1("<c8", (n_samples,), bytes(c64_buf)))
        zf.writestr("freq_mhz.npy", _encode_npy_v1("<i4", (n_bursts,), freq_arr))
        zf.writestr("rate_msps.npy", _encode_npy_v1("<i4", (n_bursts,), rate_arr))
        zf.writestr("samples_per_burst.npy", _encode_npy_v1("<i4", (n_bursts,), samp_arr))
        zf.writestr("ts_us.npy", _encode_npy_v1("<i8", (n_bursts,), ts_arr))
        zf.writestr("capture_us.npy", _encode_npy_v1("<i8", (n_bursts,), cap_arr))
        zf.writestr("gap_us.npy", _encode_npy_v1("<i8", (n_bursts,), gap_arr))
        zf.writestr("gain_code.npy", _encode_npy_v1("<i4", (n_bursts,), gain_arr))
        zf.writestr("clipped.npy", _encode_npy_v1("<i4", (n_bursts,), clip_arr))
        zf.writestr("pll_in_window.npy", _encode_npy_v1("|i1", (n_bursts,), pll_arr))


def generate_synthetic_iq8(
    samples: int,
    rate_msps: int = 16,
    *,
    tone_mhz: float = 1.0,
    amplitude: float = 64.0,
    phase_rad: float = 0.0,
) -> bytes:
    """Generate a deterministic synthetic complex tone packed in S3 wire IQ8 ``(I, -Q)``."""
    fs_mhz = float(rate_msps)
    pairs: list[tuple[int, int]] = []
    for k in range(samples):
        ang = phase_rad + (2.0 * math.pi * tone_mhz * k) / fs_mhz
        iv = int(round(amplitude * math.cos(ang)))
        qv = int(round(amplitude * math.sin(ang)))
        pairs.append((iv, qv))
    return pack_iq8_qneg(pairs)


class MockS3IqSerial:
    """In-memory mock S3 UART0 device implementing ``UINFO``, ``USTATUS``/``USTAT``, ``STOP``, ``UBAUD``, and ``USDR_CAP``."""

    def __init__(
        self,
        *,
        tone_mhz: float = 1.0,
        amplitude: float = 64.0,
        pll_in_window: bool = True,
        clipped: int = 0,
        guard_ok: bool = True,
        corrupt_crc: bool = False,
        corrupt_crc_at_burst: int | None = None,
        truncate_bytes: int = 0,
        fail_capture_step: str | None = None,
        raise_mid_capture: bool = False,
        disconnect_on_burst: int | None = None,
        reject_fast_baud: bool = False,
        ignore_revert_reply: bool = False,
        inter_burst_gap_us: int = 1500,
        abort_after_burst: int | None = None,
        abort_mid_payload_bytes: int | None = None,
        stall_after_burst: int | None = None,
        inject_seq_gap_at_burst: int | None = None,
        phase_rad_list: Iterable[float] | None = None,
        emit_summary: bool = True,
        heap_int_min: int = 124756,
        console: str = TRANSPORT_UART0,
        usb_jtag_available: bool | None = None,
        rx_desc_drops: int = 0,
        boot_id: str = "mock0001",
    ) -> None:
        self.tone_mhz = float(tone_mhz)
        self.amplitude = float(amplitude)
        self.pll_in_window = bool(pll_in_window)
        self.clipped = int(clipped)
        self.guard_ok = bool(guard_ok)
        self.corrupt_crc = bool(corrupt_crc)
        self.corrupt_crc_at_burst = corrupt_crc_at_burst
        self.truncate_bytes = max(0, int(truncate_bytes))
        self.fail_capture_step = fail_capture_step
        self.raise_mid_capture = bool(raise_mid_capture)
        self.disconnect_on_burst = disconnect_on_burst
        self.reject_fast_baud = bool(reject_fast_baud)
        self.ignore_revert_reply = bool(ignore_revert_reply)
        self.inter_burst_gap_us = max(0, int(inter_burst_gap_us))
        self.abort_after_burst = abort_after_burst
        self.abort_mid_payload_bytes = abort_mid_payload_bytes
        self.stall_after_burst = stall_after_burst
        self.inject_seq_gap_at_burst = inject_seq_gap_at_burst
        self.phase_rad_list = list(phase_rad_list) if phase_rad_list is not None else None
        self.emit_summary = bool(emit_summary)
        self.heap_int_min = int(heap_int_min)
        self.rx_desc_drops = int(rx_desc_drops)
        self.boot_id = str(boot_id)
        self.console = str(console).strip().lower()
        self.usb_jtag_available = (
            (self.console == TRANSPORT_USB_JTAG)
            if usb_jtag_available is None
            else bool(usb_jtag_available)
        )

        self._host_baud = DEFAULT_INIT_BAUD
        self.device_baud = DEFAULT_INIT_BAUD
        self.device_revert_s = 0
        self.rf_owner = "IDLE"
        self.rf_uncertain = False
        self.tx_armed = False
        self.fault_count = 0
        self.cleanup_count = 0
        self.lease_id = 0
        self.stop_count = 0
        self.ustatus_count = 0
        self.disconnected = False
        self._stalled_ctx: dict[str, Any] | None = None
        self.baud_history: list[int] = [DEFAULT_INIT_BAUD]
        self.commands_received: list[str] = []
        self.closed = False
        self._rx_buf = bytearray()
        self._tx_line = bytearray()
        self._seq = 0
        self._ts_us = 1_000_000

    @property
    def baudrate(self) -> int:
        return self._host_baud

    @baudrate.setter
    def baudrate(self, value: int) -> None:
        self._host_baud = int(value)
        self.baud_history.append(self._host_baud)

    def reset_input_buffer(self) -> None:
        self._rx_buf.clear()

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True

    def write(self, data: bytes) -> int:
        if self.closed or self.disconnected:
            raise OSError("serial port closed or disconnected")
        self._tx_line.extend(data)
        while b"\n" in self._tx_line:
            idx = self._tx_line.index(b"\n")
            raw_line = bytes(self._tx_line[:idx]).decode("ascii", errors="replace").strip()
            del self._tx_line[: idx + 1]
            if raw_line:
                self._handle_command(raw_line)
        return len(data)

    def read(self, size: int = 4096) -> bytes:
        if self.closed or self.disconnected:
            raise OSError("serial port closed or disconnected")
        if not self._rx_buf:
            return b""
        n = min(size, len(self._rx_buf))
        out = bytes(self._rx_buf[:n])
        del self._rx_buf[:n]
        return out

    def _emit_str(self, text: str) -> None:
        self._rx_buf.extend(text.encode("ascii"))

    def _handle_command(self, line: str) -> None:
        self.commands_received.append(line)
        if self.console == TRANSPORT_UART0 and self._host_baud != self.device_baud:
            # Framing mismatch drops the line silently just like real UART hardware.
            return

        parts = line.split()
        cmd = parts[0]
        args = parts[1:]

        if cmd in ("STOP", "stop"):
            self.stop_count += 1
            if self._stalled_ctx is not None:
                st = self._stalled_ctx
                self._stalled_ctx = None
                self.rf_owner = "IDLE"
                self.cleanup_count += 1
                self._emit_str(
                    f"USDR_CAP_ABORT burst_idx={st['burst_idx']} burst_total={st['burst_total']}"
                    f" seq={st['seq']} bursts_completed={st['completed']}"
                    f" bytes_sent=0 bytes_expected={st['bytes_expected']}"
                    f" reason=operator_stop err=0 rf_owner=IDLE rf_uncertain=0"
                    f" heap_int_min={self.heap_int_min}\n"
                )
                self._emit_str(
                    f"USDR_CAP_DONE ok=0 aborted=1 reason=operator_stop"
                    f" bursts_completed={st['completed']} burst_total={st['burst_total']}"
                    f" total_samples={st['total_samples']} total_bytes={st['total_bytes']}"
                    f" capture_us_sum={st['cap_sum']} gap_us_sum={st['gap_sum']}"
                    f" wall_us={st['cap_sum'] + st['gap_sum']} guard_ok=1"
                    f" rf_owner=IDLE rf_uncertain=0 heap_int_min={self.heap_int_min}\n"
                )
                self._emit_str(
                    f"USDR_CAP_SUMMARY ok=0 aborted=1 reason=operator_stop"
                    f" bursts_completed={st['completed']} burst_total={st['burst_total']}"
                    f" total_samples={st['total_samples']} total_bytes={st['total_bytes']}"
                    f" capture_us_sum={st['cap_sum']} gap_us_sum={st['gap_sum']}"
                    f" wall_us={st['cap_sum'] + st['gap_sum']} guard_ok=1"
                    f" rf_owner=IDLE rf_uncertain=0 heap_int_min={self.heap_int_min}\n"
                )
            self.rf_owner = "IDLE"
            self.tx_armed = False
            self._emit_str("USTOP ok=1 rf_owner=IDLE tx_armed=0 reason=stop\n")
            return

        if cmd in ("USTATUS", "USTAT"):
            self.ustatus_count += 1
            self._emit_str(
                f"USTATUS owner={self.rf_owner} lease_id={self.lease_id}"
                f" total_leases={self.lease_id} fault_count={self.fault_count}"
                f" cleanup_count={self.cleanup_count} guard_ok={1 if self.guard_ok else 0}"
                f" tx_armed={1 if self.tx_armed else 0} rf_uncertain={1 if self.rf_uncertain else 0}"
                f" teardown_faults=0 uptime_ms={self._ts_us // 1000}"
                f" console={self.console} iq_tx={self.console}"
                f" usb_jtag={1 if self.usb_jtag_available else 0}\n"
            )
            return

        if cmd == "UINFO":
            self._emit_str(
                f"UINFO fw=unified-rc1-2 profile=public_unified target=esp32s3 idf=v6.1.1"
                f" baud={self.device_baud} iq_tx={self.console} console={self.console}"
                f" usb_jtag={1 if self.usb_jtag_available else 0}"
                f" boot_id={self.boot_id} uptime_ms={self._ts_us // 1000}"
                f" rf_uncertain={1 if self.rf_uncertain else 0} teardown_faults=0"
                f" rx_desc_drops={self.rx_desc_drops}\n"
            )
            return

        if cmd == "UBAUD":
            if not args:
                self._emit_str(
                    f"UBAUD ok=1 baud={self.device_baud} default=115200"
                    f" revert_s={self.device_revert_s} remaining_s={self.device_revert_s}"
                    f" console={self.console} iq_tx={self.console}"
                    f" usb_jtag={1 if self.usb_jtag_available else 0}\n"
                )
                return
            try:
                target = int(args[0], 10)
            except ValueError:
                self._emit_str(f"UERR code=EINVAL msg=bad_ubaud_arg:{args[0]}\n")
                return
            if target not in ALLOWED_BAUDS:
                self._emit_str("UERR code=EINVAL msg=ubaud_unsupported\n")
                return
            if target == FAST_CAPTURE_BAUD and self.reject_fast_baud:
                self._emit_str("UERR code=EIO msg=ubaud_set_fail:-1\n")
                return
            revert_s = 0
            if target == FAST_CAPTURE_BAUD:
                revert_s = int(args[1], 10) if len(args) > 1 else REVERT_DEFAULT_S
                if revert_s < REVERT_MIN_S or revert_s > REVERT_MAX_S:
                    self._emit_str("UERR code=EINVAL msg=ubaud_revert_range\n")
                    return
            if self.console == TRANSPORT_USB_JTAG:
                self._emit_str(
                    f"UBAUD ok=1 baud={self.device_baud} uart0_baud={self.device_baud}"
                    f" prev_baud={self.device_baud} revert_s=0 console=usb_jtag"
                    f" iq_tx=usb_jtag note=usb_jtag_noop\n"
                )
                return
            prev = self.device_baud
            if target == DEFAULT_INIT_BAUD and self.ignore_revert_reply:
                self.device_baud = DEFAULT_INIT_BAUD
                self.device_revert_s = 0
                return
            self._emit_str(
                f"UBAUD ok=1 baud={target} prev_baud={prev} revert_s={revert_s}"
                f" console=uart0 iq_tx=uart0\n"
            )
            self.device_baud = target
            self.device_revert_s = revert_s
            return

        if cmd == "USDR_CAP":
            kv = _parse_kv_tokens(args)
            try:
                freq = int(kv.get("freq", "0"), 10)
                samples = int(kv.get("samples", "0"), 10)
                rate = int(kv.get("rate", "16"), 10)
                bursts = int(kv.get("bursts", "1"), 10)
                gain_raw = kv.get("gain", "auto")
                if gain_raw == "auto":
                    gain_mode = "auto"
                    gain_code = -1
                else:
                    gain_mode = "manual"
                    gain_code = int(gain_raw, 10)
                tx = kv.get("tx", self.console)
            except ValueError:
                self._emit_str("UERR code=EINVAL msg=bad_usdr_cap_arg\n")
                return

            if (
                freq < FREQ_MIN_MHZ
                or freq > FREQ_MAX_MHZ
                or samples < SAMPLES_MIN
                or samples > SAMPLES_MAX
                or rate not in ALLOWED_RATES_MSPS
                or bursts < BURSTS_MIN
                or bursts > DEVICE_BURSTS_MAX
                or (gain_mode == "manual" and (gain_code < 0 or gain_code > GAIN_MAX))
            ):
                self._emit_str("UERR code=EINVAL msg=usdr_cap_range\n")
                return

            if tx == TRANSPORT_USB_JTAG and not self.usb_jtag_available:
                self._emit_str("UERR code=ENOTSUP msg=iq_transport_unavailable:usb_jtag\n")
                return
            if tx not in (TRANSPORT_UART0, TRANSPORT_USB_JTAG):
                self._emit_str(f"UERR code=EINVAL msg=bad_iq_transport:{tx}\n")
                return

            if self.raise_mid_capture:
                raise RuntimeError("mock_serial_disconnect_mid_capture")

            if self.fail_capture_step is not None:
                self._emit_str(
                    f"USDR_CAP_END ok=0 seq={self._seq} samples=0 bytes=0 crc32=00000000"
                    f" guard_ok=1 step={self.fail_capture_step} err=259\n"
                )
                if self.emit_summary:
                    self._emit_str(
                        f"USDR_CAP_SUMMARY ok=0 aborted=0 reason={self.fail_capture_step}"
                        f" bursts_completed=0 burst_total={bursts} total_samples=0 total_bytes=0"
                        f" capture_us_sum=0 gap_us_sum=0 wall_us=0 guard_ok=1"
                        f" rf_owner={self.rf_owner} rf_uncertain={1 if self.fail_capture_step == 'rf_uncertain' else 0}"
                        f" heap_int_min={self.heap_int_min}\n"
                    )
                return

            self.lease_id += 1
            self.rf_owner = "SDR_RX"
            cap_sum = 0
            gap_sum = 0
            completed = 0
            total_samples = 0
            total_bytes = 0
            aborted = False

            for b_idx in range(bursts):
                if self.disconnect_on_burst is not None and self._seq == self.disconnect_on_burst:
                    self.disconnected = True
                    raise OSError("mock_usb_serial_disconnected")

                if self.stall_after_burst is not None and b_idx == self.stall_after_burst:
                    # Leave rf_owner=SDR_RX until host sends STOP to verify recovery path.
                    self._stalled_ctx = {
                        "burst_idx": b_idx,
                        "burst_total": bursts,
                        "seq": self._seq,
                        "completed": completed,
                        "total_samples": total_samples,
                        "total_bytes": total_bytes,
                        "cap_sum": cap_sum,
                        "gap_sum": gap_sum,
                        "bytes_expected": samples * 2,
                    }
                    return

                if self.abort_after_burst is not None and b_idx == self.abort_after_burst and self.abort_mid_payload_bytes is None:
                    aborted = True
                    self.rf_owner = "IDLE"
                    self.cleanup_count += 1
                    self._emit_str(
                        f"USDR_CAP_ABORT burst_idx={b_idx} burst_total={bursts} seq={self._seq}"
                        f" bursts_completed={completed} bytes_sent=0 bytes_expected={samples * 2}"
                        f" reason=operator_stop err=0 rf_owner=IDLE rf_uncertain=0"
                        f" heap_int_min={self.heap_int_min}\n"
                    )
                    self._emit_str(
                        f"USDR_CAP_DONE ok=0 aborted=1 reason=operator_stop"
                        f" bursts_completed={completed} burst_total={bursts}"
                        f" total_samples={total_samples} total_bytes={total_bytes}"
                        f" capture_us_sum={cap_sum} gap_us_sum={gap_sum}"
                        f" wall_us={cap_sum + gap_sum} guard_ok=1"
                        f" rf_owner=IDLE rf_uncertain=0 heap_int_min={self.heap_int_min}\n"
                    )
                    if self.emit_summary:
                        self._emit_str(
                            f"USDR_CAP_SUMMARY ok=0 aborted=1 reason=operator_stop"
                            f" bursts_completed={completed} burst_total={bursts}"
                            f" total_samples={total_samples} total_bytes={total_bytes}"
                            f" capture_us_sum={cap_sum} gap_us_sum={gap_sum}"
                            f" wall_us={cap_sum + gap_sum} guard_ok=1"
                            f" rf_owner=IDLE rf_uncertain=0 heap_int_min={self.heap_int_min}\n"
                        )
                    return

                if self.inject_seq_gap_at_burst is not None and self._seq == self.inject_seq_gap_at_burst:
                    self._seq += 2

                seq = self._seq
                self._seq += 1
                cap_us = max(1, int(round(samples / float(rate))))
                gap_us = 0 if b_idx == 0 else self.inter_burst_gap_us
                # Advance monotonic ts_us by inter-burst gap across chunks too so host derives exact gap.
                advance_gap = 0 if (seq == 0 and b_idx == 0) else self.inter_burst_gap_us
                self._ts_us += advance_gap + cap_us
                if self.phase_rad_list is not None:
                    phase_rad = float(self.phase_rad_list[seq % len(self.phase_rad_list)])
                else:
                    phase_rad = 0.25 * b_idx
                payload = generate_synthetic_iq8(
                    samples,
                    rate,
                    tone_mhz=self.tone_mhz,
                    amplitude=self.amplitude,
                    phase_rad=phase_rad,
                )
                hdr_crc = crc32_hex(payload)

                if (
                    self.abort_mid_payload_bytes is not None
                    and (self.abort_after_burst is None or b_idx == self.abort_after_burst)
                ):
                    sent = max(0, min(int(self.abort_mid_payload_bytes), len(payload)))
                    self._emit_str(
                        f"USDR_CAP_HDR burst_idx={b_idx} burst_total={bursts} seq={seq}"
                        f" ts_us={self._ts_us} freq_mhz={freq} rate_msps={rate}"
                        f" samples={samples} bytes={samples * 2} gain_mode={gain_mode}"
                        f" gain_code={gain_code} iq_fmt=iq8_qneg clipped={self.clipped}"
                        f" pll_in_window={1 if self.pll_in_window else 0}"
                        f" crc32={hdr_crc} capture_us={cap_us} gap_us={gap_us}"
                        f" heap_int_min={self.heap_int_min}\n"
                    )
                    self._rx_buf.extend(payload[:sent])
                    self._emit_str("\n")
                    self.rf_owner = "IDLE"
                    self.cleanup_count += 1
                    self._emit_str(
                        f"USDR_CAP_ABORT burst_idx={b_idx} burst_total={bursts} seq={seq}"
                        f" bursts_completed={completed} bytes_sent={sent}"
                        f" bytes_expected={samples * 2} reason=operator_stop err=0"
                        f" rf_owner=IDLE rf_uncertain=0 heap_int_min={self.heap_int_min}\n"
                    )
                    self._emit_str(
                        f"USDR_CAP_DONE ok=0 aborted=1 reason=operator_stop"
                        f" bursts_completed={completed} burst_total={bursts}"
                        f" total_samples={total_samples} total_bytes={total_bytes}"
                        f" capture_us_sum={cap_sum} gap_us_sum={gap_sum}"
                        f" wall_us={cap_sum + gap_sum} guard_ok=1"
                        f" rf_owner=IDLE rf_uncertain=0 heap_int_min={self.heap_int_min}\n"
                    )
                    if self.emit_summary:
                        self._emit_str(
                            f"USDR_CAP_SUMMARY ok=0 aborted=1 reason=operator_stop"
                            f" bursts_completed={completed} burst_total={bursts}"
                            f" total_samples={total_samples} total_bytes={total_bytes}"
                            f" capture_us_sum={cap_sum} gap_us_sum={gap_sum}"
                            f" wall_us={cap_sum + gap_sum} guard_ok=1"
                            f" rf_owner=IDLE rf_uncertain=0 heap_int_min={self.heap_int_min}\n"
                        )
                    return

                wire_payload = bytearray(payload)
                if (self.corrupt_crc or self.corrupt_crc_at_burst == seq) and wire_payload:
                    wire_payload[0] ^= 0xFF
                if self.truncate_bytes > 0:
                    del wire_payload[-min(self.truncate_bytes, len(wire_payload)) :]

                self._emit_str(
                    f"USDR_CAP_HDR burst_idx={b_idx} burst_total={bursts} seq={seq}"
                    f" ts_us={self._ts_us} freq_mhz={freq}"
                    f" rate_msps={rate} samples={samples} bytes={samples * 2}"
                    f" gain_mode={gain_mode} gain_code={gain_code} iq_fmt=iq8_qneg"
                    f" clipped={self.clipped} pll_in_window={1 if self.pll_in_window else 0}"
                    f" crc32={hdr_crc} capture_us={cap_us} gap_us={gap_us}"
                    f" heap_int_min={self.heap_int_min}\n"
                )
                self._rx_buf.extend(wire_payload)
                self._emit_str(
                    f"USDR_CAP_END ok={1 if self.guard_ok else 0} burst_idx={b_idx}"
                    f" burst_total={bursts} seq={seq}"
                    f" samples={samples} bytes={samples * 2} crc32={hdr_crc}"
                    f" guard_ok={1 if self.guard_ok else 0} transport={tx}\n"
                )
                completed += 1
                total_samples += samples
                total_bytes += samples * 2
                cap_sum += cap_us
                gap_sum += gap_us

            self.rf_owner = "IDLE"
            self.cleanup_count += 1
            if self.emit_summary:
                self._emit_str(
                    f"USDR_CAP_SUMMARY ok={1 if (self.guard_ok and not aborted) else 0}"
                    f" aborted={1 if aborted else 0} reason=ok"
                    f" bursts_completed={completed} burst_total={bursts}"
                    f" total_samples={total_samples} total_bytes={total_bytes}"
                    f" capture_us_sum={cap_sum} gap_us_sum={gap_sum}"
                    f" wall_us={cap_sum + gap_sum} guard_ok={1 if self.guard_ok else 0}"
                    f" rf_owner=IDLE rf_uncertain=0 heap_int_min={self.heap_int_min}"
                    f" transport={tx}\n"
                )
            return

        self._emit_str(f"UERR code=EUNKNOWN msg={cmd}\n")


def check_pyserial_available() -> tuple[bool, str]:
    """Check whether ``pyserial`` is importable without failing at import time."""
    try:
        import serial  # type: ignore[import-not-found]

        return True, str(getattr(serial, "__version__", "unknown"))
    except ImportError:
        return False, "pyserial not installed; install pyserial for live COM captures"


def detect_port_transport_vid_pid(
    port: str,
    *,
    list_ports_module: Any = None,
) -> str | None:
    """Detect ESP32-S3 Native USB-Serial/JTAG (``VID:PID=303A:1001``) from OS port descriptors."""
    if not port:
        return None
    try:
        lp = list_ports_module
        if lp is None:
            from serial.tools import list_ports as lp  # type: ignore[import-not-found]
        target = str(port).strip().upper()
        for info in lp.comports():
            dev = str(getattr(info, "device", "") or "").strip().upper()
            if dev != target:
                continue
            vid = getattr(info, "vid", None)
            pid = getattr(info, "pid", None)
            hwid = str(getattr(info, "hwid", "") or "").upper()
            if (
                (vid == ESP32_S3_USB_JTAG_VID and pid == ESP32_S3_USB_JTAG_PID)
                or "VID:PID=303A:1001" in hwid
                or ("VID_303A" in hwid and "PID_1001" in hwid)
            ):
                return TRANSPORT_USB_JTAG
            return None
    except Exception:
        return None
    return None


def open_s3_serial(
    port: str,
    baudrate: int = DEFAULT_INIT_BAUD,
    *,
    timeout_s: float = 1.0,
    serial_module: Any = None,
) -> Any:
    """Open an ESP32-S3 serial port safely without toggling DTR/RTS into chip reset.

    Configures ``rtscts=False``, ``dsrdtr=False``, ``dtr=False``, and ``rts=False``
    BEFORE calling ``open()`` so Windows ``SetCommState`` writes
    ``DTR_CONTROL_DISABLE`` and ``RTS_CONTROL_DISABLE`` without resetting the
    ESP32-S3 Native USB-Serial/JTAG (``303A:1001``) or CH343 auto-reset circuit.
    """
    if serial_module is None:
        import serial as serial_module  # type: ignore[import-not-found]

    ser = serial_module.Serial()
    ser.port = port
    ser.baudrate = int(baudrate)
    ser.timeout = float(timeout_s)
    ser.rtscts = False
    ser.dsrdtr = False
    ser.dtr = False
    ser.rts = False
    ser.open()
    set_buf = getattr(ser, "set_buffer_size", None)
    if callable(set_buf):
        try:
            set_buf(rx_size=524288, tx_size=8192)
        except Exception:
            pass
    return ser


class S3IqCaptureClient:
    """Line + binary UART0 / Native USB-Serial/JTAG capture client for ESP32-S3 ``USDR_CAP``."""

    def __init__(
        self,
        port: str | None = None,
        *,
        init_baud: int = DEFAULT_INIT_BAUD,
        capture_baud: int = DEFAULT_INIT_BAUD,
        revert_s: int = REVERT_DEFAULT_S,
        transport: str = TRANSPORT_AUTO,
        timeout_s: float = 0.05,
        settle_s: float | None = None,
        ser: Any = None,
        serial_module: Any = None,
        list_ports_module: Any = None,
    ) -> None:
        if init_baud != DEFAULT_INIT_BAUD:
            raise ValueError(f"init_baud must be {DEFAULT_INIT_BAUD}, got {init_baud}")
        if capture_baud not in ALLOWED_BAUDS:
            raise ValueError(f"capture_baud must be one of {ALLOWED_BAUDS}, got {capture_baud}")
        if capture_baud == FAST_CAPTURE_BAUD and (revert_s < REVERT_MIN_S or revert_s > REVERT_MAX_S):
            raise ValueError(f"revert_s must be in [{REVERT_MIN_S}, {REVERT_MAX_S}], got {revert_s}")
        norm_transport = str(transport).strip().lower()
        if norm_transport not in ALLOWED_TRANSPORTS:
            raise ValueError(f"transport must be one of {ALLOWED_TRANSPORTS}, got {transport!r}")

        self.port = port or "mock"
        self.init_baud = init_baud
        self.capture_baud = capture_baud
        self.revert_s = revert_s
        self.transport = norm_transport
        self.timeout_s = timeout_s
        self._owns_ser = ser is None
        self._is_mock = ser is not None and isinstance(ser, MockS3IqSerial)
        self.settle_s = (0.0 if self._is_mock else 0.03) if settle_s is None else max(0.0, float(settle_s))

        if norm_transport in (TRANSPORT_UART0, TRANSPORT_USB_JTAG):
            self.resolved_transport: str | None = norm_transport
        elif ser is None and port:
            self.resolved_transport = detect_port_transport_vid_pid(
                port, list_ports_module=list_ports_module
            )
        else:
            self.resolved_transport = None

        if ser is None:
            if not port:
                raise ValueError("port is required when ser is not supplied")
            self.ser = open_s3_serial(
                port,
                init_baud,
                timeout_s=timeout_s,
                serial_module=serial_module,
            )
        else:
            self.ser = ser

        self._buf = bytearray()
        self.current_baud = init_baud
        self.switched_baud = False
        self.baud_reverted = True
        self.failures: list[dict[str, Any]] = []
        self.device_summaries: list[dict[str, Any]] = []
        self.recovery_triggered = False
        self.stop_sent = False
        self.aborted = False
        self.last_ustatus: dict[str, Any] | None = None
        self.last_uinfo: dict[str, Any] | None = None
        self.last_deadline_s: float | None = None
        self.utc_clock_probes: list[dict[str, Any]] = []
        self.utc_clock_model: dict[str, Any] | None = None
        self.final_device_state: dict[str, Any] = {
            "rf_owner": "UNKNOWN",
            "rf_uncertain": None,
            "guard_ok": None,
            "tx_armed": None,
            "heap_int_min": None,
            "rx_desc_drops": None,
            "transport": self.resolved_transport or norm_transport,
            "baud": init_baud,
            "baud_reverted_to_115200": True,
            "ustatus_verified": False,
            "recovery_triggered": False,
            "stop_sent": False,
        }

    def __enter__(self) -> S3IqCaptureClient:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        del exc_type, exc, tb
        try:
            self.revert_baud()
        finally:
            self.close()

    def close(self) -> None:
        if self._owns_ser:
            try:
                self.ser.close()
            except Exception:
                pass

    def _fill(self) -> int:
        if self._is_mock:
            chunk = self.ser.read(4096)
        else:
            avail = int(getattr(self.ser, "in_waiting", 0) or 0)
            if avail > 0:
                chunk = self.ser.read(min(avail, 65536))
            else:
                chunk = self.ser.read(1)
                if chunk:
                    more = int(getattr(self.ser, "in_waiting", 0) or 0)
                    if more > 0:
                        chunk += self.ser.read(min(more, 65536))
        if chunk:
            self._buf.extend(chunk)
            return len(chunk)
        return 0

    def read_line(self, deadline_s: float = 5.0) -> str:
        end = time.monotonic() + deadline_s
        while True:
            idx = self._buf.find(b"\n")
            if idx >= 0:
                line = bytes(self._buf[:idx]).decode("ascii", errors="replace").strip()
                del self._buf[: idx + 1]
                return line
            if time.monotonic() >= end:
                raise TimeoutError("timed out waiting for line from S3")
            if self._fill() == 0:
                if self._is_mock:
                    raise TimeoutError("no more data in mock S3 serial buffer")
                time.sleep(0.005)

    def read_exact(self, nbytes: int, deadline_s: float = 30.0) -> bytes:
        end = time.monotonic() + deadline_s
        while len(self._buf) < nbytes:
            if time.monotonic() >= end:
                raise TimeoutError(f"IQ8 binary payload truncated: got {len(self._buf)}/{nbytes} B")
            if self._fill() == 0:
                if self._is_mock:
                    raise TimeoutError(f"IQ8 binary payload truncated: got {len(self._buf)}/{nbytes} B")
                time.sleep(0.005)
        out = bytes(self._buf[:nbytes])
        del self._buf[:nbytes]
        return out

    def send_line(self, cmd: str) -> None:
        self.ser.write((cmd.rstrip("\r\n") + "\n").encode("ascii"))
        flush_fn = getattr(self.ser, "flush", None)
        if callable(flush_fn):
            flush_fn()

    def detect_transport(self, deadline_s: float | None = None) -> str:
        """Resolve active console transport (``uart0`` vs ``usb_jtag``) cleanly."""
        if self.resolved_transport in (TRANSPORT_UART0, TRANSPORT_USB_JTAG):
            self._update_final_device_state(transport=self.resolved_transport)
            return self.resolved_transport

        timeout = (0.2 if self._is_mock else 1.5) if deadline_s is None else max(0.05, float(deadline_s))
        for cmd, prefix, parser in (
            ("UINFO", "UINFO ", parse_uinfo_reply),
            ("UBAUD", "UBAUD ", parse_ubaud_reply),
            ("USTATUS", "USTATUS ", parse_ustatus_reply),
        ):
            try:
                self.send_line(cmd)
                end = time.monotonic() + timeout
                while time.monotonic() < end:
                    try:
                        line = self.read_line(deadline_s=max(0.05, end - time.monotonic()))
                    except TimeoutError:
                        break
                    if not line:
                        continue
                    if line.startswith(prefix):
                        parsed = parser(line)
                        if cmd == "UINFO":
                            self.last_uinfo = parsed
                            self._update_final_device_state(
                                rx_desc_drops=parsed.get("rx_desc_drops"),
                                boot_id=parsed.get("boot_id"),
                                teardown_faults=parsed.get("teardown_faults"),
                            )
                        detected = transport_from_device_reply(parsed)
                        if detected is not None:
                            self.resolved_transport = detected
                            self._update_final_device_state(transport=detected)
                            return detected
                        break
                    if line.startswith("UERR"):
                        break
            except Exception:
                break

        self.resolved_transport = TRANSPORT_UART0
        self._update_final_device_state(transport=TRANSPORT_UART0)
        return TRANSPORT_UART0

    def switch_to_capture_baud(self) -> dict[str, Any] | None:
        """Switch S3 and host UART0 to ``self.capture_baud`` (no-op on 115200 or ``usb_jtag``)."""
        if self.detect_transport() == TRANSPORT_USB_JTAG:
            self.switched_baud = False
            self.baud_reverted = True
            self._update_final_device_state(transport=TRANSPORT_USB_JTAG)
            return None
        if self.capture_baud == self.current_baud:
            return None
        self.send_line(f"UBAUD {self.capture_baud} {self.revert_s}")
        end = time.monotonic() + 3.0
        while True:
            rem = max(0.1, end - time.monotonic())
            line = self.read_line(deadline_s=rem)
            if not line:
                continue
            if line.startswith("UERR"):
                raise IqCaptureError(f"UBAUD switch rejected: {line}")
            if line.startswith("UBAUD "):
                reply = parse_ubaud_reply(line)
                if transport_from_device_reply(reply) == TRANSPORT_USB_JTAG:
                    self.resolved_transport = TRANSPORT_USB_JTAG
                    self.switched_baud = False
                    self.baud_reverted = True
                    self._update_final_device_state(transport=TRANSPORT_USB_JTAG)
                    return None
                if not reply["ok"] or reply["baud"] != self.capture_baud:
                    raise IqCaptureError(f"unexpected UBAUD reply: {line}")
                break
        if self.settle_s > 0.0:
            time.sleep(self.settle_s)
        self.ser.baudrate = self.capture_baud
        self._buf.clear()
        reset_fn = getattr(self.ser, "reset_input_buffer", None)
        if callable(reset_fn):
            reset_fn()
        self.current_baud = self.capture_baud
        self.switched_baud = True
        self.baud_reverted = False
        return reply

    def revert_baud(self) -> bool:
        """Guarantee revert of S3 and host UART0 back to 115200 baud (safe no-op on ``usb_jtag``)."""
        if self.resolved_transport == TRANSPORT_USB_JTAG:
            self.baud_reverted = True
            return True
        if self.current_baud == DEFAULT_INIT_BAUD and not self.switched_baud:
            self.baud_reverted = True
            return True
        if self.current_baud == DEFAULT_INIT_BAUD and self.baud_reverted:
            return True

        device_acked = False
        try:
            self.send_line(f"UBAUD {DEFAULT_INIT_BAUD}")
            end = time.monotonic() + (0.2 if self._is_mock else 1.5)
            while time.monotonic() < end:
                try:
                    line = self.read_line(deadline_s=max(0.05, end - time.monotonic()))
                except TimeoutError:
                    break
                if line.startswith("UBAUD "):
                    parsed = parse_ubaud_reply(line)
                    if parsed["ok"] and parsed["baud"] == DEFAULT_INIT_BAUD:
                        device_acked = True
                        break
        except Exception:
            device_acked = False
        finally:
            if self.settle_s > 0.0:
                time.sleep(self.settle_s)
            try:
                self.ser.baudrate = DEFAULT_INIT_BAUD
            except Exception:
                pass
            self._buf.clear()
            try:
                reset_fn = getattr(self.ser, "reset_input_buffer", None)
                if callable(reset_fn):
                    reset_fn()
            except Exception:
                pass
            self.current_baud = DEFAULT_INIT_BAUD
            self.baud_reverted = True
        return device_acked

    def _record_failure(
        self,
        *,
        burst_idx: int | None,
        seq: int | None,
        stage: str,
        error_type: str,
        message: str,
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        rec: dict[str, Any] = {
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "burst_idx": burst_idx,
            "seq": seq,
            "stage": stage,
            "error_type": error_type,
            "message": message,
        }
        if detail:
            rec["detail"] = detail
        self.failures.append(rec)
        return rec

    def _update_final_device_state(self, **updates: Any) -> None:
        for k, v in updates.items():
            if v is not None:
                self.final_device_state[k] = v
        self.final_device_state["baud"] = self.current_baud
        self.final_device_state["baud_reverted_to_115200"] = self.baud_reverted
        self.final_device_state["recovery_triggered"] = self.recovery_triggered
        self.final_device_state["stop_sent"] = self.stop_sent

    def query_uinfo(self, deadline_s: float | None = None) -> dict[str, Any] | None:
        """Query ``UINFO`` on S3 and persist health counters (including ``rx_desc_drops``)."""
        timeout = (0.2 if self._is_mock else 1.5) if deadline_s is None else max(0.05, float(deadline_s))
        try:
            self.send_line("UINFO")
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                try:
                    line = self.read_line(deadline_s=max(0.05, end - time.monotonic()))
                except TimeoutError:
                    break
                if not line:
                    continue
                if line.startswith("UINFO "):
                    info = parse_uinfo_reply(line)
                    self.last_uinfo = info
                    detected_tx = transport_from_device_reply(info)
                    if detected_tx is not None and self.resolved_transport is None:
                        self.resolved_transport = detected_tx
                    self._update_final_device_state(
                        rx_desc_drops=info.get("rx_desc_drops"),
                        boot_id=info.get("boot_id"),
                        teardown_faults=info.get("teardown_faults"),
                        rf_uncertain=info.get("rf_uncertain"),
                        transport=self.resolved_transport or detected_tx,
                    )
                    return info
                if line.startswith("UERR"):
                    break
        except Exception:
            return None
        return None

    def probe_device_utc_clock(
        self,
        *,
        command: str = "UINFO",
        deadline_s: float | None = None,
    ) -> dict[str, Any] | None:
        """Bracket one ``UINFO`` or ``USTATUS`` query with host UTC timestamps for clock mapping."""
        cmd_norm = str(command).strip().upper()
        if cmd_norm not in ("UINFO", "USTATUS"):
            raise ValueError(f"unsupported clock probe command {command!r} (expected 'UINFO' or 'USTATUS')")
        t0 = time.time()
        reply = self.query_uinfo(deadline_s=deadline_s) if cmd_norm == "UINFO" else self.query_ustatus(deadline_s=deadline_s)
        t1 = time.time()
        if not reply or reply.get("uptime_ms") is None:
            return None
        probe: dict[str, Any] = {
            "source": cmd_norm,
            "host_t0_utc_s": t0,
            "host_t1_utc_s": t1,
            "host_utc_s": 0.5 * (t0 + t1),
            "rtt_s": max(0.0, t1 - t0),
            "device_uptime_ms": int(reply["uptime_ms"]),
            "device_time_s": float(reply["uptime_ms"]) / 1000.0,
            "clock_resolution_s": 0.001,
            "boot_id": reply.get("boot_id"),
        }
        self.utc_clock_probes.append(probe)
        return probe

    def query_ustatus(self, deadline_s: float | None = None) -> dict[str, Any] | None:
        """Query ``USTATUS`` on S3 and parse normalized device state (``rf_owner``, ``rf_uncertain``)."""
        timeout = (0.2 if self._is_mock else 1.5) if deadline_s is None else max(0.05, float(deadline_s))
        try:
            self.send_line("USTATUS")
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                try:
                    line = self.read_line(deadline_s=max(0.05, end - time.monotonic()))
                except TimeoutError:
                    break
                if not line:
                    continue
                if line.startswith("USTATUS "):
                    st = parse_ustatus_reply(line)
                    self.last_ustatus = st
                    detected_tx = transport_from_device_reply(st)
                    if detected_tx is not None and self.resolved_transport is None:
                        self.resolved_transport = detected_tx
                    self._update_final_device_state(
                        rf_owner=st.get("rf_owner"),
                        rf_uncertain=st.get("rf_uncertain"),
                        guard_ok=st.get("guard_ok"),
                        tx_armed=st.get("tx_armed"),
                        fault_count=st.get("fault_count"),
                        cleanup_count=st.get("cleanup_count"),
                        transport=self.resolved_transport or detected_tx,
                        ustatus_verified=True,
                    )
                    return st
                if line.startswith("USDR_CAP_SUMMARY ") or line.startswith("USDR_CAP_DONE "):
                    summary = parse_usdr_cap_summary(line)
                    self.device_summaries.append(summary)
                    self._update_final_device_state(
                        rf_owner=summary.get("rf_owner"),
                        rf_uncertain=summary.get("rf_uncertain"),
                        guard_ok=summary.get("guard_ok"),
                        heap_int_min=summary.get("heap_int_min"),
                    )
        except Exception:
            return None
        return None

    def _drain_pending_control_lines(self, max_wait_s: float) -> dict[str, Any]:
        """Drain trailing abort/summary/stop lines without hanging on binary residue."""
        drained: dict[str, Any] = {}
        end = time.monotonic() + max_wait_s
        while time.monotonic() < end:
            try:
                line = self.read_line(deadline_s=max(0.02, end - time.monotonic()))
            except (TimeoutError, OSError):
                break
            if not line:
                continue
            if "USDR_CAP_ABORT " in line:
                ab_text = line[line.index("USDR_CAP_ABORT ") :]
                try:
                    drained["abort"] = parse_usdr_cap_abort(ab_text)
                    self._update_final_device_state(
                        rf_owner=drained["abort"].get("rf_owner"),
                        rf_uncertain=drained["abort"].get("rf_uncertain"),
                        heap_int_min=drained["abort"].get("heap_int_min"),
                    )
                except ValueError:
                    pass
            elif line.startswith("USDR_CAP_DONE ") or line.startswith("USDR_CAP_SUMMARY "):
                try:
                    sm = parse_usdr_cap_summary(line)
                    self.device_summaries.append(sm)
                    drained[sm["kind"]] = sm
                    self._update_final_device_state(
                        rf_owner=sm.get("rf_owner"),
                        rf_uncertain=sm.get("rf_uncertain"),
                        guard_ok=sm.get("guard_ok"),
                        heap_int_min=sm.get("heap_int_min"),
                    )
                except ValueError:
                    pass
            elif line.startswith("USTOP "):
                try:
                    st = parse_ustop_reply(line)
                    drained["ustop"] = st
                    self._update_final_device_state(
                        rf_owner=st.get("rf_owner"),
                        tx_armed=st.get("tx_armed"),
                    )
                except ValueError:
                    pass
        return drained

    def recover_to_idle(self, reason: str = "error") -> dict[str, Any]:
        """Cancel active capture cleanly: send ``STOP``, drain, and query ``USTATUS`` for ``IDLE``."""
        self.recovery_triggered = True
        self._update_final_device_state(recovery_reason=reason)
        try:
            self.send_line("STOP")
            self.stop_sent = True
        except Exception:
            pass
        self._drain_pending_control_lines(0.15 if self._is_mock else 0.6)
        self._buf.clear()
        try:
            reset_fn = getattr(self.ser, "reset_input_buffer", None)
            if callable(reset_fn):
                reset_fn()
        except Exception:
            pass
        self.query_ustatus()
        self._update_final_device_state()
        return dict(self.final_device_state)

    def _extract_embedded_abort(self) -> dict[str, Any] | None:
        """Inspect buffered bytes for an inline ``USDR_CAP_ABORT`` emitted mid-payload."""
        marker = b"USDR_CAP_ABORT "
        idx = self._buf.find(marker)
        if idx < 0:
            return None
        tail = bytes(self._buf[idx:]).decode("ascii", errors="replace")
        self._buf.clear()
        abort_info: dict[str, Any] | None = None
        for raw_line in tail.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("USDR_CAP_ABORT "):
                abort_info = parse_usdr_cap_abort(line)
                self._update_final_device_state(
                    rf_owner=abort_info.get("rf_owner"),
                    rf_uncertain=abort_info.get("rf_uncertain"),
                    heap_int_min=abort_info.get("heap_int_min"),
                )
            elif line.startswith("USDR_CAP_DONE ") or line.startswith("USDR_CAP_SUMMARY "):
                sm = parse_usdr_cap_summary(line)
                self.device_summaries.append(sm)
                self._update_final_device_state(
                    rf_owner=sm.get("rf_owner"),
                    rf_uncertain=sm.get("rf_uncertain"),
                    guard_ok=sm.get("guard_ok"),
                    heap_int_min=sm.get("heap_int_min"),
                )
        return abort_info

    def _build_capture_result(
        self,
        *,
        freq_mhz: int,
        samples: int,
        rate_msps: int,
        bursts_requested: int,
        chunks_executed: int,
        burst_records: list[dict[str, Any]],
        raw_chunks: list[bytes],
        deadline_s: float | None = None,
        compute_stats: bool = True,
        phase_mode: str = PHASE_MODE_FIXED,
        jitter_min_ms: float = 0.0,
        jitter_max_ms: float = 0.0,
        jitter_seed: int | None = None,
        utc_clock_model: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if compute_stats:
            for rec, chunk in zip(burst_records, raw_chunks):
                if rec.get("stats") is None:
                    rec["stats"] = compute_iq_stats(unpack_iq8_qneg(chunk))
        if utc_clock_model is not None:
            annotate_bursts_with_utc(burst_records, utc_clock_model)
        combined_payload = b"".join(raw_chunks)
        timing = compute_capture_timing(burst_records, rate_msps=rate_msps)
        phase_diag = compute_phase_coverage_diagnostics(
            burst_records,
            phase_mode=phase_mode,
            jitter_min_ms=jitter_min_ms if phase_mode == PHASE_MODE_JITTER else 0.0,
            jitter_max_ms=jitter_max_ms if phase_mode == PHASE_MODE_JITTER else 0.0,
        )
        is_multi = (
            len(burst_records) > 1
            or bursts_requested > 1
            or any(int(b.get("gap_us", 0)) > 0 for b in burst_records)
        )
        capture_mode = CAPTURE_MODE_MULTI if is_multi else CAPTURE_MODE_SINGLE
        obs_mode = OBS_MODE_MULTI if is_multi else OBS_MODE_SINGLE
        return {
            "schema_version": SCHEMA_VERSION,
            "captured_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "port": "mock" if self._is_mock else self.port,
            "transport": self.resolved_transport or self.transport,
            "init_baud": self.init_baud,
            "capture_baud": self.capture_baud,
            "deadline_s": round(float(deadline_s), 3) if deadline_s is not None else None,
            "capture_mode": capture_mode,
            "observation_mode": obs_mode,
            "phase_mode": phase_mode,
            "jitter_min_ms": round(float(jitter_min_ms), 4) if phase_mode == PHASE_MODE_JITTER else 0.0,
            "jitter_max_ms": round(float(jitter_max_ms), 4) if phase_mode == PHASE_MODE_JITTER else 0.0,
            "jitter_seed": jitter_seed if phase_mode == PHASE_MODE_JITTER else None,
            "iq_fmt": "iq8_qneg",
            "freq_mhz": freq_mhz,
            "rate_msps": rate_msps,
            "samples_per_burst": samples,
            "bursts_requested": bursts_requested,
            "bursts_captured": len(burst_records),
            "chunks_executed": chunks_executed,
            "total_samples": sum(int(b["samples"]) for b in burst_records),
            "total_bytes": len(combined_payload),
            "overall_crc32": crc32_hex(combined_payload),
            "all_crc_ok": all(bool(b["crc_ok"]) for b in burst_records),
            "all_guard_ok": all(bool(b["guard_ok"]) for b in burst_records),
            "seq_contiguous": timing["seq_contiguous"],
            "seq_gaps": timing["seq_gaps"],
            "eta_capture": timing["eta_capture"],
            "timing": timing,
            "phase_diagnostics": phase_diag,
            "aborted": self.aborted,
            "failures": list(self.failures),
            "device_summaries": list(self.device_summaries),
            "final_device_state": dict(self.final_device_state),
            "utc_clock_model": utc_clock_model,
            "bursts": burst_records,
            "payload": combined_payload,
        }

    def capture(
        self,
        *,
        freq_mhz: int,
        samples: int,
        rate_msps: int = 16,
        gain: str | int = "auto",
        bursts: int = 1,
        chunk_bursts: int = DEVICE_BURSTS_MAX,
        tx: str | None = None,
        deadline_s: float | None = None,
        best_effort: bool = False,
        verify_ustatus: bool = True,
        log_stream: Any = None,
        compute_stats: bool = True,
        phase_mode: str = PHASE_MODE_FIXED,
        jitter_min_ms: float = DEFAULT_JITTER_MIN_MS,
        jitter_max_ms: float = DEFAULT_JITTER_MAX_MS,
        jitter_seed: int | None = None,
        jitter_sleep_fn: Callable[[float], None] | None = None,
        calibrate_utc_clock: bool = True,
        utc_clock_samples: Iterable[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Execute ``USDR_CAP`` (1..100+ bursts, chunked automatically) with integrity & recovery."""
        if freq_mhz < FREQ_MIN_MHZ or freq_mhz > FREQ_MAX_MHZ:
            raise ValueError(f"freq_mhz {freq_mhz} out of range [{FREQ_MIN_MHZ}, {FREQ_MAX_MHZ}]")
        if samples < SAMPLES_MIN or samples > SAMPLES_MAX:
            raise ValueError(f"samples {samples} out of range [{SAMPLES_MIN}, {SAMPLES_MAX}]")
        if rate_msps not in ALLOWED_RATES_MSPS:
            raise ValueError(f"rate_msps {rate_msps} must be in {ALLOWED_RATES_MSPS}")
        if bursts < BURSTS_MIN or bursts > BATCH_BURSTS_MAX:
            raise ValueError(f"bursts {bursts} out of range [{BURSTS_MIN}, {BATCH_BURSTS_MAX}]")
        if chunk_bursts < BURSTS_MIN or chunk_bursts > DEVICE_BURSTS_MAX:
            raise ValueError(
                f"chunk_bursts {chunk_bursts} out of range [{BURSTS_MIN}, {DEVICE_BURSTS_MAX}]"
            )
        norm_phase_mode = str(phase_mode).strip().lower()
        if norm_phase_mode not in ALLOWED_PHASE_MODES:
            raise ValueError(f"phase_mode must be in {ALLOWED_PHASE_MODES}, got {phase_mode!r}")
        j_min = float(jitter_min_ms)
        j_max = float(jitter_max_ms)
        if j_min < 0.0 or j_max < 0.0 or j_min > j_max or j_max > 10_000.0:
            raise ValueError(
                f"invalid jitter bounds [{j_min}, {j_max}] ms (require 0 <= min <= max <= 10000)"
            )

        eff_chunk_bursts = chunk_bursts
        if norm_phase_mode == PHASE_MODE_JITTER and bursts > 1 and chunk_bursts == DEVICE_BURSTS_MAX:
            # Break inter-burst cadence phase-locking on every burst by jittering between bursts.
            eff_chunk_bursts = 1

        jitter_rng: Any = None
        if norm_phase_mode == PHASE_MODE_JITTER:
            jitter_rng = random.Random(jitter_seed) if jitter_seed is not None else random.SystemRandom()

        eff_baud = self.current_baud if self.current_baud > 0 else self.capture_baud
        eff_transport = self.resolved_transport or (
            TRANSPORT_USB_JTAG if tx == TRANSPORT_USB_JTAG else TRANSPORT_UART0
        )
        eff_deadline_s = (
            float(deadline_s)
            if deadline_s is not None
            else estimate_capture_timeout_s(
                bursts,
                samples,
                eff_baud,
                transport=eff_transport,
                phase_mode=norm_phase_mode,
                jitter_max_ms=j_max if norm_phase_mode == PHASE_MODE_JITTER else 0.0,
            )
        )
        if eff_deadline_s <= 0.0:
            raise ValueError(f"deadline_s must be positive, got {eff_deadline_s}")
        self.last_deadline_s = eff_deadline_s

        if isinstance(gain, int):
            if gain < 0 or gain > GAIN_MAX:
                raise ValueError(f"gain {gain} out of range [0, {GAIN_MAX}]")
            gain_arg = str(gain)
        else:
            gain_s = str(gain).strip().lower()
            if gain_s == "auto":
                gain_arg = "auto"
            else:
                gval = int(gain_s, 10)
                if gval < 0 or gval > GAIN_MAX:
                    raise ValueError(f"gain {gval} out of range [0, {GAIN_MAX}]")
                gain_arg = str(gval)

        burst_records: list[dict[str, Any]] = []
        raw_chunks: list[bytes] = []
        byte_offset = 0
        chunks_executed = 0
        overall_end = time.monotonic() + eff_deadline_s
        remaining = bursts
        stop_batch = False
        session_probes: list[dict[str, Any]] = (
            list(utc_clock_samples) if utc_clock_samples is not None else []
        )
        active_clock_model: dict[str, Any] | None = None

        if utc_clock_samples is None and calibrate_utc_clock:
            pre_probe = self.probe_device_utc_clock(command="UINFO")
            if pre_probe is None:
                pre_probe = self.probe_device_utc_clock(command="USTATUS")
            if pre_probe is not None:
                session_probes.append(pre_probe)

        try:
            while remaining > 0 and not stop_batch:
                applied_jitter_ms = 0.0
                if norm_phase_mode == PHASE_MODE_JITTER and chunks_executed > 0:
                    applied_jitter_ms = float(jitter_rng.uniform(j_min, j_max))
                    if jitter_sleep_fn is not None:
                        jitter_sleep_fn(applied_jitter_ms / 1000.0)
                    elif self._is_mock and hasattr(self.ser, "_ts_us"):
                        self.ser._ts_us += int(round(applied_jitter_ms * 1000.0))
                    elif applied_jitter_ms > 0.0:
                        time.sleep(applied_jitter_ms / 1000.0)

                this_chunk = min(remaining, eff_chunk_bursts)
                chunks_executed += 1
                cmd = f"USDR_CAP freq={freq_mhz} samples={samples} rate={rate_msps} gain={gain_arg}"
                if this_chunk > 1:
                    cmd += f" bursts={this_chunk}"
                if tx is not None:
                    cmd += f" tx={tx}"
                self.send_line(cmd)

                for in_chunk_idx in range(this_chunk):
                    global_idx = len(burst_records)
                    header: dict[str, Any] | None = None
                    while header is None:
                        rem = max(0.05, overall_end - time.monotonic())
                        line = self.read_line(deadline_s=rem)
                        if not line:
                            continue
                        if line.startswith("UERR"):
                            raise IqCaptureError(f"USDR_CAP command error: {line}")
                        if line.startswith("USDR_CAP_ABORT "):
                            ab = parse_usdr_cap_abort(line)
                            self.aborted = True
                            self._drain_pending_control_lines(0.1 if self._is_mock else 0.5)
                            self._record_failure(
                                burst_idx=global_idx,
                                seq=ab.get("seq"),
                                stage="abort",
                                error_type="device_abort",
                                message=f"USDR_CAP aborted by device (reason={ab.get('reason')})",
                                detail=ab,
                            )
                            if best_effort:
                                stop_batch = True
                                break
                            raise IqCaptureError(
                                f"USDR_CAP aborted by device (reason={ab.get('reason')}, rf_owner={ab.get('rf_owner')})",
                                failures=self.failures,
                                final_device_state=self.final_device_state,
                            )
                        if line.startswith("USDR_CAP_DONE ") or line.startswith("USDR_CAP_SUMMARY "):
                            sm = parse_usdr_cap_summary(line)
                            self.device_summaries.append(sm)
                            self._update_final_device_state(
                                rf_owner=sm.get("rf_owner"),
                                rf_uncertain=sm.get("rf_uncertain"),
                                guard_ok=sm.get("guard_ok"),
                                heap_int_min=sm.get("heap_int_min"),
                            )
                            if sm.get("aborted") or not sm.get("ok"):
                                self.aborted = bool(sm.get("aborted"))
                                self._record_failure(
                                    burst_idx=global_idx,
                                    seq=None,
                                    stage="summary",
                                    error_type="device_abort" if self.aborted else "device_error",
                                    message=f"USDR_CAP terminated early (reason={sm.get('reason')})",
                                    detail=sm,
                                )
                                if best_effort:
                                    stop_batch = True
                                    break
                                raise IqCaptureError(
                                    f"USDR_CAP terminated early (reason={sm.get('reason')})",
                                    failures=self.failures,
                                    final_device_state=self.final_device_state,
                                )
                            continue
                        if line.startswith("USDR_CAP_END "):
                            err_end = parse_usdr_cap_end(line)
                            self._drain_pending_control_lines(0.05 if self._is_mock else 0.25)
                            raise IqCaptureError(
                                f"USDR_CAP failed before payload (ok={err_end['ok']} step={err_end.get('step', '?')} err={err_end.get('err', '?')})"
                            )
                        if line.startswith("USDR_CAP_HDR "):
                            header = parse_usdr_cap_hdr(line)

                    if stop_batch or header is None:
                        break

                    need_bytes = int(header["bytes"])
                    rem = max(0.1, overall_end - time.monotonic())
                    try:
                        payload = self.read_exact(need_bytes, deadline_s=rem)
                    except TimeoutError:
                        embedded_abort = self._extract_embedded_abort()
                        if embedded_abort is not None:
                            self.aborted = True
                            self._record_failure(
                                burst_idx=global_idx,
                                seq=header.get("seq"),
                                stage="payload_stream",
                                error_type="device_abort_mid_payload",
                                message=(
                                    f"USDR_CAP aborted mid-payload (reason={embedded_abort.get('reason')}, "
                                    f"bytes_sent={embedded_abort.get('bytes_sent')}/{need_bytes})"
                                ),
                                detail=embedded_abort,
                            )
                            if best_effort:
                                stop_batch = True
                                break
                            raise IqCaptureError(
                                f"USDR_CAP aborted mid-payload (reason={embedded_abort.get('reason')})",
                                failures=self.failures,
                                final_device_state=self.final_device_state,
                            )
                        raise

                    footer: dict[str, Any] | None = None
                    while footer is None:
                        rem = max(0.05, overall_end - time.monotonic())
                        line = self.read_line(deadline_s=rem)
                        if not line:
                            continue
                        if line.startswith("USDR_CAP_ABORT "):
                            ab = parse_usdr_cap_abort(line)
                            self.aborted = True
                            self._drain_pending_control_lines(0.1 if self._is_mock else 0.5)
                            self._record_failure(
                                burst_idx=global_idx,
                                seq=header.get("seq"),
                                stage="footer",
                                error_type="device_abort",
                                message=f"USDR_CAP aborted before footer (reason={ab.get('reason')})",
                                detail=ab,
                            )
                            if best_effort:
                                stop_batch = True
                                break
                            raise IqCaptureError(
                                f"USDR_CAP aborted before footer (reason={ab.get('reason')})",
                                failures=self.failures,
                                final_device_state=self.final_device_state,
                            )
                        if line.startswith("USDR_CAP_END "):
                            footer = parse_usdr_cap_end(line)

                    if stop_batch or footer is None:
                        break

                    rec = validate_iq8_burst(header, payload, footer, compute_stats=False)

                    # Reconcile inter-chunk gap from S3 monotonic ts_us across repeated commands.
                    if in_chunk_idx == 0 and burst_records:
                        prev_b = burst_records[-1]
                        if int(rec["gap_us"]) == 0 and int(rec["ts_us"]) > 0 and int(prev_b["ts_us"]) > 0:
                            implied = (int(rec["ts_us"]) - int(rec["capture_us"])) - int(prev_b["ts_us"])
                            if implied > 0:
                                rec["gap_us"] = int(implied)

                    # Enforce strict sequence continuity across bursts.
                    if burst_records:
                        prev_seq = int(burst_records[-1]["seq"])
                        cur_seq = int(rec["seq"])
                        if cur_seq != prev_seq + 1:
                            msg = (
                                f"sequence discontinuity at burst {global_idx}: "
                                f"expected seq={prev_seq + 1}, got seq={cur_seq}"
                            )
                            self._record_failure(
                                burst_idx=global_idx,
                                seq=cur_seq,
                                stage="seq_check",
                                error_type="seq_discontinuity",
                                message=msg,
                                detail={"prev_seq": prev_seq, "seq": cur_seq},
                            )
                            if not best_effort:
                                raise IqCaptureError(
                                    msg,
                                    failures=self.failures,
                                    final_device_state=self.final_device_state,
                                )

                    rec["burst_idx"] = global_idx
                    rec["burst_total"] = bursts
                    rec["byte_offset"] = byte_offset
                    rec["applied_jitter_ms"] = round(applied_jitter_ms, 4) if in_chunk_idx == 0 else 0.0
                    byte_offset += len(payload)
                    burst_records.append(rec)
                    raw_chunks.append(payload)

                    if "heap_int_min" in rec:
                        self._update_final_device_state(heap_int_min=rec["heap_int_min"])

                    if log_stream is not None:
                        t_now = compute_capture_timing(burst_records, rate_msps=rate_msps)
                        log_stream.write(
                            f"[iq] burst={global_idx + 1}/{bursts} seq={rec['seq']} "
                            f"crc32={rec['crc32']} gap_us={rec['gap_us']} "
                            f"eta_capture={t_now['eta_capture']:.6f}\n"
                        )

                if not stop_batch:
                    # Opportunistically consume trailing USDR_CAP_SUMMARY without blocking legacy S3.
                    self._drain_pending_control_lines(0.02 if self._is_mock else 0.15)
                remaining -= this_chunk

        except KeyboardInterrupt:
            self.aborted = True
            self._record_failure(
                burst_idx=len(burst_records),
                seq=None,
                stage="interrupt",
                error_type="KeyboardInterrupt",
                message="operator interrupted capture (KeyboardInterrupt)",
            )
            self.recover_to_idle(reason="keyboard_interrupt")
            if not best_effort:
                raise
        except Exception as exc:
            already_logged = bool(self.failures) and self.failures[-1].get("message") == str(exc)
            if not already_logged:
                self._record_failure(
                    burst_idx=len(burst_records),
                    seq=None,
                    stage="capture",
                    error_type=type(exc).__name__,
                    message=str(exc),
                )
            self.recover_to_idle(reason=type(exc).__name__)
            if best_effort:
                self.aborted = True
            else:
                if isinstance(exc, IqCaptureError):
                    exc.failures = list(self.failures)
                    exc.final_device_state = dict(self.final_device_state)
                    exc.partial_result = self._build_capture_result(
                        freq_mhz=freq_mhz,
                        samples=samples,
                        rate_msps=rate_msps,
                        bursts_requested=bursts,
                        chunks_executed=chunks_executed,
                        burst_records=burst_records,
                        raw_chunks=raw_chunks,
                        deadline_s=eff_deadline_s,
                        compute_stats=compute_stats,
                        phase_mode=norm_phase_mode,
                        jitter_min_ms=j_min,
                        jitter_max_ms=j_max,
                        jitter_seed=jitter_seed,
                    )
                raise

        if verify_ustatus and not self.recovery_triggered:
            self.query_ustatus()
        if utc_clock_samples is None and calibrate_utc_clock and not self.recovery_triggered and not self.aborted:
            post_probe = self.probe_device_utc_clock(command="UINFO")
            if post_probe is None:
                post_probe = self.probe_device_utc_clock(command="USTATUS")
            if post_probe is not None:
                session_probes.append(post_probe)
        elif not self.recovery_triggered and not self.aborted and self.final_device_state.get("rx_desc_drops") is None:
            self.query_uinfo()
        if session_probes:
            try:
                active_clock_model = fit_device_utc_clock(
                    session_probes,
                    min_span_s=0.0 if utc_clock_samples is not None else 0.1,
                )
            except ValueError:
                active_clock_model = None
        self.utc_clock_model = active_clock_model
        self._update_final_device_state()
        return self._build_capture_result(
            freq_mhz=freq_mhz,
            samples=samples,
            rate_msps=rate_msps,
            bursts_requested=bursts,
            chunks_executed=chunks_executed,
            burst_records=burst_records,
            raw_chunks=raw_chunks,
            deadline_s=eff_deadline_s,
            compute_stats=compute_stats,
            phase_mode=norm_phase_mode,
            jitter_min_ms=j_min,
            jitter_max_ms=j_max,
            jitter_seed=jitter_seed,
            utc_clock_model=active_clock_model,
        )


def write_iq8_artifacts(
    result: dict[str, Any],
    out_prefix: Path,
    *,
    write_npz: bool = False,
) -> dict[str, Path]:
    """Write ``<prefix>.iq8``, ``<prefix>.json``, and optionally ``<prefix>.npz``."""
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    iq8_path = out_prefix.with_suffix(".iq8")
    meta_path = out_prefix.with_suffix(".json")
    payload = bytes(result["payload"])
    iq8_path.write_bytes(payload)

    meta = {k: v for k, v in result.items() if k != "payload"}
    meta["iq_file"] = iq8_path.name
    written: dict[str, Path] = {"iq8": iq8_path, "json": meta_path}

    if write_npz and result.get("bursts"):
        npz_path = out_prefix.with_suffix(".npz")
        write_npz_archive(npz_path, payload, list(result["bursts"]))
        meta["npz_file"] = npz_path.name
        written["npz"] = npz_path

    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return written


def load_and_verify_iq8_capture(meta_path: Path) -> dict[str, Any]:
    """Load and verify a saved ``.json`` + ``.iq8`` capture offline (replay mode)."""
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    iq_file = meta.get("iq_file")
    if not iq_file:
        raise ValueError(f"metadata {meta_path} missing 'iq_file'")
    iq_path = meta_path.parent / iq_file
    if not iq_path.is_file():
        raise FileNotFoundError(f"IQ8 file not found: {iq_path}")

    raw = iq_path.read_bytes()
    expected_total = int(meta["total_bytes"])
    if len(raw) != expected_total:
        raise IqCaptureError(f"IQ8 file length {len(raw)} != metadata total_bytes {expected_total}")

    actual_overall_crc = crc32_hex(raw)
    if actual_overall_crc != str(meta["overall_crc32"]).lower():
        raise IqCaptureError(
            f"overall CRC32 mismatch: got {actual_overall_crc}, expected {meta['overall_crc32']}"
        )

    verified_bursts: list[dict[str, Any]] = []
    for idx, b in enumerate(meta.get("bursts", [])):
        off = int(b["byte_offset"])
        nbytes = int(b["bytes"])
        chunk = raw[off : off + nbytes]
        v = validate_iq8_burst(b, chunk)
        v["burst_idx"] = int(b.get("burst_idx", idx))
        v["byte_offset"] = off
        for utc_key in ("burst_start_utc_iso", "burst_start_utc_epoch_s", "utc_uncertainty_s"):
            if utc_key in b:
                v[utc_key] = b[utc_key]
        verified_bursts.append(v)

    timing = compute_capture_timing(verified_bursts, rate_msps=int(meta["rate_msps"]))
    is_multi = len(verified_bursts) > 1 or any(int(b.get("gap_us", 0)) > 0 for b in verified_bursts)
    return {
        "schema_version": meta.get("schema_version", SCHEMA_VERSION),
        "meta_path": str(meta_path),
        "iq_path": str(iq_path),
        "capture_mode": meta.get(
            "capture_mode", CAPTURE_MODE_MULTI if is_multi else CAPTURE_MODE_SINGLE
        ),
        "observation_mode": meta.get(
            "observation_mode", OBS_MODE_MULTI if is_multi else OBS_MODE_SINGLE
        ),
        "iq_fmt": meta.get("iq_fmt", "iq8_qneg"),
        "freq_mhz": int(meta["freq_mhz"]),
        "rate_msps": int(meta["rate_msps"]),
        "bursts_verified": len(verified_bursts),
        "total_samples": sum(int(b["samples"]) for b in verified_bursts),
        "total_bytes": len(raw),
        "overall_crc32": actual_overall_crc,
        "all_crc_ok": True,
        "seq_contiguous": timing["seq_contiguous"],
        "seq_gaps": timing["seq_gaps"],
        "eta_capture": timing["eta_capture"],
        "timing": timing,
        "failures": list(meta.get("failures", [])),
        "final_device_state": dict(meta.get("final_device_state", {})),
        "utc_clock_model": meta.get("utc_clock_model"),
        "bursts": verified_bursts,
        "payload": raw,
    }


def run_capture_session(
    *,
    port: str | None = None,
    ser: Any = None,
    freq_mhz: int = 2140,
    samples: int = 16380,
    rate_msps: int = 16,
    gain: str | int = "auto",
    bursts: int = 1,
    chunk_bursts: int = DEVICE_BURSTS_MAX,
    capture_baud: int = DEFAULT_INIT_BAUD,
    revert_s: int = REVERT_DEFAULT_S,
    transport: str = TRANSPORT_AUTO,
    tx: str | None = None,
    out_prefix: Path | None = None,
    write_npz: bool = False,
    deadline_s: float | None = None,
    best_effort: bool = False,
    save_on_error: bool = False,
    verify_ustatus: bool = True,
    log_bursts: bool = False,
    compute_stats: bool = True,
    phase_mode: str = PHASE_MODE_FIXED,
    jitter_min_ms: float = DEFAULT_JITTER_MIN_MS,
    jitter_max_ms: float = DEFAULT_JITTER_MAX_MS,
    jitter_seed: int | None = None,
    jitter_sleep_fn: Callable[[float], None] | None = None,
    calibrate_utc_clock: bool = True,
    utc_clock_samples: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run an end-to-end capture session with guaranteed IDLE recovery and ``finally`` baud revert."""
    client = S3IqCaptureClient(
        port=port,
        init_baud=DEFAULT_INIT_BAUD,
        capture_baud=capture_baud,
        revert_s=revert_s,
        transport=transport,
        ser=ser,
    )
    res: dict[str, Any] | None = None
    captured_exc: BaseException | None = None
    try:
        eff_transport = client.detect_transport()
        eff_deadline_s = (
            float(deadline_s)
            if deadline_s is not None
            else estimate_capture_timeout_s(
                bursts,
                samples,
                capture_baud,
                transport=eff_transport,
                phase_mode=phase_mode,
                jitter_max_ms=jitter_max_ms if phase_mode == PHASE_MODE_JITTER else 0.0,
            )
        )
        if eff_transport != TRANSPORT_USB_JTAG and capture_baud != DEFAULT_INIT_BAUD:
            client.switch_to_capture_baud()
        res = client.capture(
            freq_mhz=freq_mhz,
            samples=samples,
            rate_msps=rate_msps,
            gain=gain,
            bursts=bursts,
            chunk_bursts=chunk_bursts,
            tx=tx,
            deadline_s=eff_deadline_s,
            best_effort=best_effort,
            verify_ustatus=verify_ustatus,
            log_stream=sys.stderr if log_bursts else None,
            compute_stats=compute_stats,
            phase_mode=phase_mode,
            jitter_min_ms=jitter_min_ms,
            jitter_max_ms=jitter_max_ms,
            jitter_seed=jitter_seed,
            jitter_sleep_fn=jitter_sleep_fn,
            calibrate_utc_clock=calibrate_utc_clock,
            utc_clock_samples=utc_clock_samples,
        )
    except BaseException as exc:
        captured_exc = exc
        raise
    finally:
        try:
            client.revert_baud()
            if (
                verify_ustatus
                and not client.final_device_state.get("ustatus_verified")
                and client.recovery_triggered
            ):
                # Fallback check at 115200 in case S3 idle-reverted before recovery ran.
                client.query_ustatus()
            client._update_final_device_state()
        finally:
            if (
                captured_exc is not None
                and save_on_error
                and out_prefix is not None
                and isinstance(captured_exc, IqCaptureError)
                and captured_exc.partial_result is not None
            ):
                partial = dict(captured_exc.partial_result)
                partial["baud_reverted_to_115200"] = client.baud_reverted
                partial["final_device_state"] = dict(client.final_device_state)
                partial["failures"] = list(client.failures)
                try:
                    write_iq8_artifacts(partial, out_prefix, write_npz=False)
                except Exception:
                    pass
            client.close()

    assert res is not None
    res["baud_reverted_to_115200"] = client.baud_reverted
    res["final_device_state"] = dict(client.final_device_state)
    if out_prefix is not None:
        files = write_iq8_artifacts(res, out_prefix, write_npz=write_npz)
        res["written_files"] = {k: str(v) for k, v in files.items()}
    return res


def revert_baud_and_recover_idle(
    port: str | None = None,
    *,
    ser: Any = None,
    transport: str = TRANSPORT_AUTO,
    baudrate: int = DEFAULT_INIT_BAUD,
    timeout_s: float = 3.0,
) -> dict[str, Any]:
    """Recover an ESP32-S3 capture port back to ``IDLE`` and default 115200 baud."""
    owns_ser = ser is None
    active_ser = ser
    if owns_ser:
        if not port:
            raise ValueError("revert_baud_and_recover_idle requires port or ser")
        active_ser = open_s3_serial(port, baudrate=baudrate, timeout_s=min(0.2, max(0.05, float(timeout_s))))

    try:
        client = S3IqCaptureClient(
            port=None,
            init_baud=baudrate,
            capture_baud=baudrate,
            transport=transport,
            ser=active_ser,
        )
        per_cmd_t = min(1.0, max(0.1, float(timeout_s)))
        client.detect_transport(deadline_s=per_cmd_t)
        client.recover_to_idle(reason="external_recovery")
        client.revert_baud()
        client.query_uinfo(deadline_s=per_cmd_t)
        client.query_ustatus(deadline_s=per_cmd_t)
        client._update_final_device_state()
        st = dict(client.final_device_state)
        st["baud_reverted_to_115200"] = bool(client.baud_reverted)
        st["idle_recovered"] = bool(
            st.get("rf_owner") == "IDLE"
            and not st.get("tx_armed")
            and not st.get("rf_uncertain")
        )
        return st
    finally:
        if owns_ser and active_ser is not None:
            try:
                active_ser.close()
            except Exception:
                pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--port", default=None, help="Live ESP32-S3 CH343 UART0 COM port (e.g. COM9)")
    mode.add_argument("--mock", action="store_true", help="Run against in-memory MockS3IqSerial (no hardware)")
    mode.add_argument("--replay", type=Path, default=None, help="Verify and summarize an existing .json + .iq8 capture")
    mode.add_argument("--dry-run", action="store_true", help="Print capture plan and pyserial status, then exit 0")

    ap.add_argument("--freq", type=int, default=2140, help="Center frequency in MHz (1842..2700, default: 2140)")
    ap.add_argument("--samples", type=int, default=SAMPLES_MAX, help="IQ samples per burst (256..16380, default: 16380)")
    ap.add_argument("--rate", type=int, choices=ALLOWED_RATES_MSPS, default=16, help="Sample rate in MS/s (16|40|80)")
    ap.add_argument("--gain", default="auto", help="AGC 'auto' or manual gain code 0..82 (default: auto)")
    ap.add_argument(
        "--bursts",
        type=int,
        default=1,
        help="Total bursts to capture (1..100+ ; auto-chunked at --chunk-bursts up to 100 per S3 command)",
    )
    ap.add_argument(
        "--chunk-bursts",
        type=int,
        default=DEVICE_BURSTS_MAX,
        help=f"Max bursts per single S3 USDR_CAP command (1..{DEVICE_BURSTS_MAX}, default: {DEVICE_BURSTS_MAX})",
    )
    ap.add_argument(
        "--baud",
        type=int,
        choices=ALLOWED_BAUDS,
        default=DEFAULT_INIT_BAUD,
        help="Capture UART baud rate (115200 or 1000000; always reverts to 115200 in finally)",
    )
    ap.add_argument(
        "--revert-s",
        type=int,
        default=REVERT_DEFAULT_S,
        help=f"S3 UBAUD idle auto-revert timeout in seconds when --baud 1000000 ({REVERT_MIN_S}..{REVERT_MAX_S})",
    )
    ap.add_argument(
        "--transport",
        choices=ALLOWED_TRANSPORTS,
        default=TRANSPORT_AUTO,
        help="Console/IQ transport: auto (detect 303A:1001 or UINFO), uart0, or usb_jtag (skips UBAUD)",
    )
    ap.add_argument("--tx", choices=("uart0", "usb_jtag"), default=None, help="Optional explicit USDR_CAP tx= override")
    ap.add_argument("--out-prefix", type=Path, default=None, help="Output file prefix for .iq8/.json/(optional .npz)")
    ap.add_argument("--npz", action="store_true", help="Also write NumPy-compatible .npz archive")
    ap.add_argument(
        "--phase-mode",
        choices=ALLOWED_PHASE_MODES,
        default=PHASE_MODE_FIXED,
        help="Sampling phase cadence mode: fixed (back-to-back) or jitter (randomized dwell to break 5/10/20 ms aliasing).",
    )
    ap.add_argument(
        "--jitter-min-ms",
        type=float,
        default=DEFAULT_JITTER_MIN_MS,
        help="Minimum inter-burst/inter-chunk jitter dwell in ms when --phase-mode jitter (default: 0.0).",
    )
    ap.add_argument(
        "--jitter-max-ms",
        type=float,
        default=DEFAULT_JITTER_MAX_MS,
        help="Maximum inter-burst/inter-chunk jitter dwell in ms when --phase-mode jitter (default: 20.0).",
    )
    ap.add_argument(
        "--jitter-seed",
        type=int,
        default=None,
        help="Optional deterministic RNG seed for --phase-mode jitter (uses OS randomness when omitted).",
    )
    ap.add_argument("--allow-partial", action="store_true", help="Preserve verified bursts and failures[] on mid-batch abort")
    ap.add_argument("--log-bursts", action="store_true", help="Log per-burst seq/CRC32/gap_us/eta_capture progress to stderr")
    ap.add_argument(
        "--no-utc-clock-cal",
        action="store_true",
        help="Disable pre/post UINFO/USTATUS host-to-device UTC clock calibration probes.",
    )
    ap.add_argument("--mock-tone-mhz", type=float, default=1.0, help="Synthetic complex tone frequency in --mock mode")
    ap.add_argument(
        "--timeout",
        "--deadline-s",
        dest="deadline_s",
        type=float,
        default=None,
        help="Overall capture timeout/deadline in seconds (auto-scaled via estimate_capture_timeout_s if omitted)",
    )
    return ap.parse_args(argv)


def _auto_deadline_s(
    bursts: int,
    samples: int,
    baud: int,
    *,
    transport: str = TRANSPORT_UART0,
    phase_mode: str = PHASE_MODE_FIXED,
    jitter_max_ms: float = 0.0,
) -> float:
    return estimate_capture_timeout_s(
        bursts,
        samples,
        baud,
        transport=transport,
        phase_mode=phase_mode,
        jitter_max_ms=jitter_max_ms,
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    dry_transport = TRANSPORT_USB_JTAG if args.transport == TRANSPORT_USB_JTAG else TRANSPORT_UART0
    eff_deadline = (
        float(args.deadline_s)
        if args.deadline_s is not None
        else _auto_deadline_s(
            args.bursts,
            args.samples,
            args.baud,
            transport=dry_transport,
            phase_mode=args.phase_mode,
            jitter_max_ms=args.jitter_max_ms if args.phase_mode == PHASE_MODE_JITTER else 0.0,
        )
    )

    if args.dry_run:
        ok, info = check_pyserial_available()
        eff_chunk = (
            1
            if (args.phase_mode == PHASE_MODE_JITTER and args.bursts > 1 and args.chunk_bursts == DEVICE_BURSTS_MAX)
            else args.chunk_bursts
        )
        chunks = (args.bursts + eff_chunk - 1) // eff_chunk
        baud_plan = (
            "native_usb_jtag (UBAUD skipped)"
            if args.transport == TRANSPORT_USB_JTAG
            else f"115200->{args.baud}->115200 (revert_s={args.revert_s})"
        )
        print(
            f"[dry-run] S3 USDR_CAP capture plan: freq={args.freq} MHz samples={args.samples} "
            f"rate={args.rate} MS/s gain={args.gain} bursts={args.bursts} "
            f"(chunks={chunks} x <= {eff_chunk}) phase_mode={args.phase_mode} "
            f"jitter_ms=[{args.jitter_min_ms:.1f},{args.jitter_max_ms:.1f}] "
            f"transport={args.transport} "
            f"baud={baud_plan} deadline_s={eff_deadline:.1f} npz={args.npz}"
        )
        print(f"[dry-run] pyserial available: {ok} ({info})")
        return 0

    if args.replay is not None:
        rep = load_and_verify_iq8_capture(args.replay)
        summary = {k: v for k, v in rep.items() if k != "payload"}
        print(json.dumps(summary, indent=2))
        return 0

    if args.mock:
        mock_console = TRANSPORT_USB_JTAG if args.transport == TRANSPORT_USB_JTAG else TRANSPORT_UART0
        mock_ser = MockS3IqSerial(tone_mhz=args.mock_tone_mhz, console=mock_console)
        res = run_capture_session(
            ser=mock_ser,
            freq_mhz=args.freq,
            samples=args.samples,
            rate_msps=args.rate,
            gain=args.gain,
            bursts=args.bursts,
            chunk_bursts=args.chunk_bursts,
            capture_baud=args.baud,
            revert_s=args.revert_s,
            transport=args.transport,
            tx=args.tx,
            out_prefix=args.out_prefix,
            write_npz=args.npz,
            deadline_s=args.deadline_s,
            best_effort=args.allow_partial,
            log_bursts=args.log_bursts,
            phase_mode=args.phase_mode,
            jitter_min_ms=args.jitter_min_ms,
            jitter_max_ms=args.jitter_max_ms,
            jitter_seed=args.jitter_seed,
            calibrate_utc_clock=not args.no_utc_clock_cal,
        )
        summary = {k: v for k, v in res.items() if k != "payload"}
        print(json.dumps(summary, indent=2))
        return 0

    if not args.port:
        print("error: specify --port <COMx>, --mock, --replay <meta.json>, or --dry-run", file=sys.stderr)
        return 2

    ok, info = check_pyserial_available()
    if not ok:
        print(f"error: {info}", file=sys.stderr)
        return 2

    res = run_capture_session(
        port=args.port,
        freq_mhz=args.freq,
        samples=args.samples,
        rate_msps=args.rate,
        gain=args.gain,
        bursts=args.bursts,
        chunk_bursts=args.chunk_bursts,
        capture_baud=args.baud,
        revert_s=args.revert_s,
        transport=args.transport,
        tx=args.tx,
        out_prefix=args.out_prefix,
        write_npz=args.npz,
        deadline_s=args.deadline_s,
        best_effort=args.allow_partial,
        log_bursts=args.log_bursts,
        phase_mode=args.phase_mode,
        jitter_min_ms=args.jitter_min_ms,
        jitter_max_ms=args.jitter_max_ms,
        jitter_seed=args.jitter_seed,
        calibrate_utc_clock=not args.no_utc_clock_cal,
    )
    summary = {k: v for k, v in res.items() if k != "payload"}
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
