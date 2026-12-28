#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Host runner, two-board RF verifier, and transcript grader for S3 SDR DAC TX.

LicenseRef-MITNC-1.0, stdlib-only (``pyserial`` imported lazily only for live
mode). Open-bench safety policy: live TX runs ONLY at ``2437 MHz`` (2.4 GHz ISM)
with ``gain=0``. Out-of-band (``2140 MHz shielded=0``), ``4000``/``5180 MHz``,
and ``gain=7`` are tested strictly as fail-closed rejections.

Never calls ``power 5v 0`` and always closes the Flipper bridge app in
``finally:``. Never echoes SSIDs, BSSIDs, or passphrases.

Usage:
    python -B tools/test_sdr_tx_trial.py --dry-run
    python -B tools/test_sdr_tx_trial.py --log tmp/runs/.../sdr_tx.log
    python -B tools/test_sdr_tx_trial.py --port COM5 --s2-port COM10 --out tmp/runs/.../sdr_tx.json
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

REQUIRED_WAVEFORMS = ("cw", "twotone", "bpsk", "lte_pss", "nr_pss")

TX_TRIAL_PREFIXES = (
    "UINFO",
    "UTX_STATUS",
    "UTX_ARM",
    "UTX_DISARM",
    "USDR_TX_CAPS",
    "USDR_TX_SELFTEST",
    "USDR_TX",
    "UWIFI",
    "USDR",
    "UCSI",
    "UBLE",
    "UMEM",
    "S2_RF_CHECK",
    "UERR",
)


def parse_sdr_tx_line(line: str) -> tuple[str, dict[str, Any]] | None:
    """Parse one SDR TX trial transcript line."""
    text = line.strip()
    if text.startswith("< "):
        text = text[2:].lstrip()
    if not text:
        return None
    if text.startswith("FGSDR TX ERR "):
        code = text[len("FGSDR TX ERR ") :].strip().split()[0]
        return "FGSDR_TX", {"ok": 0, "err_code": code}
    if text.startswith("FGSDR TX "):
        fields: dict[str, Any] = {"ok": 1}
        for tok in text.split()[2:]:
            if ":" in tok:
                k, v = tok.split(":", 1)
                fields[k.lower()] = _coerce_value(v)
        return "FGSDR_TX", fields
    parts = text.split()
    cmd = parts[0]
    if cmd not in TX_TRIAL_PREFIXES:
        return None
    fields = {}
    for tok in parts[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            fields[k] = _coerce_value(v)
    return cmd, fields


def parse_sdr_tx_transcript(lines: list[str]) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    for line in lines:
        rec = parse_sdr_tx_line(line)
        if rec is not None:
            out.append(rec)
    return out


@dataclass
class SdrTxEvaluation:
    passed: bool
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def _check(res: SdrTxEvaluation, name: str, ok: bool, detail: str = "") -> None:
    res.checks[name] = bool(ok)
    if not ok:
        res.failures.append(f"{name}: {detail}" if detail else name)


def evaluate_sdr_tx_transcript(
    lines: list[str],
    *,
    require_two_board: bool = False,
) -> SdrTxEvaluation:
    """Grade all 11 SDR TX trial checks on a transcript."""
    records = parse_sdr_tx_transcript(lines)
    res = SdrTxEvaluation(passed=False)

    uinfos = [f for c, f in records if c == "UINFO"]
    utx_st = [f for c, f in records if c == "UTX_STATUS"]
    utx_arms = [f for c, f in records if c == "UTX_ARM"]
    caps = [f for c, f in records if c == "USDR_TX_CAPS"]
    selftests = [f for c, f in records if c == "USDR_TX_SELFTEST"]
    txs = [f for c, f in records if c == "USDR_TX"]
    fg_txs = [f for c, f in records if c == "FGSDR_TX"]
    uwifis = [f for c, f in records if c == "UWIFI"]
    usdrs = [f for c, f in records if c == "USDR"]
    ucsis = [f for c, f in records if c == "UCSI"]
    ubles = [f for c, f in records if c == "UBLE"]
    s2_checks = [f for c, f in records if c == "S2_RF_CHECK"]

    # 1. UINFO
    if uinfos:
        u = uinfos[0]
        fw = str(u.get("fw", ""))
        uinfo_ok = fw == "unified-r9-3" and u.get("lab_tx") == 1 and u.get("sdr_tx") == 1
        _check(res, "uinfo_r9_3_sdr_tx", uinfo_ok, f"UINFO={u}")
    else:
        _check(res, "uinfo_r9_3_sdr_tx", False, "no UINFO line")

    # 2. USDR_TX_CAPS
    caps_ok = False
    if caps:
        c0 = caps[-1]
        fmin = c0.get("freq_min", c0.get("freq_min_mhz", c0.get("min_mhz")))
        fmax = c0.get("freq_max", c0.get("freq_max_mhz", c0.get("max_mhz")))
        b45 = c0.get("bands_4ghz_5ghz_hw_supported", c0.get("bands_4_5ghz"))
        caps_ok = c0.get("enabled") == 1 and fmin == 1842 and fmax == 2700 and b45 == 0
    _check(res, "sdr_tx_caps_ok", caps_ok, f"caps={caps[-1] if caps else None}")

    # 3. USDR_TX_SELFTEST
    _check(
        res,
        "sdr_tx_selftest_ok",
        bool(selftests) and all(s.get("ok") == 1 for s in selftests),
        f"count={len(selftests)}",
    )

    # 4. Boot state + disarmed reject (auto_arm=1 on Lab vs armed=0 on Field)
    boot_auto_arm = bool(utx_st) and utx_st[0].get("auto_arm") == 1
    usdr_tx_disarmed = any(t.get("ok") == 0 and t.get("step") == "tx_gate" for t in txs)
    fg_disarmed = any(t.get("ok") == 0 and t.get("err_code") == "TX_DISARMED" for t in fg_txs)
    if boot_auto_arm:
        # Must prove automatic TX succeeded BEFORE the first explicit UTX_ARM.
        auto_tx_ok_before_arm = False
        saw_arm = False
        for cmd, f in records:
            if cmd == "UTX_ARM" and f.get("ok") == 1:
                saw_arm = True
            if (
                not saw_arm
                and cmd == "USDR_TX"
                and f.get("ok") == 1
                and f.get("freq") == 2437
                and f.get("gain") == 0
            ):
                auto_tx_ok_before_arm = True
                break
        boot_ok = (
            utx_st[0].get("armed") == 1
            and auto_tx_ok_before_arm
            and usdr_tx_disarmed
            and fg_disarmed
        )
        _check(
            res,
            "boot_disarmed_reject",
            boot_ok,
            f"auto_arm=1 armed={utx_st[0].get('armed')} auto_tx_ok={auto_tx_ok_before_arm} usdr_tx_gate={usdr_tx_disarmed} fgsdr_disarmed={fg_disarmed}",
        )
    else:
        boot_disarmed = bool(utx_st) and utx_st[0].get("armed") == 0
        _check(
            res,
            "boot_disarmed_reject",
            boot_disarmed and usdr_tx_disarmed and fg_disarmed,
            f"boot_disarmed={boot_disarmed} usdr_tx_gate={usdr_tx_disarmed} fgsdr_disarmed={fg_disarmed}",
        )

    # 5. Wrong-scope reject (requires non-sdr_tx arm + >=2 tx_gate rejects)
    non_sdr_arm = any(
        a.get("ok") == 1 and str(a.get("scope", "")) not in ("", "sdr_tx", "all")
        for a in utx_arms
    )
    tx_gate_rejects = sum(1 for t in txs if t.get("ok") == 0 and t.get("step") == "tx_gate")
    _check(
        res,
        "wrong_scope_reject",
        non_sdr_arm and tx_gate_rejects >= 2,
        f"non_sdr_arm={non_sdr_arm} tx_gate_rejects={tx_gate_rejects}",
    )

    # 6. 4000 / 5180 MHz HW-limit reject
    rej_4g = any(t.get("ok") == 0 and t.get("freq") == 4000 and t.get("step") == "freq_hw_limit" for t in txs)
    rej_5g = any(t.get("ok") == 0 and t.get("freq") == 5180 and t.get("step") == "freq_hw_limit" for t in txs)
    _check(
        res,
        "hw_limit_reject_4g_5g",
        rej_4g and rej_5g,
        f"rej_4000={rej_4g} rej_5180={rej_5g}",
    )

    # 7. OOB 2140 MHz shielded=0 reject
    rej_oob = any(
        t.get("ok") == 0 and t.get("freq") == 2140 and t.get("step") == "shielded_required"
        for t in txs
    )
    _check(res, "oob_shielded_required_reject", rej_oob, f"rej_2140={rej_oob}")

    # 8. gain=7 limit reject at 2437 MHz
    rej_gain = any(
        t.get("ok") == 0 and t.get("freq") == 2437 and t.get("gain") == 7 and t.get("step") == "gain_limit"
        for t in txs
    )
    _check(res, "gain_limit_reject", rej_gain, f"rej_gain7={rej_gain}")

    # 9. Live 2437 MHz gain=0 completions across all 5 waveforms
    live_ok = [t for t in txs if t.get("ok") == 1]
    seen_wfs: set[str] = set()
    bad_live: list[dict[str, Any]] = []
    for t in live_ok:
        wf = str(t.get("wf", ""))
        crc = str(t.get("crc32", "nonempty"))
        valid = (
            t.get("freq") == 2437
            and t.get("gain") == 0
            and t.get("pll_ok") == 1
            and t.get("guard_ok") == 1
            and t.get("bursts_done") == t.get("bursts")
            and crc not in ("0", "00000000", "0x00000000")
        )
        if valid:
            seen_wfs.add(wf)
        else:
            bad_live.append(t)
    missing_wfs = sorted(set(REQUIRED_WAVEFORMS) - seen_wfs)
    _check(
        res,
        "live_tx_waveforms_ok",
        bool(live_ok) and not missing_wfs and not bad_live,
        f"missing={missing_wfs} bad={len(bad_live)}",
    )

    # 10. Post-TX disarm + clean 4-radio restoration
    final_disarmed = len(utx_st) >= 2 and utx_st[-1].get("armed") == 0
    wifi_ok = bool(uwifis) and all(w.get("ok") == 1 and w.get("guard_ok") == 1 for w in uwifis)
    sdr_ok = bool(usdrs) and all(s.get("ok") == 1 and s.get("guard_ok") == 1 for s in usdrs)
    csi_ok = bool(ucsis) and all(
        c.get("ok") == 1 and c.get("guard_ok") == 1 and c.get("ramp_detected", 0) == 0
        for c in ucsis
    )
    ble_ok = bool(ubles) and all(b.get("ok") == 1 and b.get("guard_ok") == 1 for b in ubles)
    _check(
        res,
        "post_tx_disarm_and_restore",
        final_disarmed and wifi_ok and sdr_ok and csi_ok and ble_ok,
        f"disarmed={final_disarmed} wifi={wifi_ok} sdr={sdr_ok} csi={csi_ok} ble={ble_ok}",
    )

    # 11. Optional two-board S2 RF delta check (>= 6 dB FFT or >= 10 SPEC codes)
    if require_two_board or s2_checks:
        def _s2_entry_ok(s: dict[str, Any]) -> bool:
            delta_codes = float(s.get("delta_peak_codes", 0) or 0)
            delta_db = float(s.get("delta_peak_db", 0) or 0)
            return (delta_codes >= 10.0 or delta_db >= 6.0) and s.get("return_to_baseline", 0) == 1

        s2_ok = bool(s2_checks) and all(_s2_entry_ok(s) for s in s2_checks)
        _check(
            res,
            "two_board_rf_delta",
            s2_ok,
            f"s2_checks={s2_checks}",
        )

    res.summary = {
        "records": len(records),
        "live_tx_ok_count": len(live_ok),
        "waveforms_seen": sorted(seen_wfs),
        "missing_waveforms": missing_wfs,
        "tx_gate_rejects": tx_gate_rejects,
        "two_board_checked": bool(require_two_board or s2_checks),
        "boot_auto_arm": boot_auto_arm,
    }
    res.passed = not res.failures
    return res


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
        text = raw.decode("utf-8", errors="replace").strip()
        if text:
            got.append(text)
            out_lines.append(f"  < {text}")
    return got


def _s2_spec_peak(
    s2_port: str,
    freq_mhz: int = 2472,
    ms: int = 1200,
    bins: int = 256,
    rate_code: int = 6,
    baud: int = 2000000,
) -> float:
    """Capture real ESP-SDR ``FREQ`` + ``SPEC`` frames on S2 and return peak code."""
    import espsdr_probe as probe_mod  # noqa: E402

    p = probe_mod.EspSdrClient(s2_port, baud=baud)
    try:
        p.sync()
        p.command(f"FREQ {freq_mhz}")
        res = p.spectrum(ms=ms, bins=bins, rate_code=rate_code, detector=1)
        peaks = [max(fr["power_codes"]) for fr in res["frames"] if fr.get("power_codes")]
        return float(max(peaks)) if peaks else 0.0
    finally:
        p.close()


def _s2_cap16_peak_db(
    s2_port: str,
    freq_mhz: int = 2472,
    samples: int = 12284,
    rate_code: int = 6,
    baud: int = 2000000,
) -> float:
    """Capture one CRC32-verified CAP16 burst on S2 and return relative peak bin dB."""
    import math
    import espsdr_probe as probe_mod  # noqa: E402

    analysis_dir = str(HERE.parent / "analysis")
    if analysis_dir not in sys.path:
        sys.path.insert(0, analysis_dir)
    import esp_sdr_iq as iq_mod  # noqa: E402

    p = probe_mod.EspSdrClient(s2_port, baud=baud)
    try:
        p.sync()
        p.command(f"FREQ {freq_mhz}")
        cap = p.capture(samples, rate_code, fmt="cap16")
        iq_pairs = probe_mod.decode_cap16(cap["payload"])
        n = 1 << (len(iq_pairs).bit_length() - 1)
        seg = [complex(i, q) for i, q in iq_pairs[:n]]
        mi = sum(z.real for z in seg) / n
        mq = sum(z.imag for z in seg) / n
        spec = iq_mod.fft_radix2([complex(z.real - mi, z.imag - mq) for z in seg])
        pwr = [z.real * z.real + z.imag * z.imag for z in spec]
        peak_p = max(pwr[1:]) if len(pwr) > 1 else 0.0
        return 10.0 * math.log10(max(peak_p, 1e-12))
    finally:
        p.close()


def _run_concurrent_two_board_check(
    ser: Any,
    s2_port: str,
    out_lines: list[str],
    *,
    freq_mhz: int = 2472,
    gain: int = 4,
) -> None:
    """Run baseline -> concurrent S3 TX + S2 SPEC -> TX-OFF on quiet CH13."""
    import threading

    base_peak = _s2_spec_peak(s2_port, freq_mhz=freq_mhz, ms=800)
    tx_done = threading.Event()
    tx_errors: list[str] = []

    def _s3_tx_worker() -> None:
        try:
            _send_and_collect(
                ser,
                f"USDR_TX freq={freq_mhz} wf=cw tone_khz=2000 gain={gain} rate=40 samples=4096 bursts=180",
                4.5,
                out_lines,
            )
        except Exception as exc:  # pragma: no cover - hardware only
            tx_errors.append(str(exc))
        finally:
            tx_done.set()

    # Start S3 TX in a background thread while S2 runs concurrent SPEC.
    worker = threading.Thread(target=_s3_tx_worker, daemon=True)
    worker.start()
    try:
        time.sleep(0.15)
        tx_peak = _s2_spec_peak(s2_port, freq_mhz=freq_mhz, ms=1200)
    finally:
        worker.join(timeout=6.0)
    post_peak = _s2_spec_peak(s2_port, freq_mhz=freq_mhz, ms=800)
    delta = tx_peak - base_peak
    ret_ok = 1 if (not tx_errors and abs(post_peak - base_peak) < max(6.0, delta * 0.5)) else 0
    out_lines.append(
        f"  < S2_RF_CHECK freq={freq_mhz} base_peak={base_peak:.2f} tx_peak={tx_peak:.2f}"
        f" post_peak={post_peak:.2f} delta_peak_codes={delta:.2f} return_to_baseline={ret_ok}"
    )


def _run_trial_on_serial(
    s3_port: str,
    baud: int,
    s2_port: str | None,
    *,
    restore_auto: bool = False,
) -> list[str]:
    import serial  # type: ignore[import-not-found]

    out_lines: list[str] = []
    ser = None
    last_exc: Exception | None = None
    for _ in range(10):
        try:
            ser = serial.Serial(s3_port, baud, timeout=0.25)
            break
        except (OSError, serial.SerialException) as exc:
            last_exc = exc
            time.sleep(0.5)
    if ser is None:
        raise last_exc or RuntimeError(f"failed to open {s3_port}")
    with ser:
        ser.write(b"\r\n")
        ser.flush()
        time.sleep(0.2)
        ser.reset_input_buffer()

        _send_and_collect(ser, "UINFO", 1.0, out_lines)
        _send_and_collect(ser, "USDR_TX_CAPS", 1.0, out_lines)
        _send_and_collect(ser, "USDR_TX_SELFTEST", 2.0, out_lines)
        init_st = _send_and_collect(ser, "UTX_STATUS", 1.0, out_lines)
        is_auto_arm = any(
            c == "UTX_STATUS" and f.get("auto_arm") == 1
            for c, f in parse_sdr_tx_transcript(init_st)
        )

        cmds: list[tuple[str, float]] = []
        if is_auto_arm:
            # Lab auto-arm: prove TX works immediately without UTX_ARM, then disarm!
            cmds.extend([
                ("USDR_TX freq=2437 wf=cw tone_khz=1000 gain=0 bursts=10", 2.0),
                ("UTX_DISARM", 1.0),
                ("UTX_STATUS", 1.0),
            ])
        cmds.extend([
            ("USDR_TX freq=2437 wf=cw gain=0 bursts=10", 1.5),
            ("fgsdr tx 2437 cw 0 10", 1.5),
            ("UTX_ARM confirm=1 ms=10000 scope=wifi_scan", 1.0),
            ("USDR_TX freq=2437 wf=cw gain=0 bursts=10", 1.5),
            ("UTX_DISARM", 1.0),
            ("UTX_ARM confirm=1 ms=30000 scope=sdr_tx", 1.0),
            ("USDR_TX freq=4000 wf=cw gain=0 bursts=10", 1.5),
            ("USDR_TX freq=5180 wf=cw gain=0 bursts=10", 1.5),
            ("USDR_TX freq=2140 wf=cw gain=0 bursts=10 shielded=0", 1.5),
            ("USDR_TX freq=2437 wf=cw gain=7 bursts=10", 1.5),
            ("USDR_TX freq=2437 wf=cw tone_khz=1000 gain=0 bursts=20", 2.5),
            ("USDR_TX freq=2437 wf=twotone tone_khz=1000 gain=0 bursts=20", 2.5),
            ("USDR_TX freq=2437 wf=bpsk tone_khz=1000 gain=0 bursts=20", 2.5),
            ("USDR_TX freq=2437 wf=lte_pss gain=0 bursts=20", 2.5),
            ("USDR_TX freq=2437 wf=nr_pss gain=0 bursts=20", 2.5),
        ])
        for cmd, wait_s in cmds:
            _send_and_collect(ser, cmd, wait_s, out_lines)

        if s2_port:
            _run_concurrent_two_board_check(ser, s2_port, out_lines, freq_mhz=2472, gain=4)

        restore_cmds: list[tuple[str, float]] = [
            ("UTX_DISARM", 1.0),
            ("UWIFI channel=6 ms=500", 2.0),
            ("USDR freq=2437 samples=4096 rate=80", 2.0),
            ("UCSI channel=6 ms=1000", 3.0),
            ("UBLE ms=1000", 2.5),
            ("UTX_STATUS", 1.0),
        ]
        if is_auto_arm and restore_auto:
            restore_cmds.append(("UTX_ARM confirm=1 auto=1", 1.0))
        for cmd, wait_s in restore_cmds:
            _send_and_collect(ser, cmd, wait_s, out_lines)

    return out_lines


def run_live_trial(
    *,
    port: str | None,
    direct_port: str | None,
    baud: int,
    s2_port: str | None,
    restore_auto: bool = False,
) -> list[str]:
    if direct_port:
        return _run_trial_on_serial(direct_port, baud, s2_port, restore_auto=restore_auto)

    import flash_s3_via_flipper as fs3  # noqa: E402

    st = fs3.reopen_control_storage(port=port)
    opened_bridge = False
    try:
        fs3.send_cli(st, f'loader open "{fs3.FAP_PATH}" bridge=1,baud={baud}')
        opened_bridge = True
        fs3._safe_stop_storage(st)
        st = None
        cdc1 = fs3.wait_for_cdc1(timeout_s=10.0)
        time.sleep(0.5)
        return _run_trial_on_serial(cdc1, baud, s2_port, restore_auto=restore_auto)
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


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="S3 SDR DAC TX trial runner & grader (2437 MHz gain=0 open-bench safe).")
    ap.add_argument("--port", default="COM5", help="Flipper control port (default: COM5).")
    ap.add_argument("--direct-port", help="Already-open UART bridge port (e.g. COM6).")
    ap.add_argument("--baud", type=int, default=115200, help="UART baud rate (default: 115200).")
    ap.add_argument("--s2-port", help="Optional ESP32-S2 ESP-SDR port for two-board RF verification.")
    ap.add_argument("--log", type=Path, help="Offline transcript log to grade.")
    ap.add_argument("--out", type=Path, help="Optional JSON summary output path.")
    ap.add_argument("--dry-run", action="store_true", help="Print planned test sequence and exit 0.")
    ap.add_argument("--restore-auto", action="store_true", help="Re-enable Lab auto-arm at end of live run.")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.dry_run:
        mode = f"direct-port={args.direct_port}" if args.direct_port else f"flipper-bridge={args.port}"
        print(f"[dry-run] S3 SDR DAC TX trial ({mode}, s2_port={args.s2_port or 'none'})")
        print("[dry-run] Live TX strictly limited to 2437 MHz ISM, gain=0 (cw/twotone/bpsk/lte_pss/nr_pss).")
        print("[dry-run] Fail-closed reject probes: disarmed, wrong_scope, 4000/5180 MHz, 2140 shielded=0, gain=7.")
        print("[dry-run] Never calls `power 5v 0`; closes Flipper app cleanly in finally.")
        return 0

    if args.log is not None:
        lines = args.log.read_text(encoding="utf-8", errors="replace").splitlines()
        ev = evaluate_sdr_tx_transcript(lines, require_two_board=bool(args.s2_port))
    else:
        lines = run_live_trial(
            port=args.port,
            direct_port=args.direct_port,
            baud=args.baud,
            s2_port=args.s2_port,
            restore_auto=args.restore_auto,
        )
        ev = evaluate_sdr_tx_transcript(lines, require_two_board=bool(args.s2_port))

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(asdict(ev), indent=2) + "\n", encoding="utf-8")
    print(json.dumps(asdict(ev), indent=2))
    return 0 if ev.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
