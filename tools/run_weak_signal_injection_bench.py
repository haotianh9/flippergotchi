#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""CLI wrapper for D05 offline weak-signal injection benchmark on real S3 background noise.

Loads real ``.iq8`` capture files (or generates deterministic synthetic background
in ``--source mock`` mode), injects known synthetic LEO Doppler tones across an
SNR x burst-count grid, tests UTC uncertainty, multi-satellite separation, and
negative controls, and writes JSON + Markdown reports.

Examples:
    python -B tools/run_weak_signal_injection_bench.py --source mock --out-dir private/d05_mock
    python -B tools/run_weak_signal_injection_bench.py --iq-dir C:/fg/so_hw_runs/so08_tianyan01_live --freq-mhz 2278 --out-dir C:/fg/so_desktop_campaign/d05_sband
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[1]
for _sub in (ROOT / "analysis", ROOT / "tools"):
    if str(_sub) not in sys.path:
        sys.path.insert(0, str(_sub))

import satellite_signal_tracking as sattrk  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402


def load_background_bursts_from_path(
    target: Path,
    *,
    samples_per_burst: int = 16380,
    rate_msps: float = 16.0,
    freq_mhz: float = 2140.0,
    max_bursts: int = 100,
) -> list[sdr.BurstRecord]:
    """Load real ``.iq8`` bursts from a single file or directory of segment files."""
    files: list[Path] = []
    if target.is_file():
        files = [target]
    elif target.is_dir():
        files = sorted(target.rglob("*.iq8"))
    if not files:
        raise FileNotFoundError(f"no .iq8 files found under {target}")

    burst_bytes = int(samples_per_burst) * 2
    out: list[sdr.BurstRecord] = []
    for fpath in files:
        if len(out) >= max_bursts:
            break
        raw = fpath.read_bytes()
        n_b = len(raw) // burst_bytes
        for bi in range(n_b):
            if len(out) >= max_bursts:
                break
            chunk = raw[bi * burst_bytes : (bi + 1) * burst_bytes]
            iq = sdr.iq8_unpack(chunk, negate_q=True)
            idx = len(out)
            out.append(
                sdr.BurstRecord(
                    burst_idx=idx,
                    seq=idx,
                    ts_us=idx * 91_000,
                    capture_us=int(round(1e6 * samples_per_burst / (rate_msps * 1e6))),
                    gap_us=0 if idx == 0 else 90_000,
                    samples=samples_per_burst,
                    crc32=sdr.iq8_crc32_hex(chunk),
                    iq=iq,
                    freq_mhz=freq_mhz,
                    rate_msps=rate_msps,
                )
            )
    if not out:
        raise ValueError(f"no complete {samples_per_burst}-sample IQ8 bursts found under {target}")
    return out


def render_d05_markdown(result: dict) -> str:
    lines = [
        "# D05 Offline Weak-Signal Injection Benchmark (Real S3 Background)",
        "",
        f"- Background bursts: `{result['background_burst_count']}` | Center: `{result['center_freq_hz'] / 1e6:.3f} MHz` | Sample rate: `{result['sample_rate_hz'] / 1e6:.1f} MS/s`",
        f"- FFT size: `{result['fft_size']}` | Bin width: `{result['bin_width_hz']:.1f} Hz` | Pass Doppler span: `{result['doppler_span_hz']:.0f} Hz` (`{result['doppler_bins_spanned']:.2f}` bins)",
        f"- Robust background noise RMS: `{result['estimated_bg_noise_rms_lsb']:.3f} LSB` | Threshold: `z >= {result['z_threshold']:.1f}`",
        f"- Multi-satellite discrimination: `{result['multi_satellite_discrimination']['verdict']}` (`confirmed={result['multi_satellite_discrimination']['confirmed']}`, `delta_bic_null={result['multi_satellite_discrimination']['delta_bic_vs_null']}`, `delta_bic_runner_up={result['multi_satellite_discrimination']['delta_bic_vs_runner_up']}`)",
        f"- Negative controls false attributions: `{result['negative_controls']['false_attribution_count']}/{result['negative_controls']['false_attribution_total']}` (`{result['negative_controls']['false_attribution_rate'] * 100:.1f}%`; bg-only z=`{result['negative_controls']['background_only_z']}`, stationary=`{result['negative_controls']['stationary_tone_verdict']}`, drifting spur=`{result['negative_controls']['drifting_spur_verdict']}`)",
        "",
        "## Minimum Bursts for 100% Detection by Per-Burst SNR",
        "",
        "| Per-Burst SNR | Min `N` (100% hit) |",
        "| --- | ---: |",
    ]
    for k, v in result["min_bursts_for_pd_100"].items():
        lines.append(f"| `{k}` | `{v if v is not None else '>max'}` |")

    lines.extend([
        "",
        "> " + result["method_caveat"],
        "",
    ])
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", choices=("real", "mock"), default="real")
    ap.add_argument("--iq-dir", type=Path, default=None, help="File or directory of real .iq8 bursts.")
    ap.add_argument("--freq-mhz", type=float, default=2278.0)
    ap.add_argument("--rate-msps", type=float, default=16.0)
    ap.add_argument("--samples-per-burst", type=int, default=16380)
    ap.add_argument("--max-bursts", type=int, default=100)
    ap.add_argument("--fft-size", type=int, default=1024)
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.source == "mock":
        t0 = dt.datetime(2027, 1, 1, 10, 0, 0, tzinfo=dt.timezone.utc)
        times = [t0 + dt.timedelta(seconds=i) for i in range(40)]
        bg = sattrk.synthesize_doppler_burst_sequence(
            burst_times_utc=times,
            sample_rate_hz=args.rate_msps * 1e6,
            center_freq_hz=args.freq_mhz * 1e6,
            samples_per_burst=min(args.samples_per_burst, 2048),
            noise_sigma=12.0,
            stationary_tones=((args.freq_mhz * 1e6 + 2_000_000.0, 5.0),),
            quantize_iq8=True,
            seed=2027,
        )
    else:
        if args.iq_dir is None:
            print("error: --iq-dir is required when --source real", file=sys.stderr)
            return 2
        bg = load_background_bursts_from_path(
            args.iq_dir,
            samples_per_burst=args.samples_per_burst,
            rate_msps=args.rate_msps,
            freq_mhz=args.freq_mhz,
            max_bursts=args.max_bursts,
        )

    res = sattrk.run_real_background_injection_benchmark(
        bg,
        args.rate_msps * 1e6,
        args.freq_mhz * 1e6,
        fft_size=args.fft_size,
        trials_per_cell=args.trials,
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    md = render_d05_markdown(res)
    (args.out_dir / "d05_injection_report.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    (args.out_dir / "d05_injection_report.md").write_text(md, encoding="utf-8")
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
