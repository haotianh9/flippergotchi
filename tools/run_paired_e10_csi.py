#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Run concurrent paired S2/S3 E10 passive CSI + E05/E07 RSSI measurements.

Both boards run passive Wi-Fi `rf_benchmark` with CSI enabled (`RBCAPS ... CSI:1`)
and observe the same ambient/owned-AP channel concurrently in the same desk
position and time window. Emits sanitized `rf-bench-v1` manifests only (no raw
CSI buffers, SSIDs, MACs, or PCAP payloads).

Usage:
    python tools/run_paired_e10_csi.py --s2-port COM11 --s3-port COM9 \
        --s2-sha256 <hex> --s3-sha256 <hex>
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import rf_benchmark_runner as runner  # noqa: E402

DEFAULT_OUT = ROOT / "experiments/sdr_integration/rf_benchmark/s3_paired_e10_csi_2026-12-25"
DEFAULT_SCHEDULE = [
    (6, 30, 5),
    (1, 15, 3),
    (11, 15, 3),
]


def run_one(
    board: str,
    port: str,
    sha256: str,
    *,
    channel: int,
    duration_s: int,
    repeats: int,
    distance_m: float,
    antenna: str,
    output_dir: Path,
    experiment_id: str,
    commit: str,
    notes: str,
) -> list[dict[str, Any]]:
    import serial  # hardware-only dependency

    chip = "ESP32-S2" if board == "S2" else "ESP32-S3"
    ser = serial.Serial(port, 115200, timeout=1.0)
    try:
        ser.reset_input_buffer()
        client = runner.RfBenchmarkClient(ser, timeout=4.0)
        return runner.run_repeats(
            client,
            board=board,
            experiment_id=experiment_id,
            channel=channel,
            duration_ms=duration_s * 1000,
            repeats=repeats,
            distance_m=distance_m,
            antenna=antenna,
            transport="usb",
            source_type="owned_ap",
            source_calibration="uncalibrated",
            output_dir=output_dir,
            firmware={
                "name": "rf-benchmark-1",
                "image_sha256": sha256,
                "sdk": "arduino-esp32-2.0.11",
                "source_commit": commit,
                "csi_enabled": True,
            },
            chip=chip,
            run_id_prefix=f"{board.lower()}_paired_2026-12-25_{experiment_id.lower()}_ch{channel}",
            notes=notes,
        )
    finally:
        ser.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--s2-port", default="COM11")
    parser.add_argument("--s3-port", default="COM9")
    parser.add_argument("--s2-sha256", required=True)
    parser.add_argument("--s3-sha256", required=True)
    parser.add_argument("--commit", default="local-csi")
    parser.add_argument("--distance-m", type=float, default=0.0)
    parser.add_argument("--antenna", default="board")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary: list[dict[str, Any]] = []

    for channel, duration_s, repeats in DEFAULT_SCHEDULE:
        notes = (
            f"Paired passive E10 CSI + E05/E07 RSSI: S2 and S3 observed channel {channel} "
            f"concurrently ({repeats}x{duration_s} s) in the same desk position/time window; "
            "distance_m=0 sentinel (distance not measured); uncalibrated driver RSSI and "
            "subcarrier amplitude; no TX/association; no raw CSI buffers stored."
        )
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futs = {
                board: pool.submit(
                    run_one,
                    board,
                    port,
                    sha,
                    channel=channel,
                    duration_s=duration_s,
                    repeats=repeats,
                    distance_m=args.distance_m,
                    antenna=args.antenna,
                    output_dir=out,
                    experiment_id="E10",
                    commit=args.commit,
                    notes=notes,
                )
                for board, port, sha in (
                    ("S2", args.s2_port, args.s2_sha256),
                    ("S3", args.s3_port, args.s3_sha256),
                )
            }
            for board, fut in futs.items():
                manifests = fut.result()
                frames = [m["metrics"]["frame_count"] for m in manifests]
                csi_frames = [m["metrics"]["csi_frames"] for m in manifests]
                csi_amp = [round(m["metrics"].get("csi_amp_mean", 0.0), 2) for m in manifests]
                rssi_med = [m["metrics"].get("rssi_median", 0.0) for m in manifests]
                print(
                    f"CH {channel:2d} {board}: frames={frames} csi={csi_frames} "
                    f"amp_mean={csi_amp} rssi_med={rssi_med}",
                    flush=True,
                )
                summary.append(
                    {
                        "board": board,
                        "channel": channel,
                        "duration_s": duration_s,
                        "repeats": repeats,
                        "frames": frames,
                        "csi_frames": csi_frames,
                        "csi_amp_mean": csi_amp,
                        "rssi_median": rssi_med,
                    }
                )

    (out / "summary_index.json").write_text(
        json.dumps({"schema": "e10-csi-summary-index-v1", "runs": summary}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Done. {len(list(out.glob('*.json')))} JSON files in {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
