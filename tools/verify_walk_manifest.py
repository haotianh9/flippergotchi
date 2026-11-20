#!/usr/bin/env python3
"""Verify a portable Walk Survey export bundle (Issue #1).

Checks that the manifest only uses bundle-relative paths, that every listed
artifact exists with the recorded SHA-256, and that a default privacy-preserving
export does not contain raw UART/PCAP artifacts.

Usage:
    python tools/verify_walk_manifest.py <bundle_dir>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(bundle: Path) -> tuple[bool, list[str]]:
    errors: list[str] = []
    manifest_path = bundle / "run_info.json"
    if not manifest_path.is_file():
        return False, ["run_info.json missing"]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, [f"unreadable manifest: {exc}"]

    checksums = manifest.get("artifact_sha256", {})
    if not isinstance(checksums, dict) or not checksums:
        errors.append("manifest has no artifact_sha256 entries")

    for rel, expected in sorted(checksums.items()):
        if not isinstance(rel, str) or Path(rel).is_absolute() or ".." in Path(rel).parts:
            errors.append(f"unsafe relative path: {rel!r}")
            continue
        path = bundle / rel
        if not path.is_file():
            errors.append(f"missing artifact: {rel}")
            continue
        actual = sha256_file(path)
        if actual != expected:
            errors.append(f"checksum mismatch: {rel}")

    if not manifest.get("include_raw", False):
        for rel in checksums:
            parts = Path(str(rel)).parts
            if "logs" in parts or "raw_frames" in parts:
                errors.append(f"raw artifact in default export: {rel}")
    return (not errors), errors


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle")
    args = p.parse_args(argv)
    bundle = Path(args.bundle).resolve()
    ok, errors = verify(bundle)
    if ok:
        print(f"OK: {bundle} manifest and all checksums verified")
        return 0
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
