#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Run paired S2 and S3 CAP16 sweeps (E15, E12, E13, E21) plus S2 native-USB 60 s SPEC E21.

Read-only captures over each board's current transport (S2 native USB CDC,
S3 CH343 UART bridge switched to 1 Mbaud for clean CAP16); no flash write.

Experiments covered:
  * E15 gain sweep: GAIN MANUAL 0, 20, 40, 60, 82 at 2437 MHz, 80 MS/s (4096 x 3 bursts)
  * E12 frequency sweep: 2400, 2410, 2420, 2427, 2437, 2447, 2454, 2462, 2472 MHz, gain 40, 80 MS/s
  * E13 sample-rate sweep: 16/40/80 MS/s (rate codes 6/1/0) at 2437 MHz, gain 40
  * E21 stability:
      - S2 + S3 repeated CAP16 bursts over >= 60 s checking CRC32 = 100% and timing jitter
      - S2 native-USB 60 s continuous SPEC stability checking drops/abandoned

All raw IQ payloads and logs stay in memory or under gitignored tmp/; only
sanitized rf-bench-v1 manifests are written under the output directory.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import math
import statistics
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
DEFAULT_OUT = ROOT / "experiments/sdr_integration/rf_benchmark/s3_paired_sdr_sweeps_2026-12-25"

BOARDS = {
    "S2": {
        "chip": "ESP32-S2",
        "image_sha256": "d402bb745df377da24d7db7eba0989857977693e1f1cdc6027a3e5f84fde1565",
    },
    "S3": {
        "chip": "ESP32-S3",
        "image_sha256": "d0b40288c049f69ae9c121b3aaea02a1507d4f7b89431a095c3ad484d29f9a49",
    },
}

E15_GAINS = [0, 20, 40, 60, 82]
E12_CENTERS = [2400, 2410, 2420, 2427, 2437, 2447, 2454, 2462, 2472]
E13_RATES = [
    (16, 6, 4.0, 5.0, 7.5),
    (40, 1, 8.0, 12.0, 18.0),
    (80, 0, 10.0, 20.0, 35.0),
]
SPECTRUM_SAMPLES = 4096
SPECTRUM_BURSTS = 3


def time_domain_stats(bursts: list[list[tuple[int, int]]]) -> dict[str, float | int]:
    """Compute relative uncalibrated time-domain amplitude/saturation stats for CAP16."""
    total = 0
    clipped = 0
    peak = 0
    sum_sq = 0.0
    for burst in bursts:
        for i_val, q_val in burst:
            total += 1
            ai, aq = abs(i_val), abs(q_val)
            if ai > peak:
                peak = ai
            if aq > peak:
                peak = aq
            if ai >= 127 or aq >= 127:
                clipped += 1
            sum_sq += i_val * i_val + q_val * q_val
    rms = math.sqrt(sum_sq / total) if total else 0.0
    mean_power_db = 10.0 * math.log10((sum_sq / total) + 1e-9) if total else 0.0
    return {
        "rms_code": round(rms, 4),
        "peak_abs_code": int(peak),
        "clipped_pct": round(100.0 * clipped / total, 4) if total else 0.0,
        "mean_power_db": round(mean_power_db, 4),
    }


def make_manifest(
    run_id: str,
    experiment_id: str,
    board: str,
    info: str,
    port: str,
    conditions: dict[str, Any],
    metrics: dict[str, float | int],
    notes: str,
    failures: list[str] | None = None,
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
        failures=failures or [],
        notes=notes,
    )


def save_manifest(out_dir: Path, manifest: dict[str, Any]) -> None:
    path = out_dir / f"{manifest['run_id']}.json"
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def open_client(board: str, port: str, initial_baud: int = 2000000) -> tuple[probe.EspSdrClient, int]:
    """Connect to S2 (native USB CDC) or S3 (auto-detect 2M/1M UART, switch to 1 Mbaud).

    Uses a short pyserial read timeout (0.05 s) so `EspSdrClient._fill()`'s
    `read(4096)` does not stall for seconds waiting to fill a 4 KiB buffer;
    overall command deadlines stay inside `EspSdrClient.read_line`/`read_exact`.
    """
    import serial  # hardware-only dependency

    last_exc: Exception | None = None
    bauds = (115200, 2000000) if board == "S2" else (2000000, 1000000, 115200)
    for b in bauds:
        ser = None
        try:
            ser = serial.Serial(port, b, timeout=0.05)
            time.sleep(0.15)
            c = probe.EspSdrClient(port, baud=b, ser=ser, sync=True)
            ser = None  # owned by client now
            if board == "S3" and b != 1000000:
                c.command("BAUD 1000000")
                c.close()
                time.sleep(0.25)
                ser2 = serial.Serial(port, 1000000, timeout=0.05)
                try:
                    c = probe.EspSdrClient(port, baud=1000000, ser=ser2, sync=True)
                except Exception:
                    ser2.close()
                    raise
                return c, 1000000
            return c, b
        except Exception as exc:
            last_exc = exc
            if ser is not None:
                try:
                    ser.close()
                except Exception:
                    pass
            time.sleep(0.15)
    raise RuntimeError(f"Could not connect to {board} on {port}: {last_exc}")


def capture_with_retry(
    client: probe.EspSdrClient, samples: int, rate_code: int, attempts: int = 4
) -> tuple[dict[str, Any], int]:
    """Return (capture_dict, crc_retries)."""
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            return client.capture(samples, rate_code), attempt
        except (ValueError, TimeoutError) as exc:
            last_error = exc
            client.sync()
    raise RuntimeError(f"CAP16 failed after {attempts} attempts: {last_error}")


def run_board_sweeps(
    board: str,
    port: str,
    out_dir: Path,
    e21_duration_s: float = 65.0,
) -> dict[str, Any]:
    client, active_baud = open_client(board, port)
    identity: dict[str, Any] = {"board": board, "port": port, "baud": active_baud}
    try:
        info = client.command("INFO")
        caps = client.command("CAPS")
        limits = client.command("LIMITS?")
        transport = client.command("TRANSPORT?")
        identity.update({"info": info, "caps": caps, "limits": limits, "transport": transport})
        print(f"[{board}] {info} | {transport} | active_baud={active_baud}", flush=True)

        # ---- E15: gain sweep at 2437 MHz, 80 MS/s ----
        client.command("FREQ 2437")
        time.sleep(0.12)
        for gain in E15_GAINS:
            client.command(f"GAIN MANUAL {gain}")
            time.sleep(0.08)
            bursts: list[list[tuple[int, int]]] = []
            retries = 0
            cap_us_list: list[int] = []
            for _ in range(SPECTRUM_BURSTS):
                cap, r = capture_with_retry(client, SPECTRUM_SAMPLES, 0)
                retries += r
                cap_us_list.append(cap["capture_us"])
                bursts.append(probe.decode_cap16(cap["payload"]))
            stats = iq.iq_burst_spectrum(bursts, 80e6)
            td = time_domain_stats(bursts)
            metrics: dict[str, float | int] = {
                "frames": stats["bursts"],
                "crc_retries": retries,
                "capture_us_median": round(statistics.median(cap_us_list), 2),
                "passband_mean_db": stats["passband_mean_db"],
                "stopband_mean_db": stats["stopband_mean_db"],
                "stopband_bin_mad_db": stats["stopband_bin_mad_db"],
                "snr_contrast_db": stats["snr_contrast_db"],
                "contrast_mad_db": stats["contrast_mad_db"],
                "snr_ratio": stats["snr_ratio"],
                **td,
            }
            manifest = make_manifest(
                f"{board.lower()}_{DATE}_e15_gain{gain}",
                "E15",
                board,
                info,
                port,
                {
                    "center_mhz": 2437,
                    "format": "cap16",
                    "rate_code": 0,
                    "sample_rate_hz": 80_000_000,
                    "gain_mode": "manual",
                    "gain_index": gain,
                    "samples": SPECTRUM_SAMPLES,
                    "bursts": SPECTRUM_BURSTS,
                    "fft_bins": SPECTRUM_SAMPLES,
                    "transport_baud": active_baud,
                },
                metrics,
                "CAP16 gain sweep at 2437 MHz, 80 MS/s, 3 bursts x 4096 samples. "
                "Relative uncalibrated log-magnitude codes (NOT dBm or SPEC power codes); "
                "gain index is PHY table entry, not dB.",
            )
            save_manifest(out_dir, manifest)
            print(
                f"[{board}] E15 gain={gain:2d}: pass={stats['passband_mean_db']:5.1f} "
                f"stop={stats['stopband_mean_db']:5.1f} contrast={stats['snr_contrast_db']:5.1f} "
                f"rms={td['rms_code']:5.1f} clip={td['clipped_pct']:5.2f}% retries={retries}",
                flush=True,
            )

        # ---- E12: frequency sweep 2400..2472 MHz at gain 40, 80 MS/s ----
        client.command("GAIN MANUAL 40")
        time.sleep(0.08)
        for center in E12_CENTERS:
            client.command(f"FREQ {center}")
            time.sleep(0.12)
            bursts = []
            retries = 0
            for _ in range(SPECTRUM_BURSTS):
                cap, r = capture_with_retry(client, SPECTRUM_SAMPLES, 0)
                retries += r
                bursts.append(probe.decode_cap16(cap["payload"]))
            stats = iq.iq_burst_spectrum(bursts, 80e6)
            td = time_domain_stats(bursts)
            metrics = {
                "frames": stats["bursts"],
                "crc_retries": retries,
                "passband_mean_db": stats["passband_mean_db"],
                "stopband_mean_db": stats["stopband_mean_db"],
                "stopband_bin_mad_db": stats["stopband_bin_mad_db"],
                "snr_contrast_db": stats["snr_contrast_db"],
                "contrast_mad_db": stats["contrast_mad_db"],
                "snr_ratio": stats["snr_ratio"],
                **td,
            }
            manifest = make_manifest(
                f"{board.lower()}_{DATE}_e12_{center}mhz",
                "E12",
                board,
                info,
                port,
                {
                    "center_mhz": center,
                    "format": "cap16",
                    "rate_code": 0,
                    "sample_rate_hz": 80_000_000,
                    "gain_mode": "manual",
                    "gain_index": 40,
                    "samples": SPECTRUM_SAMPLES,
                    "bursts": SPECTRUM_BURSTS,
                    "fft_bins": SPECTRUM_SAMPLES,
                    "transport_baud": active_baud,
                },
                metrics,
                "CAP16 frequency sweep at manual gain 40, 80 MS/s, 3 bursts x 4096 samples. "
                "Relative uncalibrated log-magnitude codes (NOT dBm or SPEC power codes); "
                "ambient APs not excluded.",
            )
            save_manifest(out_dir, manifest)
            print(
                f"[{board}] E12 {center} MHz: pass={stats['passband_mean_db']:5.1f} "
                f"stop={stats['stopband_mean_db']:5.1f} contrast={stats['snr_contrast_db']:5.1f} "
                f"rms={td['rms_code']:5.1f} retries={retries}",
                flush=True,
            )

        # ---- E13: sample-rate sweep 16/40/80 MS/s at 2437 MHz, gain 40 ----
        client.command("FREQ 2437")
        client.command("GAIN MANUAL 40")
        time.sleep(0.12)
        for rate_ms, rate_code, pb_mhz, sb_lo, sb_hi in E13_RATES:
            bursts = []
            retries = 0
            cap_us_list = []
            for _ in range(SPECTRUM_BURSTS):
                cap, r = capture_with_retry(client, SPECTRUM_SAMPLES, rate_code)
                retries += r
                cap_us_list.append(cap["capture_us"])
                bursts.append(probe.decode_cap16(cap["payload"]))
            stats = iq.iq_burst_spectrum(
                bursts,
                rate_ms * 1e6,
                passband_mhz=pb_mhz,
                stopband_low_mhz=sb_lo,
                stopband_high_mhz=sb_hi,
            )
            td = time_domain_stats(bursts)
            theoretical = SPECTRUM_SAMPLES * 1e6 / (rate_ms * 1e6)
            cap_med = statistics.median(cap_us_list)
            metrics = {
                "frames": stats["bursts"],
                "crc_retries": retries,
                "capture_us_median": round(cap_med, 2),
                "theoretical_us": round(theoretical, 2),
                "overhead_us": round(cap_med - theoretical, 2),
                "passband_mean_db": stats["passband_mean_db"],
                "stopband_mean_db": stats["stopband_mean_db"],
                "stopband_bin_mad_db": stats["stopband_bin_mad_db"],
                "snr_contrast_db": stats["snr_contrast_db"],
                "contrast_mad_db": stats["contrast_mad_db"],
                "snr_ratio": stats["snr_ratio"],
                **td,
            }
            manifest = make_manifest(
                f"{board.lower()}_{DATE}_e13_rate{rate_code}",
                "E13",
                board,
                info,
                port,
                {
                    "center_mhz": 2437,
                    "format": "cap16",
                    "rate_code": rate_code,
                    "rate_ms": rate_ms,
                    "sample_rate_hz": rate_ms * 1_000_000,
                    "gain_mode": "manual",
                    "gain_index": 40,
                    "samples": SPECTRUM_SAMPLES,
                    "bursts": SPECTRUM_BURSTS,
                    "fft_bins": SPECTRUM_SAMPLES,
                    "passband_mhz": pb_mhz,
                    "stopband_low_mhz": sb_lo,
                    "stopband_high_mhz": sb_hi,
                    "transport_baud": active_baud,
                },
                metrics,
                "CAP16 sample-rate sweep at 2437 MHz, manual gain 40, 3 bursts x 4096 samples. "
                "Bands scale with Nyquist span; relative uncalibrated codes.",
            )
            save_manifest(out_dir, manifest)
            print(
                f"[{board}] E13 {rate_ms:2d} MS/s (code {rate_code}): cap={cap_med:.1f} us "
                f"contrast={stats['snr_contrast_db']:5.1f} rms={td['rms_code']:5.1f} retries={retries}",
                flush=True,
            )

        # ---- E21: repeated CAP16 burst stability >= 60 s ----
        client.command("FREQ 2437")
        client.command("GAIN MANUAL 40")
        t0 = time.monotonic()
        end = t0 + e21_duration_s
        attempts_total = 0
        crc_ok = 0
        crc_fail = 0
        other_fail = 0
        cap_us_samples: list[float] = []
        roundtrip_ms_samples: list[float] = []
        while time.monotonic() < end:
            attempts_total += 1
            rt0 = time.monotonic()
            try:
                cap = client.capture(SPECTRUM_SAMPLES, 0)
                rt_ms = (time.monotonic() - rt0) * 1000.0
                crc_ok += 1
                cap_us_samples.append(float(cap["capture_us"]))
                roundtrip_ms_samples.append(rt_ms)
            except ValueError:
                crc_fail += 1
                try:
                    client.sync()
                except Exception:
                    pass
            except Exception:
                other_fail += 1
                try:
                    client.sync()
                except Exception:
                    pass
        elapsed_s = time.monotonic() - t0
        cap_sum = schema.summarize(cap_us_samples)
        rt_sum = schema.summarize(roundtrip_ms_samples)
        crc_rate_pct = 100.0 * crc_ok / max(attempts_total, 1)
        metrics = {
            "attempts": attempts_total,
            "crc_ok": crc_ok,
            "crc_fail": crc_fail,
            "other_fail": other_fail,
            "crc_ok_pct": round(crc_rate_pct, 4),
            "elapsed_s": round(elapsed_s, 3),
            "bursts_per_s": round(crc_ok / max(elapsed_s, 1e-6), 3),
            "capture_us_median": round(cap_sum["median"], 2),
            "capture_us_mad": round(cap_sum["mad"], 2),
            "capture_us_min": round(cap_sum["min"], 2),
            "capture_us_max": round(cap_sum["max"], 2),
            "roundtrip_ms_median": round(rt_sum["median"], 2),
            "roundtrip_ms_mad": round(rt_sum["mad"], 2),
            "roundtrip_ms_min": round(rt_sum["min"], 2),
            "roundtrip_ms_max": round(rt_sum["max"], 2),
        }
        failures = []
        if crc_fail:
            failures.append(f"crc_fail={crc_fail}")
        if other_fail:
            failures.append(f"other_fail={other_fail}")
        manifest = make_manifest(
            f"{board.lower()}_{DATE}_e21_cap16_60s",
            "E21",
            board,
            info,
            port,
            {
                "center_mhz": 2437,
                "format": "cap16",
                "rate_code": 0,
                "sample_rate_hz": 80_000_000,
                "gain_mode": "manual",
                "gain_index": 40,
                "samples": SPECTRUM_SAMPLES,
                "target_duration_s": e21_duration_s,
                "transport_baud": active_baud,
            },
            metrics,
            f"Repeated CAP16 stability test over {elapsed_s:.1f} s (4096 samples, 80 MS/s, gain 40); "
            "checks CRC32 integrity and capture/roundtrip timing jitter.",
            failures=failures,
        )
        save_manifest(out_dir, manifest)
        print(
            f"[{board}] E21 CAP16 {elapsed_s:.1f}s: ok={crc_ok}/{attempts_total} "
            f"({crc_rate_pct:.2f}%), cap_us={cap_sum['median']:.1f}+-{cap_sum['mad']:.1f}, "
            f"rt_ms={rt_sum['median']:.1f}+-{rt_sum['mad']:.1f}",
            flush=True,
        )

        # ---- S2 native-USB 60 s continuous SPEC stability ----
        if board == "S2":
            client.command("FREQ 2437")
            client.command("GAIN MANUAL 40")
            spec_ms = 60_000
            spec = client.spectrum(spec_ms, 256, 6, detector=0)
            end_rec = spec["end"]
            frames = spec["frames"]
            # Compute passband mean across frames (relative uncalibrated codes)
            pb_vals = []
            for f in frames:
                codes = f["power_codes"]
                # At 16 MS/s, 256 bins -> 62.5 kHz/bin; central +-4 MHz -> +-64 bins
                pb = [codes[i] for i in range(256) if (i if i < 128 else i - 256) in range(-64, 65)]
                pb_vals.append(statistics.fmean(pb) / max(f["db_multiplier"], 1))
            elapsed_us = end_rec["elapsed_us"]
            fps = end_rec["frames"] / max(elapsed_us / 1e6, 1e-6)
            coverage_pct = 100.0 * (end_rec["ffts"] * 256) / max(16_000_000 * (elapsed_us / 1e6), 1.0)
            spec_metrics: dict[str, float | int] = {
                "frames": end_rec["frames"],
                "frames_received": len(frames),
                "drops": end_rec["drops"],
                "abandoned": end_rec["abandoned"],
                "ffts": end_rec["ffts"],
                "elapsed_us": elapsed_us,
                "frames_per_s": round(fps, 2),
                "coverage_pct": round(coverage_pct, 4),
                "late_max": end_rec["late_max"],
                "work_max_cycles": end_rec["work_max_cycles"],
                "stopped_by_host": end_rec["stopped_by_host"],
                "passband_mean_code": round(statistics.fmean(pb_vals), 4) if pb_vals else 0.0,
            }
            spec_failures = []
            if end_rec["drops"] != 0:
                spec_failures.append(f"drops={end_rec['drops']}")
            if end_rec["abandoned"] != 0:
                spec_failures.append(f"abandoned={end_rec['abandoned']}")
            manifest = make_manifest(
                f"s2_{DATE}_e21_spec_60s",
                "E21",
                "S2",
                info,
                port,
                {
                    "center_mhz": 2437,
                    "format": "spec",
                    "rate_code": 6,
                    "sample_rate_hz": 16_000_000,
                    "fft_bins": 256,
                    "gain_mode": "manual",
                    "gain_index": 40,
                    "duration_ms": spec_ms,
                    "detector": 0,
                    "transport_baud": active_baud,
                },
                spec_metrics,
                "60 s native-USB continuous SPEC stability check at 16 MS/s, 256 bins, manual gain 40; "
                "all SPC1 frames CRC32-verified; relative uncalibrated codes.",
                failures=spec_failures,
            )
            save_manifest(out_dir, manifest)
            print(
                f"[S2] E21 SPEC 60s: frames={end_rec['frames']} drops={end_rec['drops']} "
                f"abandoned={end_rec['abandoned']} fps={fps:.1f} cov={coverage_pct:.3f}% "
                f"late_max={end_rec['late_max']}",
                flush=True,
            )
    finally:
        client.close()
    return identity


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--s2-port", default="COM11")
    parser.add_argument("--s3-port", default="COM9")
    parser.add_argument("--boards", default="S2,S3")
    parser.add_argument("--e21-duration-s", type=float, default=65.0)
    parser.add_argument("--output-dir", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ports = {"S2": args.s2_port, "S3": args.s3_port}
    board_list = [b.strip() for b in args.boards.split(",") if b.strip()]

    identities: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(board_list)) as pool:
        futs = {
            b: pool.submit(run_board_sweeps, b, ports[b], out_dir, args.e21_duration_s)
            for b in board_list
        }
        for b, fut in futs.items():
            identities.append(fut.result())

    identity_path = out_dir / "identity.json"
    prior = json.loads(identity_path.read_text(encoding="utf-8")) if identity_path.exists() else {}
    by_board = {entry["board"]: entry for entry in prior.get("boards", [])}
    for entry in identities:
        by_board[entry["board"]] = entry
    identity_path.write_text(
        json.dumps(
            {
                "captured_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "boards": list(by_board.values()),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Done. {len(list(out_dir.glob('*.json')))} JSON files in {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
