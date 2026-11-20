#!/usr/bin/env python3
"""Export a completed Walk Survey session from the Flipper SD card (Issue #1).

Unlike ``run_flippergotchi_action.py`` this tool never launches or stops an app.
After a walk, connect the Flipper by USB and run it once; it closes any running
FAP, waits for the CLI, and pulls the complete set of session artifacts for the
most recent Walk Survey (or the sessions newer than a given index) into a
self-contained bundle with a ``run_info.json`` manifest.

Usage:
    python tools/export_walk_survey.py [--control-port COM5] [--label home-loop]
    python tools/export_walk_survey.py --since-index 170 --label session-2

The bundle lands under ``experiments/walk_survey/walk_<timestamp>_<label>/`` and is
consumed by ``analysis/analyze_walk_survey.py``. Raw captures are git-ignored;
the manifest and derived reports are the retained evidence.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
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


def select_export_files(listing: dict[str, list[str]], min_index: int) -> dict[str, list[str]]:
    """Pick which files to export for a session.

    Windows and raw-frame files use their own index counters, so filtering them
    by the module/session index silently drops them (a real bug in the first
    smoke export). They are always included in full; the analyser correlates by
    tick/session_id.
    """
    selected: dict[str, list[str]] = {}
    for sub in SUBDIRS:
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
        "--destination-root",
        default="experiments/walk_survey",
        help="Repo-relative output root.",
    )
    p.add_argument("--no-close-app", action="store_true")
    return p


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
        # walk timeline). Without --since-index take the latest module file.
        modules = listing["modules"]
        module_candidates = [name for name in modules if name.startswith("module_")]
        if not module_candidates:
            print("error: no module logs found on device", file=sys.stderr)
            return 3
        latest_module = sorted(module_candidates, key=filename_index)[-1]
        session_idx = filename_index(latest_module)
        min_index = args.since_index if args.since_index is not None else session_idx - 1

        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        bundle_name = f"walk_{stamp}_{args.label}"
        output_dir = (REPO_ROOT / args.destination_root / bundle_name).resolve()
        local_root = output_dir / "flippergotchi"
        for sub in SUBDIRS:
            (local_root / sub).mkdir(parents=True, exist_ok=True)

        pulled = select_export_files(listing, min_index)
        for sub in SUBDIRS:
            for name in pulled[sub]:
                storage.receive_file(
                    f"{APP_DATA_ROOT}/{sub}/{name}",
                    str(local_root / sub / name),
                )

        start_debug = None
        if storage.exist_file(f"{APP_DATA_ROOT}/start_debug.txt"):
            start_debug = "start_debug.txt"
            storage.receive_file(
                f"{APP_DATA_ROOT}/start_debug.txt",
                str(local_root / start_debug),
            )

        manifest = {
            "type": "walk_survey_export",
            "exported_at": datetime.now().astimezone().isoformat(),
            "control_port": control,
            "label": args.label,
            "since_index": min_index,
            "session_index": session_idx,
            "start_debug": start_debug,
            "artifacts": pulled,
            "run_dir_style": "bundle-relative",
            "note": (
                "Raw captures are git-ignored; analysis/analyze_walk_survey.py "
                "derives the committed report from these files."
            ),
        }
        (output_dir / "run_info.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )

        total = sum(len(names) for names in pulled.values())
        print(f"Exported {total} file(s) to {output_dir.relative_to(REPO_ROOT).as_posix()}")
        print(f"  session index: {session_idx}, since index: {min_index}")
        for sub, names in pulled.items():
            print(f"  {sub}: {len(names)}")
        return 0
    finally:
        storage.stop()


if __name__ == "__main__":
    raise SystemExit(main())
