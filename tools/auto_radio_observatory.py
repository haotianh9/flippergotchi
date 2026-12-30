#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""CLI entry point for the FlipperGotchi Automated Radio Observatory (WP2).

Runs the unified 7-step automated radio observation workflow across three
explicit sources:

- ``--source mock``: Deterministic synthetic radio backend (LTE/NR carriers +
  AWGN + ESP32-S3 40 MHz clock harmonics + optional failure injection).
- ``--source replay``: Offline replayer for existing ``.iq8`` + ``.json``
  single-burst, multi-burst, directory, or manifest bundles (strictly isolated
  per-burst slicing).
- ``--source live``: Real ESP32-S3 UART0 / Flipper bridge capture via
  ``tools/s3_iq_capture.py`` with lazy ``pyserial`` import and guaranteed
  ``rf_owner=IDLE``, ``armed=0``, and ``UBAUD=115200`` teardown.

Offline ``mock`` and ``replay`` modes never import ``pyserial`` and never touch
COM ports. Default outputs go to gitignored ``private/observatory/`` unless
``--out-dir`` is specified.

Examples:
    python -B tools/auto_radio_observatory.py --source mock --band eu_band1 --bursts 3
    python -B tools/auto_radio_observatory.py --source mock --band eu_band7 --dry-run
    python -B tools/auto_radio_observatory.py --source replay --replay-path private/iq/band1.json
    python -B tools/auto_radio_observatory.py --source live --port COM9 --band eu_band1 --baud 1000000
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_DIR = ROOT / "analysis"
TOOLS_DIR = Path(__file__).resolve().parent
for _p in (ANALYSIS_DIR, TOOLS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import observatory_pipeline as obs  # noqa: E402
import s3_iq_capture as s3cap  # noqa: E402


def _parse_gain_arg(raw: str) -> str | int:
    text = str(raw).strip().lower()
    if text == "auto":
        return "auto"
    val = int(text, 10)
    if val < 0 or val > s3cap.GAIN_MAX:
        raise argparse.ArgumentTypeError(f"gain must be 'auto' or 0..{s3cap.GAIN_MAX}, got {raw!r}")
    return val


def _parse_gain_list_arg(raw: str) -> tuple[str | int, ...]:
    text = str(raw or "").strip()
    if not text:
        return ()
    out: list[str | int] = []
    for part in text.split(","):
        tok = part.strip()
        if not tok:
            continue
        out.append(_parse_gain_arg(tok))
    return tuple(out)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="auto_radio_observatory.py",
        description="FlipperGotchi Automated Radio Observatory acquisition, decoding, and reporting CLI.",
    )
    ap.add_argument(
        "--source",
        choices=("mock", "replay", "live"),
        default="mock",
        help="Acquisition data source: mock (synthetic), replay (offline .iq8/.json), or live (S3 UART).",
    )
    ap.add_argument(
        "--band",
        choices=(*sorted(obs.BAND_PRESETS.keys()), "custom"),
        default=None,
        help="Band preset: eu_band1 (2110-2170 MHz), eu_band7 (2620-2690 MHz), ism_24 (2400-2485 MHz), or custom.",
    )
    ap.add_argument("--start-mhz", type=int, default=None, help="Custom sweep start frequency in MHz (1842..2700).")
    ap.add_argument("--stop-mhz", type=int, default=None, help="Custom sweep stop frequency in MHz (1842..2700).")
    ap.add_argument("--step-mhz", type=int, default=None, help="Sweep step size in MHz.")
    ap.add_argument(
        "--rate",
        type=int,
        choices=obs.SUPPORTED_RATES_MSPS,
        default=16,
        help="SDR sample rate in MS/s (16, 40, or 80; Stage 4 LTE/NR decoders use 16 MS/s).",
    )
    ap.add_argument(
        "--sweep-samples",
        type=int,
        default=4096,
        help=f"IQ samples per sweep center ({obs.SUPPORTED_MIN_SAMPLES}..{obs.SUPPORTED_MAX_SAMPLES}, default: 4096).",
    )
    ap.add_argument(
        "--capture-samples",
        type=int,
        default=obs.SUPPORTED_MAX_SAMPLES,
        help=f"IQ samples per candidate capture burst ({obs.SUPPORTED_MIN_SAMPLES}..{obs.SUPPORTED_MAX_SAMPLES}, default: 16380).",
    )
    ap.add_argument(
        "--bursts",
        "-k",
        type=int,
        default=obs.DEFAULT_BURSTS_PER_CANDIDATE,
        help=(
            f"Initial IQ snapshots (K) per selected candidate frequency "
            f"({s3cap.BURSTS_MIN}..{s3cap.BATCH_BURSTS_MAX}, default: {obs.DEFAULT_BURSTS_PER_CANDIDATE})."
        ),
    )
    ap.add_argument(
        "--escalate-bursts",
        type=int,
        default=obs.DEFAULT_ESCALATE_BURSTS,
        help=(
            f"Target total bursts per candidate when adaptive escalation triggers "
            f"(0..{s3cap.BATCH_BURSTS_MAX}, default: {obs.DEFAULT_ESCALATE_BURSTS})."
        ),
    )
    ap.add_argument(
        "--escalate-on",
        choices=obs.ALLOWED_ESCALATE_ON,
        default=obs.DEFAULT_ESCALATE_ON,
        help="Adaptive burst escalation trigger on initial batch: pss, pci, snr, or none (default: pss).",
    )
    ap.add_argument(
        "--escalate-snr-db",
        type=float,
        default=8.0,
        help="SNR threshold in dB when --escalate-on snr is active (default: 8.0).",
    )
    ap.add_argument("--max-candidates", type=int, default=3, help="Maximum candidate carriers to capture (default: 3).")
    ap.add_argument("--gain", type=_parse_gain_arg, default="auto", help="AGC 'auto' or manual gain code 0..82.")
    ap.add_argument("--fft-size", type=int, default=256, help="Welch FFT size (power of two >= 64, default: 256).")
    ap.add_argument("--max-cfo-hz", type=float, default=60_000.0, help="Stage 4 wide-CFO search bound in Hz (default: 60000).")
    ap.add_argument("--no-lte", action="store_true", help="Disable WP3 hardened LTE PSS/SSS/MIB decoding.")
    ap.add_argument("--no-nr", action="store_true", help="Disable WP3 hardened 5G NR PSS/SSS/MIB decoding.")
    ap.add_argument("--no-mib", action="store_true", help="Skip PBCH/MIB decoding after PCI sync.")
    ap.add_argument(
        "--target-motion",
        choices=obs.ALLOWED_TARGET_MOTIONS,
        default="static_terrestrial",
        help="Physical CFO target motion assumption for XTAL attribution (default: static_terrestrial).",
    )
    ap.add_argument(
        "--known-doppler-hz",
        type=float,
        default=None,
        help="Known/compensated Doppler shift in Hz for physical CFO attribution (optional).",
    )
    ap.add_argument(
        "--carrier-center-offset-hz",
        type=float,
        default=0.0,
        help="Known nominal carrier center offset from integer tune frequency in Hz (default: 0.0).",
    )
    ap.add_argument(
        "--carrier-center-uncertainty-hz",
        type=float,
        default=0.0,
        help="Unverified nominal carrier center uncertainty in Hz (default: 0.0).",
    )
    ap.add_argument(
        "--cycles",
        type=int,
        default=None,
        help="Number of observation cycles to execute (default: 1, or 0/continuous when --duration-s is set).",
    )
    ap.add_argument(
        "--interval-s",
        type=float,
        default=0.0,
        help="Wait interval in seconds between consecutive observation cycles (default: 0.0).",
    )
    # Decoupled decode & bounded queue options
    ap.add_argument(
        "--decode-mode",
        choices=obs.ALLOWED_DECODE_MODES,
        default=None,
        help=(
            "Decode execution mode: inline, async_process, async_thread, or capture_only "
            "(default: async_process for live, multi-cycle, or budget-bounded runs; inline for single-cycle offline)."
        ),
    )
    ap.add_argument(
        "--decode-queue-max",
        type=int,
        default=obs.DEFAULT_DECODE_QUEUE_MAX,
        help=f"Maximum bounded segment decode queue depth (default: {obs.DEFAULT_DECODE_QUEUE_MAX}).",
    )
    ap.add_argument(
        "--decode-backpressure-wait-s",
        type=float,
        default=obs.DEFAULT_DECODE_BACKPRESSURE_WAIT_S,
        help="Max wait in seconds when decode queue is full before deferring segment to disk (default: 0.05).",
    )
    # Segmented crash-safe long-run budgets
    ap.add_argument(
        "--duration-s",
        type=float,
        default=None,
        help="Maximum wall-clock acquisition duration budget in seconds (clean stop + teardown).",
    )
    ap.add_argument(
        "--max-disk-mb",
        type=float,
        default=None,
        help="Maximum bundle disk budget in MiB (stops cleanly before exceeding budget).",
    )
    ap.add_argument(
        "--segment-bursts",
        type=int,
        default=obs.DEFAULT_SEGMENT_BURSTS,
        help=f"Bursts per crash-safe segment under segments/seg_NNNN/ (default: {obs.DEFAULT_SEGMENT_BURSTS}).",
    )
    # Sampling phase jitter control
    ap.add_argument(
        "--phase-mode",
        choices=obs.ALLOWED_PHASE_MODES,
        default=s3cap.PHASE_MODE_FIXED,
        help="Sampling cadence phase mode: fixed or jitter (randomized dwell to break 5/10/20 ms aliasing).",
    )
    ap.add_argument(
        "--jitter-min-ms",
        type=float,
        default=s3cap.DEFAULT_JITTER_MIN_MS,
        help="Minimum inter-burst/inter-chunk jitter dwell in ms when --phase-mode jitter (default: 0.0).",
    )
    ap.add_argument(
        "--jitter-max-ms",
        type=float,
        default=s3cap.DEFAULT_JITTER_MAX_MS,
        help="Maximum inter-burst/inter-chunk jitter dwell in ms when --phase-mode jitter (default: 20.0).",
    )
    ap.add_argument(
        "--jitter-seed",
        type=int,
        default=None,
        help="Optional deterministic RNG seed for --phase-mode jitter (uses OS randomness when omitted).",
    )
    # Controlled RF experiment metadata (A1-A5) & cross-run comparator
    ap.add_argument("--experiment-id", default="", help="Controlled RF experiment identifier (e.g. A1_window_vs_indoor).")
    ap.add_argument(
        "--env-label",
        choices=obs.ALLOWED_ENV_LABELS,
        default=None,
        help="Experiment A1 environment label: indoor, window, or outdoor.",
    )
    ap.add_argument("--antenna-orientation", default="", help="Experiment A2 antenna orientation label (e.g. vertical, horizontal).")
    ap.add_argument(
        "--gain-list",
        default="",
        help="Experiment A3 comma-separated gain sweep list (e.g. auto,20,40,60).",
    )
    ap.add_argument(
        "--center-shift-mhz",
        type=float,
        default=0.0,
        help="Experiment A4 center-frequency LO shift in MHz for external-vs-spur testing (default: 0.0).",
    )
    ap.add_argument(
        "--enclosure-state",
        choices=obs.ALLOWED_ENCLOSURE_STATES,
        default=None,
        help="Experiment A5 hardware enclosure state: bare or backpack.",
    )
    ap.add_argument(
        "--compare-dirs",
        nargs="+",
        type=Path,
        default=None,
        help="Compare multiple completed observatory run directories (A1-A5) and emit Markdown + JSON tables.",
    )
    ap.add_argument(
        "--compare-out",
        type=Path,
        default=None,
        help="Optional directory to persist comparison_summary.json and comparison_report.md when using --compare-dirs.",
    )
    ap.add_argument(
        "--spur-harmonic-mhz",
        type=float,
        default=obs.DEFAULT_XTAL_HARMONIC_MHZ,
        help="Internal clock harmonic spacing in MHz to filter during candidate selection (default: 40.0; 0 disables).",
    )
    ap.add_argument(
        "--spur-mhz",
        type=float,
        action="append",
        default=[],
        help="Additional known static spur frequency in MHz to exclude (repeatable).",
    )

    # Replay options
    ap.add_argument(
        "--replay-path",
        type=Path,
        default=None,
        help="Path to .json/.iq8 capture, capture directory, or manifest JSON (required for --source replay).",
    )

    # Live UART options
    ap.add_argument("--port", default=None, help="Live ESP32-S3 or Flipper bridge COM port (required for --source live).")
    ap.add_argument(
        "--transport",
        choices=("direct", "flipper-bridge", "usb_jtag"),
        default="direct",
        help="Live UART/USB link type (direct, usb_jtag, or flipper-bridge locked to 115200 baud).",
    )
    ap.add_argument(
        "--baud",
        type=int,
        choices=s3cap.ALLOWED_BAUDS,
        default=s3cap.DEFAULT_INIT_BAUD,
        help="Capture baud rate for --source live direct UART (115200 or 1000000; always reverts to 115200).",
    )
    ap.add_argument(
        "--revert-s",
        type=int,
        default=s3cap.REVERT_DEFAULT_S,
        help=f"S3 UBAUD idle revert timeout in seconds ({s3cap.REVERT_MIN_S}..{s3cap.REVERT_MAX_S}, default: 30).",
    )
    ap.add_argument(
        "--timeout",
        "--deadline-s",
        dest="deadline_s",
        type=float,
        default=None,
        help="Per-capture serial timeout/deadline in seconds (auto-scaled via estimate_capture_timeout_s if omitted).",
    )

    # Mock simulation options
    ap.add_argument("--mock-seed", type=int, default=2026, help="Deterministic seed for --source mock.")
    ap.add_argument(
        "--mock-inject-crc-fail-burst",
        type=int,
        default=None,
        help="Inject a CRC32 failure on the N-th (1-based) candidate capture attempt in --source mock.",
    )
    ap.add_argument(
        "--mock-inject-timeout-burst",
        type=int,
        default=None,
        help="Inject a UART timeout on the N-th (1-based) candidate capture attempt in --source mock.",
    )
    ap.add_argument(
        "--mock-no-clock-spurs",
        action="store_true",
        help="Disable synthetic 40 MHz clock harmonic spurs in --source mock.",
    )

    # Output options
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Parent directory for the timestamped observatory bundle (default: private/observatory).",
    )
    ap.add_argument(
        "--exact-out-dir",
        action="store_true",
        help="Write bundle artifacts directly into --out-dir without creating a timestamped child folder.",
    )
    ap.add_argument("--label", default="", help="Optional run label suffix for the bundle directory name.")
    ap.add_argument("--npz", action="store_true", help="Also persist NumPy-compatible .npz archives per burst.")
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON summary to stdout.")
    ap.add_argument("--dry-run", action="store_true", help="Validate configuration and print sweep plan without executing.")
    return ap


def config_from_args(args: argparse.Namespace) -> obs.ObservatoryConfig:
    """Build and validate an ``ObservatoryConfig`` from parsed CLI arguments."""
    rules: list[obs.MockFailureRule] = []
    if args.mock_inject_crc_fail_burst is not None:
        rules.append(
            obs.MockFailureRule(
                stage="capture",
                kind="crc",
                attempt_index=int(args.mock_inject_crc_fail_burst),
                message=f"CLI-injected CRC32 failure on capture attempt #{args.mock_inject_crc_fail_burst}",
            )
        )
    if args.mock_inject_timeout_burst is not None:
        rules.append(
            obs.MockFailureRule(
                stage="capture",
                kind="timeout",
                attempt_index=int(args.mock_inject_timeout_burst),
                message=f"CLI-injected timeout on capture attempt #{args.mock_inject_timeout_burst}",
            )
        )

    eff_cycles = (
        int(args.cycles)
        if args.cycles is not None
        else (0 if (args.duration_s is not None and args.source != "replay") else 1)
    )
    try:
        gain_list = _parse_gain_list_arg(args.gain_list)
    except (argparse.ArgumentTypeError, ValueError) as exc:
        raise ValueError(str(exc)) from exc

    return obs.ObservatoryConfig(
        source=args.source,
        band=args.band,
        start_mhz=args.start_mhz,
        stop_mhz=args.stop_mhz,
        step_mhz=args.step_mhz,
        rate_msps=args.rate,
        sweep_samples=args.sweep_samples,
        capture_samples=args.capture_samples,
        bursts_per_candidate=args.bursts,
        escalate_bursts=args.escalate_bursts,
        escalate_on=args.escalate_on,
        escalate_snr_db=args.escalate_snr_db,
        max_candidates=args.max_candidates,
        gain=args.gain,
        fft_size=args.fft_size,
        max_cfo_hz=args.max_cfo_hz,
        decode_lte=not args.no_lte,
        decode_nr=not args.no_nr,
        decode_mib=not args.no_mib,
        target_motion=args.target_motion,
        known_doppler_hz=args.known_doppler_hz,
        carrier_center_offset_hz=args.carrier_center_offset_hz,
        carrier_center_uncertainty_hz=args.carrier_center_uncertainty_hz,
        cycles=eff_cycles,
        interval_s=args.interval_s,
        decode_mode=args.decode_mode,
        decode_queue_max=args.decode_queue_max,
        decode_backpressure_wait_s=args.decode_backpressure_wait_s,
        duration_s=args.duration_s,
        max_disk_mb=args.max_disk_mb,
        segment_bursts=args.segment_bursts,
        phase_mode=args.phase_mode,
        jitter_min_ms=args.jitter_min_ms,
        jitter_max_ms=args.jitter_max_ms,
        jitter_seed=args.jitter_seed,
        experiment_id=str(args.experiment_id or ""),
        env_label=args.env_label,
        antenna_orientation=str(args.antenna_orientation or ""),
        gain_list=gain_list,
        center_shift_mhz=float(args.center_shift_mhz),
        enclosure_state=args.enclosure_state,
        spur_harmonic_base_mhz=args.spur_harmonic_mhz,
        extra_spur_mhz=tuple(float(v) for v in (args.spur_mhz or [])),
        out_dir=args.out_dir,
        exact_out_dir=bool(args.exact_out_dir),
        run_label=str(args.label or ""),
        write_npz=bool(args.npz),
        port=args.port,
        transport=args.transport,
        capture_baud=args.baud,
        revert_s=args.revert_s,
        deadline_s=args.deadline_s,
        replay_path=args.replay_path,
        mock_seed=args.mock_seed,
        mock_include_clock_spurs=not args.mock_no_clock_spurs,
        mock_failure_rules=tuple(rules),
    )


def _format_human_summary(result: dict[str, Any]) -> str:
    s = result["summary"]
    t = s["totals"]
    cands = s["candidate_selection"]["selected"]
    spurs = s["candidate_selection"]["filtered_spurs"]
    final_dev = s["final_device_state"]
    dp = s.get("decode_pipeline") or {}
    seg = s.get("segmentation") or {}
    lines = [
        f"[observatory] run_id={s['run_id']} source={s['source']} band={s['band_plan']['band']} "
        f"cycles={s.get('cycles_completed', 1)}/{s.get('cycles_target', 1)} "
        f"decode_mode={dp.get('decode_mode', s.get('decode_mode', 'inline'))} "
        f"phase_mode={s.get('phase_mode', 'fixed')}",
        f"[observatory] sweep={s['sweep']['points_captured']}/{s['sweep']['points_requested']} centers, "
        f"selected={len(cands)} candidates ({[c['tune_freq_mhz'] for c in cands]} MHz), "
        f"filtered_spurs={len(spurs)} ({[round(sp['freq_mhz'], 1) for sp in spurs]} MHz)",
        f"[observatory] bursts_captured={t['bursts_captured']} failures={t['failures_count']} "
        f"segments={seg.get('segments_count', 0)} "
        f"q_hw={dp.get('decode_queue_high_water', 0)}/{dp.get('decode_queue_max', 0)} "
        f"bp_waits/def={dp.get('decode_backpressure_waits', 0)}/{dp.get('decode_backpressure_deferred', 0)} "
        f"escalated={t.get('candidates_escalated', 0)} "
        f"notches={t.get('total_notches_applied', 0)} "
        f"eta_capture={t['eta_capture_overall']:.6f} "
        f"lte_pci/mib={t['lte_pci_detected']}/{t['lte_mib_decoded']} "
        f"nr_pci/mib={t['nr_pci_detected']}/{t['nr_mib_decoded']} "
        f"no_decode={t['no_decode_bursts']}",
        f"[observatory] final_state: rf_owner={final_dev.get('rf_owner')} "
        f"armed={final_dev.get('armed')} baud={final_dev.get('baud')} "
        f"disk_mb={seg.get('disk_used_mb', 0.0):.3f} stop_reason={seg.get('budget_stop_reason') or 'none'}",
        f"[observatory] bundle={result['bundle_dir']}",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.compare_dirs:
        try:
            comp = obs.compare_observatory_runs(
                args.compare_dirs,
                out_dir=args.compare_out or args.out_dir,
            )
        except (FileNotFoundError, ValueError, obs.ObservatoryError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            payload = {k: v for k, v in comp.items() if k != "markdown"}
            print(json.dumps(payload, indent=2))
        else:
            print(comp["markdown"])
        return 0

    try:
        cfg = config_from_args(args)
        plan = obs.validate_config(cfg)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        if cfg.source == "live":
            pyserial_ok, pyserial_info = s3cap.check_pyserial_available()
        else:
            pyserial_ok, pyserial_info = None, "not required for offline source"
        eff_transport = s3cap.TRANSPORT_USB_JTAG if cfg.transport == "usb_jtag" else s3cap.TRANSPORT_UART0
        eff_baud = (
            cfg.capture_baud
            if cfg.transport == "direct"
            else s3cap.DEFAULT_INIT_BAUD
        )
        est_init_timeout_s = (
            float(cfg.deadline_s)
            if cfg.deadline_s is not None
            else s3cap.estimate_capture_timeout_s(
                cfg.bursts_per_candidate,
                cfg.capture_samples,
                eff_baud,
                transport=eff_transport,
                phase_mode=cfg.phase_mode,
                jitter_max_ms=cfg.jitter_max_ms if cfg.phase_mode == s3cap.PHASE_MODE_JITTER else 0.0,
            )
        )
        est_esc_timeout_s = (
            float(cfg.deadline_s)
            if cfg.deadline_s is not None
            else s3cap.estimate_capture_timeout_s(
                max(cfg.bursts_per_candidate, cfg.escalate_bursts),
                cfg.capture_samples,
                eff_baud,
                transport=eff_transport,
                phase_mode=cfg.phase_mode,
                jitter_max_ms=cfg.jitter_max_ms if cfg.phase_mode == s3cap.PHASE_MODE_JITTER else 0.0,
            )
        )
        eff_decode_mode = obs.resolve_effective_decode_mode(cfg)
        dry = {
            "dry_run": True,
            "source": cfg.source,
            "band_plan": plan,
            "rate_msps": cfg.rate_msps,
            "sweep_samples": cfg.sweep_samples,
            "capture_samples": cfg.capture_samples,
            "bursts_per_candidate": cfg.bursts_per_candidate,
            "escalate_bursts": cfg.escalate_bursts,
            "escalate_on": cfg.escalate_on,
            "cycles": cfg.cycles,
            "interval_s": cfg.interval_s,
            "decode_mode": eff_decode_mode,
            "decode_queue_max": cfg.decode_queue_max,
            "duration_s": cfg.duration_s,
            "max_disk_mb": cfg.max_disk_mb,
            "segment_bursts": cfg.segment_bursts,
            "phase_mode": cfg.phase_mode,
            "jitter_min_ms": cfg.jitter_min_ms,
            "jitter_max_ms": cfg.jitter_max_ms,
            "experiment_metadata": obs.build_experiment_metadata(cfg),
            "target_motion": cfg.target_motion,
            "estimated_timeout_s": round(est_init_timeout_s, 3),
            "estimated_escalated_timeout_s": round(est_esc_timeout_s, 3),
            "max_candidates": cfg.max_candidates,
            "decode_lte": cfg.decode_lte,
            "decode_nr": cfg.decode_nr,
            "decode_mib": cfg.decode_mib,
            "spur_harmonic_base_mhz": cfg.spur_harmonic_base_mhz,
            "pyserial_available": pyserial_ok,
            "pyserial_info": pyserial_info,
        }
        if args.json:
            print(json.dumps(dry, indent=2))
        else:
            print(
                f"[dry-run] source={cfg.source} band={plan['band']} "
                f"centers={plan['sweep_centers_mhz']} MHz rate={cfg.rate_msps} MS/s "
                f"sweep_samples={cfg.sweep_samples} capture_samples={cfg.capture_samples} "
                f"bursts={cfg.bursts_per_candidate} escalate={cfg.escalate_bursts}({cfg.escalate_on}) "
                f"cycles={cfg.cycles} interval_s={cfg.interval_s} "
                f"decode_mode={eff_decode_mode}(qmax={cfg.decode_queue_max}) "
                f"phase_mode={cfg.phase_mode} seg_bursts={cfg.segment_bursts} "
                f"duration_s={cfg.duration_s} max_disk_mb={cfg.max_disk_mb} "
                f"timeout_s={est_init_timeout_s:.1f} pyserial={pyserial_ok}"
            )
        return 0

    try:
        result = obs.run_observatory_pipeline(cfg)
    except (obs.ObservatoryError, FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result["summary"], indent=2))
    else:
        print(_format_human_summary(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
