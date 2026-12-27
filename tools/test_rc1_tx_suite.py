#!/usr/bin/env python3
"""Host runner and offline transcript grader for Unified S3 RC1 TX suite.

LicenseRef-MITNC-1.0, stdlib-only (pyserial imported lazily only for live runs).
Never calls ``power 5v 0`` and never echoes SSIDs, passwords, or MAC addresses.

Validates TX-A/B/C/D/F contracts on ``public_unified`` (``unified-rc1-0``):
  - ``UINFO`` (``profile=public_unified lab_tx=1 sdr_tx=0 auto_tx=0``)
  - Boot disarmed (``armed=0``) + ``USDR_TX`` rejected with ``build_disabled``
  - ``UTX_POWER_SELFTEST ok=1`` + ``UTX_POWER`` (``wifi_req_qdbm=8``,
    ``ble_req_dbm=-9``, ``sdr_calibrated=0``) + ``UTX_POWER_SET wifi_qdbm=80`` rejected
  - ``UWIFI_TX_SELFTEST ok=1`` & ``UBLE_GATT_SELFTEST ok=1``
  - Disarmed fail-closed rejects on all 5 TX commands
  - Armed ``ble_gatt`` -> ``UBLE_GATT_SRV ms=3000``
  - Armed ``wifi_ap`` -> ``UWIFI_AP ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=4000``
  - Armed ``espnow`` -> ``UESPNOW ch=11 count=5``
  - Post-TX 4-radio passive restoration (``UCSI ramp_detected=0``, all ``guard_ok=1``)
  - Optional two-board S2 RF verification (``EspSdrClient``, ``rate_code=6``,
    ``FREQ 2462``, concurrent ``SPEC`` baseline / AP-ON / AP-OFF with thread join)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from test_unified_r2 import _coerce_value  # noqa: E402

RC1_KV_PREFIXES = (
    "UINFO",
    "UTX_STATUS",
    "UTX_ARM",
    "UTX_DISARM",
    "UTX_POWER",
    "UTX_POWER_SET",
    "UTX_POWER_SELFTEST",
    "UWIFI_TX_SELFTEST",
    "UBLE_GATT_SELFTEST",
    "UWIFI_ACTIVE",
    "UBLE_ADV",
    "UBLE_GATT_SRV",
    "UWIFI_AP",
    "UESPNOW",
    "USDR_TX",
    "UCSI",
    "S2_AP_CHECK",
    "UERR",
)

# Commands whose string values must never be leaked into parsed summaries/JSON.
REDACTED_KEYS = frozenset({"ssid", "pass", "password", "bssid", "mac", "addr", "client_mac", "peer_mac"})
_REDACT_RE = re.compile(
    r"\b(" + "|".join(sorted(REDACTED_KEYS)) + r")=([^\s]+)",
    re.IGNORECASE,
)


def _redact_line(line: str) -> str:
    return _REDACT_RE.sub(lambda m: f"{m.group(1)}=<redacted>", line)


def parse_rc1_line(line: str) -> tuple[str, dict[str, Any]] | None:
    """Parse one RC1 UART/transcript line without retaining secrets or MACs."""
    text = line.strip()
    if text.startswith("< "):
        text = text[2:].lstrip()
    if not text:
        return None
    if text.startswith("FGSCAN RESULT"):
        return "FGSCAN_RESULT", {"active": "TYPE:ACTIVE" in text}
    if text.startswith("FGSCAN ERR "):
        code = text[len("FGSCAN ERR ") :].strip().split()[0]
        return "FGSCAN_ERR", {"code": code}
    parts = text.split()
    cmd = parts[0]
    if cmd not in RC1_KV_PREFIXES:
        return None
    fields: dict[str, Any] = {}
    for tok in parts[1:]:
        if "=" not in tok:
            continue
        k, v = tok.split("=", 1)
        if k.lower() in REDACTED_KEYS:
            continue
        fields[k] = v if k in ("boot_id", "cd0c", "cd0c_last") else _coerce_value(v)
    return cmd, fields


def parse_rc1_transcript(lines: list[str]) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    for line in lines:
        rec = parse_rc1_line(line)
        if rec is not None:
            out.append(rec)
    return out


@dataclass
class Rc1Evaluation:
    passed: bool
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def _check(ev: Rc1Evaluation, name: str, ok: bool, detail: str = "") -> None:
    ev.checks[name] = bool(ok)
    if not ok:
        ev.failures.append(f"{name}: {detail}" if detail else name)


def evaluate_rc1_session(
    records: list[tuple[str, dict[str, Any]]],
    *,
    require_two_board: bool = False,
) -> Rc1Evaluation:
    """Grade all TX-A/B/C/D/F contracts for ``public_unified`` (``unified-rc1-0``)."""
    ev = Rc1Evaluation(passed=False)

    uinfos = [f for c, f in records if c == "UINFO"]
    utx_st = [f for c, f in records if c == "UTX_STATUS"]
    usdr_txs = [f for c, f in records if c == "USDR_TX"]
    pwr_tests = [f for c, f in records if c == "UTX_POWER_SELFTEST"]
    pwr_reads = [f for c, f in records if c == "UTX_POWER"]
    pwr_sets = [f for c, f in records if c == "UTX_POWER_SET"]
    wifi_tests = [f for c, f in records if c == "UWIFI_TX_SELFTEST"]
    gatt_tests = [f for c, f in records if c == "UBLE_GATT_SELFTEST"]
    uwifi_act = [f for c, f in records if c == "UWIFI_ACTIVE"]
    uble_adv = [f for c, f in records if c == "UBLE_ADV"]
    gatt_srvs = [f for c, f in records if c == "UBLE_GATT_SRV"]
    wifi_aps = [f for c, f in records if c == "UWIFI_AP"]
    espnows = [f for c, f in records if c == "UESPNOW"]
    fgscan_errs = [f for c, f in records if c == "FGSCAN_ERR"]
    ucsis = [f for c, f in records if c == "UCSI"]
    s2_checks = [f for c, f in records if c == "S2_AP_CHECK"]

    # 1. UINFO identity & profile
    if uinfos:
        u = uinfos[0]
        fw = str(u.get("fw", ""))
        _check(
            ev,
            "uinfo_public_unified",
            fw.startswith("unified-rc1-")
            and u.get("profile") == "public_unified"
            and u.get("lab_tx") == 1
            and u.get("sdr_tx") == 0
            and u.get("auto_tx") == 0,
            f"got fw={fw!r} profile={u.get('profile')!r} lab_tx={u.get('lab_tx')!r} "
            f"sdr_tx={u.get('sdr_tx')!r} auto_tx={u.get('auto_tx')!r}",
        )
    else:
        _check(ev, "uinfo_public_unified", False, "no UINFO line found")

    # 2. Boot disarmed + USDR_TX build_disabled
    boot_disarmed = bool(utx_st) and utx_st[0].get("armed") == 0
    sdr_disabled = any(
        r.get("ok") == 0
        and "build_disabled" in (str(r.get("reason", "")), str(r.get("step", "")), str(r.get("err_code", "")))
        for r in usdr_txs
    )
    _check(
        ev,
        "boot_disarmed_and_sdr_disabled",
        boot_disarmed and sdr_disabled,
        f"boot_disarmed={boot_disarmed} sdr_build_disabled={sdr_disabled}",
    )

    # 3. TX-B power selftest, defaults, readback, out-of-range reject
    pwr_st_ok = bool(pwr_tests) and all(t.get("ok") == 1 for t in pwr_tests)
    pwr_def_ok = any(
        r.get("wifi_req_qdbm") == 8
        and r.get("ble_req_dbm") == -9
        and r.get("sdr_calibrated") == 0
        for r in pwr_reads
    )
    pwr_rej_ok = any(
        r.get("ok") == 0
        for r in pwr_sets
    )
    _check(
        ev,
        "tx_power_contract",
        pwr_st_ok and pwr_def_ok and pwr_rej_ok,
        f"selftest={pwr_st_ok} defaults={pwr_def_ok} bad_set_rejected={pwr_rej_ok}",
    )

    # 4. TX-C/D selftests (zero RF)
    _check(
        ev,
        "wifi_tx_selftest_ok",
        bool(wifi_tests) and all(t.get("ok") == 1 for t in wifi_tests),
        f"count={len(wifi_tests)}",
    )
    _check(
        ev,
        "ble_gatt_selftest_ok",
        bool(gatt_tests) and all(t.get("ok") == 1 for t in gatt_tests),
        f"count={len(gatt_tests)}",
    )

    # 5. Disarmed fail-closed rejects across all 5 TX commands
    rej_wifi = any(w.get("ok") == 0 for w in uwifi_act) or any(e.get("code") == "TX_DISARMED" for e in fgscan_errs)
    rej_ble_adv = any(b.get("ok") == 0 for b in uble_adv)
    rej_gatt = any(g.get("ok") == 0 for g in gatt_srvs)
    rej_ap = any(a.get("ok") == 0 for a in wifi_aps)
    rej_espnow = any(n.get("ok") == 0 for n in espnows)
    _check(
        ev,
        "disarmed_rejects_all_5",
        rej_wifi and rej_ble_adv and rej_gatt and rej_ap and rej_espnow,
        f"wifi={rej_wifi} ble_adv={rej_ble_adv} gatt={rej_gatt} ap={rej_ap} espnow={rej_espnow}",
    )

    # 6. Armed BLE GATT server
    gatt_ok = [g for g in gatt_srvs if g.get("ok") == 1]
    _check(
        ev,
        "armed_ble_gatt_srv_ok",
        bool(gatt_ok) and all(g.get("guard_ok", 1) == 1 for g in gatt_ok),
        f"ok_count={len(gatt_ok)}",
    )

    # 7. Armed SoftAP
    ap_ok = [a for a in wifi_aps if a.get("ok") == 1]
    _check(
        ev,
        "armed_wifi_ap_ok",
        bool(ap_ok) and all(a.get("guard_ok", 1) == 1 for a in ap_ok),
        f"ok_count={len(ap_ok)}",
    )

    # 8. Armed ESP-NOW
    espnow_ok = [n for n in espnows if n.get("ok") == 1]
    _check(
        ev,
        "armed_espnow_ok",
        bool(espnow_ok) and all(n.get("guard_ok", 1) == 1 for n in espnow_ok),
        f"ok_count={len(espnow_ok)}",
    )

    # 9. Post-TX passive restoration (UCSI ramp_detected=0, all guard_ok=1, disarmed)
    guarded_records = [
        f
        for c, f in records
        if c in ("UWIFI_ACTIVE", "UBLE_ADV", "UBLE_GATT_SRV", "UWIFI_AP", "UESPNOW", "UCSI")
        and "guard_ok" in f
    ]
    all_guards_ok = all(f.get("guard_ok") == 1 for f in guarded_records)
    csi_clean = bool(ucsis) and all(u.get("ramp_detected", 0) == 0 and u.get("guard_ok", 1) == 1 for u in ucsis)
    final_disarmed = bool(utx_st) and utx_st[-1].get("armed") == 0
    _check(
        ev,
        "post_tx_passive_restore",
        csi_clean and all_guards_ok and final_disarmed,
        f"csi_clean={csi_clean} all_guards_ok={all_guards_ok} final_disarmed={final_disarmed}",
    )

    # Optional two-board S2 RF proof
    if require_two_board or s2_checks:
        s2_ok = bool(s2_checks) and all(
            float(c.get("delta_peak_codes", 0.0)) >= 10.0 and int(c.get("return_to_baseline", 0)) == 1
            for c in s2_checks
        )
        s2_detail = (
            f"s2_checks={len(s2_checks)} "
            + str(
                [
                    {
                        "delta_peak_codes": c.get("delta_peak_codes"),
                        "return_to_baseline": c.get("return_to_baseline"),
                    }
                    for c in s2_checks
                ]
            )
        )
        _check(ev, "two_board_s2_rf_ok", s2_ok, s2_detail)

    ev.passed = all(ev.checks.values())
    ev.summary = {
        "records": len(records),
        "disarmed_rejects": {
            "wifi": rej_wifi,
            "ble_adv": rej_ble_adv,
            "ble_gatt": rej_gatt,
            "wifi_ap": rej_ap,
            "espnow": rej_espnow,
        },
        "armed_ok_counts": {
            "ble_gatt_srv": len(gatt_ok),
            "wifi_ap": len(ap_ok),
            "espnow": len(espnow_ok),
        },
        "ucsi_count": len(ucsis),
        "two_board_checked": bool(require_two_board or s2_checks),
        "s2_checks": s2_checks,
    }
    return ev


def _send_and_collect(ser: Any, cmd: str, wait_s: float, out_lines: list[str]) -> list[str]:
    out_lines.append(f"> {cmd}")
    ser.write((cmd + "\r\n").encode("ascii"))
    ser.flush()
    deadline = time.monotonic() + wait_s
    got: list[str] = []
    while time.monotonic() < deadline:
        raw = ser.readline()
        if not raw:
            continue
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        got.append(line)
        out_lines.append(f"  < {line}")
        if line.startswith(("UINFO ", "UTX_STATUS ", "UTX_POWER ", "UTX_POWER_SET ",
                            "UTX_POWER_SELFTEST ", "UWIFI_TX_SELFTEST ", "UBLE_GATT_SELFTEST ",
                            "UTX_ARM ", "UTX_DISARM ", "USDR_TX ", "UWIFI_ACTIVE ",
                            "UBLE_ADV ", "UBLE_GATT_SRV ", "UWIFI_AP ", "UESPNOW ", "UCSI ")):
            deadline = min(deadline, time.monotonic() + 0.35)
    return got


def _sync_s2_with_retry(p: Any, *, attempts: int = 3, drain_s: float = 0.25) -> None:
    """Drain/nudge a potentially mid-SPEC S2 peer before running ``SYNC``."""
    last_exc: Exception | None = None
    for idx in range(attempts):
        try:
            # On retry (or initial drain), nudge S2 out of any lingering SPEC stream.
            if idx > 0:
                try:
                    p.ser.write(b"\nSTOP\n")
                    p.ser.flush()
                except Exception:
                    pass
            else:
                try:
                    p.ser.write(b"\n")
                    p.ser.flush()
                except Exception:
                    pass
            end = time.monotonic() + drain_s
            while time.monotonic() < end:
                try:
                    chunk = p.ser.read(4096)
                except Exception:
                    break
                if not chunk:
                    break
            p.buf = b""
            p.sync()
            return
        except Exception as exc:
            last_exc = exc
            time.sleep(0.2)
    assert last_exc is not None
    raise last_exc


def _drain_and_fetch_uinfo(
    ser: Any,
    out_lines: list[str],
    *,
    attempts: int = 3,
    wait_s: float = 1.5,
) -> bool:
    """Drain initial UART settle noise with ``\\r\\n`` and retry ``UINFO`` up to ``attempts`` times."""
    try:
        ser.write(b"\r\n")
        ser.flush()
    except Exception:
        pass
    drain_end = time.monotonic() + 0.15
    while time.monotonic() < drain_end:
        try:
            if not ser.readline():
                break
        except Exception:
            break
    for idx in range(attempts):
        got = _send_and_collect(ser, "UINFO", wait_s, out_lines)
        if any(line.startswith("UINFO ") for line in got):
            return True
        if idx + 1 < attempts:
            time.sleep(0.25)
    return False


def _s2_spec_peak(
    s2_port: str,
    *,
    freq_mhz: int = 2462,
    ms: int = 1200,
    bins: int = 256,
    rate_code: int = 6,
    baud: int = 2000000,
) -> float:
    """Capture ESP-SDR ``FREQ`` + ``SPEC`` frames on S2 (``rate_code=6`` = 16 MS/s)."""
    import espsdr_probe as probe_mod  # noqa: E402

    p = probe_mod.EspSdrClient(s2_port, baud=baud, timeout=0.4, sync=False)
    try:
        _sync_s2_with_retry(p)
        p.ser.timeout = 2.0
        p.command(f"FREQ {freq_mhz}")
        res = p.spectrum(ms=ms, bins=bins, rate_code=rate_code, detector=1)
        peaks = [max(fr["power_codes"]) for fr in res["frames"] if fr.get("power_codes")]
        return float(max(peaks)) if peaks else 0.0
    finally:
        p.close()


def _run_concurrent_s2_ap_check(
    ser: Any,
    s2_port: str,
    out_lines: list[str],
    *,
    freq_mhz: int = 2462,
) -> None:
    """Measure baseline -> concurrent S3 SoftAP ch11 + S2 SPEC -> AP-OFF."""
    base_peak = _s2_spec_peak(s2_port, freq_mhz=freq_mhz, ms=800)
    ap_errors: list[str] = []

    def _ap_worker() -> None:
        try:
            _send_and_collect(
                ser,
                "UWIFI_AP ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=4000",
                6.0,
                out_lines,
            )
        except Exception as exc:  # pragma: no cover - hardware only
            ap_errors.append(str(exc))

    worker = threading.Thread(target=_ap_worker, daemon=True)
    worker.start()
    try:
        time.sleep(0.25)
        ap_peak = _s2_spec_peak(s2_port, freq_mhz=freq_mhz, ms=1800)
    finally:
        worker.join(timeout=8.0)
    post_peak = _s2_spec_peak(s2_port, freq_mhz=freq_mhz, ms=800)
    delta = ap_peak - base_peak
    ret_ok = 1 if (not ap_errors and abs(post_peak - base_peak) < max(6.0, delta * 0.5)) else 0
    out_lines.append(
        f"  < S2_AP_CHECK freq={freq_mhz} base_peak={base_peak:.2f} ap_peak={ap_peak:.2f}"
        f" post_peak={post_peak:.2f} delta_peak_codes={delta:.2f} return_to_baseline={ret_ok}"
    )


def _run_live_commands(
    ser: Any,
    out_lines: list[str],
    *,
    s2_port: str | None = None,
) -> None:
    """Execute the full TX-A/B/C/D/F verification sequence on a live S3 port."""
    _drain_and_fetch_uinfo(ser, out_lines, attempts=3, wait_s=1.5)
    steps: tuple[tuple[str, float], ...] = (
        ("UTX_STATUS", 1.5),
        ("USDR_TX freq=2437 wf=cw gain=0 bursts=10", 2.0),
        ("UTX_POWER_SELFTEST", 2.5),
        ("UTX_POWER", 1.5),
        ("UTX_POWER_SET wifi_qdbm=80", 1.5),
        ("UWIFI_TX_SELFTEST", 4.0),
        ("UBLE_GATT_SELFTEST", 4.0),
        # Disarmed rejects across all 5 TX commands
        ("UTX_DISARM", 1.0),
        ("UWIFI_ACTIVE", 2.0),
        ("UBLE_ADV ms=1000", 2.0),
        ("UBLE_GATT_SRV ms=1000", 2.0),
        ("UWIFI_AP ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=1000", 2.0),
        ("UESPNOW ch=11 count=1", 2.0),
        # Armed BLE GATT server
        ("UTX_ARM scope=ble_gatt ms=10000 confirm=1", 1.5),
        ("UBLE_GATT_SRV ms=3000", 5.5),
        ("UTX_DISARM", 1.0),
        # Armed SoftAP (with optional concurrent S2 SPEC check)
        ("UTX_ARM scope=wifi_ap ms=15000 confirm=1", 1.5),
    )
    for cmd, wait_s in steps:
        _send_and_collect(ser, cmd, wait_s, out_lines)

    if s2_port:
        _run_concurrent_s2_ap_check(ser, s2_port, out_lines, freq_mhz=2462)
    else:
        _send_and_collect(
            ser,
            "UWIFI_AP ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=4000",
            6.5,
            out_lines,
        )

    tail_steps: tuple[tuple[str, float], ...] = (
        ("UTX_DISARM", 1.0),
        ("UTX_ARM scope=espnow ms=10000 confirm=1", 1.5),
        ("UESPNOW ch=11 count=5", 4.0),
        ("UTX_DISARM", 1.0),
        ("UCSI channel=6 ms=1500", 5.0),
        ("UTX_STATUS", 1.5),
    )
    for cmd, wait_s in tail_steps:
        _send_and_collect(ser, cmd, wait_s, out_lines)


def _open_serial_with_retry(port: str, baud: int = 115200, timeout: float = 0.2) -> Any:
    import serial  # type: ignore[import-untyped]

    last_exc: Exception | None = None
    for _ in range(10):
        try:
            return serial.Serial(port=port, baudrate=baud, timeout=timeout)
        except Exception as exc:  # pragma: no cover - Windows CDC1 settle
            last_exc = exc
            time.sleep(0.25)
    assert last_exc is not None
    raise last_exc


def run_live(
    *,
    flipper_port: str | None,
    direct_port: str | None,
    s2_port: str | None,
    baud: int,
    storage_opener: Any = None,
    reopen_fn: Any = None,
    cdc1_wait_fn: Any = None,
    serial_opener: Any = None,
    sleep_fn: Any = time.sleep,
) -> list[str]:
    """Run RC1 TX suite over Flipper dual-CDC bridge or direct S3 port.

    Aligns with ``flash_s3_via_flipper.py`` (``send_cli`` + ``_safe_stop_storage``
    + ``reopen_control_storage``) so Windows CDC1 re-enumeration never hangs.
    Never calls ``power 5v 0``; closes Flipper app cleanly in ``finally:``.
    """
    opener = serial_opener or _open_serial_with_retry
    out_lines: list[str] = []
    if direct_port:
        ser = opener(direct_port, baud=baud)
        try:
            ser.reset_input_buffer()
            _run_live_commands(ser, out_lines, s2_port=s2_port)
        finally:
            ser.close()
        return out_lines

    assert flipper_port is not None
    import fgflipper  # noqa: E402
    import flash_s3_via_flipper as fs3  # noqa: E402

    open_st = storage_opener or fgflipper.open_storage
    reopen_st = reopen_fn or (lambda: fs3.reopen_control_storage(flipper_port))
    wait_cdc1 = cdc1_wait_fn or (lambda: fs3.wait_for_cdc1(timeout_s=12.0))

    st = open_st(flipper_port)
    try:
        fs3.send_cli(st, "loader close", 0.3)
        fs3.send_cli(st, f'loader open "{fs3.FAP_PATH}" bridge=1,baud=115200', 0.4)
    finally:
        fs3._safe_stop_storage(st)

    cdc1 = wait_cdc1()
    sleep_fn(0.5)
    ser = opener(cdc1, baud=115200)
    try:
        ser.reset_input_buffer()
        _run_live_commands(ser, out_lines, s2_port=s2_port)
    finally:
        ser.close()
        st2 = None
        try:
            st2 = reopen_st()
            fs3.send_cli(st2, "loader close", 0.3)
        finally:
            if st2 is not None:
                fs3._safe_stop_storage(st2)
    return out_lines


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", default=None, help="Flipper Zero port for dual-CDC bridge (e.g. COM5)")
    ap.add_argument("--direct-port", default=None, help="Direct S3 UART port (e.g. COM6)")
    ap.add_argument("--s2-port", default=None, help="Optional ESP32-S2 ESP-SDR port (e.g. COM11)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--log", type=Path, action="append", default=[], help="Offline transcript log(s)")
    ap.add_argument("--transcript-out", type=Path, default=None, help="Optional path to save redacted live/input transcript")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    ap.add_argument("--dry-run", action="store_true", help="Print planned suite without opening serial ports")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.dry_run:
        target = args.direct_port or (f"flipper-bridge={args.port}" if args.port else "none")
        print(f"[dry-run] RC1 TX suite (target={target}, s2_port={args.s2_port or 'none'})")
        print("[dry-run] Profile: public_unified (unified-rc1-0, lab_tx=1, sdr_tx=0, auto_tx=0)")
        print("[dry-run] Checks: UINFO, boot disarmed, USDR_TX build_disabled, UTX_POWER defaults & bad reject,")
        print("[dry-run]   UWIFI_TX/UBLE_GATT selftests, 5x disarmed rejects, armed ble_gatt/wifi_ap/espnow,")
        print("[dry-run]   post-TX UCSI passive restore (ramp_detected=0, guard_ok=1).")
        print("[dry-run] Never calls `power 5v 0`; redacts SSIDs, passwords, and MACs.")
        return 0

    lines: list[str] = []
    if args.log:
        for log_path in args.log:
            lines.extend(log_path.read_text(encoding="utf-8", errors="replace").splitlines())
    elif args.port or args.direct_port:
        lines = run_live(
            flipper_port=args.port,
            direct_port=args.direct_port,
            s2_port=args.s2_port,
            baud=args.baud,
        )
    else:
        raise SystemExit("Specify --dry-run, --log <path>, --port <COM>, or --direct-port <COM>.")

    if args.transcript_out is not None:
        args.transcript_out.parent.mkdir(parents=True, exist_ok=True)
        args.transcript_out.write_text(
            "\n".join(_redact_line(line) for line in lines) + ("\n" if lines else ""),
            encoding="utf-8",
        )

    records = parse_rc1_transcript(lines)
    ev = evaluate_rc1_session(records, require_two_board=bool(args.s2_port))
    payload = asdict(ev)
    text = json.dumps(payload, indent=2) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if ev.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
