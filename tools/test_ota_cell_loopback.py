#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Two-board 2.4 GHz ISM bench RF loopback decoder for LTE cell & 5G NR SSB.

LicenseRef-MITNC-1.0, stdlib-only (lazy ``pyserial``). Explicitly a
**2.4 GHz ISM bench two-board RF loopback** (NOT public cellular OTA or modem
attach). Concurrently triggers ESP32-S3 ``USDR_TX`` (``lte_cell`` / ``nr_ssb``)
at ``2472 MHz`` (quiet CH13) while capturing CRC32-verified ``CAP16 12284``
IQ bursts on ESP32-S2 ``ESP-SDR``, resamples ``16 MS/s -> 1.92/3.84 MS/s``,
sweeps coarse CFO (``-50..+50 kHz``, ``2.5 kHz`` step), and runs the clean-room
TS 36.211 / TS 38.211 detectors (LTE PSS+SSS ``PCI=149, SF=0`` and NR PSS+SSS
+ PBCH/Polar MIB ``PCI=507, SFN=612, SCS=15``).

Usage:
    python -B tools/test_ota_cell_loopback.py --dry-run
    python -B tools/test_ota_cell_loopback.py --port COM5 --s2-port COM11 --freq 2472 --gain 5 --out tmp/runs/.../ota_loopback.json
"""

from __future__ import annotations

import argparse
import cmath
import json
import math
import sys
import threading
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ANALYSIS = ROOT / "analysis"
for _p in (str(HERE), str(ANALYSIS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import cell_nr_vectors as cnv  # noqa: E402
import esp_sdr_iq as iq_mod  # noqa: E402
import nr_mib_vectors as nr_mib  # noqa: E402

MODE_LABEL = "2.4GHz ISM bench two-board RF loopback"
S2_RATE_HZ = 16_000_000.0
LTE_TARGET_HZ = 1_920_000.0
NR_TARGET_HZ = 3_840_000.0
CFO_MIN_HZ = -50_000.0
CFO_MAX_HZ = 50_000.0
CFO_STEP_HZ = 2_500.0

LTE_EXPECT_PCI = 149
LTE_EXPECT_SF = 0
NR_EXPECT_PCI = 507
NR_EXPECT_SFN = 612
NR_EXPECT_SCS = 15


def resample_linear(samples: list[complex], src_hz: float, dst_hz: float) -> list[complex]:
    """Linearly resample complex baseband samples from ``src_hz`` to ``dst_hz``."""
    if not samples or src_hz <= 0 or dst_hz <= 0:
        return []
    ratio = src_hz / dst_hz
    out_len = max(1, int(math.floor((len(samples) - 1) / ratio)))
    out: list[complex] = []
    n_src = len(samples)
    for k in range(out_len):
        pos = k * ratio
        i0 = int(pos)
        frac = pos - i0
        i1 = i0 + 1 if i0 + 1 < n_src else i0
        s0 = samples[i0]
        s1 = samples[i1]
        out.append(s0 + (s1 - s0) * frac)
    return out


def apply_cfo(samples: list[complex], freq_hz: float, sample_rate_hz: float) -> list[complex]:
    """Apply complex frequency rotation ``exp(-j 2 pi f n / fs)``."""
    if abs(freq_hz) < 1e-6:
        return list(samples)
    w = -2.0 * math.pi * freq_hz / sample_rate_hz
    return [s * cmath.exp(1j * (w * i)) for i, s in enumerate(samples)]


def _cfo_candidates(
    cfo_min_hz: float = CFO_MIN_HZ,
    cfo_max_hz: float = CFO_MAX_HZ,
    cfo_step_hz: float = CFO_STEP_HZ,
) -> list[float]:
    steps = int(round((cfo_max_hz - cfo_min_hz) / cfo_step_hz))
    return [cfo_min_hz + i * cfo_step_hz for i in range(steps + 1)]


def _remove_dc(samples: list[complex]) -> list[complex]:
    if not samples:
        return []
    mr = sum(z.real for z in samples) / len(samples)
    mi = sum(z.imag for z in samples) / len(samples)
    return [complex(z.real - mr, z.imag - mi) for z in samples]


def decode_lte_with_cfo_sweep(
    iq_16m: list[complex],
    *,
    expect_pci: int | None = LTE_EXPECT_PCI,
    cfo_min_hz: float = CFO_MIN_HZ,
    cfo_max_hz: float = CFO_MAX_HZ,
    cfo_step_hz: float = CFO_STEP_HZ,
    papr_threshold_db: float = 10.0,
    min_corr: float = 0.25,
) -> dict[str, Any]:
    """Resample 16 MS/s IQ -> 1.92 MS/s and sweep CFO for LTE PSS+SSS."""
    base = resample_linear(_remove_dc(iq_16m), S2_RATE_HZ, LTE_TARGET_HZ)
    if len(base) < 2 * cnv.LTE_SYM_LEN:
        return {"detected": False, "reason": "too_short", "samples_1p92m": len(base)}

    best: dict[str, Any] = {"detected": False, "best_papr_db": -1.0, "best_cfo_hz": 0.0}
    for cfo in _cfo_candidates(cfo_min_hz, cfo_max_hz, cfo_step_hz):
        shifted = apply_cfo(base, cfo, LTE_TARGET_HZ)
        det = cnv.detect_lte_cell(
            shifted,
            papr_threshold_db=papr_threshold_db,
            min_corr=min_corr,
        )
        papr = float(det.get("pss", {}).get("papr_db", 0.0) or 0.0)
        if papr > best.get("best_papr_db", -1.0):
            best = {
                "detected": bool(det.get("detected")),
                "pci": det.get("pci"),
                "subframe": det.get("subframe"),
                "best_papr_db": round(papr, 2),
                "best_cfo_hz": cfo,
                "sss_corr": round(float(det.get("sss", {}).get("corr", 0.0) or 0.0), 4)
                if isinstance(det.get("sss"), dict)
                else None,
            }
        if det.get("detected") and (expect_pci is None or det.get("pci") == expect_pci):
            return {
                "detected": True,
                "pci": det.get("pci"),
                "subframe": det.get("subframe"),
                "best_papr_db": round(papr, 2),
                "best_cfo_hz": cfo,
                "pci_match": True if expect_pci is not None else None,
            }
    best["pci_match"] = (best.get("pci") == expect_pci) if expect_pci is not None else None
    return best


def decode_nr_with_cfo_sweep(
    iq_16m: list[complex],
    *,
    expect_pci: int | None = NR_EXPECT_PCI,
    cfo_min_hz: float = CFO_MIN_HZ,
    cfo_max_hz: float = CFO_MAX_HZ,
    cfo_step_hz: float = CFO_STEP_HZ,
    papr_threshold_db: float = 10.0,
    min_corr: float = 0.25,
) -> dict[str, Any]:
    """Resample 16 MS/s IQ -> 3.84 MS/s and sweep CFO for 5G NR PSS+SSS."""
    base = resample_linear(_remove_dc(iq_16m), S2_RATE_HZ, NR_TARGET_HZ)
    if len(base) < 3 * cnv.NR_SYM_LEN:
        return {"detected": False, "reason": "too_short", "samples_3p84m": len(base)}

    best: dict[str, Any] = {"detected": False, "best_papr_db": -1.0, "best_cfo_hz": 0.0}
    for cfo in _cfo_candidates(cfo_min_hz, cfo_max_hz, cfo_step_hz):
        shifted = apply_cfo(base, cfo, NR_TARGET_HZ)
        det = cnv.detect_nr_ssb(
            shifted,
            papr_threshold_db=papr_threshold_db,
            min_corr=min_corr,
        )
        papr = float(det.get("pss", {}).get("papr_db", 0.0) or 0.0)
        if papr > best.get("best_papr_db", -1.0):
            best = {
                "detected": bool(det.get("detected")),
                "pci": det.get("pci"),
                "best_papr_db": round(papr, 2),
                "best_cfo_hz": cfo,
                "mib_ok": False,
                "sfn": None,
            }
        if det.get("detected") and (expect_pci is None or det.get("pci") == expect_pci):
            # Optional clean-room Polar PBCH/MIB extraction when >= 4 symbols fit.
            mib_info: dict[str, Any] = {"mib_ok": False, "sfn": None, "scs_common": None}
            pss_lag = int(det.get("pss", {}).get("lag", 0) or 0)
            pss_start = max(0, pss_lag - cnv.NR_CP_LEN)
            if pss_start + 4 * cnv.NR_SYM_LEN <= len(shifted):
                mib_info = _try_decode_nr_mib(shifted[pss_start:], int(det["pci"]))
            return {
                "detected": True,
                "pci": det.get("pci"),
                "best_papr_db": round(papr, 2),
                "best_cfo_hz": cfo,
                "pci_match": True if expect_pci is not None else None,
                **mib_info,
            }
    best["pci_match"] = (best.get("pci") == expect_pci) if expect_pci is not None else None
    return best


def _try_decode_nr_mib(ssb_4sym: list[complex], pci: int) -> dict[str, Any]:
    """Attempt clean-room 1-tap equalized NR PBCH/Polar MIB decode from 4 symbols."""
    try:
        pss_seq = cnv.nr_pss_freq_sequence(pci % 3)
        pss_td = ssb_4sym[cnv.NR_CP_LEN : cnv.NR_CP_LEN + cnv.NR_FFT_LEN]
        pss_fd = iq_mod.fft_radix2(pss_td)
        # Extract 1-tap H across centered 127 subcarriers (match cell_nr_vectors map).
        h_map: dict[int, complex] = {}
        for i, ref in enumerate(pss_seq):
            k = i - 63
            if abs(ref) > 0:
                bin_idx = (k + cnv.NR_FFT_LEN) % cnv.NR_FFT_LEN
                h_map[k] = pss_fd[bin_idx] / ref
        dmrs_off = pci % 4
        syms: list[complex] = []
        for sym_idx, k_ranges in (
            (1, (range(-120, 120),)),
            (2, (range(-120, -72), range(72, 120))),
            (3, (range(-120, 120),)),
        ):
            base = sym_idx * cnv.NR_SYM_LEN + cnv.NR_CP_LEN
            fd = iq_mod.fft_radix2(ssb_4sym[base : base + cnv.NR_FFT_LEN])
            for kr in k_ranges:
                for k_off, k in enumerate(kr):
                    if (k + 120) % 4 == dmrs_off:
                        continue
                    h_k = h_map.get(max(-63, min(63, k)), 1.0 + 0j)
                    denom = (h_k.real * h_k.real + h_k.imag * h_k.imag) + 1e-9
                    bin_idx = (k + cnv.NR_FFT_LEN) % cnv.NR_FFT_LEN
                    syms.append(fd[bin_idx] * h_k.conjugate() / denom)
        if len(syms) < nr_mib.PBCH_QPSK_SYMS:
            return {"mib_ok": False, "sfn": None, "scs_common": None}
        dec = nr_mib.decode_nr_pbch(syms[: nr_mib.PBCH_QPSK_SYMS], pci=pci, noise_var=0.25, list_size=4)
        if dec.get("crc_ok"):
            pl = dec.get("payload", {})
            return {
                "mib_ok": True,
                "sfn": pl.get("sfn"),
                "scs_common": pl.get("scs_common"),
            }
    except Exception:
        pass
    return {"mib_ok": False, "sfn": None, "scs_common": None}


def _send_s3(ser: Any, cmd: str, wait_s: float) -> list[str]:
    ser.write((cmd + "\r\n").encode("ascii"))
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


def run_live_loopback(
    *,
    port: str | None,
    direct_port: str | None,
    s2_port: str,
    freq_mhz: int,
    gain: int,
    baud: int = 115200,
    s2_baud: int = 2000000,
    frames: int = 4,
) -> dict[str, Any]:
    """Run concurrent S3 TX (lte_cell / nr_ssb) + S2 CAP16 loopback capture."""
    import serial  # type: ignore[import-not-found]
    import espsdr_probe as probe_mod  # noqa: E402
    import flash_s3_via_flipper as fs3  # noqa: E402

    def _run_on_s3_port(s3_dev: str) -> dict[str, Any]:
        results: dict[str, Any] = {
            "mode": MODE_LABEL,
            "freq_mhz": freq_mhz,
            "gain": gain,
            "s2_rate_hz": S2_RATE_HZ,
            "lte_cell": [],
            "nr_ssb": [],
        }
        p = probe_mod.EspSdrClient(s2_port, baud=s2_baud)
        try:
            p.sync()
            p.command(f"FREQ {freq_mhz}")
            ser = None
            last_exc: Exception | None = None
            for _ in range(10):
                try:
                    ser = serial.Serial(s3_dev, baud, timeout=0.25)
                    break
                except (OSError, serial.SerialException) as exc:
                    last_exc = exc
                    time.sleep(0.5)
            if ser is None:
                raise last_exc or RuntimeError(f"failed to open {s3_dev}")
            with ser:
                _send_s3(ser, "UTX_ARM confirm=1 ms=60000 scope=sdr_tx", 1.0)
                for label, cmd, decoder in (
                    (
                        "lte_cell",
                        f"USDR_TX freq={freq_mhz} wf=lte_cell gain={gain} rate=40 samples=8192 bursts=120",
                        decode_lte_with_cfo_sweep,
                    ),
                    (
                        "nr_ssb",
                        f"USDR_TX freq={freq_mhz} wf=nr_ssb gain={gain} rate=40 samples=12000 bursts=80",
                        decode_nr_with_cfo_sweep,
                    ),
                ):
                    tx_done = threading.Event()

                    def _tx_worker(c: str = cmd, ev: threading.Event = tx_done) -> None:
                        try:
                            _send_s3(ser, c, 5.0)
                        finally:
                            ev.set()

                    th = threading.Thread(target=_tx_worker, daemon=True)
                    th.start()
                    try:
                        time.sleep(0.15)
                        for _ in range(frames):
                            cap = p.capture(12284, 6, fmt="cap16")
                            pairs = probe_mod.decode_cap16(cap["payload"])
                            # Match Q-sign convention from analysis/esp_sdr_iq.py.
                            iq_c = [complex(i, q) for i, q in pairs]
                            rec = decoder(iq_c)
                            rec["crc32"] = cap["crc32"]
                            results[label].append(rec)
                    finally:
                        th.join(timeout=6.0)
                _send_s3(ser, "UTX_DISARM", 1.0)
        finally:
            p.close()

        results["lte_detected_any"] = any(r.get("detected") for r in results["lte_cell"])
        results["nr_detected_any"] = any(r.get("detected") for r in results["nr_ssb"])
        return results

    if direct_port:
        return _run_on_s3_port(direct_port)

    st = fs3.reopen_control_storage(port=port)
    opened_bridge = False
    try:
        fs3.send_cli(st, f'loader open "{fs3.FAP_PATH}" bridge=1,baud={baud}')
        opened_bridge = True
        fs3._safe_stop_storage(st)
        st = None
        cdc1 = fs3.wait_for_cdc1(timeout_s=10.0)
        time.sleep(0.5)
        return _run_on_s3_port(cdc1)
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
    ap = argparse.ArgumentParser(description=f"{MODE_LABEL} decoder & live runner.")
    ap.add_argument("--port", default="COM5", help="Flipper control port (default: COM5).")
    ap.add_argument("--direct-port", help="Already-open S3 bridge port (e.g. COM6).")
    ap.add_argument("--s2-port", default="COM11", help="ESP32-S2 ESP-SDR port (default: COM11).")
    ap.add_argument("--freq", type=int, default=2472, help="ISM bench center MHz (default: 2472).")
    ap.add_argument("--gain", type=int, default=5, help="S3 ISM TX gain 0..6 (default: 5).")
    ap.add_argument("--frames", type=int, default=4, help="CAP16 frames per waveform (default: 4).")
    ap.add_argument("--out", type=Path, help="Optional JSON output path.")
    ap.add_argument("--dry-run", action="store_true", help="Print planned loopback config and exit 0.")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.dry_run:
        mode = f"direct-port={args.direct_port}" if args.direct_port else f"flipper-bridge={args.port}"
        print(f"[dry-run] {MODE_LABEL}")
        print(f"[dry-run] S3={mode}, S2={args.s2_port}, freq={args.freq} MHz, gain={args.gain}, frames={args.frames}")
        print("[dry-run] Waveforms: lte_cell (rate=40, samples=8192, bursts=120), nr_ssb (rate=40, samples=12000, bursts=80)")
        print("[dry-run] CFO sweep: -50..+50 kHz (2.5 kHz step), resampling 16 MS/s -> 1.92/3.84 MS/s.")
        return 0

    res = run_live_loopback(
        port=args.port,
        direct_port=args.direct_port,
        s2_port=args.s2_port,
        freq_mhz=args.freq,
        gain=args.gain,
        frames=args.frames,
    )
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
