#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Host runner for the shared passive Wi-Fi RF benchmark firmware.

Drives firmware/esp32_firmware/rf_benchmark over USB serial (or a Flipper-
mediated serial port), repeats one observation condition, converts the firmware
RSSI histogram into robust statistics and writes one sanitized rf-bench-v1
manifest per repeat. No raw IQ/log/PCAP payload is written.

Examples:
    # real board on COM7, 5 paired repeats at channel 6 / 1 m / 30 s
    python tools/rf_benchmark_runner.py --port COM7 --board S2 --experiment E05 \
        --channel 6 --duration-s 30 --distance-m 1 --repeats 5

    # offline tool-mechanics validation (clearly marked SIMULATED)
    python tools/rf_benchmark_runner.py --simulate --board S3 --repeats 2 \
        --duration-s 1 --output-dir tmp/rf_sim
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

try:
    import serial  # type: ignore
except ImportError:  # pragma: no cover - pyserial is optional in simulate mode
    serial = None  # type: ignore

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import rf_benchmark_manifest as schema  # noqa: E402

REPLY_MARKERS = (
    "RBINFO", "RBCAPS", "RBSTARTED", "RBSTAT", "RBHIST", "RBCSI",
    "RBRESET", "RBDONE", "RBERR", "RBBOOT", "RBHELP",
)
LOG_PREFIXES = ("I (", "E (", "W (", "D (", "V (")


def strip_reply_noise(line: str) -> str | None:
    """Return the RB* reply embedded in a noisy console line, if present."""
    positions = [line.find(marker) for marker in REPLY_MARKERS]
    idx = min((p for p in positions if p >= 0), default=-1)
    if idx < 0:
        return None
    return line[idx:].rstrip("\r\n")


def parse_kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for token in text.split():
        if ":" in token:
            key, value = token.split(":", 1)
            out[key] = value
    return out


def parse_stat(line: str) -> dict[str, Any]:
    """Parse an RBSTAT line into typed fields."""
    if not line.startswith("RBSTAT"):
        raise ValueError(f"not an RBSTAT line: {line!r}")
    kv = parse_kv(line)
    return {
        "state": kv.get("STATE", "UNKNOWN"),
        "channel": int(kv.get("CHANNEL", 0)),
        "elapsed_ms": int(kv.get("ELAPSED_MS", 0)),
        "duration_ms": int(kv.get("DURATION_MS", 0)),
        "frames": int(kv.get("FRAMES", 0)),
        "mgmt": int(kv.get("MGMT", 0)),
        "rssi_min": int(kv.get("RSSI_MIN", 0)),
        "rssi_max": int(kv.get("RSSI_MAX", 0)),
        "rssi_sum": int(kv.get("RSSI_SUM", 0)),
        "csi_frames": int(kv.get("CSI_FRAMES", 0)),
    }


def parse_csi(line: str) -> dict[str, Any]:
    """Parse an RBCSI line into typed fields."""
    if not line.startswith("RBCSI"):
        raise ValueError(f"not an RBCSI line: {line!r}")
    kv = parse_kv(line)
    return {
        "state": kv.get("STATE", "UNKNOWN"),
        "channel": int(kv.get("CHANNEL", 0)),
        "csi_ok": int(kv.get("CSI_OK", 0)),
        "csi_err": int(kv.get("CSI_ERR", 0)),
        "csi_frames": int(kv.get("CSI_FRAMES", 0)),
        "csi_len_last": int(kv.get("CSI_LEN_LAST", 0)),
        "subc_sum": int(kv.get("SUBC_SUM", 0)),
        "amp_mean": float(kv.get("AMP_MEAN", 0.0)),
        "amp_min": float(kv.get("AMP_MIN", 0.0)),
        "amp_max": float(kv.get("AMP_MAX", 0.0)),
        "amp_sum": float(kv.get("AMP_SUM", 0.0)),
        "rssi_min": int(kv.get("RSSI_MIN", 0)),
        "rssi_max": int(kv.get("RSSI_MAX", 0)),
        "rssi_sum": int(kv.get("RSSI_SUM", 0)),
    }


def parse_hist(line: str) -> list[int]:
    """Parse RBHIST BINS:a,b,c into a list of counts."""
    if not line.startswith("RBHIST"):
        raise ValueError(f"not an RBHIST line: {line!r}")
    kv = parse_kv(line)
    raw = kv.get("BINS", "")
    bins = [int(part) for part in raw.split(",") if part != ""]
    expected = int(kv.get("N", len(bins)))
    if len(bins) != expected:
        raise ValueError(f"RBHIST expected {expected} bins, got {len(bins)}")
    return bins


def stats_from_hist(bins: list[int], offset: int = -100) -> dict[str, float | int]:
    """Compute count/mean/median/MAD/min/max from an RSSI histogram.

    Bins are assumed to be 1 dBm wide; bin i represents offset+i dBm.
    Returns count=0 and zeroed fields when empty.
    """
    total = sum(bins)
    if total <= 0:
        return {"count": 0, "mean": 0.0, "median": 0.0, "mad": 0.0, "min": 0, "max": 0}
    weighted_sum = sum((offset + i) * count for i, count in enumerate(bins))
    mean = weighted_sum / total

    def weighted_median(pairs: list[tuple[float, int]]) -> float:
        target = (total + 1) / 2
        cumulative = 0
        for value, count in sorted(pairs):
            cumulative += count
            if cumulative >= target:
                return float(value)
        return float(pairs[-1][0])

    values = [(offset + i, count) for i, count in enumerate(bins) if count > 0]
    median = weighted_median(values)
    deviations = [(abs(value - median), count) for value, count in values]
    mad = weighted_median(deviations)
    return {
        "count": total,
        "mean": mean,
        "median": median,
        "mad": mad,
        "min": min(value for value, _ in values),
        "max": max(value for value, _ in values),
    }


class RfBenchmarkClient:
    """Minimal line-protocol client over a pyserial-compatible object."""

    def __init__(self, port: Any, timeout: float = 2.0) -> None:
        self.port = port
        self.timeout = timeout
        self.last_done: str | None = None

    def _readline(self, deadline: float) -> str | None:
        while time.monotonic() < deadline:
            raw = self.port.readline()
            if not raw:
                continue
            text = raw.decode("utf-8", errors="replace").strip()
            if not text or text.startswith(LOG_PREFIXES):
                continue
            reply = strip_reply_noise(text)
            if reply:
                return reply
        return None

    def command(self, cmd: str, expect: str, timeout: float | None = None) -> str:
        self.port.write((cmd + "\n").encode("ascii"))
        deadline = time.monotonic() + (timeout if timeout is not None else self.timeout)
        while True:
            line = self._readline(deadline)
            if line is None:
                raise TimeoutError(f"no reply to {cmd!r} (wanted {expect})")
            if line.startswith("RBDONE"):
                self.last_done = line
                continue
            if line.startswith("RBERR"):
                return line
            if line.startswith(expect):
                return line

    def info(self) -> dict[str, str]:
        return parse_kv(self.command("RBINFO", "RBINFO"))

    def caps(self) -> dict[str, str]:
        return parse_kv(self.command("RBCAPS", "RBCAPS"))

    def reset(self) -> str:
        return self.command("RBRESET", "RBRESET")

    def start(self, channel: int, duration_ms: int) -> str:
        return self.command(f"RBSTART channel={channel} duration_ms={duration_ms}", "RBSTARTED")

    def stat(self) -> dict[str, Any]:
        return parse_stat(self.command("RBSTAT", "RBSTAT"))

    def hist(self) -> list[int]:
        return parse_hist(self.command("RBHIST", "RBHIST"))

    def csi(self) -> dict[str, Any]:
        return parse_csi(self.command("RBCSI", "RBCSI"))

    def stop(self) -> dict[str, Any]:
        return parse_stat(self.command("RBSTOP", "RBSTAT"))

    def wait_done(self, duration_ms: int, grace_ms: int = 2000) -> dict[str, Any]:
        deadline = time.monotonic() + (duration_ms + grace_ms) / 1000.0
        while time.monotonic() < deadline:
            stat = self.stat()
            if stat["state"] == "DONE":
                return stat
            time.sleep(0.05)
        return self.stop()


class FakeRfBenchmarkSerial:
    """Deterministic pyserial stand-in for offline tests and --simulate."""

    def __init__(self, board: str = "S2") -> None:
        self.chip = "ESP32S2" if board == "S2" else "ESP32S3"
        self.lines: list[bytes] = []
        self.channel = 1
        self.duration_ms = 0
        self.running = False
        self.start_ms = 0
        self.done = False

    def _emit(self, text: str) -> None:
        self.lines.append((text + "\r\n").encode("ascii"))

    def write(self, data: bytes) -> int:
        cmd = data.decode("ascii", errors="replace").strip()
        if cmd == "RBINFO":
            self._emit(f"RBINFO CHIP:{self.chip} FW:rf-benchmark-1 PROTO:1 MODE:rx")
        elif cmd == "RBCAPS":
            self._emit(f"RBCAPS CHIP:{self.chip} WIFI:1 PROMISC:1 CSI:1 CHANNELS:1-14")
        elif cmd.startswith("RBSTART "):
            assignments = dict(
                part.split("=", 1) for part in cmd.split()[1:] if "=" in part
            )
            self.channel = int(assignments.get("channel", 6))
            self.duration_ms = int(assignments.get("duration_ms", 1000))
            self.running = True
            self.done = False
            self._emit(f"RBSTARTED CHANNEL:{self.channel} DURATION_MS:{self.duration_ms}")
        elif cmd == "RBSTAT":
            self._emit(self._stat_line())
            if self.running:
                # Let the first poll observe RUNNING, then complete immediately.
                self.running = False
                self.done = True
        elif cmd == "RBHIST":
            self._emit(self._hist_line())
        elif cmd == "RBCSI":
            self._emit(self._csi_line())
        elif cmd == "RBSTOP":
            self.running = False
            self.done = True
            self._emit(self._stat_line())
        elif cmd == "RBRESET":
            self.running = False
            self.done = False
            self.channel = 1
            self.duration_ms = 0
            self._emit("RBRESET OK")
        else:
            self._emit("RBERR CMD")
        return len(data)

    def _frames(self) -> int:
        # Deterministic ~12 frames/s observation rate for tool-mechanics tests.
        return max(1, self.duration_ms * 12 // 1000) if (self.duration_ms or self.done) else 0

    def _stat_line(self) -> str:
        state = "RUNNING" if self.running else ("DONE" if self.done else "IDLE")
        frames = self._frames() if state != "IDLE" else 0
        csi_frames = max(1, frames // 2) if frames else 0
        center = -55 - (self.channel % 3)
        rssi_sum = center * frames
        return (
            f"RBSTAT STATE:{state} CHANNEL:{self.channel} ELAPSED_MS:{self.duration_ms} "
            f"DURATION_MS:{self.duration_ms} FRAMES:{frames} MGMT:{frames} "
            f"RSSI_MIN:{center - 6 if frames else 0} RSSI_MAX:{center + 4 if frames else 0} "
            f"RSSI_SUM:{rssi_sum} CSI_FRAMES:{csi_frames}"
        )

    def _csi_line(self) -> str:
        state = "RUNNING" if self.running else ("DONE" if self.done else "IDLE")
        frames = self._frames() if state != "IDLE" else 0
        csi_frames = max(1, frames // 2) if frames else 0
        center = -55 - (self.channel % 3)
        amp_mean = 14.5 if csi_frames else 0.0
        amp_sum = amp_mean * csi_frames
        return (
            f"RBCSI STATE:{state} CHANNEL:{self.channel} CSI_OK:1 CSI_ERR:0 "
            f"CSI_FRAMES:{csi_frames} CSI_LEN_LAST:{128 if csi_frames else 0} "
            f"SUBC_SUM:{64 * csi_frames} AMP_MEAN:{amp_mean:.2f} "
            f"AMP_MIN:{9.25 if csi_frames else 0.0:.2f} "
            f"AMP_MAX:{22.75 if csi_frames else 0.0:.2f} "
            f"AMP_SUM:{amp_sum:.2f} "
            f"RSSI_MIN:{center - 5 if csi_frames else 0} "
            f"RSSI_MAX:{center + 3 if csi_frames else 0} "
            f"RSSI_SUM:{center * csi_frames}"
        )

    def _hist_line(self) -> str:
        frames = self._frames() if (self.running or self.done) else 0
        center = -55 - (self.channel % 3)
        bins = [0] * 101
        if frames:
            bins[center + 100] = frames
        return "RBHIST N:101 BINS:" + ",".join(str(v) for v in bins)

    def readline(self) -> bytes:
        return self.lines.pop(0) if self.lines else b""

    def reset_input_buffer(self) -> None:
        self.lines.clear()

    def close(self) -> None:
        pass


def build_metrics(
    stat: dict[str, Any],
    bins: list[int],
    csi: dict[str, Any] | None = None,
) -> dict[str, float | int]:
    metrics: dict[str, float | int] = {
        "frame_count": stat["frames"],
        "mgmt_frame_count": stat["mgmt"],
        "elapsed_ms": stat["elapsed_ms"],
        "csi_frames": csi["csi_frames"] if csi is not None else stat["csi_frames"],
    }
    if stat["frames"] > 0:
        metrics["rssi_min"] = stat["rssi_min"]
        metrics["rssi_max"] = stat["rssi_max"]
        metrics["rssi_mean"] = stat["rssi_sum"] / stat["frames"]
        hist_stats = stats_from_hist(bins)
        metrics["rssi_median"] = hist_stats["median"]
        metrics["rssi_mad"] = hist_stats["mad"]
    if csi is not None:
        metrics["csi_ok"] = csi["csi_ok"]
        metrics["csi_err"] = csi["csi_err"]
        metrics["csi_len_last"] = csi["csi_len_last"]
        metrics["csi_subc_sum"] = csi["subc_sum"]
        if csi["csi_frames"] > 0:
            metrics["csi_amp_mean"] = csi["amp_mean"]
            metrics["csi_amp_min"] = csi["amp_min"]
            metrics["csi_amp_max"] = csi["amp_max"]
            metrics["csi_amp_sum"] = csi["amp_sum"]
            metrics["csi_rssi_min"] = csi["rssi_min"]
            metrics["csi_rssi_max"] = csi["rssi_max"]
            metrics["csi_rssi_mean"] = csi["rssi_sum"] / csi["csi_frames"]
    return metrics


def run_repeats(
    client: RfBenchmarkClient,
    *,
    board: str,
    experiment_id: str,
    channel: int,
    duration_ms: int,
    repeats: int,
    distance_m: float,
    antenna: str,
    transport: str,
    source_type: str,
    source_calibration: str,
    output_dir: Path,
    firmware: dict[str, Any],
    chip: str,
    run_id_prefix: str,
    notes: str = "",
    simulate: bool = False,
) -> list[dict[str, Any]]:
    client.info()
    caps = client.caps()
    has_csi = caps.get("CSI") == "1"
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[dict[str, Any]] = []
    for index in range(1, repeats + 1):
        client.reset()
        reply = client.start(channel, duration_ms)
        if reply.startswith("RBERR"):
            raise RuntimeError(f"RBSTART failed: {reply}")
        stat = client.wait_done(duration_ms)
        bins = client.hist()
        csi = client.csi() if has_csi else None
        client.stop()
        metrics = build_metrics(stat, bins, csi=csi)
        run_id = f"{run_id_prefix}_r{index}"
        manifest = schema.new_manifest(
            run_id=run_id,
            experiment_id=experiment_id,
            board=board,
            chip=chip,
            firmware=firmware,
            transport=transport,
            source={"type": source_type, "calibration_status": source_calibration},
            conditions={
                "channel": channel,
                "distance_m": distance_m,
                "antenna": antenna,
                "mode": "passive_rx",
                "duration_ms": duration_ms,
            },
            timestamps={"repeat": index, "duration_ms": duration_ms},
            metrics=metrics,
            raw_evidence={"available": False, "location": None},
            notes=("SIMULATED — not a measurement. " if simulate else "") + notes,
        )
        path = output_dir / f"{run_id}.json"
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        written.append(manifest)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="serial port (e.g. COM7); required unless --simulate")
    parser.add_argument("--board", choices=("S2", "S3"), required=True)
    parser.add_argument("--experiment", default="E05")
    parser.add_argument("--channel", type=int, default=6)
    parser.add_argument("--duration-s", type=float, default=30.0)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--distance-m", type=float, default=1.0)
    parser.add_argument("--antenna", default="board")
    parser.add_argument("--transport", choices=("usb", "flipper"), default="usb")
    parser.add_argument("--source-type", default="router")
    parser.add_argument("--source-calibration", default="uncalibrated")
    parser.add_argument("--firmware-name", default="rf-benchmark")
    parser.add_argument("--firmware-commit", default="unknown")
    parser.add_argument("--firmware-sdk", default="arduino-esp32-2.0.11")
    parser.add_argument("--firmware-sha256", default="unknown")
    parser.add_argument("--chip", default=None)
    parser.add_argument("--output-dir", default=str(ROOT / "experiments/sdr_integration/rf_benchmark"))
    parser.add_argument("--run-id-prefix", default=None)
    parser.add_argument("--timeout", type=float, default=3.0)
    parser.add_argument("--notes", default="")
    parser.add_argument("--simulate", action="store_true")
    args = parser.parse_args(argv)

    if args.channel < 1 or args.channel > 14:
        parser.error("--channel must be 1..14")
    if args.duration_s < 0.1 or args.duration_s > 3600:
        parser.error("--duration-s must be 0.1..3600")
    if args.repeats < 1:
        parser.error("--repeats must be >= 1")
    if not args.simulate and not args.port:
        parser.error("--port is required unless --simulate")

    duration_ms = int(args.duration_s * 1000)
    if args.simulate:
        duration_ms = min(duration_ms, 100)  # keep simulation fast
        port: Any = FakeRfBenchmarkSerial(args.board)
    else:
        if serial is None:
            raise SystemExit("pyserial is required for hardware runs: pip install pyserial")
        port = serial.Serial(args.port, 115200, timeout=0.2)

    client = RfBenchmarkClient(port, timeout=args.timeout)
    chip = args.chip or ("ESP32-S2" if args.board == "S2" else "ESP32-S3")
    firmware = {
        "name": args.firmware_name,
        "source_commit": args.firmware_commit,
        "sdk": args.firmware_sdk,
        "image_sha256": args.firmware_sha256,
    }
    prefix = args.run_id_prefix or (
        f"{args.experiment}_{args.board}_ch{args.channel}_{args.distance_m:g}m_"
        f"{time.strftime('%Y%m%d_%H%M%S')}"
    )
    try:
        manifests = run_repeats(
            client,
            board=args.board,
            experiment_id=args.experiment,
            channel=args.channel,
            duration_ms=duration_ms,
            repeats=args.repeats,
            distance_m=args.distance_m,
            antenna=args.antenna,
            transport=args.transport,
            source_type=args.source_type,
            source_calibration=args.source_calibration,
            output_dir=Path(args.output_dir),
            firmware=firmware,
            chip=chip,
            run_id_prefix=prefix,
            notes=args.notes,
            simulate=args.simulate,
        )
    finally:
        port.close()
    print(f"Wrote {len(manifests)} manifest(s) to {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
