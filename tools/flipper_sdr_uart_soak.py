#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Repeated 115200-baud fg* bridge soak for ESP-SDR Phase 2.

Use this with the Flipper UART path (Flipper bridge firmware on the ESP32,
FlipperGotchi FAP running) once the Flipper is connected. It can also be pointed
at the ESP32-S2 native USB CDC port for tool-mechanics dry runs; that is useful
but is NOT a substitute for the 115200-baud UART acceptance gate.

Only sanitized results are written: command verdicts, frame counts, power
readings, snapshot CRC status, and timing. No raw IQ payload is retained.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from flipper_sdr_bridge import (
    BridgeClient,
    parse_config,
    parse_fgcap,
    parse_power,
    parse_spectrum,
)


def summarize_soak(rows: list[dict]) -> dict:
    """Reduce per-cycle soak rows to a compact, sanitized summary."""
    total = len(rows)
    passed = sum(1 for row in rows if row.get("ok"))
    errors = [err for row in rows for err in row.get("errors", [])]
    elapsed = [row.get("elapsed_s", 0.0) for row in rows]
    snapshots = [row.get("snapshot") for row in rows if row.get("snapshot")]
    return {
        "cycles": total,
        "passed": passed,
        "failed": total - passed,
        "spectrum_frames": sum(row.get("spectrum_frames", 0) for row in rows),
        "snapshot_crc_ok": sum(1 for snap in snapshots if snap.get("crc_ok")),
        "snapshot_count": len(snapshots),
        "error_count": len(errors),
        "errors": errors[:20],
        "elapsed_s_total": round(sum(elapsed), 3),
        "elapsed_s_mean": round(sum(elapsed) / total, 3) if total else 0.0,
    }


def run_cycle(client: BridgeClient, args: argparse.Namespace, index: int) -> dict:
    """Run one complete fgcap/config/spectrum/power/snapshot/stop cycle."""
    started = time.monotonic()
    row: dict = {"cycle": index, "ok": False, "errors": []}

    try:
        cap = parse_fgcap(client.command_once("fgcap", deadline_s=5.0))
        row["sdr"] = cap["sdr"]
        if not cap["sdr"]:
            raise RuntimeError("FGCAP did not advertise SDR:1")

        row["status"] = client.command_once("fgradio status", deadline_s=5.0)
        config_line = (
            f"fgsdr config -freq {args.freq} -rate 16 -fft {args.fft} "
            f"-avg {args.avg} -gain auto"
        )
        row["config"] = parse_config(client.command_once(config_line, deadline_s=5.0))

        spectrum_lines = client.command_until_done(
            f"fgsdr spectrum {args.spectrum_ms}", deadline_s=30.0
        )
        frames = [parse_spectrum(x) for x in spectrum_lines if x.startswith("FGSDR SPECTRUM")]
        row["spectrum_frames"] = len(frames)
        row["spectrum_bins"] = frames[0]["bins"] if frames else None
        row["spectrum_done"] = spectrum_lines[-1] if spectrum_lines else None

        power_lines = client.command_until_done(
            f"fgsdr power {args.power_ms}", deadline_s=30.0
        )
        power = [parse_power(x) for x in power_lines if x.startswith("FGSDR POWER")]
        row["power"] = power[0] if power else None
        row["power_done"] = power_lines[-1] if power_lines else None

        snap = client.command_snapshot(args.snapshot_samples, deadline_s=60.0)["snapshot"]
        row["snapshot"] = {
            "samples": snap["samples"],
            "crc_ok": snap["crc_ok"],
            "capture_us": snap["capture_us"],
        }
        row["stop"] = client.command_once("fgradio stop", deadline_s=5.0)
        row["ok"] = True
    except Exception as exc:  # keep the soak going; report every failed cycle
        row["errors"].append(f"{type(exc).__name__}: {exc}")

    row["elapsed_s"] = round(time.monotonic() - started, 3)
    return row


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", required=True)
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--cycles", type=int, default=10)
    p.add_argument("--freq", type=int, default=2437)
    p.add_argument("--fft", type=int, default=256)
    p.add_argument("--avg", type=int, default=4)
    p.add_argument("--spectrum-ms", type=int, default=200)
    p.add_argument("--power-ms", type=int, default=200)
    p.add_argument("--snapshot-samples", type=int, default=2048)
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--note", default="", help="optional sanitized note, e.g. transport used")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    client = BridgeClient(args.port, args.baud, timeout=2.0)
    rows: list[dict] = []
    try:
        for index in range(1, args.cycles + 1):
            row = run_cycle(client, args, index)
            rows.append(row)
            print(
                f"cycle {index:03d}: {'PASS' if row['ok'] else 'FAIL'} "
                f"({row['elapsed_s']:.3f}s)",
                flush=True,
            )
    finally:
        client.close()

    result = {"port": args.port, "baud": args.baud, "note": args.note, "rows": rows}
    result["summary"] = summarize_soak(rows)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))
    return 0 if result["summary"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
