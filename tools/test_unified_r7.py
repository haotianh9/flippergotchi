#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Host driver and offline transcript grader for FlipperGotchi Radio OS R7.

LicenseRef-MITNC-1.0, stdlib-only (pyserial imported lazily only for ``--port``).
Grades ``UINFO``, ``UMEM``, ``ULTE_PSS_SELFTEST``, ``ULTE_CELL_SELFTEST``,
``UNR_SYNC_SELFTEST``, ``ULTE_SCAN``, ``UNR_SCAN``, ``UTASK``, ``UOBS``,
``UCSI``/``CSI_SUM`` (explicitly catching the S3 baseband ramp-bug signature
``4527 / 2611``), and ``UCYCLE`` (``heap_int_delta == 0``, invariant
``boot_id``, ``guard_ok == 1``).

Usage:
    python tools/test_unified_r7.py --log tmp/r7_s3_hw_2026-12-25/r7_1_hw_transcript.log
    python tools/test_unified_r7.py --port COM9 --baud 115200 --out tmp/r7_live.json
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

R7_PREFIXES = (
    "UINFO",
    "USTATUS",
    "UMEM",
    "UCSI",
    "CSI_SUM",
    "BLE_SUM",
    "CELL_SUM",
    "CELL_SELFTEST",
    "ULTE_PSS_SELFTEST",
    "ULTE_CELL_SELFTEST",
    "ULTE_MIB_SELFTEST",
    "UNR_SYNC_SELFTEST",
    "UNR_MIB_SELFTEST",
    "ULTE_SCAN",
    "UNR_SCAN",
    "UTASK",
    "UTASK_SELFTEST",
    "UDSP_SELFTEST",
    "UOBS",
    "UOBS_SELFTEST",
    "UCYCLE",
    "UCYCLE3",
    "UBLE",
    "USDR",
    "UWIFI",
    "UERR",
)


def parse_kv_line(line: str) -> tuple[str, dict[str, Any]] | None:
    """Parse one ``CMD k=v ...`` or ``CSI_SUM K:V ...`` line, or return None.

    Accepts optional UART transcript prefixes such as ``"  < "`` or ``"< "``.
    """
    text = line.strip()
    if text.startswith("< "):
        text = text[2:].lstrip()
    if not text:
        return None
    parts = text.split()
    cmd = parts[0]
    if cmd not in R7_PREFIXES:
        return None
    fields: dict[str, Any] = {}
    sep = ":" if cmd in ("CSI_SUM", "BLE_SUM", "CELL_SUM", "CELL_SELFTEST") else "="
    for tok in parts[1:]:
        if sep in tok:
            k, v = tok.split(sep, 1)
            fields[k] = _coerce_value(v)
    return cmd, fields


def parse_transcript_lines(lines: list[str]) -> list[tuple[str, dict[str, Any]]]:
    """Parse all recognized R7 response lines from a text transcript."""
    records: list[tuple[str, dict[str, Any]]] = []
    for line in lines:
        parsed = parse_kv_line(line)
        if parsed is not None:
            records.append(parsed)
    return records


def is_ramp_signature(mean_x100: Any, std_x100: Any) -> bool:
    """True when CSI amplitude mean/std match the linear ramp im=k, re=k+1."""
    try:
        return int(mean_x100) == RAMP_AMP_MEAN_X100 and int(std_x100) == RAMP_AMP_STD_X100
    except (TypeError, ValueError):
        return False


@dataclass
class R7Evaluation:
    passed: bool
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    boot_ids: list[str] = field(default_factory=list)
    ramp_hits: int = 0
    summary: dict[str, Any] = field(default_factory=dict)


def evaluate_r7_session(
    records: list[tuple[str, dict[str, Any]]],
    *,
    require_cell: bool = False,
    allow_lab_tx: bool = False,
) -> R7Evaluation:
    """Grade collected R7 protocol responses against acceptance checks."""
    checks: dict[str, bool] = {}
    failures: list[str] = []

    infos = [f for cmd, f in records if cmd == "UINFO"]
    mems = [f for cmd, f in records if cmd == "UMEM"]
    pss_st = [f for cmd, f in records if cmd == "ULTE_PSS_SELFTEST"]
    cell_st = [f for cmd, f in records if cmd == "ULTE_CELL_SELFTEST"]
    mib_st = [f for cmd, f in records if cmd == "ULTE_MIB_SELFTEST"]
    nr_st = [f for cmd, f in records if cmd == "UNR_SYNC_SELFTEST"]
    nr_mib_st = [f for cmd, f in records if cmd == "UNR_MIB_SELFTEST"]
    lte_scans = [f for cmd, f in records if cmd == "ULTE_SCAN"]
    nr_scans = [f for cmd, f in records if cmd == "UNR_SCAN"]
    utasks = [f for cmd, f in records if cmd == "UTASK"]
    uobs = [f for cmd, f in records if cmd == "UOBS"]
    ucsis = [f for cmd, f in records if cmd == "UCSI"]
    csi_sums = [f for cmd, f in records if cmd == "CSI_SUM"]
    ble_sums = [f for cmd, f in records if cmd == "BLE_SUM"]
    cell_sums = [f for cmd, f in records if cmd == "CELL_SUM"]
    cell_sts = [f for cmd, f in records if cmd == "CELL_SELFTEST"]
    cycles = [f for cmd, f in records if cmd == "UCYCLE"]
    cycles3 = [f for cmd, f in records if cmd == "UCYCLE3"]
    ubles = [f for cmd, f in records if cmd == "UBLE"]

    boot_ids = sorted({str(f.get("boot_id", "")) for f in infos if f.get("boot_id")})
    checks["no_unplanned_reboot"] = len(boot_ids) == 1
    if not checks["no_unplanned_reboot"]:
        failures.append(f"expected exactly 1 boot_id, saw {boot_ids}")

    if allow_lab_tx:
        checks["rx_only_reported"] = bool(infos) and all(f.get("lab_tx") == 1 for f in infos)
        if not checks["rx_only_reported"]:
            failures.append("UINFO missing or lab_tx != 1 (--lab-tx mode)")
    else:
        checks["rx_only_reported"] = bool(infos) and all(f.get("rx_only") == 1 for f in infos)
        if not checks["rx_only_reported"]:
            failures.append("UINFO missing or rx_only != 1")

    checks["mem_guard_ok"] = bool(mems) and all(
        f.get("guard_ok") == 1
        and int(f.get("iram_margin", -1)) >= 0
        and int(f.get("data_margin", -1)) >= 0
        and int(f.get("bss_margin", -1)) >= 0
        and all(int(f.get(b, 1)) == 1 for b in ("guard_b0", "guard_b1", "guard_b2"))
        for f in mems
    )
    if not checks["mem_guard_ok"]:
        failures.append("UMEM missing, guard_ok != 1, guard_b* != 1, or negative margin")

    checks["lte_pss_selftest_ok"] = bool(pss_st) and all(
        f.get("ok") == 1
        and f.get("nid0") == 1
        and f.get("nid1") == 1
        and f.get("nid2") == 1
        and f.get("neg_rejected") == 1
        for f in pss_st
    )
    if not checks["lte_pss_selftest_ok"]:
        failures.append("ULTE_PSS_SELFTEST missing or failed")

    checks["lte_cell_selftest_ok"] = bool(cell_st) and all(
        f.get("ok") == 1 and f.get("neg_rejected") == 1 for f in cell_st
    )
    if not checks["lte_cell_selftest_ok"]:
        failures.append("ULTE_CELL_SELFTEST missing or failed")

    checks["nr_sync_selftest_ok"] = bool(nr_st) and all(
        f.get("ok") == 1 and f.get("neg_rejected") == 1 for f in nr_st
    )
    if not checks["nr_sync_selftest_ok"]:
        failures.append("UNR_SYNC_SELFTEST missing or failed")

    # Scans are valid as long as they ran without reporting ok=0.
    checks["scans_ok"] = bool(lte_scans) and bool(nr_scans) and all(
        f.get("ok", 1) == 1 for f in (lte_scans + nr_scans)
    )
    if not checks["scans_ok"]:
        failures.append("ULTE_SCAN or UNR_SCAN missing or reported ok != 1")

    utask_stats = [f for f in utasks if "restoration_failures" in f or "deadline_misses" in f]
    checks["utask_ok"] = bool(utasks) and all(
        int(f.get("restoration_failures", 0)) == 0 and int(f.get("deadline_misses", 0)) == 0
        for f in utask_stats
    )
    if not checks["utask_ok"]:
        failures.append("UTASK missing or non-zero restoration_failures/deadline_misses")

    checks["uobs_present"] = bool(uobs)
    if not checks["uobs_present"]:
        failures.append("UOBS records missing")

    # Ramp-bug detector across both UCSI and CSI_SUM.
    ramp_hits = 0
    for f in ucsis:
        if f.get("ramp_detected") == 1 or is_ramp_signature(
            f.get("amp_mean_x100"), f.get("amp_std_x100")
        ):
            ramp_hits += 1
    for f in csi_sums:
        if is_ramp_signature(f.get("AMP_MEAN_X100"), f.get("AMP_STD_X100")):
            ramp_hits += 1
    for f in cycles3:
        ramp_hits += int(f.get("ramp_hits", 0))

    checks["csi_present"] = bool(ucsis) or bool(csi_sums)
    if not checks["csi_present"]:
        failures.append("no UCSI or CSI_SUM lines found")
    checks["csi_no_ramp_bug"] = checks["csi_present"] and ramp_hits == 0
    if not checks["csi_no_ramp_bug"]:
        failures.append(f"CSI ramp-bug signature detected (hits={ramp_hits})")

    checks["cycles_ok"] = bool(cycles) and all(
        f.get("ok") == 1
        and f.get("guard_ok") == 1
        and int(f.get("heap_int_delta", -1)) == 0
        for f in cycles
    )
    if not checks["cycles_ok"]:
        failures.append("UCYCLE missing, failed, guard_ok != 1, or heap_int_delta != 0")

    # Optional R8+ extensions (backward-compatible: only added when present).
    if mib_st:
        checks["lte_mib_selftest_ok"] = all(
            f.get("ok") == 1
            and int(f.get("neg_pci_ok", 1)) == 1
            and int(f.get("neg_crc_ok", 1)) == 1
            for f in mib_st
        )
        if not checks["lte_mib_selftest_ok"]:
            failures.append("ULTE_MIB_SELFTEST failed")

    if nr_mib_st:
        checks["nr_mib_selftest_ok"] = all(
            f.get("ok") == 1
            and int(f.get("neg_pci_ok", 1)) == 1
            and int(f.get("neg_crc_ok", 1)) == 1
            for f in nr_mib_st
        )
        if not checks["nr_mib_selftest_ok"]:
            failures.append("UNR_MIB_SELFTEST failed")

    if ble_sums:
        req_ble_keys = ("ADV", "UNIQ", "RSSI_MIN", "RSSI_MAX", "RSSI_MEAN")
        checks["ble_sum_ok"] = all(
            all(k in f for k in req_ble_keys)
            and int(f["ADV"]) >= 0
            and int(f["UNIQ"]) >= 0
            and int(f["RSSI_MIN"]) <= int(f["RSSI_MAX"])
            for f in ble_sums
        )
        if not checks["ble_sum_ok"]:
            failures.append("BLE_SUM missing required fields or invalid values")

    if cell_sums or require_cell:
        req_cell_keys = ("RAT", "FREQ", "DET", "PCI", "SF", "PAPR_X10", "CORR_X1000", "BURSTS")
        cell_fields_ok = bool(cell_sums) and all(
            all(k in f for k in req_cell_keys)
            and str(f["RAT"]) in ("LTE", "NR")
            and int(f["BURSTS"]) >= 1
            for f in cell_sums
        )
        if require_cell:
            has_lte = any(
                str(f.get("RAT")) == "LTE"
                and f.get("FREQ") == 2140
                and f.get("BURSTS") == 12
                for f in cell_sums
            )
            has_nr = any(
                str(f.get("RAT")) == "NR"
                and f.get("FREQ") == 2140
                and f.get("BURSTS") == 8
                for f in cell_sums
            )
            checks["cell_sum_ok"] = cell_fields_ok and has_lte and has_nr
            if not checks["cell_sum_ok"]:
                failures.append(
                    "CELL_SUM missing required LTE(2140,12)/NR(2140,8) rows or invalid values"
                )
        else:
            checks["cell_sum_ok"] = cell_fields_ok
            if not checks["cell_sum_ok"]:
                failures.append("CELL_SUM missing required fields or invalid values")

    if cell_sts or require_cell:
        checks["cell_selftest_ok"] = bool(cell_sts) and all(
            f.get("OK") == 1
            and f.get("LTE_PSS") == 1
            and f.get("LTE_CELL") == 1
            and f.get("LTE_MIB") == 1
            and f.get("NR_SYNC") == 1
            and f.get("NR_MIB") == 1
            for f in cell_sts
        )
        if not checks["cell_selftest_ok"]:
            failures.append("CELL_SELFTEST missing or failed")

    if cycles3:
        checks["ucycle3_ok"] = all(
            f.get("ok") == 1
            and f.get("guard_ok") == 1
            and int(f.get("heap_int_delta", -1)) == 0
            and int(f.get("ramp_hits", 0)) == 0
            for f in cycles3
        )
        if not checks["ucycle3_ok"]:
            failures.append("UCYCLE3 failed, guard_ok != 1, heap_int_delta != 0, or ramp_hits != 0")

    ble_enabled = any(f.get("ble") == 1 for f in infos)
    if ble_enabled and ubles:
        checks["ble_ok"] = all(
            f.get("ok") == 1 and int(f.get("guard_ok", 1)) == 1
            for f in ubles
        )
        if not checks["ble_ok"]:
            failures.append("UBLE failed or guard_ok != 1 on BLE-enabled image")

    return R7Evaluation(
        passed=all(checks.values()),
        checks=checks,
        failures=failures,
        boot_ids=boot_ids,
        ramp_hits=ramp_hits,
        summary={
            "uinfo_count": len(infos),
            "umem_count": len(mems),
            "lte_pss_selftest_count": len(pss_st),
            "lte_cell_selftest_count": len(cell_st),
            "lte_mib_selftest_count": len(mib_st),
            "nr_sync_selftest_count": len(nr_st),
            "nr_mib_selftest_count": len(nr_mib_st),
            "lte_scan_count": len(lte_scans),
            "nr_scan_count": len(nr_scans),
            "utask_count": len(utasks),
            "uobs_count": len(uobs),
            "ucsi_count": len(ucsis),
            "csi_sum_count": len(csi_sums),
            "ble_sum_count": len(ble_sums),
            "cell_sum_count": len(cell_sums),
            "cell_selftest_count": len(cell_sts),
            "ucycle_count": len(cycles),
            "ucycle3_count": len(cycles3),
            "uble_count": len(ubles),
        },
    )


def _send_and_collect(ser: Any, cmd: str, wait_s: float = 2.0) -> list[str]:
    ser.write((cmd.strip() + "\n").encode("ascii"))
    ser.flush()
    deadline = time.monotonic() + wait_s
    lines: list[str] = []
    buf = b""
    while time.monotonic() < deadline:
        chunk = ser.read(4096)
        if chunk:
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                lines.append(raw.decode("utf-8", errors="replace").strip())
        else:
            time.sleep(0.02)
    return lines


def run_live(port: str, baud: int, *, run_cell: bool = False) -> list[str]:
    import serial  # type: ignore  # lazy import so offline --log stays stdlib-only

    commands = [
        ("UINFO", 1.0),
        ("UMEM", 1.0),
        ("ULTE_PSS_SELFTEST", 2.0),
        ("ULTE_CELL_SELFTEST", 3.0),
        ("UNR_SYNC_SELFTEST", 3.0),
        ("ULTE_SCAN freq=2140", 3.0),
        ("UNR_SCAN freq=2140", 3.0),
        ("UTASK submit type=lte_rx freq=2140", 3.0),
        ("UTASK stats", 1.0),
        ("UOBS list", 1.0),
        ("USDR freq=2437 samples=4096 rate=80 gain=auto", 2.0),
        ("UCSI channel=6 ms=3000", 4.5),
        ("UCYCLE count=5 order=wifi_first", 35.0),
    ]
    if run_cell:
        commands.extend([
            ("fgcell selftest", 4.0),
            ("fgcell lte 2140 12", 8.0),
            ("fgcell nr 2140 8", 8.0),
        ])
    commands.extend([
        ("UINFO", 1.0),
        ("UMEM", 1.0),
    ])
    transcript: list[str] = []
    with serial.Serial(port, baudrate=baud, timeout=0.1) as ser:
        time.sleep(0.2)
        for cmd, wait_s in commands:
            transcript.append(f"> {cmd}")
            transcript.extend(_send_and_collect(ser, cmd, wait_s=wait_s))
    return transcript


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--log", type=Path, help="Offline UART transcript file to grade")
    group.add_argument("--port", help="Live ESP32-S3 serial port (e.g. COM9)")
    parser.add_argument("--baud", type=int, default=115200, help="Serial baud rate for --port")
    parser.add_argument(
        "--cell",
        action="store_true",
        help="Run/require fgcell selftest, fgcell lte 2140 12, and fgcell nr 2140 8",
    )
    parser.add_argument(
        "--lab-tx",
        action="store_true",
        help="Accept Lab TX build (UINFO lab_tx=1 instead of rx_only=1)",
    )
    parser.add_argument("--out", type=Path, help="Optional JSON report output path")
    args = parser.parse_args(argv)

    if args.log is not None:
        lines = args.log.read_text(encoding="utf-8", errors="replace").splitlines()
    else:
        lines = run_live(args.port, args.baud, run_cell=args.cell)

    records = parse_transcript_lines(lines)
    ev = evaluate_r7_session(records, require_cell=args.cell, allow_lab_tx=args.lab_tx)
    text = json.dumps(asdict(ev), indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if ev.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
