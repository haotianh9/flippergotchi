#!/usr/bin/env python3
"""Export a completed Walk Survey session from the Flipper SD card (Issue #1).

Unlike ``run_flippergotchi_action.py`` this tool never launches or stops an app.
After a walk, connect the Flipper by USB and run it once; it closes any running
FAP, waits for the CLI, and pulls the complete set of session artifacts for the
most recent Walk Survey (or the sessions newer than a given index) into a
self-contained bundle with a ``run_info.json`` manifest.

Usage:
    python tools/export_walk_survey.py --control-port COM5 --label home-loop
    python tools/export_walk_survey.py --session-id fg_2026... --label site-2
    python tools/export_walk_survey.py --since-index 170 --label session-2

The bundle lands under ``experiments/walk_survey/walk_<timestamp>_<label>/`` and is
consumed by ``analysis/analyze_walk_survey.py``. By default only pseudonymous
summary logs are exported; ``--include-raw`` opts into raw UART/PCAP artifacts.
Raw captures are git-ignored; the manifest and derived reports are retained.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))

FILE_INDEX_RE = re.compile(r"(\d+)")


def filename_index(name: str) -> int:
    matches = FILE_INDEX_RE.findall(name)
    return int(matches[-1]) if matches else -1


# Hardware transport is imported lazily in main() so the pure selection helper
# below stays dependency-free and unit-testable on CI (no pyserial/ufbt there).

APP_DATA_ROOT = "/ext/apps_data/flippergotchi"

SUBDIRS = ("logs", "telemetry", "modules", "windows", "raw_frames")
# Default export is summary-first (Issue #1 privacy contract): raw UART logs and
# raw PCAP frames can contain real MACs/SSIDs and are opt-in via --include-raw.
PRIVATE_SUBDIRS = ("logs", "raw_frames")
DEFAULT_SUBDIRS = ("telemetry", "modules", "windows")
PREFIXES = {
    "logs": "session_",
    "telemetry": "session_",
    "modules": "module_",
    "windows": "windows_",
    "raw_frames": "session_",
}
# Only these subdirs share the session module-index counter. windows/raw_frames
# have independent counters and are always pulled in full.
INDEXED_SUBDIRS = ("logs", "telemetry", "modules")


def export_subdirs(include_raw: bool) -> tuple[str, ...]:
    return SUBDIRS if include_raw else DEFAULT_SUBDIRS


def select_export_files(
    listing: dict[str, list[str]], min_index: int, include_raw: bool = False
) -> dict[str, list[str]]:
    """Pick which files to export for a session.

    Windows and raw-frame files use their own index counters, so filtering them
    by the module/session index silently drops them (a real bug in the first
    smoke export). They are always included in full; the analyser correlates by
    tick/session_id.
    """
    selected: dict[str, list[str]] = {}
    for sub in export_subdirs(include_raw):
        prefix = PREFIXES[sub]
        if sub in INDEXED_SUBDIRS:
            names = [
                name
                for name in listing.get(sub, [])
                if name.startswith(prefix) and filename_index(name) > min_index
            ]
        else:
            names = [name for name in listing.get(sub, []) if name.startswith(prefix)]
        selected[sub] = sorted(names, key=filename_index)
    return selected


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--control-port", default="auto")
    p.add_argument("--label", default="walk")
    p.add_argument(
        "--since-index",
        type=int,
        default=None,
        help="Pull only files with an index greater than this value (default: latest session only).",
    )
    p.add_argument(
        "--session-id",
        default=None,
        help="Pull the complete session with this walk_session_id (default: latest module log).",
    )
    p.add_argument(
        "--include-raw",
        action="store_true",
        help="Include raw UART logs and PCAP frames (may contain real identifiers).",
    )
    p.add_argument(
        "--destination-root",
        default="experiments/walk_survey",
        help="Repo-relative output root.",
    )
    p.add_argument("--no-close-app", action="store_true")
    return p


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_session_index(storage, module_names: list[str], session_id: str) -> int | None:
    """Probe module logs for a walk_session_id and return its file index."""
    with tempfile.TemporaryDirectory(prefix="fg_walk_probe_") as tmp:
        probe = Path(tmp)
        for name in sorted(module_names, key=filename_index, reverse=True):
            local = probe / name
            storage.receive_file(f"{APP_DATA_ROOT}/modules/{name}", str(local))
            try:
                text = local.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if f'"session_id":"{session_id}"' in text:
                return filename_index(name)
    return None


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    # Import the proven hardware transport only when actually exporting.
    from run_flippergotchi_action import (  # noqa: E402
        detect_flipper_ports,
        nudge_flipper_cli,
        open_storage_with_retry,
        wait_for_cli_ready,
        walk_files,
    )

    control = args.control_port
    if control == "auto":
        detected, _stream = detect_flipper_ports()
        control = detected or "COM5"

    if not args.no_close_app:
        nudge_flipper_cli(control)
        if not wait_for_cli_ready(control):
            print(f"error: CLI on {control} did not become ready", file=sys.stderr)
            return 2

    storage = open_storage_with_retry(control)
    try:
        listing = {sub: walk_files(storage, sub) for sub in SUBDIRS}

        # Determine the target session index from module logs (the authoritative
        # walk timeline). --session-id probes logs for an exact session match.
        modules = listing["modules"]
        module_candidates = [name for name in modules if name.startswith("module_")]
        if not module_candidates:
            print("error: no module logs found on device", file=sys.stderr)
            return 3
        latest_module = sorted(module_candidates, key=filename_index)[-1]
        session_idx = filename_index(latest_module)
        if args.session_id:
            found = find_session_index(storage, module_candidates, args.session_id)
            if found is None:
                print(f"error: session id not found on device: {args.session_id}", file=sys.stderr)
                return 4
            session_idx = found
        min_index = args.since_index if args.since_index is not None else session_idx - 1

        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        bundle_name = f"walk_{stamp}_{args.label}"
        output_dir = (REPO_ROOT / args.destination_root / bundle_name).resolve()
        local_root = output_dir / "flippergotchi"
        active_subdirs = export_subdirs(args.include_raw)
        for sub in active_subdirs:
            (local_root / sub).mkdir(parents=True, exist_ok=True)

        pulled = select_export_files(listing, min_index, args.include_raw)
        for sub in active_subdirs:
            for name in pulled[sub]:
                storage.receive_file(
                    f"{APP_DATA_ROOT}/{sub}/{name}",
                    str(local_root / sub / name),
                )

        checksums: dict[str, str] = {}
        for sub in active_subdirs:
            for name in pulled[sub]:
                rel = (Path("flippergotchi") / sub / name).as_posix()
                checksums[rel] = sha256_file(local_root / sub / name)

        start_debug = None
        if storage.exist_file(f"{APP_DATA_ROOT}/start_debug.txt"):
            start_debug = "start_debug.txt"
            storage.receive_file(
                f"{APP_DATA_ROOT}/start_debug.txt",
                str(local_root / start_debug),
            )
            checksums[f"flippergotchi/{start_debug}"] = sha256_file(local_root / start_debug)

        fap_path = REPO_ROOT / "firmware/flipper_app/dist/flippergotchi.fap"
        fap_sha256 = sha256_file(fap_path) if fap_path.exists() else None

        schema = {}
        for name in pulled["modules"]:
            path = local_root / "modules" / name
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("walk_event") in {"header", "start"} and row.get("schema_version"):
                    schema = {
                        "schema_version": row.get("schema_version"),
                        "walk_session_id": row.get("session_id"),
                        "boot_id": row.get("boot_id"),
                        "build_id": row.get("build_id"),
                        "config_hash": row.get("config_hash"),
                        "receive_only": row.get("receive_only"),
                        "privacy_mode": row.get("privacy_mode"),
                        "utc_valid": row.get("utc_valid"),
                        "utc_time": row.get("utc_time"),
                    }
                    break
            if schema:
                break

        manifest = {
            "type": "walk_survey_export",
            "manifest_version": 2,
            "exported_at": datetime.now().astimezone().isoformat(),
            "control_port": control,
            "label": args.label,
            "session_id_requested": args.session_id,
            "since_index": min_index,
            "session_index": session_idx,
            "include_raw": bool(args.include_raw),
            "privacy_mode": "raw-included" if args.include_raw else "pseudonymous-summary",
            "start_debug": start_debug,
            "artifacts": pulled,
            "artifact_sha256": checksums,
            "fap_sha256": fap_sha256,
            "session_header": schema,
            "run_dir_style": "bundle-relative",
            "note": (
                "Raw captures are git-ignored and excluded by default; "
                "analysis/analyze_walk_survey.py derives the committed report."
            ),
        }
        (output_dir / "run_info.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        total = sum(len(names) for names in pulled.values())
        print(f"Exported {total} file(s) to {output_dir.relative_to(REPO_ROOT).as_posix()}")
        print(f"  session index: {session_idx}, since index: {min_index}")
        print(f"  privacy: {manifest['privacy_mode']}, checksums: {len(checksums)}")
        for sub, names in pulled.items():
            print(f"  {sub}: {len(names)}")
        return 0
    finally:
        storage.stop()


if __name__ == "__main__":
    raise SystemExit(main())
