#!/usr/bin/env python3
"""Archive generated FlipperGotchi SD data to the PC and optionally prune it.

Only generated session artifacts are touched (logs, telemetry, modules,
windows, raw_frames, active_trials). Configuration and profile files stay on
the Flipper. Every file is downloaded and MD5-verified against the device
before it is removed, and the destination directory carries a JSON manifest.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, r"C:/Users/<user>/.ufbt/current/scripts")

from flipper.storage import FlipperStorage  # noqa: E402
from run_flippergotchi_action import open_storage_with_retry  # noqa: E402

APP_DATA = "/ext/apps_data/flippergotchi"
DATA_DIRS = ("logs", "telemetry", "modules", "windows", "raw_frames", "active_trials")


def collect_device_files(storage: FlipperStorage) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for subdir in DATA_DIRS:
        base = f"{APP_DATA}/{subdir}"
        try:
            for path, _dirs, files in storage.walk(base):
                for name in files:
                    found.append((subdir, f"{base}/{name}"))
        except Exception as exc:  # missing optional folder is normal
            print(f"skip {base}: {exc}")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default="COM5", help="Flipper control serial port")
    parser.add_argument(
        "--destination-root",
        default="experiments/device_archive",
        help="Local root for the archive directory",
    )
    parser.add_argument("--label", default="", help="Optional archive label")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Remove device files after every copy is verified (default: dry run)",
    )
    parser.add_argument(
        "--resume",
        default="",
        help="Reuse an existing archive directory and skip files already verified",
    )
    args = parser.parse_args()

    if args.resume:
        destination = Path(args.resume)
        destination.mkdir(parents=True, exist_ok=True)
        manifest_path = destination / "manifest.json"
        if manifest_path.exists():
            prior = json.loads(manifest_path.read_text(encoding="utf-8"))
            prior_files = prior.get("files", [])
            already_verified = {
                item["device_path"] for item in prior_files if item.get("verified")
            }
        else:
            prior_files = []
            already_verified = set()
    else:
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        name = f"archive_{stamp}" + (f"_{args.label}" if args.label else "")
        destination = Path(args.destination_root) / name
        destination.mkdir(parents=True, exist_ok=True)
        manifest_path = destination / "manifest.json"
        prior_files = []
        already_verified = set()

    storage = open_storage_with_retry(args.port, retries=15, delay_s=0.5)
    files = collect_device_files(storage)
    manifest: dict[str, object] = {
        "type": "flippergotchi_device_archive",
        "archived_at": dt.datetime.now().astimezone().isoformat(),
        "port": args.port,
        "device_root": APP_DATA,
        "destination": str(destination).replace("\\", "/"),
        "apply": bool(args.apply),
        "files": prior_files,
    }
    verified: list[str] = list(already_verified)
    failures: list[str] = []

    def write_manifest() -> None:
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    for subdir, remote in sorted(files, key=lambda item: item[1]):
        if remote in already_verified and (destination / subdir / Path(remote).name).exists():
            continue
        local = destination / subdir / Path(remote).name
        local.parent.mkdir(parents=True, exist_ok=True)
        remote_size = 0
        try:
            remote_size = storage.size(remote)
            storage.receive_file(remote, str(local))
            local_size = local.stat().st_size
            remote_md5 = storage.hash_flipper(remote).strip().lower()
            local_md5 = hashlib.md5(local.read_bytes()).hexdigest()
            ok = local_size == remote_size and local_md5 == remote_md5
        except Exception as exc:
            ok = False
            remote_md5 = local_md5 = ""
            failures.append(f"{remote}: {exc}")

        record = {
            "device_path": remote,
            "local_path": str(local).replace("\\", "/"),
            "size": remote_size,
            "md5": local_md5,
            "device_md5": remote_md5,
            "verified": ok,
        }
        manifest["files"].append(record)  # type: ignore[union-attr]
        if ok:
            verified.append(remote)
        else:
            print(f"VERIFY FAILED: {remote}")
        write_manifest()

    removed: list[str] = []
    if args.apply and not failures:
        for remote in verified:
            try:
                storage.remove(remote)
                removed.append(remote)
            except Exception as exc:
                failures.append(f"remove {remote}: {exc}")
    manifest["removed_from_device"] = removed  # type: ignore[assignment]
    manifest["failures"] = failures  # type: ignore[assignment]

    write_manifest()
    storage.stop()

    print(
        f"Archived {len(verified)}/{len(files)} file(s) to {destination}; "
        f"removed {len(removed)} from device."
    )
    print(f"Manifest: {manifest_path}")
    if failures:
        print("Failures:")
        for item in failures:
            print(f"  {item}")
        return 1
    if not args.apply:
        print("Dry run: device files were NOT removed. Re-run with --apply to prune.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
