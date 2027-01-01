#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Unified CLI for Space Observatory P0 Receiver Diagnostics (R01-R09),
Clean-Room BLE 1M GFSK Raw-IQ Decoding (SO-02), Per-Burst UTC Clock Verification
(SO-03), and Sprint 6 WP2 Sampling Phase Efficiency.

Supports three acquisition sources:
- ``--source mock``: Deterministic offline synthetic suite (zero COM port I/O).
- ``--source replay``: Offline replay of saved ``.json`` + ``.iq8`` capture bundles.
- ``--source live``: Receive-only ESP32-S3 capture via ``tools/s3_iq_capture.py``
  (lazy ``pyserial`` import, guaranteed ``IDLE`` + ``115200`` teardown).

Examples:
    python -B tools/run_receiver_diagnostics.py --selftest
    python -B tools/run_receiver_diagnostics.py --source mock --tests all --out-dir private/rx_diag
    python -B tools/run_receiver_diagnostics.py --source replay --replay-path private/iq/cap.json --tests R01,R02,R07,R08
    python -B tools/run_receiver_diagnostics.py --source live --port COM12 --tests R01,R02,R03,R04,R05,R07,R08
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_DIR = ROOT / "analysis"
TOOLS_DIR = Path(__file__).resolve().parent
for _p in (ANALYSIS_DIR, TOOLS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import receiver_diagnostics as rxdiag  # noqa: E402
import s3_iq_capture as s3cap  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="run_receiver_diagnostics.py",
        description="Run FlipperGotchi Space Observatory P0 (R01-R09, BLE 1M GFSK, UTC clock, WP2) diagnostics.",
    )
    ap.add_argument(
        "--source",
        choices=("mock", "replay", "live"),
        default="mock",
        help="Input source: mock (synthetic offline), replay (.json/.iq8), or live (ESP32-S3 COM port).",
    )
    ap.add_argument(
        "--port",
        default=None,
        help="ESP32-S3 COM port for --source live (e.g. COM12; never touched in mock/replay/selftest).",
    )
    ap.add_argument(
        "--transport",
        choices=s3cap.ALLOWED_TRANSPORTS,
        default=s3cap.TRANSPORT_AUTO,
        help="Console/IQ transport for --source live (auto, uart0, usb_jtag).",
    )
    ap.add_argument(
        "--baud",
        type=int,
        choices=s3cap.ALLOWED_BAUDS,
        default=s3cap.DEFAULT_INIT_BAUD,
        help="UART0 capture baud rate for --source live (115200 or 1000000; skipped on usb_jtag).",
    )
    ap.add_argument(
        "--replay-path",
        action="append",
        default=[],
        help="Capture .json/.iq8 file or directory for --source replay (may be repeated).",
    )
    ap.add_argument(
        "--tests",
        default="all",
        help="Comma-separated test IDs (R01..R09, WP2) or 'all' (default: all).",
    )
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory for receiver_diagnostics_report.json and .md.",
    )
    ap.add_argument(
        "--no-write",
        action="store_true",
        help="Do not write report files to disk (stdout only).",
    )
    ap.add_argument(
        "--crosscheck-upstream",
        action="store_true",
        help="Opt-in black-box BLE subprocess cross-check against external --upstream-dir (skips if absent).",
    )
    ap.add_argument(
        "--upstream-dir",
        type=Path,
        default=rxdiag.DEFAULT_SPACE_OBS_DIR,
        help="Optional external space-observatory checkout directory for black-box BLE cross-check.",
    )
    ap.add_argument("--seed", type=int, default=2026, help="Deterministic RNG seed for --source mock / --selftest.")
    ap.add_argument(
        "--selftest",
        action="store_true",
        help="Run offline deterministic self-test across R01-R09, BLE 1M GFSK, UTC clock, and WP2.",
    )
    ap.add_argument(
        "--long-term-duration-s",
        type=float,
        default=0.0,
        help="Run D02 single-process multi-band long-term RX characterization campaign when > 0 (e.g. 900 or 43200).",
    )
    ap.add_argument(
        "--long-term-interval-s",
        type=float,
        default=60.0,
        help="Cycle interval in seconds for --long-term-duration-s (default: 60).",
    )
    ap.add_argument(
        "--long-term-max-cycles",
        type=int,
        default=None,
        help="Optional cycle cap for --long-term-duration-s.",
    )
    ap.add_argument(
        "--long-term-max-disk-mb",
        type=float,
        default=2048.0,
        help="Disk budget in MiB for --long-term-duration-s.",
    )
    ap.add_argument(
        "--crosscheck-cellular-iq8",
        type=Path,
        default=None,
        help="Opt-in D03 black-box cellular cross-check on a saved .iq8 file.",
    )
    ap.add_argument(
        "--crosscheck-freq-mhz",
        type=float,
        default=2140.0,
        help="Center frequency in MHz for --crosscheck-cellular-iq8.",
    )
    ap.add_argument(
        "--crosscheck-ppm",
        type=float,
        default=-4.5,
        help="Crystal offset ppm for --crosscheck-cellular-iq8.",
    )
    ap.add_argument("--json", action="store_true", help="Print full JSON report to stdout.")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.selftest:
        report = rxdiag.run_selftest(seed=args.seed)
        if args.out_dir is not None and not args.no_write:
            written = rxdiag.write_diagnostics_report(report, args.out_dir)
            report["written_files"] = {k: str(v) for k, v in written.items()}
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(rxdiag.render_diagnostics_markdown(report))
        return 0 if report["overall_status"] == "PASS" else 1

    if args.crosscheck_cellular_iq8 is not None:
        xc = rxdiag.crosscheck_cellular_with_space_observatory(
            args.crosscheck_cellular_iq8,
            args.crosscheck_freq_mhz,
            ppm=args.crosscheck_ppm,
            upstream_dir=args.upstream_dir,
        )
        print(json.dumps(xc, indent=2))
        return 0 if xc["status"] != "error_input_missing" else 1

    if args.long_term_duration_s and args.long_term_duration_s > 0.0:
        out_dir_lt = args.out_dir
        if out_dir_lt is None:
            stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%SZ")
            out_dir_lt = ROOT / "private" / "d02_long_term_rx" / f"{args.source}_{stamp}"
        rep_lt = rxdiag.run_long_term_receiver_campaign(
            source=args.source,
            out_dir=out_dir_lt,
            port=args.port,
            transport=args.transport,
            duration_s=args.long_term_duration_s,
            interval_s=args.long_term_interval_s,
            max_cycles=args.long_term_max_cycles,
            max_disk_mb=args.long_term_max_disk_mb,
            seed=args.seed,
        )
        if args.json:
            print(json.dumps(rep_lt, indent=2))
        else:
            print((Path(out_dir_lt) / "long_term_rx_report.md").read_text(encoding="utf-8"))
        return 0

    if args.source == "live" and not args.port:
        print("error: --port is required when --source live", file=sys.stderr)
        return 2
    if args.source == "replay" and not args.replay_path:
        print("error: --replay-path is required when --source replay", file=sys.stderr)
        return 2

    report = rxdiag.run_receiver_diagnostics_suite(
        source=args.source,
        tests=args.tests,
        port=args.port,
        transport=args.transport,
        baud=args.baud,
        replay_paths=args.replay_path,
        seed=args.seed,
        crosscheck_upstream=args.crosscheck_upstream,
        upstream_dir=args.upstream_dir,
    )

    if not args.no_write:
        out_dir = args.out_dir
        if out_dir is None:
            stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%SZ")
            out_dir = ROOT / "private" / "receiver_diagnostics" / f"{args.source}_{stamp}"
        written = rxdiag.write_diagnostics_report(report, out_dir)
        report["written_files"] = {k: str(v) for k, v in written.items()}

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(rxdiag.render_diagnostics_markdown(report))
        if "written_files" in report:
            print(f"Wrote JSON:     {report['written_files']['json']}")
            print(f"Wrote Markdown: {report['written_files']['markdown']}")

    return 0 if report["overall_status"] != "FAIL" else 1


if __name__ == "__main__":
    raise SystemExit(main())
