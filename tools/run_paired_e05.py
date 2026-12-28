#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Run paired common-source Wi-Fi RSSI E05 on S2 and S3 concurrently.

Both boards run the shared passive Wi-Fi `rf_benchmark` firmware and observe the
same owned AP in the same time window and desk position, giving a genuinely
paired S2/S3 comparison under identical conditions. Uses the existing
RfBenchmarkClient and run_repeats; only sanitized rf-bench-v1 manifests are
written.

Usage:
    python tools/run_paired_e05.py --s2-port COM10 --s3-port COM9 \
        --channel 6 --duration-s 30 --repeats 5
"""

from __future__ import annotations

import argparse
import concurrent.futures
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import rf_benchmark_manifest as schema  # noqa: E402
import rf_benchmark_runner as runner  # noqa: E402

FIRMWARE = {
    "S2": {
        "chip": "ESP32-S2",
        "sha256": "8859280134b1fc983ef446a65753e334530b6afe9c555a120f2580a0d0b63c09",
        "baud": 115200,
    },
    "S3": {
        "chip": "ESP32-S3",
        "sha256": "d52349f4ec23e74da30cfffd75925a9de26a6a3db88e714495e0dc73cb5162a8",
        "baud": 115200,
    },
}


def run_one(
    board: str,
    port: str,
    *,
    channel: int,
    duration_s: int,
    repeats: int,
    distance_m: float,
    antenna: str,
    output_dir: Path,
    notes: str,
) -> list[dict[str, Any]]:
    import serial  # hardware-only dependency

    spec = FIRMWARE[board]
    ser = serial.Serial(port, spec["baud"], timeout=1.0)
    try:
        ser.reset_input_buffer()
        client = runner.RfBenchmarkClient(ser, timeout=4.0)
        return runner.run_repeats(
            client,
            board=board,
            experiment_id="E05",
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
                "image_sha256": spec["sha256"],
                "sdk": "arduino-esp32-2.0.11",
                "source_commit": "bd14909",
            },
            chip=spec["chip"],
            run_id_prefix=f"{board.lower()}_paired_2026-12-25_e05_ch{channel}",
            notes=notes,
        )
    finally:
        ser.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--s2-port", default="COM10")
    parser.add_argument("--s3-port", default="COM9")
    parser.add_argument("--channel", type=int, default=6)
    parser.add_argument("--duration-s", type=int, default=30)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--distance-m", type=float, default=0.0)
    parser.add_argument("--antenna", default="board")
    parser.add_argument("--output-dir", default="experiments/sdr_integration/rf_benchmark/s3_paired_e05_2026-12-25")
    args = parser.parse_args(argv)
    out = Path(args.output_dir)
    if not out.is_absolute():
        out = ROOT / out
    notes = (
        f"Paired common-source E05: S2 and S3 observed owned AP channel {args.channel} "
        "concurrently in the same desk position/time window; distance_m=0 sentinel "
        "(distance not measured); uncalibrated driver RSSI; ambient traffic not controlled."
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = {
            board: pool.submit(
                run_one,
                board,
                port,
                channel=args.channel,
                duration_s=args.duration_s,
                repeats=args.repeats,
                distance_m=args.distance_m,
                antenna=args.antenna,
                output_dir=out,
                notes=notes,
            )
            for board, port in (("S2", args.s2_port), ("S3", args.s3_port))
        }
        for board, future in futures.items():
            manifests = future.result()
            medians = [m["metrics"]["rssi_median"] for m in manifests]
            frames = [m["metrics"]["frame_count"] for m in manifests]
            print(f"{board}: {len(manifests)} manifests; RSSI medians {medians}; frames {frames}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
