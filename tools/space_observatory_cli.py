#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Unified FlipperGotchi Space Observatory & Field Experiment CLI (D07).

Single entry point for desktop diagnostics, guided Stage 2 field comparisons
(indoor / window / outdoor / antenna orientation), satellite pass planning and
execution, portable Walk Survey import/validation, and comparative reporting.

Subcommands:
- ``desk``: Execute desktop campaign (D01-D06) using single-process COM12 ownership.
- ``field``: Guided F1a/F1b/F1c/F1d capture with environment and antenna labels.
- ``satellite``: F1e/D06 satellite pass planner (``--plan-only``) and passive runner.
- ``portable``: F2 Walk Survey bundle importer, MARK/drop validator & summary.
- ``report``: Aggregate any desk/field/satellite/portable outputs into one comparison report.

Examples:
    python -B tools/space_observatory_cli.py desk --source mock --out-dir private/so_desk
    python -B tools/space_observatory_cli.py field --source live --port COM12 --env outdoor --antenna-orient vertical --duration-s 300 --out-dir C:/fg/field_f1c
    python -B tools/space_observatory_cli.py satellite --plan-only --hours 24 --min-el 15 --cache-dir private/catalog_cache --out-dir C:/fg/f1e_plan
    python -B tools/space_observatory_cli.py portable --walk-dirs D:/walk1 D:/walk2 D:/walk3 --out-dir C:/fg/f2_portable
    python -B tools/space_observatory_cli.py report --campaign-dir C:/fg/so_desktop_campaign --out-dir C:/fg/so_desktop_campaign/summary
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
for _sub in (ROOT / "analysis", ROOT / "tools"):
    if str(_sub) not in sys.path:
        sys.path.insert(0, str(_sub))

import auto_satellite_observatory as satobs  # noqa: E402
import receiver_diagnostics as rxdiag  # noqa: E402
import s3_iq_capture as s3cap  # noqa: E402
import satellite_catalog as satcat  # noqa: E402
import satellite_signal_tracking as sattrk  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402
import sky_ephemeris as sky  # noqa: E402

SCHEMA_VERSION = "fg-space-obs-cli-v1"
FIELD_BAND_PRESETS: dict[str, tuple[int, ...]] = {
    "eu_band1": (2140,),
    "eu_band7": (2655,),
    "sband_2278": (2278,),
    "ble_ref": (2402, 2426, 2480),
}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json_md(out_dir: Path, stem: str, data: dict[str, Any], md: str) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jp = out_dir / f"{stem}.json"
    mp = out_dir / f"{stem}.md"
    jp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    mp.write_text(md, encoding="utf-8")
    return {"json": str(jp), "markdown": str(mp)}


def _run_field_capture_segment(
    *,
    source: str,
    port: str | None,
    transport: str,
    env_label: str,
    antenna_orient: str,
    bands: Sequence[str],
    duration_s: float,
    bursts_per_freq: int,
    samples: int,
    out_dir: Path,
    seed: int = 2027,
) -> dict[str, Any]:
    """Capture one labeled F1 environment/antenna segment (mock or live RX-only)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    freqs: list[tuple[str, int]] = []
    for b_name in bands:
        b_key = b_name.strip().lower()
        if b_key in FIELD_BAND_PRESETS:
            for fm in FIELD_BAND_PRESETS[b_key]:
                freqs.append((b_key, fm))
        else:
            try:
                freqs.append((f"f{int(b_key)}", int(b_key)))
            except ValueError:
                raise ValueError(f"unknown field band preset {b_name!r}; expected {sorted(FIELD_BAND_PRESETS)} or integer MHz")

    t0 = dt.datetime.now(dt.timezone.utc)
    band_results: dict[str, Any] = {}
    ble_pkts: list[dict[str, Any]] = []
    total_bursts = 0
    total_crc_ok = 0
    last_dev_state: dict[str, Any] = {}

    if source == "live":
        if not port:
            raise ValueError("--port is required for field --source live")
        ok_ser, msg_ser = s3cap.check_pyserial_available()
        if not ok_ser:
            raise RuntimeError(msg_ser)

    n_samp = int(samples) if source == "live" else min(int(samples), 4096)
    for b_label, freq_mhz in freqs:
        if source == "mock":
            # Deterministic environment-dependent SNR offset so comparisons are testable.
            env_bonus = {"indoor": 0.0, "window": 4.0, "outdoor": 8.0}.get(env_label, 0.0)
            is_ble = freq_mhz in (2402, 2426, 2480)
            nf_val = round(-2.0 + (0.4 if is_ble else 0.0), 3)
            dc_val = 12.6
            if is_ble:
                ch_n = 37 if freq_mhz == 2402 else (38 if freq_mhz == 2426 else 39)
                syn = rxdiag.synthesize_ble_adv_iq16msps(
                    ch_n,
                    bytes([0x02, 0x11, 0x22, 0x33, 0x44, 0x55]),
                    b"FIELD-MOCK",
                    cfo_hz=float(freq_mhz) * -4.2,
                    snr_db=12.0 + env_bonus,
                    gain=48.0,
                    seed=seed + freq_mhz,
                )
                dec = rxdiag.decode_ble_1m_iq(syn["iq"], float(freq_mhz), channels=(ch_n,))
                for pk in dec["packets"]:
                    ble_pkts.append({
                        "t_s": t0.timestamp(),
                        "channel_freq_mhz": float(freq_mhz),
                        "adva_hash": pk.get("adva_hash"),
                        "cfo_hz": float(pk["cfo_hz"]),
                    })
            total_bursts += bursts_per_freq
            total_crc_ok += bursts_per_freq
            band_results[f"{b_label}_{freq_mhz}mhz"] = {
                "band": b_label,
                "freq_mhz": freq_mhz,
                "bursts": bursts_per_freq,
                "crc_ok": bursts_per_freq,
                "noise_floor_db_median": nf_val,
                "dc_offset_lsb_median": dc_val,
                "ble_decoded": 1 if is_ble else 0,
                "lte_mib_decoded": 0,
                "nr_mib_decoded": 0,
            }
        else:
            cap = s3cap.run_capture_session(
                port=port,
                freq_mhz=freq_mhz,
                samples=n_samp,
                rate_msps=16,
                bursts=bursts_per_freq,
                gain="auto",
                transport=transport,
                calibrate_utc_clock=True,
            )
            last_dev_state = dict(cap.get("final_device_state") or {})
            raw_p = cap["payload"]
            seg_dir = out_dir / "raw_iq" / f"{env_label}_{antenna_orient}"
            seg_dir.mkdir(parents=True, exist_ok=True)
            meta_save = {k: v for k, v in cap.items() if k != "payload"}
            sdr.save_iq8_capture(seg_dir / f"{b_label}_{freq_mhz}mhz", raw_p, metadata=meta_save, bursts=cap["bursts"])

            nf_vals: list[float] = []
            dc_vals: list[float] = []
            ble_cnt = 0
            c_ok = 0
            is_ble = freq_mhz in (2402, 2426, 2480)
            for b in cap["bursts"]:
                total_bursts += 1
                if b.get("crc_ok", True):
                    c_ok += 1
                    total_crc_ok += 1
                off = int(b["byte_offset"])
                nb = int(b["bytes"])
                iq = sdr.iq8_unpack(raw_p[off : off + nb], negate_q=True)
                mi = sum(v.real for v in iq) / len(iq)
                mq = sum(v.imag for v in iq) / len(iq)
                dc_vals.append(math.hypot(mi, mq))
                sp = sdr.compute_spectrum(iq, 16e6, fft_size=1024, remove_dc=True, normalize="power")
                nf_vals.append(float(statistics.median(sp["psd_db"])))
                if is_ble:
                    ch_n = 37 if freq_mhz == 2402 else (38 if freq_mhz == 2426 else 39)
                    dec = rxdiag.decode_ble_1m_iq(iq, float(freq_mhz), sample_rate_hz=16e6, channels=(ch_n,))
                    t_b = float(b.get("burst_start_utc_epoch_s", t0.timestamp()))
                    for pk in dec["packets"]:
                        ble_cnt += 1
                        ble_pkts.append({
                            "t_s": t_b,
                            "channel_freq_mhz": float(freq_mhz),
                            "adva_hash": pk.get("adva_hash"),
                            "cfo_hz": float(pk["cfo_hz"]),
                        })

            band_results[f"{b_label}_{freq_mhz}mhz"] = {
                "band": b_label,
                "freq_mhz": freq_mhz,
                "bursts": len(cap["bursts"]),
                "crc_ok": c_ok,
                "noise_floor_db_median": round(statistics.median(nf_vals), 3) if nf_vals else None,
                "dc_offset_lsb_median": round(statistics.median(dc_vals), 3) if dc_vals else None,
                "ble_decoded": ble_cnt,
                "lte_mib_decoded": 0,
                "nr_mib_decoded": 0,
            }

    cfo_model = rxdiag.estimate_multi_source_ble_cfo_model(ble_pkts)
    rec = {
        "schema": "fg-field-f1-record-v1",
        "kind": "field",
        "source": source,
        "recorded_at_utc": _utc_now_iso(),
        "env_label": env_label,
        "antenna_orient": antenna_orient,
        "requested_duration_s": float(duration_s),
        "total_bursts": total_bursts,
        "total_crc_ok": total_crc_ok,
        "ble_packets_decoded": len(ble_pkts),
        "ble_multi_source_cfo_model": cfo_model,
        "bands": band_results,
        "device_state": last_dev_state,
    }
    md_lines = [
        f"# Stage 2 Field Capture — `{env_label}` / `{antenna_orient}` (`{source}`)",
        "",
        f"- Bursts CRC32 OK: `{total_crc_ok}/{total_bursts}` | BLE CRC-24 decoded: `{len(ble_pkts)}` | RX XTAL median: `{cfo_model['rx_xtal_offset_ppm_median']} ppm`",
        "",
        "| Band | Freq (MHz) | Bursts OK | Noise Floor (dB) | DC (LSB) | BLE Decoded |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for k, bv in sorted(band_results.items()):
        md_lines.append(
            f"| `{bv['band']}` | {bv['freq_mhz']} | {bv['crc_ok']}/{bv['bursts']} | "
            f"{bv['noise_floor_db_median']} | {bv['dc_offset_lsb_median']} | {bv['ble_decoded']} |"
        )
    md_lines.append("")
    stem = f"field_{env_label}_{antenna_orient}"
    _write_json_md(out_dir, stem, rec, "\n".join(md_lines))
    return rec


def cmd_desk(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "subcommand": "desk",
        "source": args.source,
        "started_utc": _utc_now_iso(),
        "steps": {},
    }

    # D02: Multi-band long-term RX characterization (single-process COM12 owner).
    d02_dir = out_dir / "d02_long_term_rx"
    d02_rep = rxdiag.run_long_term_receiver_campaign(
        source=args.source,
        out_dir=d02_dir,
        port=args.port,
        transport=args.transport,
        duration_s=args.d02_duration_s,
        interval_s=args.d02_interval_s,
        max_cycles=args.d02_max_cycles,
        seed=args.seed,
    )
    summary["steps"]["D02"] = {
        "cycles_completed": d02_rep["cycles_completed"],
        "total_bursts": d02_rep["total_bursts"],
        "total_crc_ok": d02_rep["total_crc_ok"],
        "ble_packets": d02_rep["ble_multi_source_cfo_model"]["packet_count"],
        "rx_xtal_ppm_median": d02_rep["ble_multi_source_cfo_model"]["rx_xtal_offset_ppm_median"],
        "usb_error_count": d02_rep["usb_error_count"],
        "report_json": str(d02_dir / "long_term_rx_report.json"),
    }

    # D04: Satellite catalog screening (offline cache or demo).
    orb = satcat.load_orbital_catalog(cache_dir=args.cache_dir, allow_network=args.allow_network)
    txs = satcat.load_transmitter_catalog(cache_dir=args.cache_dir, allow_network=args.allow_network)
    joined = satcat.join_orbital_and_transmitter_catalogs(orb["elements"], txs["transmitters"])
    screened = satcat.score_and_filter_satellite_targets(joined["targets"], observer_region=args.region)
    d04_dir = out_dir / "d04_catalog_screening"
    screen_clean = {
        **screened,
        "tiers": {
            k: [{fk: fv for fk, fv in r.items() if fk not in ("element", "transmitter")} for r in rows]
            for k, rows in screened["tiers"].items()
        },
    }
    _write_json_md(
        d04_dir,
        "d04_target_screening",
        screen_clean,
        f"# D04 Target Screening (`{args.region}`)\n\n"
        f"- Counts: `{json.dumps(screened['counts'])}`\n"
        f"- Note: {screened['d2c_regional_note']}\n",
    )
    summary["steps"]["D04"] = {
        "counts": screened["counts"],
        "report_json": str(d04_dir / "d04_target_screening.json"),
    }

    # D05: Offline weak-signal injection benchmark.
    d05_dir = out_dir / "d05_weak_signal_bench"
    if args.real_bg_dir and Path(args.real_bg_dir).exists():
        import run_weak_signal_injection_bench as d05_cli

        bg = d05_cli.load_background_bursts_from_path(Path(args.real_bg_dir), freq_mhz=2278.0, max_bursts=100)
        d05_res = sattrk.run_real_background_injection_benchmark(bg, 16e6, 2278e6, fft_size=1024, trials_per_cell=2)
    else:
        t0 = dt.datetime(2027, 1, 1, 10, 0, 0, tzinfo=dt.timezone.utc)
        bg = sattrk.synthesize_doppler_burst_sequence(
            burst_times_utc=[t0 + dt.timedelta(seconds=i) for i in range(20)],
            sample_rate_hz=16e6,
            center_freq_hz=2278e6,
            samples_per_burst=1024,
            noise_sigma=12.0,
            quantize_iq8=True,
            seed=args.seed,
        )
        d05_res = sattrk.run_real_background_injection_benchmark(
            bg, 16e6, 2278e6, snr_db_grid=(-9.0, -3.0, 3.0), burst_counts=(5, 10, 20), trials_per_cell=2
        )
    _write_json_md(
        d05_dir,
        "d05_injection_report",
        d05_res,
        f"# D05 Weak-Signal Injection\n\n- False attributions: `{d05_res['negative_controls']['false_attribution_count']}/{d05_res['negative_controls']['false_attribution_total']}`\n",
    )
    summary["steps"]["D05"] = {
        "false_attribution_rate": d05_res["negative_controls"]["false_attribution_rate"],
        "multi_sat_verdict": d05_res["multi_satellite_discrimination"]["verdict"],
        "report_json": str(d05_dir / "d05_injection_report.json"),
    }

    # D06: Satellite pass plan-only (or mock run).
    sat_dir = out_dir / "d06_satellite_plan"
    sat_cfg = satobs.SatelliteObservatoryConfig(
        source=args.source,
        observer_region=args.region,
        s3_port=args.port or "COM12",
        flipper_port=args.flipper_port or "COM5",
        cache_dir=args.cache_dir,
        allow_network=args.allow_network,
        plan_only=(args.source == "live"),
        out_dir=str(sat_dir),
    )
    sat_res = satobs.run_satellite_observatory(sat_cfg)
    summary["steps"]["D06"] = sat_res["report"]["summary"]
    summary["finished_utc"] = _utc_now_iso()

    md = (
        f"# Space Observatory Desktop Campaign (`{args.source}`)\n\n"
        f"- D02: `{summary['steps']['D02']['total_crc_ok']}/{summary['steps']['D02']['total_bursts']}` bursts CRC OK, "
        f"`{summary['steps']['D02']['ble_packets']}` BLE packets, XTAL median `{summary['steps']['D02']['rx_xtal_ppm_median']} ppm`\n"
        f"- D04: `{json.dumps(summary['steps']['D04']['counts'])}`\n"
        f"- D05: false-attribution rate `{summary['steps']['D05']['false_attribution_rate']}` (`{summary['steps']['D05']['multi_sat_verdict']}`)\n"
        f"- D06: planned `{summary['steps']['D06']['passes_planned']}`, executed `{summary['steps']['D06']['passes_executed']}`\n"
    )
    _write_json_md(out_dir, "desktop_campaign_summary", summary, md)
    print(json.dumps(summary, indent=2) if args.json else md)
    return 0


def cmd_field(args: argparse.Namespace) -> int:
    bands = [b.strip() for b in str(args.bands).split(",") if b.strip()]
    out_dir = Path(args.out_dir)
    records: list[dict[str, Any]] = []

    if args.interactive and args.source == "live":
        print("Interactive F1 mode: press Enter to record next marker (or type 'q' to finish).")
        env_cur = args.env
        ori_cur = args.antenna_orient
        while True:
            rec = _run_field_capture_segment(
                source=args.source,
                port=args.port,
                transport=args.transport,
                env_label=env_cur,
                antenna_orient=ori_cur,
                bands=bands,
                duration_s=args.duration_s,
                bursts_per_freq=args.bursts_per_freq,
                samples=args.samples,
                out_dir=out_dir,
                seed=args.seed,
            )
            records.append(rec)
            nxt = input("Next position/orientation (format 'env:orient', or 'q' to quit): ").strip()
            if nxt.lower() == "q":
                break
            if ":" in nxt:
                env_cur, ori_cur = [x.strip() for x in nxt.split(":", 1)]
            elif nxt:
                ori_cur = nxt
    else:
        rec = _run_field_capture_segment(
            source=args.source,
            port=args.port,
            transport=args.transport,
            env_label=args.env,
            antenna_orient=args.antenna_orient,
            bands=bands,
            duration_s=args.duration_s,
            bursts_per_freq=args.bursts_per_freq,
            samples=args.samples,
            out_dir=out_dir,
            seed=args.seed,
        )
        records.append(rec)

    summary = {"schema": SCHEMA_VERSION, "subcommand": "field", "segments": len(records), "records": records}
    print(json.dumps(summary, indent=2) if args.json else f"[field] captured {len(records)} segment(s) -> {out_dir}")
    return 0


def cmd_satellite(args: argparse.Namespace) -> int:
    start_dt = sky._parse_utc_timestamp(args.start_utc) if args.start_utc else None
    norads = tuple(int(x.strip()) for x in str(args.norad).split(",") if x.strip()) if args.norad else ()
    cfg = satobs.SatelliteObservatoryConfig(
        source=args.source,
        observer_region=args.region,
        start_utc=start_dt,
        hours=args.hours,
        min_elevation_deg=args.min_el,
        max_passes=args.max_passes,
        s3_port=args.port or "COM12",
        flipper_port=args.flipper_port or "COM5",
        cache_dir=args.cache_dir,
        allow_network=bool(args.allow_network),
        plan_only=bool(args.plan_only),
        out_dir=args.out_dir,
        norad_ids=norads,
        live_immediate=bool(args.live_immediate),
        live_max_wait_s=float(args.live_max_wait_s),
    )
    res = satobs.run_satellite_observatory(cfg)
    print(json.dumps(res["report"], indent=2) if args.json else res["markdown"])
    return 0


def cmd_portable(args: argparse.Namespace) -> int:
    """Validate Stage 2 F2 portable Walk Survey bundle directories."""
    walk_results: list[dict[str, Any]] = []
    for wd in args.walk_dirs:
        p = Path(wd)
        exists = p.is_dir()
        jsonl_files = sorted(p.rglob("*.jsonl")) if exists else []
        marks = 0
        drops = 0
        records_cnt = 0
        max_uptime_s = 0.0
        for jf in jsonl_files:
            try:
                for line in jf.read_text(encoding="utf-8", errors="replace").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    obj = json.loads(line)
                    records_cnt += 1
                    if str(obj.get("walk_event") or "").upper() == "MARK" or str(obj.get("event") or "").upper() == "MARK":
                        marks += 1
                    h = obj.get("health") if isinstance(obj.get("health"), dict) else obj
                    drops = max(drops, int(h.get("uart_rx_drops", h.get("rx_drops", obj.get("uart_rx_drops", 0))) or 0))
                    el_val = obj.get("elapsed_s") if obj.get("elapsed_s") is not None else h.get("elapsed_s")
                    if el_val is not None:
                        max_uptime_s = max(max_uptime_s, float(el_val))
                    elif h.get("uptime_ms") is not None:
                        max_uptime_s = max(max_uptime_s, float(h["uptime_ms"]) / 1000.0)
                    elif obj.get("uptime_ms") is not None:
                        max_uptime_s = max(max_uptime_s, float(obj["uptime_ms"]) / 1000.0)
            except (OSError, json.JSONDecodeError, ValueError):
                continue
        dur_ok = max_uptime_s >= 1800.0
        walk_results.append({
            "walk_dir": str(p),
            "exists": exists,
            "jsonl_files": len(jsonl_files),
            "records": records_cnt,
            "mark_events": marks,
            "max_uart_drops": drops,
            "duration_s": round(max_uptime_s, 1),
            "meets_30min_target": dur_ok,
            "clean_drops": drops == 0,
            "status": "PASS" if (exists and records_cnt > 0 and drops == 0 and marks >= 1 and dur_ok) else ("INCOMPLETE" if exists else "MISSING"),
        })

    pass_cnt = sum(1 for r in walk_results if r["status"] == "PASS")
    report = {
        "schema": "fg-portable-f2-summary-v1",
        "generated_at_utc": _utc_now_iso(),
        "walks_checked": len(walk_results),
        "walks_passed_30min": pass_cnt,
        "f2_gate_pass": pass_cnt >= 3,
        "walks": walk_results,
    }
    md_lines = [
        "# Stage 2 F2 Portable Walk Survey Summary",
        "",
        f"- Walks checked: `{len(walk_results)}` | Passed (>=30 min, >=1 MARK, 0 drops): `{pass_cnt}` | F2 Gate: `{'PASS' if pass_cnt >= 3 else 'OPEN'}`",
        "",
        "| Dir | Records | MARKs | Max Drops | Duration (s) | Status |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in walk_results:
        md_lines.append(
            f"| `{Path(r['walk_dir']).name}` | {r['records']} | {r['mark_events']} | {r['max_uart_drops']} | {r['duration_s']} | **{r['status']}** |"
        )
    md_lines.append("")
    md = "\n".join(md_lines)
    if args.out_dir:
        _write_json_md(Path(args.out_dir), "f2_portable_summary", report, md)
    print(json.dumps(report, indent=2) if args.json else md)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    """Aggregate desk/field/satellite/portable outputs into one comparative campaign report."""
    cdir = Path(args.campaign_dir)
    if not cdir.is_dir():
        raise FileNotFoundError(f"campaign directory not found: {cdir}")

    field_rows: list[dict[str, Any]] = []
    sat_rows: list[dict[str, Any]] = []
    portable_rows: list[dict[str, Any]] = []
    desk_summaries: list[dict[str, Any]] = []

    for jp in sorted(cdir.rglob("*.json")):
        if jp.name.startswith("campaign_comparison_report"):
            continue
        try:
            doc = json.loads(jp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(doc, dict):
            continue
        sch = doc.get("schema")
        if sch == "fg-field-f1-record-v1":
            field_rows.append(doc)
        elif sch == "fg-sat-observatory-report-v1":
            sat_rows.append(doc)
        elif sch == "fg-portable-f2-summary-v1":
            portable_rows.append(doc)
        elif sch == SCHEMA_VERSION and doc.get("subcommand") == "desk":
            desk_summaries.append(doc)

    comp = {
        "schema": "fg-campaign-comparison-v1",
        "generated_at_utc": _utc_now_iso(),
        "campaign_dir": str(cdir),
        "desk_count": len(desk_summaries),
        "field_segments": [
            {
                "env": r["env_label"],
                "antenna_orient": r["antenna_orient"],
                "crc_ok": r["total_crc_ok"],
                "total_bursts": r["total_bursts"],
                "ble_decoded": r["ble_packets_decoded"],
                "rx_xtal_ppm": r["ble_multi_source_cfo_model"]["rx_xtal_offset_ppm_median"],
            }
            for r in field_rows
        ],
        "satellite_reports": [
            {
                "run_id": r["run_id"],
                "source": r["source"],
                "summary": r["summary"],
            }
            for r in sat_rows
        ],
        "portable_f2_reports": [
            {
                "walks_checked": r["walks_checked"],
                "walks_passed_30min": r["walks_passed_30min"],
                "f2_gate_pass": r["f2_gate_pass"],
            }
            for r in portable_rows
        ],
    }
    md_lines = [
        "# Space Observatory Comparative Campaign Report",
        "",
        f"- Desk summaries: `{len(desk_summaries)}` | Field segments: `{len(field_rows)}` | Satellite reports: `{len(sat_rows)}` | Portable F2 summaries: `{len(portable_rows)}`",
        "",
    ]
    if comp["field_segments"]:
        md_lines.extend([
            "## Field Environment / Antenna Comparison (F1)",
            "",
            "| Environment | Antenna | Bursts OK | BLE Decoded | RX XTAL Median (ppm) |",
            "| --- | --- | ---: | ---: | ---: |",
        ])
        for row in comp["field_segments"]:
            md_lines.append(
                f"| `{row['env']}` | `{row['antenna_orient']}` | {row['crc_ok']}/{row['total_bursts']} | {row['ble_decoded']} | {row['rx_xtal_ppm']} |"
            )
        md_lines.append("")
    if comp["satellite_reports"]:
        md_lines.extend([
            "## Satellite Pass Reports (D06 / F1e)",
            "",
            "| Run ID | Source | Planned | Executed | Confirmed | No-Signal | Invalid |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ])
        for sr in comp["satellite_reports"]:
            sm = sr["summary"]
            md_lines.append(
                f"| `{sr['run_id']}` | `{sr['source']}` | {sm.get('passes_planned', 0)} | {sm.get('passes_executed', 0)} | "
                f"{sm.get('confirmed_attributions', 0)} | {sm.get('no_signal_passes', 0)} | {sm.get('invalid_observations', 0)} |"
            )
        md_lines.append("")

    md = "\n".join(md_lines)
    out_dir = Path(args.out_dir) if args.out_dir else (cdir / "summary")
    _write_json_md(out_dir, "campaign_comparison_report", comp, md)
    print(json.dumps(comp, indent=2) if args.json else md)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="space_observatory_cli.py",
        description="Unified Space Observatory & Field Experiment CLI (desk, field, satellite, portable, report).",
    )
    sub = ap.add_subparsers(dest="command", required=True)

    p_desk = sub.add_parser("desk", help="Run desktop campaign (D01-D06) with single-process COM12 ownership.")
    p_desk.add_argument("--source", choices=("mock", "live"), default="mock")
    p_desk.add_argument("--port", default="COM12")
    p_desk.add_argument("--flipper-port", default="COM5")
    p_desk.add_argument("--transport", choices=s3cap.ALLOWED_TRANSPORTS, default="usb_jtag")
    p_desk.add_argument("--d02-duration-s", type=float, default=900.0)
    p_desk.add_argument("--d02-interval-s", type=float, default=60.0)
    p_desk.add_argument("--d02-max-cycles", type=int, default=None)
    p_desk.add_argument("--real-bg-dir", default=None)
    p_desk.add_argument("--cache-dir", default=None)
    p_desk.add_argument("--region", default=satcat.DEFAULT_OBSERVER_REGION)
    p_desk.add_argument("--allow-network", action="store_true")
    p_desk.add_argument("--seed", type=int, default=2027)
    p_desk.add_argument("--out-dir", required=True)
    p_desk.add_argument("--json", action="store_true")
    p_desk.set_defaults(func=cmd_desk)

    p_field = sub.add_parser("field", help="Guided F1 indoor/window/outdoor/antenna-orientation capture.")
    p_field.add_argument("--source", choices=("mock", "live"), default="mock")
    p_field.add_argument("--port", default="COM12")
    p_field.add_argument("--transport", choices=s3cap.ALLOWED_TRANSPORTS, default="usb_jtag")
    p_field.add_argument("--env", choices=("indoor", "window", "outdoor"), default="indoor")
    p_field.add_argument("--antenna-orient", default="vertical_default")
    p_field.add_argument("--bands", default="eu_band1,eu_band7,ble_ref")
    p_field.add_argument("--duration-s", type=float, default=300.0)
    p_field.add_argument("--bursts-per-freq", type=int, default=10)
    p_field.add_argument("--samples", type=int, default=16380)
    p_field.add_argument("--interactive", action="store_true")
    p_field.add_argument("--seed", type=int, default=2027)
    p_field.add_argument("--out-dir", required=True)
    p_field.add_argument("--json", action="store_true")
    p_field.set_defaults(func=cmd_field)

    p_sat = sub.add_parser("satellite", help="F1e/D06 satellite pass planner & passive runner.")
    p_sat.add_argument("--source", choices=("mock", "replay", "live"), default="mock")
    p_sat.add_argument("--port", default="COM12")
    p_sat.add_argument("--flipper-port", default="COM5")
    p_sat.add_argument("--region", default=satcat.DEFAULT_OBSERVER_REGION)
    p_sat.add_argument("--start-utc", default=None)
    p_sat.add_argument("--hours", type=float, default=24.0)
    p_sat.add_argument("--min-el", type=float, default=15.0)
    p_sat.add_argument("--max-passes", type=int, default=6)
    p_sat.add_argument("--norad", default=None)
    p_sat.add_argument("--cache-dir", default=None)
    p_sat.add_argument("--allow-network", action="store_true")
    p_sat.add_argument("--plan-only", action="store_true")
    p_sat.add_argument("--live-immediate", action="store_true")
    p_sat.add_argument("--live-max-wait-s", type=float, default=1800.0)
    p_sat.add_argument("--out-dir", required=True)
    p_sat.add_argument("--json", action="store_true")
    p_sat.set_defaults(func=cmd_satellite)

    p_port = sub.add_parser("portable", help="Validate Stage 2 F2 Walk Survey bundles.")
    p_port.add_argument("--walk-dirs", nargs="+", required=True)
    p_port.add_argument("--out-dir", default=None)
    p_port.add_argument("--json", action="store_true")
    p_port.set_defaults(func=cmd_portable)

    p_rep = sub.add_parser("report", help="Generate comparative campaign report across desk/field/satellite/portable.")
    p_rep.add_argument("--campaign-dir", required=True)
    p_rep.add_argument("--out-dir", default=None)
    p_rep.add_argument("--json", action="store_true")
    p_rep.set_defaults(func=cmd_report)

    return ap


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
