#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Run S2 E14 (relative noise floor and SNR) on a live ESP-SDR board.

Read-only spectrum captures over native USB CDC; no flash write. Drives the
already-flashed standalone ESP-SDR image at fixed manual gain, captures paired
conditions — channel-6 reference signal (2437 MHz) and quieter band edges
(2400 / 2472 MHz) — and computes relative noise-floor and SNR contrast
statistics with the import-safe analysis.esp_sdr_noise module.

Raw spectrum `run_info.json` files are stored under ignored tmp/ and are NOT
committed; only sanitized rf-bench-v1 manifests are written to the campaign run
directory. Firmware identity comes from the device INFO line.

Usage:
    python tools/run_s2_e14_noise_snr.py --port COM10 --repeats 5
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "analysis"))
import esp_sdr_noise as noise  # noqa: E402
import espsdr_probe as probe  # noqa: E402
import rf_benchmark_manifest as schema  # noqa: E402

DATE = "2026-12-24"
# (center_mhz, condition_label) — channel 6 occupied vs quiet band edges.
CONDITIONS: list[tuple[int, str]] = [
    (2437, "ch6_reference"),
    (2400, "quiet_low_edge"),
    (2472, "quiet_high_edge"),
]
RESTORE_APP_SHA256 = "d402bb745df377da24d7db7eba0989857977693e1f1cdc6027a3e5f84fde1565"
RUN_DIR = ROOT / "experiments/sdr_integration/rf_benchmark/s2_e14_2026-12-24"
RAW_ROOT = ROOT / "tmp/s2_rf_2026-12-24"


def build_manifest(
    run_id: str,
    center_mhz: int,
    label: str,
    repeat: int,
    info: str,
    start: dict[str, Any],
    port: str,
    metrics: dict[str, float | int],
) -> dict[str, Any]:
    return schema.new_manifest(
        run_id=run_id,
        experiment_id="E14",
        board="S2",
        chip="ESP32-S2",
        firmware={
            "name": "esp-sdr-standalone-s2",
            "info": info,
            "image_sha256": RESTORE_APP_SHA256,
            "sdk": "esp-idf-6.2.0-pin-25fe69f946",
            "source_commit": "3ab3b65bb62f2d9427ee33c2c3b627427e729294",
        },
        transport="usb",
        source={"type": "owned_ap", "calibration_status": "uncalibrated"},
        conditions={
            "center_mhz": center_mhz,
            "label": label,
            "gain_mode": "manual",
            "gain_index": 40,
            "sample_rate_hz": int(start["sample_rate_hz"]),
            "fft_bins": int(start["fft_bins"]),
            "duration_ms": 2000,
        },
        timestamps={"date": DATE, "repeat": repeat, "transport_port": port},
        metrics=metrics,
        raw_evidence={"available": False, "location": None},
        notes=(
            "Relative uncalibrated FFT power codes; manual gain 40; passband |f|<=10 MHz, "
            "stopband 20-35 MHz; 20*log10 in normalized Q15 domain. snr_contrast_codes is "
            "passband_mean_code - noise_floor_code, not calibrated dB SNR. Ambient APs not "
            "excluded. Raw spectrum under ignored tmp/s2_rf_2026-12-24/."
        ),
    )


def run(port: str, repeats: int, ms: int, bins: int, rate_code: int) -> int:
    client = probe.EspSdrClient(port, timeout=3.0)
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    try:
        info = client.command("INFO")
        print(f"INFO: {info}")
        if "S2SDR" not in info:
            raise RuntimeError(f"unexpected INFO: {info!r}")
        gain_reply = client.command("GAIN MANUAL 40")
        print(f"GAIN MANUAL 40 -> {gain_reply}")
        for center_mhz, label in CONDITIONS:
            freq_reply = client.command(f"FREQ {center_mhz}")
            print(f"FREQ {center_mhz} -> {freq_reply}")
            for repeat in range(1, repeats + 1):
                capture = client.spectrum(ms, bins, rate_code)
                metrics = noise.noise_snr_stats(capture)
                raw_dir = RAW_ROOT / f"e14_{label}_{center_mhz}_r{repeat}"
                raw_dir.mkdir(parents=True, exist_ok=True)
                (raw_dir / "run_info.json").write_text(
                    json.dumps(capture, indent=2) + "\n", encoding="utf-8"
                )
                run_id = f"s2_2026-12-24_e14_{label}_{center_mhz}_r{repeat}"
                manifest = build_manifest(
                    run_id, center_mhz, label, repeat, info,
                    capture["start"], port, metrics,
                )
                (RUN_DIR / f"{run_id}.json").write_text(
                    json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
                )
                print(
                    f"  r{repeat}: noise_floor={metrics['noise_floor_code']:.2f} "
                    f"passband={metrics['passband_mean_code']:.2f} "
                    f"snr_contrast={metrics['snr_contrast_codes']:.2f} "
                    f"frames={metrics['frames']} drops={metrics['drops']}"
                )
    finally:
        client.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--ms", type=int, default=2000)
    parser.add_argument("--bins", type=int, default=256)
    parser.add_argument("--rate", type=int, default=0, help="rate code (0=80 MS/s, 1=40, 6=16)")
    args = parser.parse_args(argv)
    return run(args.port, args.repeats, args.ms, args.bins, args.rate)


if __name__ == "__main__":
    raise SystemExit(main())
