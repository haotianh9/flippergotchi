#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Safe, non-destructive workspace hygiene reporter and cleaner.

LicenseRef-MITNC-1.0, stdlib-only.
Defaults to ``--dry-run`` (zero mutation). Pass ``--apply`` to remove only
regenerable ``__pycache__/`` directories and truly empty untracked directories.

Hard-coded safety guardrails:
  - Never deletes or modifies any git-tracked file (``git ls-files``).
  - Never descends into or touches ``.git/``, ``vendor/``,
    ``tmp/esp_flasher/``, ``release/esp_flasher/``, or
    ``experiments/device_archive/``.

Usage:
    python tools/clean_workspace.py             # dry-run report (default)
    python tools/clean_workspace.py --apply     # remove __pycache__ & empty untracked dirs
    python tools/clean_workspace.py --json      # machine-readable report
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

PROTECTED_PREFIXES = (
    ".git",
    "vendor",
    "private",
    "tmp/esp_flasher",
    "release/esp_flasher",
    "experiments/device_archive",
)

# Ignored toolchain / archived-run subtrees where empty subdirectories (e.g.
# include/ or Flipper session raw_frames/windows/) are structurally expected.
PRESERVE_EMPTY_SUBTREES = (
    ".tooling",
    "tmp/runs",
    "tmp/archive",
    "experiments",
    "firmware/esp32_firmware/ESP32Marauder",
)

SUMMARY_DIRS = (
    "tmp",
    "release",
    "experiments",
    "docs",
    "tools",
    "analysis",
    "tests",
)


def _norm_rel(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _is_protected(rel: str) -> bool:
    for prefix in PROTECTED_PREFIXES:
        if rel == prefix or rel.startswith(prefix + "/"):
            return True
    return False


def _preserve_empty(rel: str) -> bool:
    for prefix in PRESERVE_EMPTY_SUBTREES:
        if rel == prefix or rel.startswith(prefix + "/"):
            return True
    return False


def _git_tracked_files_and_dirs(root: Path) -> tuple[set[str], set[str]]:
    """Return tracked file paths and all ancestor directory paths (POSIX)."""
    proc = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"],
        capture_output=True,
        check=True,
    )
    tracked_files: set[str] = set()
    tracked_dirs: set[str] = set()
    for raw in proc.stdout.split(b"\x00"):
        if not raw:
            continue
        rel = raw.decode("utf-8", errors="surrogateescape").replace("\\", "/")
        tracked_files.add(rel)
        parts = rel.split("/")
        for i in range(1, len(parts)):
            tracked_dirs.add("/".join(parts[:i]))
    return tracked_files, tracked_dirs


def _dir_stats(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"exists": False, "files": 0, "bytes": 0}
    file_count = 0
    total_bytes = 0
    for cur_root, dirnames, filenames in os.walk(path):
        # Skip .git if ever nested
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for fname in filenames:
            fp = Path(cur_root) / fname
            try:
                total_bytes += fp.lstat().st_size
                file_count += 1
            except OSError:
                continue
    return {"exists": True, "files": file_count, "bytes": total_bytes}


def _has_tracked_descendant(rel: str, tracked_files: set[str]) -> bool:
    prefix = rel + "/"
    return any(f.startswith(prefix) for f in tracked_files)


def scan_workspace(root: Path) -> dict[str, Any]:
    """Scan repo for regenerable ``__pycache__/`` and empty untracked dirs."""
    root = root.resolve()
    tracked_files, tracked_dirs = _git_tracked_files_and_dirs(root)

    pycache_dirs: list[str] = []
    empty_untracked_dirs: list[str] = []

    for cur_root, dirnames, filenames in os.walk(root, topdown=True):
        cur_path = Path(cur_root)
        rel_cur = "" if cur_path == root else _norm_rel(cur_path, root)

        # Prune protected subtrees so we never inspect or mutate them.
        kept: list[str] = []
        for d in sorted(dirnames):
            rel_d = f"{rel_cur}/{d}" if rel_cur else d
            if d == ".git" or _is_protected(rel_d):
                continue
            if d == "__pycache__":
                if not _has_tracked_descendant(rel_d, tracked_files):
                    pycache_dirs.append(rel_d)
                continue
            kept.append(d)
        dirnames[:] = kept

    # Collect empty untracked directories bottom-up (excluding protected/root).
    for cur_root, dirnames, filenames in os.walk(root, topdown=False):
        cur_path = Path(cur_root)
        if cur_path == root:
            continue
        rel_cur = _norm_rel(cur_path, root)
        if _is_protected(rel_cur) or _preserve_empty(rel_cur):
            continue
        if rel_cur in pycache_dirs or any(
            rel_cur.startswith(pc + "/") for pc in pycache_dirs
        ):
            continue
        if rel_cur in tracked_dirs:
            continue
        try:
            if not any(cur_path.iterdir()):
                empty_untracked_dirs.append(rel_cur)
        except OSError:
            continue

    summary = {name: _dir_stats(root / name) for name in SUMMARY_DIRS}

    return {
        "root": str(root),
        "protected_prefixes": list(PROTECTED_PREFIXES),
        "pycache_dirs": sorted(set(pycache_dirs)),
        "empty_untracked_dirs": sorted(set(empty_untracked_dirs)),
        "summary": summary,
    }


def apply_cleanup(root: Path, scan: dict[str, Any]) -> dict[str, Any]:
    """Delete only candidates verified safe by ``scan_workspace``."""
    root = root.resolve()
    tracked_files, tracked_dirs = _git_tracked_files_and_dirs(root)
    removed_pycache: list[str] = []
    removed_empty: list[str] = []

    for rel in scan["pycache_dirs"]:
        if _is_protected(rel) or _has_tracked_descendant(rel, tracked_files):
            continue
        target = root / rel
        if target.is_dir() and target.name == "__pycache__":
            shutil.rmtree(target)
            removed_pycache.append(rel)

    for rel in scan["empty_untracked_dirs"]:
        if _is_protected(rel) or _preserve_empty(rel) or rel in tracked_dirs:
            continue
        target = root / rel
        if target.is_dir():
            try:
                if not any(target.iterdir()):
                    target.rmdir()
                    removed_empty.append(rel)
            except OSError:
                continue

    return {
        "removed_pycache": removed_pycache,
        "removed_empty_dirs": removed_empty,
    }


def _fmt_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.2f} MiB"


def format_report(scan: dict[str, Any], applied: dict[str, Any] | None) -> str:
    mode = "APPLY" if applied is not None else "DRY-RUN"
    lines = [
        f"clean_workspace [{mode}] root={scan['root']}",
        "Protected: " + ", ".join(scan["protected_prefixes"]),
        "",
        "Directory summary:",
    ]
    for name, st in scan["summary"].items():
        if not st["exists"]:
            lines.append(f"  {name + '/':<14} (absent)")
        else:
            lines.append(
                f"  {name + '/':<14} {st['files']:>6} files  {_fmt_mb(st['bytes']):>10}"
            )

    lines.append("")
    lines.append(f"__pycache__ candidates ({len(scan['pycache_dirs'])}):")
    for rel in scan["pycache_dirs"]:
        lines.append(f"  - {rel}")
    lines.append(f"Empty untracked dirs ({len(scan['empty_untracked_dirs'])}):")
    for rel in scan["empty_untracked_dirs"]:
        lines.append(f"  - {rel}")

    if applied is not None:
        lines.append("")
        lines.append(
            f"Removed: {len(applied['removed_pycache'])} __pycache__ dir(s), "
            f"{len(applied['removed_empty_dirs'])} empty untracked dir(s)."
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Safely report or clean __pycache__/ and empty untracked dirs."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root (default: parent of tools/).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually delete candidates (default is --dry-run).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report candidates without modifying anything (default).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON instead of human-readable text.",
    )
    args = parser.parse_args(argv)

    do_apply = bool(args.apply) and not bool(args.dry_run)
    scan = scan_workspace(args.root)
    applied = apply_cleanup(args.root, scan) if do_apply else None

    if args.json:
        payload: dict[str, Any] = dict(scan)
        payload["applied"] = applied
        payload["mode"] = "apply" if do_apply else "dry-run"
        print(json.dumps(payload, indent=2))
    else:
        print(format_report(scan, applied))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
