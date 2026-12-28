#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Pure verification/deletion guards for the Flipper data archive tool.

Kept free of pyserial and uFBT imports so the safety rules can be unit-tested
on a clean CI machine without hardware.
"""
from __future__ import annotations

import hashlib
from pathlib import Path


def md5_file(path: Path) -> str:
    digest = hashlib.md5()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_local_copy(
    local: Path,
    remote_size: int,
    remote_md5: str,
) -> tuple[bool, str]:
    """Return (ok, reason) for a downloaded copy against device metadata."""
    local = Path(local)
    if not local.is_file():
        return False, "local copy missing"
    local_size = local.stat().st_size
    if local_size != remote_size:
        return False, f"size {local_size} != {remote_size}"
    local_md5 = md5_file(local)
    if local_md5.lower() != remote_md5.strip().lower():
        return False, f"md5 {local_md5} != {remote_md5}"
    return True, "verified"


def deletion_candidates(
    current_verified: list[str],
    current_failures: list[str],
    apply: bool,
) -> list[str]:
    """Only prune files verified in this run, and only with zero failures."""
    if not apply or current_failures:
        return []
    return list(dict.fromkeys(current_verified))
