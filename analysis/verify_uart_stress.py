#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Verify a synthetic ESP32→Flipper UART stress capture (Issue #1 P0).

The ESP32 sketch in ``firmware/esp32_firmware/uart_stress`` emits numbered,
checksummed frames. This tool reads the raw UART log from a Walk Survey export
made with ``--include-raw`` and reconciles sender/receiver counts, gaps,
checksum failures, achieved rate and Flipper RX queue health.

Usage:
    python analysis/verify_uart_stress.py <bundle_or_log> --json-out out.json --md-out out.md
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import fgutil  # noqa: E402

LEGACY_RX_BUFFER_BYTES = 2048
DEFAULT_RX_BUFFER_BYTES = 4096
RX_BUFFER_BYTES = DEFAULT_RX_BUFFER_BYTES
LEGACY_CAP_RACE_MARGIN = 64


def resolve_rx_buffer_bytes(
    health: dict[str, Any] | None = None,
    run_info: dict[str, Any] | None = None,
    override: int | None = None,
) -> int:
    """Resolve the effective Flipper RX stream capacity (4096 B current vs legacy 2048 B)."""
    if override is not None:
        if override <= 0:
            raise ValueError(f"rx_buffer_bytes must be positive, got {override}")
        return int(override)
    for source in (run_info, health):
        if isinstance(source, dict) and source.get("rx_buffer_bytes"):
            val = int(source["rx_buffer_bytes"])
            if val > 0:
                return val
    peak = int((health or {}).get("rx_queue_peak") or 0)
    dropped = int(
        (health or {}).get("final_rx_dropped")
        or (health or {}).get("uart_dropped")
        or 0
    )
    if peak > LEGACY_RX_BUFFER_BYTES + LEGACY_CAP_RACE_MARGIN:
        return DEFAULT_RX_BUFFER_BYTES
    if dropped > 0 and LEGACY_RX_BUFFER_BYTES <= peak <= LEGACY_RX_BUFFER_BYTES + LEGACY_CAP_RACE_MARGIN:
        return LEGACY_RX_BUFFER_BYTES
    return RX_BUFFER_BYTES


def parse_stress_lines(lines: list[str]) -> dict[str, Any]:
    """Pure parser: returns source metadata, frames, gaps and checksum errors."""
    start: dict[str, Any] | None = None
    end: dict[str, Any] | None = None
    seqs: list[int] = []
    errors: list[dict[str, Any]] = []
    received_payload_bytes = 0

    for line in lines:
        line = line.rstrip("\r\n")
        if line.startswith("FGSTRESS_START,"):
            parts = line.split(",")
            if len(parts) >= 4:
                start = {
                    "offered_bytes_per_s": int(parts[1]),
                    "payload_len": int(parts[2]),
                    "duration_ms": int(parts[3]),
                }
        elif line.startswith("FGSTRESS_END,"):
            parts = line.split(",")
            if len(parts) >= 3:
                end = {"sent": int(parts[1]), "elapsed_us": int(parts[2])}
        elif line.startswith("FGSTRESS,"):
            parts = line.split(",", 4)
            if len(parts) != 5:
                errors.append({"reason": "malformed_frame", "line": line[:120]})
                continue
            try:
                seq, length, checksum = int(parts[1]), int(parts[2]), int(parts[3])
            except ValueError:
                errors.append({"reason": "non_numeric_header", "line": line[:120]})
                continue
            payload = parts[4]
            if len(payload) != length:
                errors.append(
                    {"reason": "length_mismatch", "seq": seq, "expected": length, "actual": len(payload)}
                )
            actual_sum = sum(payload.encode("utf-8", errors="replace")) % 65521
            if actual_sum != checksum:
                errors.append(
                    {"reason": "checksum_mismatch", "seq": seq, "expected": checksum, "actual": actual_sum}
                )
            seqs.append(seq)
            received_payload_bytes += len(payload)

    ordered = sorted(set(seqs))
    gaps: list[dict[str, int]] = []
    for prev, curr in zip(ordered, ordered[1:]):
        if curr != prev + 1:
            gaps.append({"after": prev, "before": curr, "missing": curr - prev - 1})
    return {
        "start": start,
        "end": end,
        "frames_parsed": len(seqs),
        "unique_sequences": len(ordered),
        "first_seq": ordered[0] if ordered else None,
        "last_seq": ordered[-1] if ordered else None,
        "gaps": gaps,
        "missing_frames": sum(g["missing"] for g in gaps),
        "errors": errors,
        "received_payload_bytes": received_payload_bytes,
    }


def read_raw_logs(target: Path) -> list[str]:
    if target.is_file():
        return target.read_text(encoding="utf-8", errors="replace").splitlines()
    fg_logs = target / "flippergotchi" / "logs"
    if fg_logs.is_dir():
        logs = sorted(fg_logs.glob("*.log"))
    else:
        logs = sorted(target.rglob("logs/*.log"))
    lines: list[str] = []
    for path in logs:
        lines.extend(path.read_text(encoding="utf-8", errors="replace").splitlines())
    return lines


def read_module_health(target: Path) -> dict[str, Any]:
    root = target if target.is_dir() else target.parent
    fg_modules = root / "flippergotchi" / "modules"
    if fg_modules.is_dir():
        mod_paths = sorted(fg_modules.glob("*.jsonl"))
    else:
        mod_paths = sorted(root.rglob("modules/*.jsonl"))
    health: dict[str, Any] = {"final_rx_bytes": 0, "final_rx_dropped": 0, "rx_queue_peak": 0}
    for path in mod_paths:
        for row in fgutil.load_jsonl(path, collect_parse_errors=True):
            if not isinstance(row, dict):
                continue
            h = row.get("health")
            if isinstance(h, dict):
                for key, dst in (
                    ("rx_bytes", "final_rx_bytes"),
                    ("uart_dropped", "final_rx_dropped"),
                    ("rx_queue_peak", "rx_queue_peak"),
                ):
                    health[dst] = max(health[dst], int(h.get(key) or 0))
                if h.get("rx_buffer_bytes"):
                    health["rx_buffer_bytes"] = int(h["rx_buffer_bytes"])
            if row.get("walk_event"):
                health["final_rx_bytes"] = max(health["final_rx_bytes"], int(row.get("rx_bytes") or 0))
                health["final_rx_dropped"] = max(
                    health["final_rx_dropped"], int(row.get("uart_dropped") or 0)
                )
                health["rx_queue_peak"] = max(
                    health["rx_queue_peak"], int(row.get("rx_queue_peak") or 0)
                )
                if row.get("rx_buffer_bytes"):
                    health["rx_buffer_bytes"] = int(row["rx_buffer_bytes"])
    return health


def analyse(target: Path, rx_buffer_bytes: int | None = None) -> dict[str, Any]:
    parsed = parse_stress_lines(read_raw_logs(target))
    health = read_module_health(target) if target.is_dir() else {}
    run_info: dict[str, Any] | None = None
    if target.is_dir() and (target / "run_info.json").is_file():
        try:
            loaded = json.loads((target / "run_info.json").read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                run_info = loaded
        except json.JSONDecodeError:
            run_info = None
    buf_bytes = resolve_rx_buffer_bytes(health, run_info, rx_buffer_bytes)
    queue_peak = int(health.get("rx_queue_peak") or 0)
    start = parsed["start"] or {}
    end = parsed["end"] or {}
    elapsed_s = (end.get("elapsed_us", 0) or 0) / 1_000_000.0
    sent = end.get("sent", parsed["frames_parsed"]) or parsed["frames_parsed"]
    frame_bytes = int(start.get("payload_len", 0) or 0) + 48
    return {
        "type": "uart_stress_verification",
        "source": str(target),
        "source_header": parsed["start"],
        "source_footer": parsed["end"],
        "offered_bytes_per_s": start.get("offered_bytes_per_s"),
        "achieved_source_bytes_per_s": round(sent * frame_bytes / elapsed_s, 2) if elapsed_s else None,
        "received_payload_bytes": parsed["received_payload_bytes"],
        "received_payload_bytes_per_s": (
            round(parsed["received_payload_bytes"] / elapsed_s, 2) if elapsed_s else None
        ),
        "frames_received": parsed["frames_parsed"],
        "frames_sent": sent,
        "missing_frames": parsed["missing_frames"],
        "gaps": parsed["gaps"],
        "checksum_or_length_errors": len(parsed["errors"]),
        "error_samples": parsed["errors"][:10],
        "rx_buffer_bytes": buf_bytes,
        "queue_hit_cap": queue_peak >= buf_bytes,
        "queue_occupancy_pct": round(100.0 * queue_peak / buf_bytes, 1) if buf_bytes else 0.0,
        "flipper_health": health,
        "verdict": (
            "no_source_frames"
            if not parsed["start"] and not parsed["end"] and not parsed["frames_parsed"]
            else (
                "complete"
                if sent
                and parsed["frames_parsed"] == sent
                and not parsed["missing_frames"]
                and not parsed["errors"]
                else "loss_or_corruption_detected"
            )
        ),
        "note": (
            "Sequence gaps localise loss; checksum/length errors localise corruption. "
            f"Compare queue peak with the {buf_bytes}-byte RX cap to separate saturation from corruption."
        ),
    }


def render_md(report: dict[str, Any]) -> str:
    buf_bytes = int(report.get("rx_buffer_bytes") or RX_BUFFER_BYTES)
    return "\n".join(
        [
            "# Synthetic UART stress verification",
            "",
            f"Source: `{report['source']}`",
            "",
            f"- Offered rate: {report['offered_bytes_per_s']} B/s",
            f"- Achieved source rate: {report['achieved_source_bytes_per_s']} B/s",
            f"- Received payload rate: {report['received_payload_bytes_per_s']} B/s",
            f"- Frames: {report['frames_received']} received / {report['frames_sent']} sent",
            f"- Missing frames: {report['missing_frames']} · checksum/length errors: "
            f"{report['checksum_or_length_errors']}",
            f"- Flipper RX dropped: {report['flipper_health'].get('final_rx_dropped')} · "
            f"queue peak: {report['flipper_health'].get('rx_queue_peak')} / {buf_bytes}",
            f"- Verdict: **{report['verdict']}**",
            "",
            report["note"],
            "",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("target", help="Raw log file or export bundle directory")
    p.add_argument(
        "--rx-buffer-bytes",
        type=int,
        default=None,
        help="Explicit Flipper RX stream buffer capacity in bytes (default: auto-detect 4096 vs legacy 2048)",
    )
    p.add_argument("--json-out", required=True)
    p.add_argument("--md-out", required=True)
    args = p.parse_args(argv)
    target = Path(args.target).resolve()
    if not target.exists():
        print(f"error: target not found: {target}", file=sys.stderr)
        return 2
    report = analyse(target, rx_buffer_bytes=args.rx_buffer_bytes)
    json_out = ROOT / args.json_out
    md_out = ROOT / args.md_out
    json_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md_out.write_text(render_md(report), encoding="utf-8")
    print(f"Wrote {json_out} and {md_out}: {report['verdict']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
