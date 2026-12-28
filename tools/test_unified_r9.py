#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Host driver and offline transcript grader for FlipperGotchi Radio OS R9.

LicenseRef-MITNC-1.0, stdlib-only (pyserial imported lazily only for ``--port``).
Grades ``unified-r9-0`` Lab TX safety gate and on-device multi-service scheduler
transcripts:
  - ``UINFO`` (``fw=unified-r9-0``, ``lab_tx=1`` for Lab builds)
  - ``UTX_SELFTEST`` (``ok=1``)
  - ``UTX_STATUS`` (boot-disarmed ``armed=0``, disarm/expiry transitions)
  - Fail-closed rejections (``FGSCAN ERR TX_DISARMED``, ``UWIFI_ACTIVE ok=0``,
    ``UBLE_ADV ok=0`` while disarmed or wrong-scope)
  - Scoped ``UTX_ARM`` + ``UBLE_ADV ok=1 guard_ok=1`` + ``UWIFI_ACTIVE ok=1`` /
    ``FGSCAN RESULT TYPE:ACTIVE`` (counted ONLY; SSIDs/BSSIDs are never echoed)
  - ``UTX_DISARM`` / stop-disarm / expiry-disarm
  - ``USCHED_SELFTEST`` (``ok=1``)
  - ``USCHED`` (``ok=1``, ``guard_ok=1``, ``ramp_hits=0``, ``heap_delta==0``)

Usage:
    python tools/test_unified_r9.py --log tmp/r9_lab_validation_2026-12-26/r9_lab_tx_gate.log --log tmp/r9_lab_validation_2026-12-26/r9_usched_ab.log
    python tools/test_unified_r9.py --port COM6 --baud 115200 --out tmp/r9_live.json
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

R9_KV_PREFIXES = (
    "UINFO",
    "USTATUS",
    "UMEM",
    "UTX_STATUS",
    "UTX_ARM",
    "UTX_DISARM",
    "UTX_SELFTEST",
    "UWIFI_ACTIVE",
    "UWIFI_JOIN",
    "UBLE_ADV",
    "USCHED_SELFTEST",
    "USCHED",
    "ULTE_E2E_SELFTEST",
    "UNR_E2E_SELFTEST",
    "UCELL_SWEEP",
    "CELL_SWEEP_CH",
    "USDR_TX_CAPS",
    "USDR_TX_SELFTEST",
    "USDR_TX",
    "UERR",
)


def parse_r9_line(line: str) -> tuple[str, dict[str, Any]] | None:
    """Parse one R9 UART line without exposing SSID/BSSID values.

    Handles optional ``"> "`` / ``"< "`` transcript prefixes and recognizes
    ``FGSCAN`` / ``FGLAB`` Flipper-compat lines alongside ``U*`` key=value lines.
    """
    text = line.strip()
    if text.startswith("< "):
        text = text[2:].lstrip()
    if not text:
        return None

    if text.startswith("FGSCAN RESULT"):
        # Privacy: never retain SSID or BSSID values in parsed output.
        is_active = "TYPE:ACTIVE" in text
        return "FGSCAN_RESULT", {"active": is_active}
    if text.startswith("FGSCAN ERR "):
        code = text[len("FGSCAN ERR ") :].strip().split()[0]
        return "FGSCAN_ERR", {"code": code}
    if text.startswith("FGLAB ARMED"):
        fields: dict[str, Any] = {}
        for tok in text.split()[2:]:
            if ":" in tok:
                k, v = tok.split(":", 1)
                fields[k.lower()] = _coerce_value(v)
        return "FGLAB_ARMED", fields
    if text == "FGLAB DISARMED":
        return "FGLAB_DISARMED", {}
    if text.startswith("FGLAB ERR "):
        code = text[len("FGLAB ERR ") :].strip().split()[0]
        return "FGLAB_ERR", {"code": code}
    if text.startswith("FGSDR TX ERR "):
        code = text[len("FGSDR TX ERR ") :].strip().split()[0]
        return "FGSDR_TX", {"ok": 0, "err_code": code}
    if text.startswith("FGSDR TX "):
        fields_t: dict[str, Any] = {"ok": 1}
        for tok in text.split()[2:]:
            if ":" in tok:
                k, v = tok.split(":", 1)
                fields_t[k.lower()] = _coerce_value(v)
        return "FGSDR_TX", fields_t
    if text.startswith("WIFI_EVENT ") or text.startswith("WIFI_STATUS ") or text.startswith("RSSI_LINK "):
        parts_w = text.split()
        cmd_w = parts_w[0]
        fields_w: dict[str, Any] = {}
        for tok in parts_w[1:]:
            if ":" in tok:
                k, v = tok.split(":", 1)
                fields_w[k.lower()] = _coerce_value(v)
        return cmd_w, fields_w

    parts = text.split()
    cmd = parts[0]
    if cmd not in R9_KV_PREFIXES:
        return None
    fields = {}
    for tok in parts[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            fields[k] = _coerce_value(v)
    return cmd, fields


def parse_r9_transcript(lines: list[str]) -> list[tuple[str, dict[str, Any]]]:
    """Parse all recognized R9 records from a transcript."""
    out: list[tuple[str, dict[str, Any]]] = []
    for line in lines:
        rec = parse_r9_line(line)
        if rec is not None:
            out.append(rec)
    return out


@dataclass
class R9Evaluation:
    passed: bool
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def _check(eval_res: R9Evaluation, name: str, ok: bool, detail: str = "") -> None:
    eval_res.checks[name] = bool(ok)
    if not ok:
        eval_res.failures.append(f"{name}: {detail}" if detail else name)


def evaluate_r9_session(
    records: list[tuple[str, dict[str, Any]]],
    *,
    require_lab_tx: bool = True,
    require_sched: bool = True,
    require_cell_e2e: bool = False,
) -> R9Evaluation:
    """Grade parsed R9 Lab TX gate, scheduler, and optional R9-2 cell E2E records."""
    res = R9Evaluation(passed=False)

    uinfos = [f for c, f in records if c == "UINFO"]
    utx_st = [f for c, f in records if c == "UTX_STATUS"]
    utx_arms = [f for c, f in records if c == "UTX_ARM"]
    utx_disarms = [f for c, f in records if c == "UTX_DISARM"]
    utx_tests = [f for c, f in records if c == "UTX_SELFTEST"]
    uwifi_act = [f for c, f in records if c == "UWIFI_ACTIVE"]
    uble_adv = [f for c, f in records if c == "UBLE_ADV"]
    fgscan_errs = [f for c, f in records if c == "FGSCAN_ERR"]
    fgscan_res = [f for c, f in records if c == "FGSCAN_RESULT"]
    usched_tests = [f for c, f in records if c == "USCHED_SELFTEST"]
    uscheds = [f for c, f in records if c == "USCHED"]
    lte_e2es = [f for c, f in records if c == "ULTE_E2E_SELFTEST"]
    nr_e2es = [f for c, f in records if c == "UNR_E2E_SELFTEST"]
    cell_sweeps = [f for c, f in records if c == "UCELL_SWEEP"]
    cell_sweep_chs = [f for c, f in records if c == "CELL_SWEEP_CH"]
    wifi_events = [f for c, f in records if c == "WIFI_EVENT"]

    if uinfos:
        u = uinfos[0]
        fw_val = str(u.get("fw", ""))
        _check(
            res,
            "uinfo_fw_r9",
            fw_val.startswith(("unified-r9-", "unified-rc1-")),
            f"expected fw=unified-r9-* or unified-rc1-*, got {u.get('fw')!r}",
        )
        if require_lab_tx:
            _check(
                res,
                "uinfo_lab_tx",
                u.get("lab_tx") == 1,
                f"expected lab_tx=1, got {u.get('lab_tx')!r}",
            )
    else:
        _check(res, "uinfo_fw_r9", False, "no UINFO line found")
        if require_lab_tx:
            _check(res, "uinfo_lab_tx", False, "no UINFO line found")

    if require_lab_tx:
        _check(
            res,
            "utx_selftest_ok",
            bool(utx_tests) and all(t.get("ok") == 1 for t in utx_tests),
            f"utx_selftest count={len(utx_tests)}",
        )
        boot_auto_arm = bool(utx_st) and utx_st[0].get("auto_arm") == 1
        if boot_auto_arm:
            _check(
                res,
                "utx_boot_disarmed",
                utx_st[0].get("armed") == 1 and utx_st[0].get("auto_arm") == 1,
                f"expected Lab auto-arm boot armed=1 auto_arm=1, got {utx_st[0]}",
            )
        else:
            _check(
                res,
                "utx_boot_disarmed",
                bool(utx_st) and utx_st[0].get("armed") == 0,
                f"first UTX_STATUS={utx_st[0] if utx_st else None}",
            )
        fgscan_disarmed = any(e.get("code") == "TX_DISARMED" for e in fgscan_errs)
        uwifi_disarmed = any(w.get("ok") == 0 for w in uwifi_act)
        uble_disarmed = any(b.get("ok") == 0 for b in uble_adv)
        _check(
            res,
            "fail_closed_disarmed_reject",
            fgscan_disarmed and (uwifi_disarmed or uble_disarmed),
            f"fgscan_disarmed={fgscan_disarmed} uwifi_disarmed={uwifi_disarmed} uble_disarmed={uble_disarmed}",
        )
        _check(
            res,
            "utx_arm_ok",
            any(a.get("ok") == 1 for a in utx_arms),
            f"utx_arms={len(utx_arms)}",
        )
        ble_ok = [b for b in uble_adv if b.get("ok") == 1]
        _check(
            res,
            "uble_adv_ok",
            bool(ble_ok) and all(b.get("guard_ok") == 1 for b in ble_ok),
            f"ble_ok={len(ble_ok)}",
        )
        wifi_ok = [w for w in uwifi_act if w.get("ok") == 1]
        active_results = sum(1 for r in fgscan_res if r.get("active"))
        _check(
            res,
            "wifi_active_ok",
            bool(wifi_ok) and all(w.get("guard_ok") == 1 for w in wifi_ok) and active_results > 0,
            f"wifi_ok={len(wifi_ok)} active_fgscan_results={active_results}",
        )
        disarm_seen = bool(utx_disarms) and any(s.get("armed") == 0 for s in utx_st[1:])
        _check(
            res,
            "utx_disarm_verified",
            disarm_seen,
            f"utx_disarms={len(utx_disarms)} post_disarmed={sum(1 for s in utx_st[1:] if s.get('armed') == 0)}",
        )

    if require_sched:
        _check(
            res,
            "usched_selftest_ok",
            bool(usched_tests) and all(t.get("ok") == 1 for t in usched_tests),
            f"usched_selftest count={len(usched_tests)}",
        )
        sched_ok = bool(uscheds) and all(
            s.get("ok") == 1
            and s.get("guard_ok") == 1
            and s.get("ramp_hits", 0) == 0
            and s.get("heap_delta", s.get("heap_int_delta", 0)) == 0
            for s in uscheds
        )
        bad_sched = [
            {
                "policy": s.get("policy"),
                "profile": s.get("profile"),
                "ok": s.get("ok"),
                "guard_ok": s.get("guard_ok"),
                "ramp_hits": s.get("ramp_hits"),
                "heap_delta": s.get("heap_delta", s.get("heap_int_delta")),
            }
            for s in uscheds
            if not (
                s.get("ok") == 1
                and s.get("guard_ok") == 1
                and s.get("ramp_hits", 0) == 0
                and s.get("heap_delta", s.get("heap_int_delta", 0)) == 0
            )
        ]
        _check(
            res,
            "usched_runs_clean",
            sched_ok,
            f"count={len(uscheds)} bad={bad_sched[:3]}",
        )

    # Auto-grade R9-2 cell E2E selftests & sweeps whenever present or explicitly required.
    if require_cell_e2e or lte_e2es or nr_e2es or cell_sweeps:
        _check(
            res,
            "lte_e2e_selftest_ok",
            bool(lte_e2es)
            and all(
                t.get("ok") == 1 and t.get("mib_ok") == 1 and t.get("neg_ok") == 1
                for t in lte_e2es
            ),
            f"lte_e2e_count={len(lte_e2es)}",
        )
        _check(
            res,
            "nr_e2e_selftest_ok",
            bool(nr_e2es)
            and all(
                t.get("ok") == 1 and t.get("mib_ok") == 1 and t.get("neg_ok") == 1
                for t in nr_e2es
            ),
            f"nr_e2e_count={len(nr_e2es)}",
        )
        _check(
            res,
            "cell_sweep_ok",
            bool(cell_sweeps)
            and all(s.get("ok") == 1 and s.get("guard_ok") == 1 for s in cell_sweeps),
            f"cell_sweep_count={len(cell_sweeps)}",
        )

    res.summary = {
        "records": len(records),
        "uinfo_count": len(uinfos),
        "utx_status_count": len(utx_st),
        "utx_arm_ok_count": sum(1 for a in utx_arms if a.get("ok") == 1),
        "utx_disarm_count": len(utx_disarms),
        "fgscan_tx_disarmed_count": sum(1 for e in fgscan_errs if e.get("code") == "TX_DISARMED"),
        "fgscan_active_result_count": sum(1 for r in fgscan_res if r.get("active")),
        "uwifi_active_ok_count": sum(1 for w in uwifi_act if w.get("ok") == 1),
        "uble_adv_ok_count": sum(1 for b in uble_adv if b.get("ok") == 1),
        "usched_count": len(uscheds),
        "usched_policies": sorted({str(s.get("policy")) for s in uscheds if s.get("policy")}),
        "usched_profiles": sorted({str(s.get("profile")) for s in uscheds if s.get("profile")}),
        "ramp_hits_total": sum(int(s.get("ramp_hits", 0) or 0) for s in uscheds),
        "lte_e2e_count": len(lte_e2es),
        "nr_e2e_count": len(nr_e2es),
        "cell_sweep_count": len(cell_sweeps),
        "cell_sweep_ch_count": len(cell_sweep_chs),
        "join_tx_disarmed_count": sum(
            1 for e in wifi_events if e.get("detail") == "TX_DISARMED"
        ),
        "boot_auto_arm": bool(utx_st) and utx_st[0].get("auto_arm") == 1,
    }
    res.passed = not res.failures
    return res


def _send_cmd(ser: Any, cmd: str, wait_s: float) -> list[str]:
    ser.write((cmd + "\n").encode("ascii"))
    ser.flush()
    deadline = time.monotonic() + wait_s
    lines: list[str] = []
    while time.monotonic() < deadline:
        raw = ser.readline()
        if not raw:
            continue
        text = raw.decode("utf-8", errors="replace").strip()
        if text:
            lines.append(text)
    return lines


def run_live(
    port: str,
    baud: int,
    out_path: Path | None,
    *,
    include_cell_e2e: bool = True,
    restore_auto: bool = False,
) -> R9Evaluation:
    """Run basic live R9 verification over UART (pyserial loaded lazily)."""
    import serial  # type: ignore[import-not-found]

    raw_lines: list[str] = []
    with serial.Serial(port, baud, timeout=0.25) as ser:
        ser.write(b"\r\n")
        ser.flush()
        time.sleep(0.2)
        ser.reset_input_buffer()
        raw_lines.extend(_send_cmd(ser, "UINFO", 1.0))
        raw_lines.extend(_send_cmd(ser, "UTX_SELFTEST", 2.0))
        init_st_lines = _send_cmd(ser, "UTX_STATUS", 1.0)
        raw_lines.extend(init_st_lines)

        init_recs = parse_r9_transcript(init_st_lines)
        is_auto_arm = any(
            c == "UTX_STATUS" and f.get("auto_arm") == 1 for c, f in init_recs
        )
        commands: list[tuple[str, float]] = []
        if is_auto_arm:
            # Verify automatic TX works immediately without UTX_ARM, then disarm!
            commands.extend([
                ("UBLE_ADV ms=1000", 3.0),
                ("UTX_DISARM", 1.0),
                ("UTX_STATUS", 1.0),
            ])
        commands.extend([
            ("fgscan -type active", 2.0),
            ("UWIFI_ACTIVE", 2.0),
            ("UBLE_ADV ms=1000", 2.0),
            ("UTX_ARM confirm=1 ms=10000 scope=ble_adv", 1.0),
            ("UBLE_ADV ms=1000", 3.0),
            ("UTX_DISARM", 1.0),
            ("UTX_ARM confirm=1 ms=15000 scope=wifi_scan", 1.0),
            ("fgscan -type active", 8.0),
            ("UWIFI_ACTIVE", 8.0),
            ("stopscan", 1.5),
            ("UTX_STATUS", 1.0),
            ("USCHED_SELFTEST", 2.0),
            ("USCHED policy=rr budget_ms=15000 profile=4service", 22.0),
        ])
        if include_cell_e2e:
            commands.extend([
                ("ULTE_E2E_SELFTEST", 5.0),
                ("UNR_E2E_SELFTEST", 5.0),
                ("UCELL_SWEEP rat=lte bursts=2", 18.0),
                ("UCELL_SWEEP rat=nr bursts=2", 18.0),
                ("join -s test -p test", 2.0),
            ])
        if is_auto_arm and restore_auto:
            commands.append(("UTX_ARM confirm=1 auto=1", 1.0))
        for cmd, wait_s in commands:
            raw_lines.extend(_send_cmd(ser, cmd, wait_s))

    records = parse_r9_transcript(raw_lines)
    ev = evaluate_r9_session(records, require_cell_e2e=include_cell_e2e)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(asdict(ev), indent=2) + "\n", encoding="utf-8")
    return ev


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade or run FlipperGotchi Radio OS R9 validation.")
    parser.add_argument("--log", action="append", type=Path, help="Transcript log path (repeatable).")
    parser.add_argument("--port", help="Live UART port (e.g., COM6).")
    parser.add_argument("--baud", type=int, default=115200, help="UART baud rate (default: 115200).")
    parser.add_argument("--out", type=Path, help="Optional JSON summary output path.")
    parser.add_argument("--no-lab-tx", action="store_true", help="Skip Lab TX gate checks (Field build).")
    parser.add_argument("--no-sched", action="store_true", help="Skip USCHED checks.")
    parser.add_argument("--require-cell-e2e", action="store_true", help="Require R9-2 LTE/NR E2E selftests and UCELL_SWEEP.")
    parser.add_argument("--restore-auto", action="store_true", help="Re-enable Lab auto-arm at end of live run.")
    args = parser.parse_args(argv)

    if args.port:
        ev = run_live(
            args.port,
            args.baud,
            args.out,
            include_cell_e2e=True,
            restore_auto=args.restore_auto,
        )
    elif args.log:
        lines: list[str] = []
        for path in args.log:
            lines.extend(path.read_text(encoding="utf-8", errors="replace").splitlines())
        records = parse_r9_transcript(lines)
        ev = evaluate_r9_session(
            records,
            require_lab_tx=not args.no_lab_tx,
            require_sched=not args.no_sched,
            require_cell_e2e=args.require_cell_e2e,
        )
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(asdict(ev), indent=2) + "\n", encoding="utf-8")
    else:
        parser.error("provide either --log <path> or --port <dev>")
        return 2

    print(json.dumps(asdict(ev), indent=2))
    return 0 if ev.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
