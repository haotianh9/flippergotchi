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
    logs = sorted((target / "flippergotchi" / "logs").glob("*.log"))
    lines: list[str] = []
    for path in logs:
        lines.extend(path.read_text(encoding="utf-8", errors="replace").splitlines())
    return lines


def read_module_health(target: Path) -> dict[str, Any]:
    root = target if target.is_dir() else target.parent
    modules = root / "flippergotchi" / "modules"
    health: dict[str, Any] = {"final_rx_bytes": 0, "final_rx_dropped": 0, "rx_queue_peak": 0}
    for path in sorted(modules.glob("*.jsonl")):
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
            if row.get("walk_event"):
                health["final_rx_bytes"] = max(health["final_rx_bytes"], int(row.get("rx_bytes") or 0))
                health["final_rx_dropped"] = max(
                    health["final_rx_dropped"], int(row.get("uart_dropped") or 0)
                )
                health["rx_queue_peak"] = max(
                    health["rx_queue_peak"], int(row.get("rx_queue_peak") or 0)
                )
    return health


def analyse(target: Path) -> dict[str, Any]:
    parsed = parse_stress_lines(read_raw_logs(target))
    health = read_module_health(target) if target.is_dir() else {}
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
            "Compare queue peak with the 2048-byte RX cap to separate saturation from corruption."
        ),
    }


def render_md(report: dict[str, Any]) -> str:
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
            f"queue peak: {report['flipper_health'].get('rx_queue_peak')} / 2048",
            f"- Verdict: **{report['verdict']}**",
            "",
            report["note"],
            "",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("target", help="Raw log file or export bundle directory")
    p.add_argument("--json-out", required=True)
    p.add_argument("--md-out", required=True)
    args = p.parse_args(argv)
    target = Path(args.target).resolve()
    if not target.exists():
        print(f"error: target not found: {target}", file=sys.stderr)
        return 2
    report = analyse(target)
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
