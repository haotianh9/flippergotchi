#!/usr/bin/env python3
"""Verify a run_info.json manifest and its artifact checksums.

A fresh GitHub clone contains no JSONL/PCAP/CSV hardware captures (they are
gitignored). This tool distinguishes "manifest valid, artifact absent locally"
from "manifest broken", and always verifies the tracked synthetic fixture.

Usage:
    python tools/verify_evidence_manifest.py [run_info.json | run-directory]
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "minimal_run" / "run_info.json"
SEARCH_SUBDIRS = ("", "flippergotchi", "modules", "telemetry", "windows", "raw_frames", "logs")
TEXT_SUFFIXES = {".json", ".jsonl", ".log", ".txt", ".csv", ".md"}


def canonical_bytes(path: Path) -> bytes:
    """Hash text artifacts with LF endings so Windows and Linux checkouts agree."""
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return data


def find_artifact(run_dir: Path, name: str) -> Path | None:
    candidates = [run_dir / sub / name for sub in SEARCH_SUBDIRS]
    candidates += [run_dir / "flippergotchi" / sub / name for sub in SEARCH_SUBDIRS[2:]]
    return next((p for p in candidates if p.is_file()), None)


def verify(manifest: Path) -> tuple[bool, str]:
    try:
        info = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return False, f"cannot read manifest {manifest}: {error}"

    run_dir = manifest.parent if manifest.name == "run_info.json" else manifest
    artifacts = info.get("artifacts") or {}
    checksums = info.get("checksums") or {}
    missing: list[str] = []
    failures: list[str] = []

    for name in artifacts.values():
        if not name:
            continue  # optional artifact explicitly absent in this run
        path = find_artifact(run_dir, name)
        if path is None:
            missing.append(name)
            continue
        expected = checksums.get(name)
        if expected:
            digest = hashlib.sha256(canonical_bytes(path)).hexdigest()
            if digest != expected:
                failures.append(f"{name}: SHA-256 mismatch")
        elif path.stat().st_size == 0:
            failures.append(f"{name}: empty artifact")

    details = f"{len(artifacts)} artifact(s), {len(missing)} absent locally, {len(failures)} failure(s)"
    if failures:
        return False, f"{details}: " + "; ".join(failures)
    if missing:
        return True, f"{details} (raw captures are gitignored; regenerate or restore to check bytes)"
    return True, f"{details} (all present and verified)"


def main() -> int:
    target = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else FIXTURE
    if target.is_dir():
        target = target / "run_info.json"
    if not target.is_file():
        print(f"manifest not found: {target}")
        return 1

    ok, detail = verify(target)
    print(f"[{'OK' if ok else 'FAIL'}] {target.relative_to(ROOT) if ROOT in target.parents else target}: {detail}")

    fixture_ok, fixture_detail = verify(FIXTURE)
    if target != FIXTURE:
        print(f"[{'OK' if fixture_ok else 'FAIL'}] tracked fixture: {fixture_detail}")
    return 0 if ok and fixture_ok else 1


if __name__ == "__main__":
    sys.exit(main())
