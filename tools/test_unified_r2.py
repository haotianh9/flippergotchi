#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Host driver and response parser for the FlipperGotchi Radio OS R2 proof.

Talks the UART0 line protocol (115200 8N1) exposed by
``firmware/esp32_firmware/unified/``. Pure parsing/evaluation helpers are
unit-tested offline in ``tests/test_unified_r2_host.py``; serial access happens
only when invoked with ``--port``.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


EXPECTED_PREFIXES = ("UINFO", "USTATUS", "UMEM", "UWIFI", "USDR", "UCYCLE", "ULEASE_TEST", "URESET", "UERR")


def _coerce_value(raw: str) -> int | float | str:
    if raw.startswith(("0x", "0X")):
        return raw
    try:
        return int(raw, 10)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        return raw


def parse_kv_line(line: str) -> tuple[str, dict[str, Any]] | None:
    """Parse one ``CMD k=v ...`` response line, or return None if unrelated."""
    text = line.strip()
    if not text:
        return None
    parts = text.split()
    cmd = parts[0]
    if cmd not in EXPECTED_PREFIXES and cmd != "UEVT":
        return None
    fields: dict[str, Any] = {}
    for tok in parts[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            fields[k] = _coerce_value(v)
    return cmd, fields


@dataclass
class R2Evaluation:
    passed: bool
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    boot_ids: list[str] = field(default_factory=list)
    heap_int_start: int | None = None
    heap_int_end: int | None = None
    heap_int_delta: int | None = None
    summary: dict[str, Any] = field(default_factory=dict)


def evaluate_r2_session(records: list[tuple[str, dict[str, Any]]]) -> R2Evaluation:
    """Evaluate collected R2 protocol responses for coexistence acceptance."""
    checks: dict[str, bool] = {}
    failures: list[str] = []

    infos = [f for cmd, f in records if cmd == "UINFO"]
    mems = [f for cmd, f in records if cmd == "UMEM"]
    wifis = [f for cmd, f in records if cmd == "UWIFI"]
    sqrs = [f for cmd, f in records if cmd == "USDR"]
    cycles = [f for cmd, f in records if cmd == "UCYCLE"]
    lease_tests = [f for cmd, f in records if cmd == "ULEASE_TEST"]
    statuses = [f for cmd, f in records if cmd == "USTATUS"]

    boot_ids = sorted({str(f.get("boot_id", "")) for f in infos if f.get("boot_id")})
    checks["no_unplanned_reboot"] = len(boot_ids) == 1
    if not checks["no_unplanned_reboot"]:
        failures.append(f"expected exactly 1 boot_id, saw {boot_ids}")

    checks["rx_only_reported"] = bool(infos) and all(f.get("rx_only") == 1 for f in infos)
    if not checks["rx_only_reported"]:
        failures.append("UINFO missing or rx_only != 1")

    checks["mem_guard_ok"] = bool(mems) and all(
        f.get("guard_ok") == 1
        and int(f.get("iram_margin", -1)) >= 0
        and int(f.get("data_margin", -1)) >= 0
        and int(f.get("bss_margin", -1)) >= 0
        for f in mems
    )
    if not checks["mem_guard_ok"]:
        failures.append("UMEM missing, guard_ok != 1, or negative static margin")

    checks["lease_test_ok"] = bool(lease_tests) and all(f.get("ok") == 1 for f in lease_tests)
    if not checks["lease_test_ok"]:
        failures.append("ULEASE_TEST missing or failed")

    checks["wifi_all_ok"] = bool(wifis) and all(f.get("ok") == 1 and f.get("guard_ok") == 1 for f in wifis)
    if not checks["wifi_all_ok"]:
        bad = [f for f in wifis if f.get("ok") != 1 or f.get("guard_ok") != 1]
        failures.append(f"UWIFI failed count={len(bad)} of {len(wifis)}")

    checks["sdr_all_ok"] = bool(sqrs) and all(
        f.get("ok") == 1
        and f.get("guard_ok") == 1
        and int(f.get("sentinel_hits", -1)) == 0
        for f in sqrs
    )
    if not checks["sdr_all_ok"]:
        bad = [f for f in sqrs if f.get("ok") != 1 or f.get("guard_ok") != 1 or int(f.get("sentinel_hits", -1)) != 0]
        failures.append(f"USDR failed count={len(bad)} of {len(sqrs)}")

    checks["cycles_all_ok"] = bool(cycles) and all(f.get("ok") == 1 and f.get("guard_ok") == 1 for f in cycles)
    if not checks["cycles_all_ok"]:
        bad = [f for f in cycles if f.get("ok") != 1 or f.get("guard_ok") != 1]
        failures.append(f"UCYCLE failed count={len(bad)} of {len(cycles)}")

    checks["idle_at_end"] = bool(statuses) and statuses[-1].get("owner") == "IDLE" and statuses[-1].get("guard_ok") == 1
    if not checks["idle_at_end"]:
        failures.append("final USTATUS not IDLE or guard_ok != 1")

    # Sanity: Wi-Fi must actually observe nonzero frames in at least one run (live RF check).
    checks["wifi_observed_frames"] = any(int(f.get("frames", 0)) > 0 for f in wifis)
    if not checks["wifi_observed_frames"]:
        failures.append("no Wi-Fi frames observed across all UWIFI runs")

    # Sanity: SDR bursts must show nonzero sample variance (not stuck constant words).
    checks["sdr_nonzero_variance"] = any(
        float(f.get("i_var", 0.0)) > 0.0 or float(f.get("q_var", 0.0)) > 0.0 for f in sqrs
    )
    if not checks["sdr_nonzero_variance"]:
        failures.append("no nonzero IQ variance across all USDR runs")

    heap_start = int(mems[0]["heap_int_free"]) if mems and "heap_int_free" in mems[0] else None
    heap_end = int(mems[-1]["heap_int_free"]) if mems and "heap_int_free" in mems[-1] else None
    heap_delta = (heap_end - heap_start) if (heap_start is not None and heap_end is not None) else None

    summary = {
        "uinfo_count": len(infos),
        "umem_count": len(mems),
        "uwifi_count": len(wifis),
        "usdr_count": len(sqrs),
        "ucycle_count": len(cycles),
        "wifi_frames_total": sum(int(f.get("frames", 0)) for f in wifis),
        "wifi_mgmt_total": sum(int(f.get("mgmt", 0)) for f in wifis),
        "sdr_crcs": [str(f.get("crc32", "")) for f in sqrs],
    }

    return R2Evaluation(
        passed=all(checks.values()),
        checks=checks,
        failures=failures,
        boot_ids=boot_ids,
        heap_int_start=heap_start,
        heap_int_end=heap_end,
        heap_int_delta=heap_delta,
        summary=summary,
    )


def send_and_collect(
    ser: Any,
    command: str,
    done_prefix: str,
    timeout_s: float = 30.0,
) -> list[tuple[str, dict[str, Any]]]:
    """Send one UART command and collect parsed lines until ``done_prefix`` or ``UERR``."""
    ser.write((command + "\n").encode("ascii"))
    ser.flush()
    deadline = time.monotonic() + timeout_s
    out: list[tuple[str, dict[str, Any]]] = []
    while time.monotonic() < deadline:
        raw = ser.readline()
        if not raw:
            continue
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            continue
        print(f"  < {text}")
        parsed = parse_kv_line(text)
        if parsed is None:
            continue
        out.append(parsed)
        if parsed[0] == done_prefix or parsed[0] == "UERR":
            return out
    raise TimeoutError(f"timed out waiting for {done_prefix} after '{command}'")


def run_hardware_suite(
    port: str,
    baud: int,
    channel: int,
    wifi_ms: int,
    freq_mhz: int,
    samples: int,
    rate_msps: int,
    gain: str,
    cycles: int,
    out_path: Path | None,
) -> int:
    import serial  # deferred so offline tests need no pyserial

    all_records: list[tuple[str, dict[str, Any]]] = []
    with serial.Serial(port, baud, timeout=0.5) as ser:
        # Let ESP32 finish booting after RTS/DTR pulse on CH343 open.
        time.sleep(2.5)
        ser.reset_input_buffer()

        steps: list[tuple[str, str, float]] = [
            ("UINFO", "UINFO", 5.0),
            ("UMEM", "UMEM", 5.0),
            ("ULEASE_TEST", "ULEASE_TEST", 5.0),
            (f"USDR freq={freq_mhz} samples={samples} rate={rate_msps} gain={gain}", "USDR", 15.0),
            (f"UWIFI channel={channel} ms={wifi_ms}", "UWIFI", max(10.0, wifi_ms / 1000.0 + 10.0)),
            (
                f"UCYCLE count={cycles} channel={channel} ms={wifi_ms} freq={freq_mhz}"
                f" samples={samples} rate={rate_msps} gain={gain} order=wifi_first",
                "UCYCLE",
                max(30.0, cycles * (wifi_ms / 1000.0 + 3.0) + 15.0),
            ),
            (
                f"UCYCLE count={cycles} channel={channel} ms={wifi_ms} freq={freq_mhz}"
                f" samples={samples} rate={rate_msps} gain={gain} order=sdr_first",
                "UCYCLE",
                max(30.0, cycles * (wifi_ms / 1000.0 + 3.0) + 15.0),
            ),
            ("UINFO", "UINFO", 5.0),
            ("UMEM", "UMEM", 5.0),
            ("USTATUS", "USTATUS", 5.0),
        ]
        for cmd, done, tmo in steps:
            print(f"> {cmd}")
            all_records.extend(send_and_collect(ser, cmd, done, timeout_s=tmo))

    eval_res = evaluate_r2_session(all_records)
    report = {
        "port": port,
        "baud": baud,
        "params": {
            "channel": channel,
            "wifi_ms": wifi_ms,
            "freq_mhz": freq_mhz,
            "samples": samples,
            "rate_msps": rate_msps,
            "gain": gain,
            "cycles": cycles,
        },
        "evaluation": asdict(eval_res),
        "records": [{"cmd": cmd, "fields": fields} for cmd, fields in all_records],
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Saved R2 report: {out_path}")

    print(f"R2 verdict: {'PASS' if eval_res.passed else 'FAIL'}")
    for k, v in eval_res.checks.items():
        print(f"  [{'OK' if v else 'FAIL'}] {k}")
    if eval_res.failures:
        for msg in eval_res.failures:
            print(f"  ! {msg}")
    return 0 if eval_res.passed else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="FlipperGotchi Radio OS R2 coexistence test driver")
    ap.add_argument("--port", required=True, help="Serial port (e.g. COM9)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--channel", type=int, default=6)
    ap.add_argument("--wifi-ms", type=int, default=1000)
    ap.add_argument("--freq", type=int, default=2437)
    ap.add_argument("--samples", type=int, default=4096)
    ap.add_argument("--rate", type=int, choices=(16, 40, 80), default=80)
    ap.add_argument("--gain", default="auto", help="auto or manual index 0..82")
    ap.add_argument("--cycles", type=int, default=3)
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = ap.parse_args(argv)
    return run_hardware_suite(
        port=args.port,
        baud=args.baud,
        channel=args.channel,
        wifi_ms=args.wifi_ms,
        freq_mhz=args.freq,
        samples=args.samples,
        rate_msps=args.rate,
        gain=args.gain,
        cycles=args.cycles,
        out_path=args.out,
    )


if __name__ == "__main__":
    sys.exit(main())
