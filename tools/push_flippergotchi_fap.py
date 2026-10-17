#!/usr/bin/env python3
"""Push the latest FlipperGotchi .fap onto Flipper storage over USB."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
UFBT_SCRIPTS = Path.home() / ".ufbt" / "current" / "scripts"
if not UFBT_SCRIPTS.exists():
    raise SystemExit(f"UFBT scripts not found at {UFBT_SCRIPTS}")
sys.path.insert(0, str(UFBT_SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fgflipper  # noqa: E402

DEFAULT_LOCAL_FILE = REPO_ROOT / "firmware" / "flipper_app" / "dist" / "flippergotchi.fap"
REMOTE_DIR = "/ext/apps/GPIO"
REMOTE_FILE = f"{REMOTE_DIR}/flippergotchi.fap"

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Flipper control port (auto-detected if omitted)")
    parser.add_argument(
        "--local-file",
        type=Path,
        default=DEFAULT_LOCAL_FILE,
        help=f"Path to local .fap (default: {DEFAULT_LOCAL_FILE})",
    )
    return parser.parse_args()

def main() -> int:
    args = parse_args()
    local_file = args.local_file.resolve()
    if not local_file.exists():
        raise SystemExit(f"Local .fap not found: {local_file}")

    port = args.port or fgflipper.detect_flipper_control_port()
    if not port:
        raise SystemExit("Unable to detect Flipper control port")

    storage = fgflipper.open_storage(port)
    try:
        for path in ("/ext/apps", REMOTE_DIR):
            try:
                storage.mkdir(path)
            except Exception:
                pass
        try:
            storage.remove(REMOTE_FILE)
        except Exception:
            pass
        storage.send_file(str(local_file), REMOTE_FILE)
        print(f"Uploaded {local_file} -> {REMOTE_FILE} via {port}")
        return 0
    finally:
        storage.stop()

if __name__ == "__main__":
    raise SystemExit(main())
