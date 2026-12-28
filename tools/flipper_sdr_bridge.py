#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Host-side client for the FlipperGotchi ESP-SDR bridge (Phase 2).

Speaks the fg* command surface implemented by
firmware/esp32_firmware/sdr_bridge/flipper_bridge.h. Works over the ESP32-S2
native USB CDC (e.g. COM11) or, with the Flipper attached, over its UART at
115200 baud. All DSP stays on the ESP32; this tool only sends commands and
parses the compact FGSDR/FGRADIO responses. Parsing helpers are pure and
unit-tested in tests/test_flipper_sdr_bridge.py.
"""

from __future__ import annotations

import argparse
import json
import time
import zlib
from pathlib import Path

# ESP-IDF boot logs share the console with FG* replies.  On native USB CDC a
# log line can be concatenated directly with a reply (e.g. "Calling aFGCAP ..."),
# so the bridge client must recover the reply token instead of rejecting the
# whole line.
_REPLY_MARKERS = ("FGCAP", "FGRADIO", "FGSDR")
_LOG_PREFIX_MARKERS = ("I (", "E (", "W (", "D (", "V (")


def strip_reply_noise(line: str) -> str | None:
    """Return the FG* reply embedded in a noisy console line, if present."""
    candidates = [line.find(marker) for marker in _REPLY_MARKERS]
    idx = min((i for i in candidates if i >= 0), default=-1)
    if idx < 0:
        return None
    return line[idx:].rstrip()


def _is_log_line(line: str) -> bool:
    return line.startswith(_LOG_PREFIX_MARKERS)


def parse_kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for tok in text.split():
        if ":" in tok:
            key, value = tok.split(":", 1)
            out[key] = value
    return out


def parse_fgcap(line: str) -> dict:
    if not line.startswith("FGCAP"):
        raise ValueError(f"not an FGCAP line: {line!r}")
    kv = parse_kv(line)
    return {
        "chip": kv.get("CHIP"),
        "sdr": kv.get("SDR") == "1",
        "lte_rx": kv.get("LTE_RX") == "1",
    }


def parse_config(line: str) -> dict:
    if not line.startswith("FGSDR CONFIG"):
        raise ValueError(f"not an FGSDR CONFIG line: {line!r}")
    kv = parse_kv(line)
    return {
        "freq_mhz": int(kv["FREQ"]),
        "rate_msps": int(kv["RATE"]),
        "fft_bins": int(kv["FFT"]),
        "avg": int(kv["AVG"]),
    }


def parse_spectrum(line: str) -> dict:
    if not line.startswith("FGSDR SPECTRUM"):
        raise ValueError(f"not an FGSDR SPECTRUM line: {line!r}")
    kv = parse_kv(line)
    codes = list(bytes.fromhex(kv["DATA"]))
    return {
        "seq": int(kv["SEQ"]),
        "bins": int(kv["BINS"]),
        "rate_msps": int(kv["RATE"]),
        "freq_mhz": int(kv["FREQ"]),
        "codes": codes,
    }


def parse_power(line: str) -> dict:
    if not line.startswith("FGSDR POWER"):
        raise ValueError(f"not an FGSDR POWER line: {line!r}")
    kv = parse_kv(line)
    return {
        "mean": int(kv["MEAN"]),
        "peak": int(kv["PEAK"]),
        "unit": kv.get("UNIT"),
    }


def parse_snapshot(line: str) -> dict:
    if not line.startswith("FGSDR SNAPSHOT"):
        raise ValueError(f"not an FGSDR SNAPSHOT line: {line!r}")
    kv = parse_kv(line)
    data = bytes.fromhex(kv["DATA"])
    return {
        "samples": int(kv["SAMPLES"]),
        "rate_msps": int(kv["RATE"]),
        "freq_mhz": int(kv["FREQ"]),
        "crc": kv["CRC"].lower(),
        "data": data,
        "crc_ok": format(zlib.crc32(data) & 0xFFFFFFFF, "08x") == kv["CRC"].lower(),
    }


def parse_snapshot_binary(meta_line: str, data_line: str, payload: bytes, done: str) -> dict:
    """Parse the proven upstream DATA/IQ8 snapshot response."""
    if not meta_line.startswith("FGSDR SNAPSHOT"):
        raise ValueError(f"not an FGSDR SNAPSHOT line: {meta_line!r}")
    kv = parse_kv(meta_line)
    parts = data_line.split()
    if len(parts) != 4 or parts[0] != "DATA":
        raise ValueError(f"not a DATA header: {data_line!r}")
    samples = int(parts[1])
    crc = parts[2].lower()
    if len(payload) != 2 * samples:
        raise ValueError(f"snapshot payload length {len(payload)} != {2 * samples}")
    return {
        "samples": samples,
        "rate_msps": int(kv["RATE"]),
        "freq_mhz": int(kv["FREQ"]),
        "crc": crc,
        "data": payload.hex(),
        "crc_ok": format(zlib.crc32(payload) & 0xFFFFFFFF, "08x") == crc,
        "capture_us": int(parts[3]),
        "done": done,
    }


class BridgeClient:
    """Line-based serial client for the fg* bridge. pyserial is imported lazily."""

    def __init__(self, port: str, baud: int = 115200, timeout: float = 2.0):
        import serial  # noqa: PLC0415 - hardware-only dependency

        self.ser = serial.Serial(port, baud, timeout=timeout)
        self.buf = b""

    def close(self) -> None:
        try:
            self.ser.close()
        except Exception:
            pass

    def _fill(self) -> None:
        data = self.ser.read(4096)
        if data:
            self.buf += data

    def read_line(self, deadline_s: float = 5.0) -> str:
        """Read one CR-, LF-, or CRLF-terminated console line."""
        end = time.monotonic() + deadline_s
        while time.monotonic() < end:
            lf = self.buf.find(b"\n")
            cr = self.buf.find(b"\r")
            candidates = [i for i in (lf, cr) if i >= 0]
            if candidates:
                idx = min(candidates)
                line = self.buf[:idx].decode("ascii", errors="replace").strip()
                consumed = idx + 1
                if self.buf[idx : idx + 2] == b"\r\n":
                    consumed += 1
                self.buf = self.buf[consumed:]
                return line
            self._fill()
        raise TimeoutError("no reply line from the SDR bridge")

    def read_reply(self, deadline_s: float = 5.0) -> str:
        """Read the next FG* reply, ignoring interleaved ESP-IDF log lines."""
        end = time.monotonic() + deadline_s
        while time.monotonic() < end:
            line = self.read_line(max(0.5, end - time.monotonic()))
            if not line:
                continue
            reply = strip_reply_noise(line)
            if reply is None:
                if not _is_log_line(line):
                    raise ValueError(f"unexpected SDR bridge line: {line!r}")
                continue
            return reply
        raise TimeoutError("no FG* reply from the SDR bridge")

    def read_exact(self, size: int, deadline_s: float = 30.0) -> bytes:
        """Read exactly size bytes, including any already-buffered console data."""
        end = time.monotonic() + deadline_s
        while len(self.buf) < size:
            remaining = end - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"snapshot payload truncated: {len(self.buf)}/{size}")
            data = self.ser.read(4096)
            if data:
                self.buf += data
        payload = self.buf[:size]
        self.buf = self.buf[size:]
        return payload

    def read_data_header(self, deadline_s: float = 5.0) -> str:
        end = time.monotonic() + deadline_s
        while time.monotonic() < end:
            line = self.read_line(max(0.5, end - time.monotonic()))
            if line.startswith("DATA "):
                return line
            if not _is_log_line(line):
                raise ValueError(f"unexpected SDR bridge data header: {line!r}")
        raise TimeoutError("no DATA header from the SDR bridge")

    def command_once(self, line: str, deadline_s: float = 5.0) -> str:
        self.ser.write((line + "\n").encode())
        return self.read_reply(deadline_s)

    def command_snapshot(self, samples: int, deadline_s: float = 60.0) -> dict:
        """Run fgsdr snapshot and parse the upstream binary DATA/IQ8 response."""
        self.ser.write(f"fgsdr snapshot {samples}\n".encode())
        meta = self.read_reply(deadline_s)
        data_line = self.read_data_header(deadline_s)
        count = int(data_line.split()[1])
        payload = self.read_exact(2 * count, deadline_s)
        done = self.read_reply(deadline_s)
        return {
            "snapshot": parse_snapshot_binary(meta, data_line, payload, done),
            "done": done,
        }

    def command_until_done(self, line: str, deadline_s: float = 30.0) -> list[str]:
        """Send a streaming command; collect lines until FGRADIO DONE/ERR."""
        self.ser.write((line + "\n").encode())
        lines: list[str] = []
        end = time.monotonic() + deadline_s
        while time.monotonic() < end:
            reply = self.read_reply(max(0.5, end - time.monotonic()))
            if reply.startswith("FGRADIO DONE") or " ERR " in reply or reply.startswith("ERR"):
                lines.append(reply)
                return lines
            lines.append(reply)
        raise TimeoutError("no FGRADIO DONE from the SDR bridge")


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", required=True)
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--out", type=Path, default=None, help="write JSON result here")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("cap")
    sub.add_parser("status")
    sub.add_parser("reset")
    cfg = sub.add_parser("config")
    cfg.add_argument("--freq", type=int)
    cfg.add_argument("--rate", type=int)
    cfg.add_argument("--fft", type=int)
    cfg.add_argument("--avg", type=int)
    cfg.add_argument("--gain")
    spec = sub.add_parser("spectrum")
    spec.add_argument("--ms", type=int, default=1000)
    pwr = sub.add_parser("power")
    pwr.add_argument("--ms", type=int, default=1000)
    snap = sub.add_parser("snapshot")
    snap.add_argument("--samples", type=int, default=2048)
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    client = BridgeClient(args.port, args.baud)
    try:
        result: dict
        if args.cmd == "cap":
            result = parse_fgcap(client.command_once("fgcap"))
        elif args.cmd == "status":
            result = {"reply": client.command_once("fgradio status")}
        elif args.cmd == "reset":
            result = {"reply": client.command_once("fgradio reset")}
        elif args.cmd == "config":
            parts = ["fgsdr config"]
            if args.freq is not None:
                parts += ["-freq", str(args.freq)]
            if args.rate is not None:
                parts += ["-rate", str(args.rate)]
            if args.fft is not None:
                parts += ["-fft", str(args.fft)]
            if args.avg is not None:
                parts += ["-avg", str(args.avg)]
            if args.gain is not None:
                parts += ["-gain", args.gain]
            result = parse_config(client.command_once(" ".join(parts)))
        elif args.cmd == "spectrum":
            lines = client.command_until_done(f"fgsdr spectrum {args.ms}")
            frames = [parse_spectrum(x) for x in lines if x.startswith("FGSDR SPECTRUM")]
            result = {"frames": len(frames), "first": frames[0] if frames else None,
                      "done": lines[-1] if lines else None}
        elif args.cmd == "power":
            lines = client.command_until_done(f"fgsdr power {args.ms}")
            pwr = [parse_power(x) for x in lines if x.startswith("FGSDR POWER")]
            result = {"power": pwr[0] if pwr else None, "done": lines[-1] if lines else None}
        else:  # snapshot
            result = client.command_snapshot(args.samples, deadline_s=60.0)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, indent=2))
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
