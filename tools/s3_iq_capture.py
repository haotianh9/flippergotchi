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
import struct
import sys
import time
import zipfile
import zlib
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = "fg-s3-iq8-v1"
DEFAULT_INIT_BAUD = 115200
FAST_CAPTURE_BAUD = 1000000
ALLOWED_BAUDS = (DEFAULT_INIT_BAUD, FAST_CAPTURE_BAUD)
ALLOWED_RATES_MSPS = (16, 40, 80)
FREQ_MIN_MHZ = 1842
FREQ_MAX_MHZ = 2700
SAMPLES_MIN = 256
SAMPLES_MAX = 16380
GAIN_MAX = 82
BURSTS_MIN = 1
BURSTS_MAX = 32
REVERT_MIN_S = 5
REVERT_MAX_S = 300
REVERT_DEFAULT_S = 30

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

    return {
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
    if "step" in kv:
        out["step"] = kv["step"]
    if "err" in kv:
        out["err"] = int(kv["err"], 10)
    return out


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
    for key in ("prev_baud", "default", "revert_s", "remaining_s"):
        if key in kv:
            out[key] = int(kv[key], 10)
    if "iq_tx" in kv:
        out["iq_tx"] = kv["iq_tx"]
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

    pairs = unpack_iq8_qneg(payload)
    if len(pairs) != expected_samples:
        raise IqCaptureError(
            f"unpacked sample count {len(pairs)} != expected {expected_samples}"
        )
    stats = compute_iq_stats(pairs)
    return {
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
    """In-memory mock S3 UART0 device implementing ``UINFO``, ``UBAUD``, and ``USDR_CAP``."""

    def __init__(
        self,
        *,
        tone_mhz: float = 1.0,
        amplitude: float = 64.0,
        pll_in_window: bool = True,
        clipped: int = 0,
        guard_ok: bool = True,
        corrupt_crc: bool = False,
        truncate_bytes: int = 0,
        fail_capture_step: str | None = None,
        raise_mid_capture: bool = False,
        reject_fast_baud: bool = False,
        ignore_revert_reply: bool = False,
        inter_burst_gap_us: int = 1500,
    ) -> None:
        self.tone_mhz = float(tone_mhz)
        self.amplitude = float(amplitude)
        self.pll_in_window = bool(pll_in_window)
        self.clipped = int(clipped)
        self.guard_ok = bool(guard_ok)
        self.corrupt_crc = bool(corrupt_crc)
        self.truncate_bytes = max(0, int(truncate_bytes))
        self.fail_capture_step = fail_capture_step
        self.raise_mid_capture = bool(raise_mid_capture)
        self.reject_fast_baud = bool(reject_fast_baud)
        self.ignore_revert_reply = bool(ignore_revert_reply)
        self.inter_burst_gap_us = max(0, int(inter_burst_gap_us))

        self._host_baud = DEFAULT_INIT_BAUD
        self.device_baud = DEFAULT_INIT_BAUD
        self.device_revert_s = 0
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
        if self.closed:
            raise OSError("serial port closed")
        self._tx_line.extend(data)
        while b"\n" in self._tx_line:
            idx = self._tx_line.index(b"\n")
            raw_line = bytes(self._tx_line[:idx]).decode("ascii", errors="replace").strip()
            del self._tx_line[: idx + 1]
            if raw_line:
                self._handle_command(raw_line)
        return len(data)

    def read(self, size: int = 4096) -> bytes:
        if self.closed:
            raise OSError("serial port closed")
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
        if self._host_baud != self.device_baud:
            # Framing mismatch drops the line silently just like real UART hardware.
            return

        parts = line.split()
        cmd = parts[0]
        args = parts[1:]

        if cmd == "UINFO":
            self._emit_str(
                f"UINFO fw=unified-rc1-2 profile=public_unified target=esp32s3 idf=v6.1.1"
                f" baud={self.device_baud} iq_tx=uart0\n"
            )
            return

        if cmd == "UBAUD":
            if not args:
                self._emit_str(
                    f"UBAUD ok=1 baud={self.device_baud} default=115200"
                    f" revert_s={self.device_revert_s} remaining_s={self.device_revert_s} iq_tx=uart0\n"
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
            prev = self.device_baud
            if target == DEFAULT_INIT_BAUD and self.ignore_revert_reply:
                self.device_baud = DEFAULT_INIT_BAUD
                self.device_revert_s = 0
                return
            self._emit_str(f"UBAUD ok=1 baud={target} prev_baud={prev} revert_s={revert_s}\n")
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
                tx = kv.get("tx", "uart0")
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
                or bursts > BURSTS_MAX
                or (gain_mode == "manual" and (gain_code < 0 or gain_code > GAIN_MAX))
            ):
                self._emit_str("UERR code=EINVAL msg=usdr_cap_range\n")
                return

            if tx == "usb_jtag":
                self._emit_str("UERR code=ENOTSUP msg=iq_transport_unavailable:usb_jtag\n")
                return
            if tx != "uart0":
                self._emit_str(f"UERR code=EINVAL msg=bad_iq_transport:{tx}\n")
                return

            if self.raise_mid_capture:
                raise RuntimeError("mock_serial_disconnect_mid_capture")

            if self.fail_capture_step is not None:
                self._emit_str(
                    f"USDR_CAP_END ok=0 seq={self._seq} samples=0 bytes=0 crc32=00000000"
                    f" guard_ok=1 step={self.fail_capture_step} err=259\n"
                )
                return

            for b_idx in range(bursts):
                seq = self._seq
                self._seq += 1
                cap_us = max(1, int(round(samples / float(rate))))
                gap_us = 0 if seq == 0 else self.inter_burst_gap_us
                self._ts_us += gap_us + cap_us
                payload = generate_synthetic_iq8(
                    samples,
                    rate,
                    tone_mhz=self.tone_mhz,
                    amplitude=self.amplitude,
                    phase_rad=0.25 * b_idx,
                )
                hdr_crc = crc32_hex(payload)
                wire_payload = bytearray(payload)
                if self.corrupt_crc and wire_payload:
                    wire_payload[0] ^= 0xFF
                if self.truncate_bytes > 0:
                    del wire_payload[-min(self.truncate_bytes, len(wire_payload)) :]

                self._emit_str(
                    f"USDR_CAP_HDR seq={seq} ts_us={self._ts_us} freq_mhz={freq}"
                    f" rate_msps={rate} samples={samples} bytes={samples * 2}"
                    f" gain_mode={gain_mode} gain_code={gain_code} iq_fmt=iq8_qneg"
                    f" clipped={self.clipped} pll_in_window={1 if self.pll_in_window else 0}"
                    f" crc32={hdr_crc} capture_us={cap_us} gap_us={gap_us}\n"
                )
                self._rx_buf.extend(wire_payload)
                self._emit_str(
                    f"USDR_CAP_END ok={1 if self.guard_ok else 0} seq={seq}"
                    f" samples={samples} bytes={samples * 2} crc32={hdr_crc}"
                    f" guard_ok={1 if self.guard_ok else 0} transport=uart0\n"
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


class S3IqCaptureClient:
    """Line + binary UART0 capture client for ESP32-S3 unified ``USDR_CAP`` & ``UBAUD``."""

    def __init__(
        self,
        port: str | None = None,
        *,
        init_baud: int = DEFAULT_INIT_BAUD,
        capture_baud: int = DEFAULT_INIT_BAUD,
        revert_s: int = REVERT_DEFAULT_S,
        timeout_s: float = 1.0,
        settle_s: float | None = None,
        ser: Any = None,
    ) -> None:
        if init_baud != DEFAULT_INIT_BAUD:
            raise ValueError(f"init_baud must be {DEFAULT_INIT_BAUD}, got {init_baud}")
        if capture_baud not in ALLOWED_BAUDS:
            raise ValueError(f"capture_baud must be one of {ALLOWED_BAUDS}, got {capture_baud}")
        if capture_baud == FAST_CAPTURE_BAUD and (revert_s < REVERT_MIN_S or revert_s > REVERT_MAX_S):
            raise ValueError(f"revert_s must be in [{REVERT_MIN_S}, {REVERT_MAX_S}], got {revert_s}")

        self.port = port or "mock"
        self.init_baud = init_baud
        self.capture_baud = capture_baud
        self.revert_s = revert_s
        self.timeout_s = timeout_s
        self._owns_ser = ser is None
        self._is_mock = ser is not None and isinstance(ser, MockS3IqSerial)
        self.settle_s = (0.0 if self._is_mock else 0.03) if settle_s is None else max(0.0, float(settle_s))

        if ser is None:
            if not port:
                raise ValueError("port is required when ser is not supplied")
            import serial  # type: ignore[import-not-found]

            self.ser = serial.Serial(port, init_baud, timeout=timeout_s)
        else:
            self.ser = ser

        self._buf = bytearray()
        self.current_baud = init_baud
        self.switched_baud = False
        self.baud_reverted = True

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
        chunk = self.ser.read(4096)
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

    def switch_to_capture_baud(self) -> dict[str, Any] | None:
        """Switch S3 and host UART0 to ``self.capture_baud`` (no-op if 115200)."""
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
        """Guarantee revert of S3 and host UART0 back to 115200 baud (safe in ``finally``)."""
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

    def capture(
        self,
        *,
        freq_mhz: int,
        samples: int,
        rate_msps: int = 16,
        gain: str | int = "auto",
        bursts: int = 1,
        tx: str | None = None,
        deadline_s: float = 30.0,
    ) -> dict[str, Any]:
        """Execute ``USDR_CAP`` and validate every burst's framing, count, and CRC32."""
        if freq_mhz < FREQ_MIN_MHZ or freq_mhz > FREQ_MAX_MHZ:
            raise ValueError(f"freq_mhz {freq_mhz} out of range [{FREQ_MIN_MHZ}, {FREQ_MAX_MHZ}]")
        if samples < SAMPLES_MIN or samples > SAMPLES_MAX:
            raise ValueError(f"samples {samples} out of range [{SAMPLES_MIN}, {SAMPLES_MAX}]")
        if rate_msps not in ALLOWED_RATES_MSPS:
            raise ValueError(f"rate_msps {rate_msps} must be in {ALLOWED_RATES_MSPS}")
        if bursts < BURSTS_MIN or bursts > BURSTS_MAX:
            raise ValueError(f"bursts {bursts} out of range [{BURSTS_MIN}, {BURSTS_MAX}]")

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

        cmd = f"USDR_CAP freq={freq_mhz} samples={samples} rate={rate_msps} gain={gain_arg}"
        if bursts > 1:
            cmd += f" bursts={bursts}"
        if tx is not None:
            cmd += f" tx={tx}"
        self.send_line(cmd)

        burst_records: list[dict[str, Any]] = []
        raw_chunks: list[bytes] = []
        byte_offset = 0
        overall_end = time.monotonic() + deadline_s

        for _ in range(bursts):
            header: dict[str, Any] | None = None
            while header is None:
                rem = max(0.1, overall_end - time.monotonic())
                line = self.read_line(deadline_s=rem)
                if not line:
                    continue
                if line.startswith("UERR"):
                    raise IqCaptureError(f"USDR_CAP command error: {line}")
                if line.startswith("USDR_CAP_END "):
                    err_end = parse_usdr_cap_end(line)
                    raise IqCaptureError(
                        f"USDR_CAP failed before payload (ok={err_end['ok']} step={err_end.get('step', '?')} err={err_end.get('err', '?')})"
                    )
                if line.startswith("USDR_CAP_HDR "):
                    header = parse_usdr_cap_hdr(line)

            need_bytes = int(header["bytes"])
            rem = max(0.2, overall_end - time.monotonic())
            payload = self.read_exact(need_bytes, deadline_s=rem)

            footer: dict[str, Any] | None = None
            while footer is None:
                rem = max(0.1, overall_end - time.monotonic())
                line = self.read_line(deadline_s=rem)
                if not line:
                    continue
                if line.startswith("USDR_CAP_END "):
                    footer = parse_usdr_cap_end(line)

            rec = validate_iq8_burst(header, payload, footer)
            rec["byte_offset"] = byte_offset
            byte_offset += len(payload)
            burst_records.append(rec)
            raw_chunks.append(payload)

        combined_payload = b"".join(raw_chunks)
        return {
            "schema_version": SCHEMA_VERSION,
            "captured_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "port": "mock" if self._is_mock else self.port,
            "init_baud": self.init_baud,
            "capture_baud": self.capture_baud,
            "iq_fmt": "iq8_qneg",
            "freq_mhz": freq_mhz,
            "rate_msps": rate_msps,
            "samples_per_burst": samples,
            "bursts_requested": bursts,
            "bursts_captured": len(burst_records),
            "total_samples": sum(int(b["samples"]) for b in burst_records),
            "total_bytes": len(combined_payload),
            "overall_crc32": crc32_hex(combined_payload),
            "all_crc_ok": all(bool(b["crc_ok"]) for b in burst_records),
            "all_guard_ok": all(bool(b["guard_ok"]) for b in burst_records),
            "bursts": burst_records,
            "payload": combined_payload,
        }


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

    if write_npz:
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
    for b in meta.get("bursts", []):
        off = int(b["byte_offset"])
        nbytes = int(b["bytes"])
        chunk = raw[off : off + nbytes]
        v = validate_iq8_burst(b, chunk)
        v["byte_offset"] = off
        verified_bursts.append(v)

    return {
        "schema_version": meta.get("schema_version", SCHEMA_VERSION),
        "meta_path": str(meta_path),
        "iq_path": str(iq_path),
        "iq_fmt": meta.get("iq_fmt", "iq8_qneg"),
        "freq_mhz": int(meta["freq_mhz"]),
        "rate_msps": int(meta["rate_msps"]),
        "bursts_verified": len(verified_bursts),
        "total_samples": sum(int(b["samples"]) for b in verified_bursts),
        "total_bytes": len(raw),
        "overall_crc32": actual_overall_crc,
        "all_crc_ok": True,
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
    capture_baud: int = DEFAULT_INIT_BAUD,
    revert_s: int = REVERT_DEFAULT_S,
    tx: str | None = None,
    out_prefix: Path | None = None,
    write_npz: bool = False,
    deadline_s: float = 30.0,
) -> dict[str, Any]:
    """Run an end-to-end capture session with guaranteed ``finally`` baud revert to 115200."""
    client = S3IqCaptureClient(
        port=port,
        init_baud=DEFAULT_INIT_BAUD,
        capture_baud=capture_baud,
        revert_s=revert_s,
        ser=ser,
    )
    try:
        if capture_baud != DEFAULT_INIT_BAUD:
            client.switch_to_capture_baud()
        res = client.capture(
            freq_mhz=freq_mhz,
            samples=samples,
            rate_msps=rate_msps,
            gain=gain,
            bursts=bursts,
            tx=tx,
            deadline_s=deadline_s,
        )
    finally:
        try:
            client.revert_baud()
        finally:
            client.close()

    res["baud_reverted_to_115200"] = client.baud_reverted
    if out_prefix is not None:
        files = write_iq8_artifacts(res, out_prefix, write_npz=write_npz)
        res["written_files"] = {k: str(v) for k, v in files.items()}
    return res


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
    ap.add_argument("--bursts", type=int, default=1, help="Consecutive bursts under one SDR_RX lease (1..32)")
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
    ap.add_argument("--tx", choices=("uart0", "usb_jtag"), default=None, help="Optional IQ transport selector")
    ap.add_argument("--out-prefix", type=Path, default=None, help="Output file prefix for .iq8/.json/(optional .npz)")
    ap.add_argument("--npz", action="store_true", help="Also write NumPy-compatible .npz archive")
    ap.add_argument("--mock-tone-mhz", type=float, default=1.0, help="Synthetic complex tone frequency in --mock mode")
    ap.add_argument("--deadline-s", type=float, default=30.0, help="Overall capture deadline in seconds")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.dry_run:
        ok, info = check_pyserial_available()
        print(
            f"[dry-run] S3 USDR_CAP capture plan: freq={args.freq} MHz samples={args.samples} "
            f"rate={args.rate} MS/s gain={args.gain} bursts={args.bursts} "
            f"baud=115200->{args.baud}->115200 (revert_s={args.revert_s}) npz={args.npz}"
        )
        print(f"[dry-run] pyserial available: {ok} ({info})")
        return 0

    if args.replay is not None:
        rep = load_and_verify_iq8_capture(args.replay)
        summary = {k: v for k, v in rep.items() if k != "payload"}
        print(json.dumps(summary, indent=2))
        return 0

    if args.mock:
        mock_ser = MockS3IqSerial(tone_mhz=args.mock_tone_mhz)
        res = run_capture_session(
            ser=mock_ser,
            freq_mhz=args.freq,
            samples=args.samples,
            rate_msps=args.rate,
            gain=args.gain,
            bursts=args.bursts,
            capture_baud=args.baud,
            revert_s=args.revert_s,
            tx=args.tx,
            out_prefix=args.out_prefix,
            write_npz=args.npz,
            deadline_s=args.deadline_s,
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
        capture_baud=args.baud,
        revert_s=args.revert_s,
        tx=args.tx,
        out_prefix=args.out_prefix,
        write_npz=args.npz,
        deadline_s=args.deadline_s,
    )
    summary = {k: v for k, v in res.items() if k != "payload"}
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
