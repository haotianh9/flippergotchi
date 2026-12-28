#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Minimal PC-side probe client for ESP-SDR firmware (Phase 1 of the SDR plan).

Speaks the upstream line-based protocol (docs/protocol.md in ESPARGOS/esp-sdr)
over UART or USB CDC: SYNC/INFO/CAPS/LIMITS?/FREQ/CAP16/CAP20/SPEC. Binary
payloads are CRC32-verified (zlib polynomial) before use. Receive-only.

This tool is for PC-direct validation of a standalone ESP-SDR firmware; it is
NOT the Flipper bridge (Phase 2). Parsing helpers are import-safe without
pyserial so the offline test suite can exercise them.

Examples (ufbt Python has pyserial):
  python tools/espsdr_probe.py --port COM7 info
  python tools/espsdr_probe.py --port COM7 capture --samples 4096 --rate 6
  python tools/espsdr_probe.py --port COM7 spectrum --ms 2000 --bins 256 --rate 6
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import struct
import sys
import time
import zlib
from pathlib import Path

# Rate codes from upstream docs/protocol.md (MS/s).
RATE_CODES_MS = {
    0: 80.0, 1: 40.0, 2: 20.0, 3: 10.0, 4: 8.0,
    5: 4.0, 6: 16.0, 7: 32.0, 8: 10.667, 9: 6.4,
}
SPEC_MAGIC = b"SPC1"
STATS_MAGIC = b"SPS1"
SPEC_HEADER_LEN = 28
# Payloads smaller than this can stall in the S2 USB-console TX buffer until the
# next device write (verified 2026-12-19: <2048-sample captures, both CAP16/CAP20).
SMALL_CAPTURE_FLUSH_THRESHOLD = 4096


def crc32_hex(data: bytes) -> str:
    return format(zlib.crc32(data) & 0xFFFFFFFF, "08x")


def parse_data_line(line: str) -> tuple[int, str, int]:
    """Parse `DATA <samples> <crc32-hex> <capture-microseconds>`."""
    parts = line.split()
    if len(parts) != 4 or parts[0] != "DATA":
        raise ValueError(f"not a DATA line: {line!r}")
    return int(parts[1]), parts[2].lower(), int(parts[3])


def payload_bytes(samples: int, fmt: str) -> int:
    # Upstream: ceil(samples * bits_per_component * 2 / 8); CAP16 = 8-bit
    # components, CAP20 = packed 10-bit components (20 bits per sample).
    if fmt == "cap16":
        return samples * 2
    if fmt == "cap20":
        return (samples * 10 * 2 + 7) // 8
    raise ValueError(f"unknown format {fmt}")


def _sign10(v: int) -> int:
    return v - 1024 if v >= 512 else v


def decode_cap16(payload: bytes) -> list[tuple[int, int]]:
    """CAP16: signed 8-bit (I, -Q) pairs; return standard (I, Q)."""
    if len(payload) % 2:
        raise ValueError("CAP16 payload must have even length")
    out = []
    for k in range(0, len(payload), 2):
        i = payload[k] - 256 if payload[k] >= 128 else payload[k]
        nq = payload[k + 1] - 256 if payload[k + 1] >= 128 else payload[k + 1]
        out.append((i, -nq))
    return out


def decode_cap20(payload: bytes) -> list[tuple[int, int]]:
    """CAP20: packed 20-bit samples, LSB first; bits 0-9 I, bits 10-19 -Q."""
    out = []
    acc = 0
    accbits = 0
    pos = 0
    while pos < len(payload):
        acc |= payload[pos] << accbits
        accbits += 8
        pos += 1
        while accbits >= 20:
            word = acc & 0xFFFFF
            acc >>= 20
            accbits -= 20
            i = _sign10(word & 0x3FF)
            nq = _sign10((word >> 10) & 0x3FF)
            out.append((i, -nq))
    return out


def parse_spec_start(line: str) -> dict:
    """`SPEC <fft_bins> <sample_rate_hz> <unit_pairs> <MHz>`."""
    parts = line.split()
    if len(parts) != 5 or parts[0] != "SPEC":
        raise ValueError(f"not a SPEC start line: {line!r}")
    return {
        "fft_bins": int(parts[1]),
        "sample_rate_hz": int(parts[2]),
        "unit_pairs": int(parts[3]),
        "center_mhz": int(parts[4]),
    }


def parse_specend(line: str) -> dict:
    """SPECEND with twelve decimal fields (see upstream docs/spectrum.md)."""
    parts = line.split()
    if len(parts) != 13 or parts[0] != "SPECEND":
        raise ValueError(f"not a SPECEND line: {line!r}")
    keys = [
        "status", "detail", "units", "pairs", "elapsed_us", "late_max",
        "work_max_cycles", "frames", "drops", "abandoned", "ffts",
        "stopped_by_host",
    ]
    return {k: int(v) for k, v in zip(keys, parts[1:])}


def parse_spec_frame(buf: bytes) -> dict:
    """Parse one SPC1 frame (header + power codes + CRC32). Raises on bad CRC."""
    if len(buf) < SPEC_HEADER_LEN + 4:
        raise ValueError("short SPC1 frame")
    if buf[:4] != SPEC_MAGIC:
        raise ValueError("bad SPC1 magic")
    seq = struct.unpack_from("<I", buf, 4)[0]
    first_sample = struct.unpack_from("<Q", buf, 8)[0]
    span = struct.unpack_from("<I", buf, 16)[0]
    ffts = struct.unpack_from("<H", buf, 20)[0]
    flags = buf[22]
    gain = buf[23]
    drops = struct.unpack_from("<H", buf, 24)[0]
    log2bins = buf[26]
    db_mult = buf[27]
    n = 1 << log2bins
    if len(buf) != SPEC_HEADER_LEN + n + 4:
        raise ValueError(f"SPC1 length {len(buf)} != {SPEC_HEADER_LEN + n + 4}")
    body = buf[: SPEC_HEADER_LEN + n]
    crc = struct.unpack_from("<I", buf, SPEC_HEADER_LEN + n)[0]
    if crc != (zlib.crc32(body) & 0xFFFFFFFF):
        raise ValueError("SPC1 CRC mismatch")
    return {
        "seq": seq,
        "first_sample": first_sample,
        "span_samples": span,
        "ffts": ffts,
        "flags": flags,
        "max_detector": bool(flags & 1),
        "snapshot_gaps": bool(flags & 8),
        "gain_index": gain,
        "frame_drops": drops,
        "fft_bins": n,
        "db_multiplier": db_mult,
        "power_codes": list(buf[SPEC_HEADER_LEN : SPEC_HEADER_LEN + n]),
    }


def build_spec_frame(seq: int, bins: list[int], first_sample: int = 0,
                     span: int = 0, ffts: int = 1, flags: int = 0,
                     gain: int = 0, drops: int = 0) -> bytes:
    """Synthetic SPC1 frame builder for tests and offline fixtures."""
    n = len(bins)
    log2 = n.bit_length() - 1
    if 1 << log2 != n:
        raise ValueError("bins must be a power of two")
    header = SPEC_MAGIC + struct.pack(
        "<IQIHBBHBB", seq, first_sample, span, ffts, flags, gain, drops, log2, 2
    )
    body = header + bytes(bins)
    return body + struct.pack("<I", zlib.crc32(body) & 0xFFFFFFFF)


class EspSdrClient:
    """Line protocol client; pyserial is imported lazily."""

    def __init__(self, port: str, baud: int = 2000000, timeout: float = 2.0,
                 ser=None, sync: bool = True):
        if ser is None:
            import serial  # noqa: PLC0415 - hardware-only dependency
            self.ser = serial.Serial(port, baud, timeout=timeout)
        else:
            self.ser = ser
        self.buf = b""
        if sync:
            self.sync()

    def close(self) -> None:
        try:
            self.ser.close()
        except Exception:
            pass

    def _fill(self) -> None:
        data = self.ser.read(4096)
        if data:
            self.buf += data

    def read_line(self, deadline_s: float = 10.0) -> str:
        end = time.monotonic() + deadline_s
        while time.monotonic() < end:
            idx = self.buf.find(b"\n")
            if idx >= 0:
                line = self.buf[:idx].decode("ascii", errors="replace").strip()
                self.buf = self.buf[idx + 1 :]
                return line
            self._fill()
        raise TimeoutError("no reply line from ESP-SDR")

    def read_exact(self, n: int, deadline_s: float = 30.0) -> bytes:
        end = time.monotonic() + deadline_s
        while len(self.buf) < n and time.monotonic() < end:
            self._fill()
        if len(self.buf) < n:
            raise TimeoutError(f"binary payload truncated: {len(self.buf)}/{n}")
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def sync(self, nonce: int | None = None) -> None:
        nonce = nonce if nonce is not None else int(time.time()) & 0xFFFF
        self.ser.reset_input_buffer()
        self.buf = b""
        self.ser.write(f"SYNC {nonce}\n".encode())
        end = time.monotonic() + 5.0
        while time.monotonic() < end:
            line = self.read_line(deadline_s=max(0.1, end - time.monotonic()))
            if line == f"SYNC {nonce}":
                return
        raise TimeoutError("SYNC not echoed; check port/baud and firmware")

    def command(self, line: str) -> str:
        self.ser.write((line + "\n").encode())
        reply = self.read_line()
        if reply.startswith("ERR"):
            raise RuntimeError(f"device error for {line!r}: {reply}")
        return reply

    def capture(self, samples: int, rate_code: int, fmt: str = "cap16") -> dict:
        cmd = "CAP16" if fmt == "cap16" else "CAP20"
        self.ser.write(f"{cmd} {samples} {rate_code}\n".encode())
        reply = self.read_line()
        if reply.startswith("ERR"):
            raise RuntimeError(f"capture error: {reply}")
        got, crc, us = parse_data_line(reply)
        need = payload_bytes(got, fmt)
        if need < SMALL_CAPTURE_FLUSH_THRESHOLD:
            # S2 USB-console quirk: payloads smaller than ~4096 B (captures under
            # 2048 samples) can sit in the console TX buffer until the next device
            # write. Nudge with INFO, read the payload, then drain the INFO reply.
            try:
                payload = self.read_exact(need, deadline_s=1.0)
            except TimeoutError:
                self.ser.write(b"INFO\n")
                payload = self.read_exact(need, deadline_s=5.0)
                self.read_line(deadline_s=2.0)  # drain the INFO reply line
        else:
            payload = self.read_exact(need)
        if crc32_hex(payload) != crc:
            raise ValueError("capture CRC32 mismatch")
        return {
            "samples": got, "crc32": crc, "capture_us": us,
            "rate_code": rate_code, "rate_ms": RATE_CODES_MS.get(rate_code),
            "format": fmt, "payload": payload,
        }

    def spectrum(self, ms: int, bins: int, rate_code: int,
                 detector: int = 0) -> dict:
        self.ser.write(
            f"SPEC {ms} 1 1 {detector} {rate_code} {bins}\n".encode()
        )
        start = parse_spec_start(self.read_line())
        frames = []
        end_record = None
        deadline = time.monotonic() + max(10.0, ms / 1000.0 + 15.0)
        while time.monotonic() < deadline:
            magic = self.read_exact(4)
            if magic == SPEC_MAGIC:
                hdr = self.read_exact(SPEC_HEADER_LEN - 4)
                log2bins = hdr[22]  # offset 26 overall
                n = 1 << log2bins
                rest = self.read_exact(n + 4)
                frames.append(parse_spec_frame(magic + hdr + rest))
            elif magic == STATS_MAGIC:
                self.read_exact(36)  # stats body + CRC, not requested in v1
            else:
                # text line: put magic back and read to newline
                self.buf = magic + self.buf
                line = self.read_line()
                if line.startswith("SPECEND"):
                    end_record = parse_specend(line)
                    break
                if line.startswith("ERR"):
                    raise RuntimeError(f"spectrum error: {line}")
        if end_record is None:
            raise TimeoutError("no SPECEND received")
        return {"start": start, "frames": frames, "end": end_record}


def _save_run(out_dir: Path, meta: dict, payload: bytes | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    if payload is not None:
        (out_dir / "capture.iq").write_bytes(payload)
    (out_dir / "run_info.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8"
    )
    return out_dir


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", required=True)
    p.add_argument("--baud", type=int, default=2000000)
    p.add_argument("--out-root", default="experiments/sdr_integration")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info")
    sub.add_parser("caps")
    sub.add_parser("limits")
    f = sub.add_parser("freq")
    f.add_argument("mhz", type=int)
    c = sub.add_parser("capture")
    c.add_argument("--samples", type=int, default=4096)
    c.add_argument("--rate", type=int, default=6, help="rate code (6=16 MS/s)")
    c.add_argument("--format", choices=["cap16", "cap20"], default="cap16")
    s = sub.add_parser("spectrum")
    s.add_argument("--ms", type=int, default=2000)
    s.add_argument("--bins", type=int, default=256)
    s.add_argument("--rate", type=int, default=6)
    s.add_argument("--detector", type=int, choices=[0, 1], default=0)
    args = p.parse_args(argv)

    client = EspSdrClient(args.port, args.baud)
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    out_dir = Path(args.out_root) / f"devrun_{stamp}_{args.cmd}"
    try:
        info = client.command("INFO")
        meta: dict = {"info": info, "port": args.port, "baud": args.baud,
                      "command": args.cmd}
        if args.cmd == "info":
            print(info)
        elif args.cmd == "caps":
            print(client.command("CAPS"))
        elif args.cmd == "limits":
            print(client.command("LIMITS?"))
        elif args.cmd == "freq":
            print(client.command(f"FREQ {args.mhz}"))
        elif args.cmd == "capture":
            cap = client.capture(args.samples, args.rate, args.format)
            payload = cap.pop("payload")
            meta.update(cap)
            meta["iq_pairs_preview"] = (
                decode_cap16(payload)[:8] if args.format == "cap16"
                else decode_cap20(payload)[:8]
            )
            _save_run(out_dir, meta, payload)
            print(json.dumps(meta, indent=2))
            print(f"saved {out_dir}")
        elif args.cmd == "spectrum":
            spec = client.spectrum(args.ms, args.bins, args.rate, args.detector)
            meta.update(spec)
            _save_run(out_dir, meta)
            print(json.dumps({"start": spec["start"], "end": spec["end"],
                              "frames": len(spec["frames"])}, indent=2))
            print(f"saved {out_dir}")
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())