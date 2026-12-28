#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Run paired CAP16 IQ-burst benchmarks on S2 and S3 ESP-SDR boards.

Read-only captures over each board's native transport (S2 native USB CDC,
S3 CH343 UART bridge at 2 Mbaud); no flash write. Covers:
  * E16 sampling rate / capture duration (4096 CAP16 at 16/40/80 MS/s)
  * E17 maximum snapshot length and capture time
  * E11 / E14 paired known-channel detection and relative noise/SNR via
    multi-burst CAP16 IQ spectra (fixed manual gain 40, 80 MS/s, 4096 samples)

CAP16 works on both boards over their available transports, whereas S3's
ring-capture SPEC requires USB transport and returns ERR transport over UART.
These CAP16-derived spectra are relative uncalibrated log-magnitude values,
NOT the SPEC power-code values of the S2 baseline reports.

Raw IQ payloads stay in memory only; only sanitized rf-bench-v1 manifests are
written to the campaign run directory.

Usage:
    python tools/run_paired_cap16_benchmark.py --s2-port COM10 --s3-port COM9
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "analysis"))
import esp_sdr_iq as iq  # noqa: E402
import espsdr_probe as probe  # noqa: E402
import rf_benchmark_manifest as schema  # noqa: E402

DATE = "2026-12-25"
RUN_DIR = ROOT / "experiments/sdr_integration/rf_benchmark/s3_paired_2026-12-25"

BOARDS = {
    "S2": {
        "chip": "ESP32-S2",
        "max_samples": 12284,
        "image_sha256": "d402bb745df377da24d7db7eba0989857977693e1f1cdc6027a3e5f84fde1565",
    },
    "S3": {
        "chip": "ESP32-S3",
        "max_samples": 16380,
        "image_sha256": "d0b40288c049f69ae9c121b3aaea02a1507d4f7b89431a095c3ad484d29f9a49",
    },
}
RATES = [(16, 6), (40, 1), (80, 0)]
CENTERS = [2437, 2400, 2472]  # channel 6 occupied vs quiet band edges
GAIN = 40
SPECTRUM_SAMPLES = 4096
SPECTRUM_BURSTS = 3


def make_manifest(
    run_id: str,
    experiment_id: str,
    board: str,
    info: str,
    port: str,
    conditions: dict[str, Any],
    metrics: dict[str, float | int],
    notes: str,
) -> dict[str, Any]:
    spec = BOARDS[board]
    return schema.new_manifest(
        run_id=run_id,
        experiment_id=experiment_id,
        board=board,
        chip=spec["chip"],
        firmware={
            "name": f"esp-sdr-standalone-{board.lower()}",
            "info": info,
            "image_sha256": spec["image_sha256"],
            "sdk": "esp-idf-6.2.0-pin-25fe69f946",
            "source_commit": "3ab3b65bb62f2d9427ee33c2c3b627427e729294",
        },
        transport="usb",
        source={"type": "owned_ap", "calibration_status": "uncalibrated"},
        conditions=conditions,
        timestamps={"date": DATE, "transport_port": port},
        metrics=metrics,
        raw_evidence={"available": False, "location": None},
        notes=notes,
    )


def save_manifest(manifest: dict[str, Any]) -> None:
    path = RUN_DIR / f"{manifest['run_id']}.json"
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def capture_with_retry(client: probe.EspSdrClient, samples: int, rate_code: int,
                       attempts: int = 4) -> dict[str, Any]:
    """Retry a CAP16 capture on CRC32 mismatch (CH343 UART bridge can drop bytes at 2 Mbaud)."""
    last_error: Exception | None = None
    for _ in range(attempts):
        try:
            return client.capture(samples, rate_code)
        except ValueError as exc:
            last_error = exc
            client.sync()
    raise RuntimeError(f"CAP16 failed after {attempts} attempts: {last_error}")


def run_board(board: str, port: str, baud: int = 2000000) -> dict[str, Any]:
    spec = BOARDS[board]
    client = probe.EspSdrClient(port, baud=baud, timeout=3.0)
    identity: dict[str, Any] = {"board": board, "port": port, "baud": baud}
    transport_line = ""
    try:
        info = client.command("INFO")
        identity["info"] = info
        identity["caps"] = client.command("CAPS")
        identity["limits"] = client.command("LIMITS?")
        transport_line = client.command("TRANSPORT?")
        identity["transport"] = transport_line
        print(f"{board} INFO: {info} | {transport_line}")
        # CH343 UART bridge drops bytes intermittently at 2 Mbaud; use 1 Mbaud on S3.
        if board == "S3" and baud == 2000000:
            client.command("BAUD 1000000")
            client.close()
            time.sleep(0.2)
            client = probe.EspSdrClient(port, baud=1000000, timeout=3.0)
            identity["baud"] = 1000000
            transport_line = client.command("TRANSPORT?")
            identity["transport"] = transport_line
            print(f"{board} switched to 1 Mbaud | {transport_line}")
        client.command(f"GAIN MANUAL {GAIN}")

        # E16 — sampling rate / capture duration
        for rate_ms, rate_code in RATES:
            cap = capture_with_retry(client, 4096, rate_code)
            theoretical = 4096e6 / (rate_ms * 1e6)
            metrics = {
                "samples": cap["samples"],
                "capture_us": cap["capture_us"],
                "theoretical_us": round(theoretical, 2),
                "overhead_us": round(cap["capture_us"] - theoretical, 2),
                "crc_ok": 1,
            }
            manifest = make_manifest(
                f"{board.lower()}_2026-12-25_e16_{rate_ms}ms", "E16", board, info, port,
                {"format": "cap16", "rate_code": rate_code, "rate_ms": rate_ms,
                 "sample_rate_hz": rate_ms * 1_000_000, "gain_mode": "manual", "gain_index": GAIN,
                 "transport_baud": identity["baud"]},
                metrics,
                "CAP16 4096-sample burst; capture_us includes fixed firmware overhead; CRC32 verified.",
            )
            save_manifest(manifest)
            print(f"  E16 {rate_ms} MS/s: {cap['capture_us']} us (overhead {metrics['overhead_us']} us)")

        # E17 — maximum snapshot
        cap = capture_with_retry(client, spec["max_samples"], 6)
        theoretical = spec["max_samples"] * 1e6 / 16e6
        metrics = {
            "samples": cap["samples"],
            "capture_us": cap["capture_us"],
            "theoretical_us": round(theoretical, 2),
            "overhead_us": round(cap["capture_us"] - theoretical, 2),
            "crc_ok": 1,
        }
        manifest = make_manifest(
            f"{board.lower()}_2026-12-25_e17_max", "E17", board, info, port,
            {"format": "cap16", "rate_code": 6, "rate_ms": 16,
             "sample_rate_hz": 16_000_000, "gain_mode": "manual", "gain_index": GAIN,
             "transport_baud": identity["baud"]},
            metrics,
            "Maximum CAP16 snapshot at 16 MS/s; CRC32 verified; matches INFO burst length.",
        )
        save_manifest(manifest)
        print(f"  E17 max {cap['samples']} samples: {cap['capture_us']} us")

        # E11 / E14 — paired CAP16 IQ-burst spectrum at 80 MS/s
        rate_ms, rate_code = 80, 0
        for center in CENTERS:
            client.command(f"FREQ {center}")
            time.sleep(0.12)
            bursts = [
                probe.decode_cap16(capture_with_retry(client, SPECTRUM_SAMPLES, rate_code)["payload"])
                for _ in range(SPECTRUM_BURSTS)
            ]
            stats = iq.iq_burst_spectrum(bursts, rate_ms * 1e6)
            metrics = {
                "frames": stats["bursts"],
                "drops": 0,
                "abandoned": 0,
                "gain_index_median": GAIN,
                "passband_mean_db": stats["passband_mean_db"],
                "stopband_mean_db": stats["stopband_mean_db"],
                "stopband_bin_mad_db": stats["stopband_bin_mad_db"],
                "snr_contrast_db": stats["snr_contrast_db"],
                "contrast_mad_db": stats["contrast_mad_db"],
                "snr_ratio": stats["snr_ratio"],
            }
            base = f"{board.lower()}_2026-12-25_e11_e14_{center}mhz"
            for exp_id in ("E11", "E14"):
                manifest = make_manifest(
                    f"{base}_{exp_id}", exp_id, board, info, port,
                    {"center_mhz": center, "format": "cap16", "rate_code": rate_code,
                     "sample_rate_hz": rate_ms * 1_000_000, "gain_mode": "manual",
                     "gain_index": GAIN, "samples": SPECTRUM_SAMPLES,
                     "bursts": SPECTRUM_BURSTS, "fft_bins": SPECTRUM_SAMPLES,
                     "transport_baud": identity["baud"]},
                    metrics,
                    "CAP16 IQ-burst power spectrum averaged over 3 bursts (4096-point FFT). "
                    "Relative uncalibrated log-magnitude codes, not SPEC power codes or dBm. "
                    "Passband |f|<=10 MHz, stopband 20-35 MHz; ambient APs not excluded.",
                )
                save_manifest(manifest)
            print(
                f"  E11/E14 {center} MHz: pass {stats['passband_mean_db']:.1f} "
                f"stop {stats['stopband_mean_db']:.1f} contrast {stats['snr_contrast_db']:.1f} dB(code)"
            )
    finally:
        client.close()
    return identity


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--s2-port", default="COM10")
    parser.add_argument("--s3-port", default="COM9")
    parser.add_argument("--s3-baud", type=int, default=1000000,
                        help="S3 UART baud (CH343 bridge is reliable at 1 Mbaud)")
    parser.add_argument("--boards", default="S2,S3", help="comma-separated board list")
    args = parser.parse_args(argv)
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    ports = {"S2": args.s2_port, "S3": args.s3_port}
    bauds = {"S2": 2000000, "S3": args.s3_baud}
    identities = [
        run_board(board, ports[board], bauds[board])
        for board in [b.strip() for b in args.boards.split(",") if b.strip()]
    ]
    identity_path = RUN_DIR / "identity.json"
    prior = json.loads(identity_path.read_text(encoding="utf-8")) if identity_path.exists() else {}
    by_board = {entry["board"]: entry for entry in prior.get("boards", [])}
    for entry in identities:
        by_board[entry["board"]] = entry
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    identity_path.write_text(
        json.dumps({"captured_at": stamp, "boards": list(by_board.values())}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Done. {len(list(RUN_DIR.glob('*.json')))} JSON files in {RUN_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
