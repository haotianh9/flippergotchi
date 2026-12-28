#!/usr/bin/env python3
"""Archive generated FlipperGotchi SD data to the PC and optionally prune it.

SPDX-License-Identifier: LicenseRef-MITNC-1.0

Only generated session artifacts are touched (logs, telemetry, modules,
windows, raw_frames, active_trials). Configuration and profile files stay on
the Flipper. Every file is downloaded and MD5-verified against the device
before it is removed, and the destination directory carries a JSON manifest.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from archive_safety import deletion_candidates, md5_file, verify_local_copy  # noqa: E402
from flipper_serial_cli import FlipperSerialClient  # noqa: E402
from run_flippergotchi_action import detect_flipper_ports, open_storage_with_retry  # noqa: E402

try:
    from fg_file_stream import StreamError, stream_file  # noqa: E402
except ImportError:  # pragma: no cover - pyserial optional until --stream is used
    class StreamError(RuntimeError):  # type: ignore[no-redef]
        pass

    def stream_file(*_args, **_kwargs):  # type: ignore[no-redef]
        raise SystemExit("pyserial is required for --stream: pip install pyserial")

APP_DATA = "/ext/apps_data/flippergotchi"
DATA_DIRS = ("logs", "telemetry", "modules", "windows", "raw_frames", "active_trials")


def collect_device_files(storage: FlipperSerialClient) -> list[tuple[str, str]]:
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


def reopen_control_storage(storage: FlipperSerialClient, port: str) -> FlipperSerialClient:
    """Get a fresh CLI handle after stream mode re-enumerates the control CDC.

    ``stream_file`` stops/restarts the supplied storage handle while launching
    stream mode. On Windows the restarted handle can no longer write after the
    FAP exits, so callers that keep using storage must replace it before the
    MD5 verification.
    """
    try:
        storage.stop()
    except Exception:
        pass
    return open_storage_with_retry(port, retries=15, delay_s=0.5)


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
        "--stream",
        action="store_true",
        help="Export through FlipperGotchi's framed host stream instead of CLI bulk reads",
    )
    parser.add_argument(
        "--stream-port",
        default="auto",
        help="Host-stream serial port for --stream (default: auto-detect)",
    )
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
    stream_port = ""
    if args.stream:
        _control, detected_stream = detect_flipper_ports()
        # Empty is valid: the stream-mode app launch creates COM6 and the
        # reader discovers it after launch.
        stream_port = detected_stream if args.stream_port == "auto" else args.stream_port
    files = collect_device_files(storage)
    manifest: dict[str, object] = {
        "type": "flippergotchi_device_archive",
        "archived_at": dt.datetime.now().astimezone().isoformat(),
        "port": args.port,
        "device_root": APP_DATA,
        "destination": str(destination).replace("\\", "/"),
        "apply": bool(args.apply),
        "transport": "host-stream" if args.stream else "cli-receive",
        "stream_port": stream_port if args.stream else None,
        "files": prior_files,
    }
    current_verified: list[str] = []
    current_failures: list[str] = []

    def write_manifest() -> None:
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    def prior_record(remote: str) -> dict[str, object] | None:
        for item in manifest.get("files", []):  # type: ignore[union-attr]
            if item.get("device_path") == remote:
                return item
        return None

    for subdir, remote in sorted(files, key=lambda item: item[1]):
        local = destination / subdir / Path(remote).name
        local.parent.mkdir(parents=True, exist_ok=True)
        prior = prior_record(remote)

        # Resume never trusts the manifest alone: re-check the existing local
        # copy against the device's current size and checksum.
        if prior and prior.get("verified") and local.is_file():
            try:
                remote_size = storage.size(remote)
                remote_md5 = storage.hash_flipper(remote).strip().lower()
                ok, reason = verify_local_copy(local, remote_size, remote_md5)
            except Exception as exc:
                ok, reason = False, repr(exc)
            if ok:
                prior["reverified_at"] = dt.datetime.now().astimezone().isoformat()
                current_verified.append(remote)
                write_manifest()
                continue
            current_failures.append(f"resume recheck {remote}: {reason}")

        remote_size = 0
        remote_md5 = ""
        local_md5 = ""
        stream_crc = ""
        try:
            remote_size = storage.size(remote)
            if args.stream:
                # A CDC window can be lost while the FAP exits stream mode.
                # Retry a bounded number of times with a fresh control handle
                # instead of marking an otherwise good file as failed.
                for attempt in range(4):
                    try:
                        stream_result = stream_file(
                            storage, stream_port, remote, local, resume=True
                        )
                        stream_crc = str(stream_result.get("crc32", ""))
                        break
                    except StreamError:
                        if attempt == 3:
                            raise
                        time.sleep(0.5)
                    finally:
                        storage = reopen_control_storage(storage, args.port)
            else:
                storage.receive_file(remote, str(local))
            remote_md5 = storage.hash_flipper(remote).strip().lower()
            local_md5 = md5_file(local)
            ok, reason = verify_local_copy(local, remote_size, remote_md5)
        except Exception as exc:
            ok, reason = False, repr(exc)

        if not ok:
            current_failures.append(f"{remote}: {reason}")
        record = {
            "device_path": remote,
            "local_path": str(local).replace("\\", "/"),
            "size": remote_size,
            "md5": local_md5,
            "device_md5": remote_md5,
            "stream_crc32": stream_crc or None,
            "verified": ok,
            "verification_reason": reason,
        }
        if prior:
            manifest["files"].remove(prior)  # type: ignore[union-attr]
        manifest["files"].append(record)  # type: ignore[union-attr]
        if ok:
            current_verified.append(remote)
        else:
            print(f"VERIFY FAILED: {remote}: {reason}")
        write_manifest()

    candidates = deletion_candidates(current_verified, current_failures, args.apply)
    removed: list[str] = []
    for remote in candidates:
        try:
            if not storage.exist_file(remote):
                continue
            storage.remove(remote)
            removed.append(remote)
        except Exception as exc:
            current_failures.append(f"remove {remote}: {exc}")
    manifest["removed_from_device"] = removed  # type: ignore[assignment]
    manifest["failures"] = current_failures  # type: ignore[assignment]

    write_manifest()
    storage.stop()

    print(
        f"Verified {len(current_verified)}/{len(files)} file(s) this run to {destination}; "
        f"removed {len(removed)} from device."
    )
    print(f"Manifest: {manifest_path}")
    if current_failures:
        print("Failures (deletion was blocked):")
        for item in current_failures:
            print(f"  {item}")
        return 1
    if not args.apply:
        print("Dry run: device files were NOT removed. Re-run with --apply to prune.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
