#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Reusable R8 multi-service endurance soak runner and offline grader.

LicenseRef-MITNC-1.0, stdlib-only (``pyserial`` imported lazily only for live
mode). Drives repeated 4-service/6-service cycles across ``unified-r9-*`` over
either an auto-managed Flipper dual-CDC bridge (``--port COM5``) or an
already-open UART bridge (``--direct-port COM6``).

Never calls ``power 5v 0`` and always closes the Flipper bridge app cleanly in
``finally:``. Never records SSIDs, BSSIDs, or passphrases (aggregate ``U*``
telemetry only).

Usage:
    python -B tools/run_r8_soak.py --dry-run --minutes 10
    python -B tools/run_r8_soak.py --log tmp/runs/.../soak_transcript.log
    python -B tools/run_r8_soak.py --port COM5 --minutes 10 --out-dir tmp/runs/.../soak_10m
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from test_unified_r2 import _coerce_value  # noqa: E402

RAMP_AMP_MEAN_X100 = 4527
RAMP_AMP_STD_X100 = 2611
DEFAULT_HEAP_DELTA_LIMIT = 4096
DEFAULT_HEAP_MIN_FLOOR = 60000

SOAK_PREFIXES = (
    "UINFO",
    "UMEM",
    "USTATUS",
    "UTX_STATUS",
    "USCHED",
    "UCYCLE3",
    "UCSI",
    "UERR",
)

# Planned workload executed once per soak cycle.
CYCLE_COMMANDS: tuple[tuple[str, float], ...] = (
    ("USCHED policy=edf budget_ms=15000 profile=6service", 24.0),
    ("USCHED policy=ucb budget_ms=15000 profile=4service", 24.0),
    ("UCYCLE3 count=2", 20.0),
    ("UCSI channel=6 ms=1500", 6.0),
)

CHECKPOINT_COMMANDS: tuple[tuple[str, float], ...] = (
    ("UINFO", 1.5),
    ("UMEM", 1.5),
    ("UTX_STATUS", 1.5),
)

BASELINE_COMMANDS: tuple[tuple[str, float], ...] = (
    ("UINFO", 1.5),
    ("UMEM", 1.5),
    ("USTATUS", 1.5),
    ("UTX_STATUS", 1.5),
)


def parse_soak_line(line: str) -> tuple[str, dict[str, Any]] | None:
    """Parse one recognized ``U*`` soak line, ignoring prefixes like ``< ``."""
    text = line.strip()
    if text.startswith("< "):
        text = text[2:].lstrip()
    if not text:
        return None
    parts = text.split()
    cmd = parts[0]
    if cmd not in SOAK_PREFIXES:
        return None
    fields: dict[str, Any] = {}
    for tok in parts[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            # Keep hex/ID fields as raw strings so e.g. boot_id=82e07587 does not coerce to float inf.
            fields[k] = v if k in ("boot_id", "cd0c", "cd0c_last") else _coerce_value(v)
    return cmd, fields


def parse_soak_transcript(lines: list[str]) -> list[tuple[str, dict[str, Any]]]:
    """Parse all recognized soak records from a transcript."""
    out: list[tuple[str, dict[str, Any]]] = []
    for line in lines:
        rec = parse_soak_line(line)
        if rec is not None:
            out.append(rec)
    return out


def _is_ramp_signature(mean_x100: Any, std_x100: Any) -> bool:
    try:
        return int(mean_x100) == RAMP_AMP_MEAN_X100 and int(std_x100) == RAMP_AMP_STD_X100
    except (TypeError, ValueError):
        return False


def _build_checkpoint(
    records: list[tuple[str, dict[str, Any]]],
    *,
    cycle_idx: int,
    elapsed_s: float,
) -> dict[str, Any]:
    uinfo = next((f for c, f in reversed(records) if c == "UINFO"), {})
    umem = next((f for c, f in reversed(records) if c == "UMEM"), {})
    utx = next((f for c, f in reversed(records) if c == "UTX_STATUS"), {})
    return {
        "cycle_idx": cycle_idx,
        "elapsed_s": round(elapsed_s, 3),
        "boot_id": str(uinfo.get("boot_id", "")),
        "heap_int_free": umem.get("heap_int_free"),
        "heap_int_min": umem.get("heap_int_min"),
        "iram_margin": umem.get("iram_margin"),
        "bss_margin": umem.get("bss_margin"),
        "guard_ok": umem.get("guard_ok", uinfo.get("guard_ok")),
        "tx_armed": utx.get("armed"),
    }


@dataclass
class SoakSummary:
    passed: bool
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)


def _record_check(res: SoakSummary, name: str, ok: bool, detail: str = "") -> None:
    res.checks[name] = bool(ok)
    if not ok:
        res.failures.append(f"{name}: {detail}" if detail else name)


def evaluate_soak_transcript(
    lines: list[str],
    *,
    min_cycles: int = 1,
    heap_delta_limit: int = DEFAULT_HEAP_DELTA_LIMIT,
    heap_min_floor: int = DEFAULT_HEAP_MIN_FLOOR,
) -> SoakSummary:
    """Grade an R8 endurance soak transcript (offline or live)."""
    records = parse_soak_transcript(lines)
    res = SoakSummary(passed=False)

    uinfos = [f for c, f in records if c == "UINFO"]
    umems = [f for c, f in records if c == "UMEM"]
    utx_statuses = [f for c, f in records if c == "UTX_STATUS"]
    uscheds = [f for c, f in records if c == "USCHED"]
    ucycle3s = [f for c, f in records if c == "UCYCLE3"]
    ucsis = [f for c, f in records if c == "UCSI"]

    boot_ids = sorted({str(u.get("boot_id")) for u in uinfos if u.get("boot_id")})
    ramp_hits_usched = sum(int(s.get("ramp_hits", 0) or 0) for s in uscheds)
    ramp_hits_ucycle3 = sum(int(s.get("ramp_hits", 0) or 0) for s in ucycle3s)
    ramp_hits_ucsi = sum(
        1
        for s in ucsis
        if s.get("ramp_detected", 0) != 0
        or _is_ramp_signature(s.get("amp_mean_x100"), s.get("amp_std_x100"))
    )
    ramp_hits_total = ramp_hits_usched + ramp_hits_ucycle3 + ramp_hits_ucsi

    guard_failures = sum(
        1
        for c, f in records
        if c in ("UINFO", "UMEM", "USTATUS", "USCHED", "UCYCLE3", "UCSI")
        and "guard_ok" in f
        and f.get("guard_ok") != 1
    )
    usched_failures = sum(1 for s in uscheds if s.get("ok") != 1 or s.get("guard_ok") != 1)
    ucycle3_failures = sum(
        1
        for s in ucycle3s
        if s.get("ok") != 1 or s.get("guard_ok") != 1 or int(s.get("ramp_hits", 0) or 0) != 0
    )
    ucsi_failures = sum(
        1
        for s in ucsis
        if s.get("ok") != 1
        or s.get("guard_ok") != 1
        or s.get("ramp_detected", 0) != 0
        or _is_ramp_signature(s.get("amp_mean_x100"), s.get("amp_std_x100"))
    )
    tx_always_disarmed = bool(utx_statuses) and all(s.get("armed") == 0 for s in utx_statuses)

    heap_frees = [int(m["heap_int_free"]) for m in umems if m.get("heap_int_free") is not None]
    heap_mins = [int(m["heap_int_min"]) for m in umems if m.get("heap_int_min") is not None]
    bss_margins = [int(m["bss_margin"]) for m in umems if m.get("bss_margin") is not None]
    iram_margins = [int(m["iram_margin"]) for m in umems if m.get("iram_margin") is not None]

    # Compare end heap against post-warmup baseline (index 1 when >=2 samples exist).
    if len(heap_frees) >= 2:
        heap_baseline = heap_frees[1] if len(heap_frees) >= 3 else heap_frees[0]
        heap_net_delta = heap_frees[-1] - heap_baseline
    elif len(heap_frees) == 1:
        heap_baseline = heap_frees[0]
        heap_net_delta = 0
    else:
        heap_baseline = None
        heap_net_delta = None

    heap_int_min_floor = min(heap_mins) if heap_mins else None
    min_bss_margin = min(bss_margins) if bss_margins else None
    min_iram_margin = min(iram_margins) if iram_margins else None

    completed_cycles = min(len(ucycle3s), len(ucsis), len(uscheds) // 2) if (ucycle3s or ucsis or uscheds) else 0

    _record_check(
        res,
        "single_boot_id",
        len(boot_ids) == 1,
        f"boot_ids={boot_ids}",
    )
    _record_check(
        res,
        "min_cycles_completed",
        completed_cycles >= min_cycles,
        f"completed_cycles={completed_cycles} required>={min_cycles}",
    )
    _record_check(
        res,
        "ramp_hits_zero",
        ramp_hits_total == 0,
        f"ramp_hits_total={ramp_hits_total}",
    )
    _record_check(
        res,
        "guard_ok_all",
        guard_failures == 0 and bool(umems),
        f"guard_failures={guard_failures} umem_count={len(umems)}",
    )
    _record_check(
        res,
        "usched_ok_all",
        bool(uscheds) and usched_failures == 0,
        f"usched_count={len(uscheds)} failures={usched_failures}",
    )
    _record_check(
        res,
        "ucycle3_ok_all",
        bool(ucycle3s) and ucycle3_failures == 0,
        f"ucycle3_count={len(ucycle3s)} failures={ucycle3_failures}",
    )
    _record_check(
        res,
        "ucsi_ok_all",
        bool(ucsis) and ucsi_failures == 0,
        f"ucsi_count={len(ucsis)} failures={ucsi_failures}",
    )
    _record_check(
        res,
        "tx_always_disarmed",
        tx_always_disarmed,
        f"utx_status_count={len(utx_statuses)} armed_seen={sum(1 for s in utx_statuses if s.get('armed') != 0)}",
    )
    _record_check(
        res,
        "heap_net_delta_bounded",
        heap_net_delta is not None and abs(heap_net_delta) <= heap_delta_limit,
        f"heap_net_delta={heap_net_delta} limit=+-{heap_delta_limit}",
    )
    _record_check(
        res,
        "heap_int_min_floor_ok",
        heap_int_min_floor is not None and heap_int_min_floor >= heap_min_floor,
        f"heap_int_min_floor={heap_int_min_floor} required>={heap_min_floor}",
    )
    _record_check(
        res,
        "bss_margin_positive",
        min_bss_margin is not None and min_bss_margin > 0,
        f"min_bss_margin={min_bss_margin}",
    )
    _record_check(
        res,
        "iram_margin_positive",
        min_iram_margin is not None and min_iram_margin > 0,
        f"min_iram_margin={min_iram_margin}",
    )

    res.metrics = {
        "records": len(records),
        "boot_ids": boot_ids,
        "completed_cycles": completed_cycles,
        "usched_count": len(uscheds),
        "usched_failures": usched_failures,
        "ucycle3_count": len(ucycle3s),
        "ucycle3_failures": ucycle3_failures,
        "ucsi_count": len(ucsis),
        "ucsi_failures": ucsi_failures,
        "ramp_hits_total": ramp_hits_total,
        "guard_failures": guard_failures,
        "tx_always_disarmed": tx_always_disarmed,
        "heap_baseline": heap_baseline,
        "heap_end": heap_frees[-1] if heap_frees else None,
        "heap_net_delta": heap_net_delta,
        "heap_int_min_floor": heap_int_min_floor,
        "bss_margin_min": min_bss_margin,
        "iram_margin_min": min_iram_margin,
        "umem_count": len(umems),
        "utx_status_count": len(utx_statuses),
    }
    res.passed = not res.failures
    return res


def _send_and_collect(
    ser: Any,
    cmd: str,
    timeout_s: float,
    log_fh: Any,
    *,
    expect_prefixes: tuple[str, ...] = (),
) -> list[str]:
    """Write ``cmd`` to UART, flush lines to ``log_fh``, return collected lines."""
    log_fh.write(f"> {cmd}\n")
    log_fh.flush()
    ser.write((cmd + "\r\n").encode("ascii"))
    ser.flush()

    deadline = time.monotonic() + timeout_s
    lines: list[str] = []
    quiet_after = 0.0
    while time.monotonic() < deadline:
        raw = ser.readline()
        if not raw:
            if quiet_after and time.monotonic() >= quiet_after:
                break
            continue
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            continue
        lines.append(text)
        log_fh.write(f"  < {text}\n")
        log_fh.flush()
        if expect_prefixes and any(text.startswith(p) for p in expect_prefixes):
            quiet_after = time.monotonic() + 0.3
    return lines


def _run_soak_on_serial(
    serial_port: str,
    baud: int,
    minutes: float,
    out_dir: Path,
    *,
    disarm_before_soak: bool = True,
    restore_auto: bool = False,
) -> SoakSummary:
    """Execute the timed R8 multi-service soak over an open UART port."""
    import serial  # type: ignore[import-not-found]

    out_dir.mkdir(parents=True, exist_ok=True)
    transcript_path = out_dir / "soak_transcript.log"
    checkpoints_path = out_dir / "soak_checkpoints.jsonl"
    summary_path = out_dir / "soak_summary.json"

    target_s = max(0.0, minutes * 60.0)
    t_start = time.monotonic()
    all_lines: list[str] = []
    disarmed_auto = False

    with (
        serial.Serial(serial_port, baud, timeout=0.25) as ser,
        transcript_path.open("w", encoding="utf-8") as log_fh,
        checkpoints_path.open("w", encoding="utf-8") as cp_fh,
    ):
        ser.write(b"\r\n")
        ser.flush()
        time.sleep(0.25)
        ser.reset_input_buffer()

        if disarm_before_soak:
            pre_tx = _send_and_collect(ser, "UTX_STATUS", 1.5, log_fh, expect_prefixes=("UTX_STATUS",))
            pre_recs = parse_soak_transcript(pre_tx)
            if any(c == "UTX_STATUS" and f.get("armed") == 1 for c, f in pre_recs):
                disarmed_auto = True
                _send_and_collect(ser, "UTX_DISARM", 1.5, log_fh, expect_prefixes=("UTX_DISARM",))

        # Baseline checkpoint (after optional auto-disarm so tx_always_disarmed holds).
        base_lines: list[str] = []
        for cmd, tout in BASELINE_COMMANDS:
            prefix = (cmd.split()[0],)
            got = _send_and_collect(ser, cmd, tout, log_fh, expect_prefixes=prefix)
            base_lines.extend(got)
            all_lines.extend(got)
        cp = _build_checkpoint(
            parse_soak_transcript(base_lines),
            cycle_idx=0,
            elapsed_s=time.monotonic() - t_start,
        )
        cp_fh.write(json.dumps(cp) + "\n")
        cp_fh.flush()

        cycle_idx = 0
        while (time.monotonic() - t_start) < target_s:
            cycle_idx += 1
            for cmd, tout in CYCLE_COMMANDS:
                prefix = (cmd.split()[0],)
                got = _send_and_collect(ser, cmd, tout, log_fh, expect_prefixes=prefix)
                all_lines.extend(got)
            cp_lines: list[str] = []
            for cmd, tout in CHECKPOINT_COMMANDS:
                prefix = (cmd.split()[0],)
                got = _send_and_collect(ser, cmd, tout, log_fh, expect_prefixes=prefix)
                cp_lines.extend(got)
                all_lines.extend(got)
            cp = _build_checkpoint(
                parse_soak_transcript(cp_lines),
                cycle_idx=cycle_idx,
                elapsed_s=time.monotonic() - t_start,
            )
            cp_fh.write(json.dumps(cp) + "\n")
            cp_fh.flush()

        if restore_auto and disarmed_auto:
            _send_and_collect(ser, "UTX_ARM confirm=1 auto=1", 1.5, log_fh, expect_prefixes=("UTX_ARM",))

    summary = evaluate_soak_transcript(all_lines, min_cycles=1)
    summary.metrics["elapsed_s"] = round(time.monotonic() - t_start, 3)
    summary.metrics["target_minutes"] = minutes
    summary.metrics["disarmed_before_soak"] = disarmed_auto
    summary_path.write_text(json.dumps(asdict(summary), indent=2) + "\n", encoding="utf-8")
    return summary


def run_live_soak(
    *,
    port: str | None,
    direct_port: str | None,
    baud: int,
    minutes: float,
    out_dir: Path,
    disarm_before_soak: bool = True,
    restore_auto: bool = False,
) -> SoakSummary:
    """Manage Flipper dual-CDC bridge if needed and run the live soak."""
    if direct_port:
        return _run_soak_on_serial(
            direct_port,
            baud,
            minutes,
            out_dir,
            disarm_before_soak=disarm_before_soak,
            restore_auto=restore_auto,
        )

    import flash_s3_via_flipper as fs3  # noqa: E402

    ch343 = fs3.detect_ch343_ports()
    if ch343:
        raise RuntimeError(
            f"Refusing Flipper bridge soak while CH343 S3 USB port(s) attached: {ch343}"
        )

    st = fs3.reopen_control_storage(port=port)
    opened_bridge = False
    try:
        fs3.send_cli(st, f'loader open "{fs3.FAP_PATH}" bridge=1,baud={baud}')
        opened_bridge = True
        fs3._safe_stop_storage(st)
        st = None
        cdc1 = fs3.wait_for_cdc1(timeout_s=10.0)
        return _run_soak_on_serial(
            cdc1,
            baud,
            minutes,
            out_dir,
            disarm_before_soak=disarm_before_soak,
            restore_auto=restore_auto,
        )
    finally:
        if opened_bridge:
            try:
                if st is None:
                    st = fs3.reopen_control_storage(port=port)
                fs3.send_cli(st, "loader close")
            except Exception:
                pass
        if st is not None:
            fs3._safe_stop_storage(st)


def format_dry_run(minutes: float, port: str | None, direct_port: str | None, out_dir: Path) -> str:
    est_cycle_s = 15.0 + 15.0 + 6.0 + 1.8 + 1.0
    est_cycles = max(1, int((minutes * 60.0) // est_cycle_s))
    mode = f"direct-port={direct_port}" if direct_port else f"flipper-bridge={port or 'auto'}"
    lines = [
        f"[dry-run] R8 multi-service endurance soak ({minutes:g} min, {mode})",
        f"[dry-run] Estimated cycles: ~{est_cycles} (~{est_cycle_s:.1f}s/cycle)",
        f"[dry-run] Output dir: {out_dir}",
        "[dry-run] Baseline: " + ", ".join(c for c, _ in BASELINE_COMMANDS),
        "[dry-run] Per-cycle workload:",
    ]
    for cmd, tout in CYCLE_COMMANDS:
        lines.append(f"  - {cmd}  (timeout {tout:.0f}s)")
    lines.append("[dry-run] Checkpoint: " + ", ".join(c for c, _ in CHECKPOINT_COMMANDS))
    lines.append("[dry-run] Note: never calls `power 5v 0`; closes Flipper app cleanly in finally.")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="R8 multi-service endurance soak runner & grader.")
    ap.add_argument("--port", default="COM5", help="Flipper control port (default: COM5).")
    ap.add_argument("--direct-port", help="Already-open UART bridge port (e.g. COM6).")
    ap.add_argument("--baud", type=int, default=115200, help="UART baud rate (default: 115200).")
    ap.add_argument("--minutes", type=float, default=10.0, help="Soak duration in minutes (default: 10).")
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=Path("tmp/runs/2026-12-s3-unified/r8_soak"),
        help="Output directory for soak_transcript.log, soak_checkpoints.jsonl, soak_summary.json.",
    )
    ap.add_argument("--log", type=Path, help="Offline transcript log to grade instead of running live.")
    ap.add_argument("--min-cycles", type=int, default=1, help="Minimum cycles required when grading.")
    ap.add_argument("--dry-run", action="store_true", help="Print planned workload and exit 0.")
    ap.add_argument(
        "--disarm-before-soak",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Auto-issue UTX_DISARM before passive soak if armed=1 (default: true).",
    )
    ap.add_argument(
        "--restore-auto",
        action="store_true",
        help="Restore UTX_ARM confirm=1 auto=1 at end if soak disarmed an auto-armed Lab build.",
    )
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.dry_run:
        print(format_dry_run(args.minutes, args.port, args.direct_port, args.out_dir))
        return 0

    if args.log is not None:
        lines = args.log.read_text(encoding="utf-8", errors="replace").splitlines()
        summary = evaluate_soak_transcript(lines, min_cycles=args.min_cycles)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "soak_summary.json").write_text(
            json.dumps(asdict(summary), indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(asdict(summary), indent=2))
        return 0 if summary.passed else 1

    summary = run_live_soak(
        port=args.port,
        direct_port=args.direct_port,
        baud=args.baud,
        minutes=args.minutes,
        out_dir=args.out_dir,
        disarm_before_soak=args.disarm_before_soak,
        restore_auto=args.restore_auto,
    )
    print(json.dumps(asdict(summary), indent=2))
    return 0 if summary.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
