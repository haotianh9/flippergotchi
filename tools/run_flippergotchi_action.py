#!/usr/bin/env python3
"""Launch one FlipperGotchi action over Flipper USB, optionally capture host NDJSON, and pull fresh artifacts.

SPDX-License-Identifier: LicenseRef-MITNC-1.0

This supports the normal development topology:

    computer --USB--> Flipper --UART--> ESP32

It automates the repetitive loop of:
1. close current app
2. launch FlipperGotchi with an autostart action
3. wait for the action to run
4. pull only the new session/module files, raw frame artifacts, and start_debug.txt

It does not flash the ESP32. Fully unattended ESP32 reflashing still requires
hardware control of the ESP32 BOOT and EN/RESET pins.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

try:
    import serial  # type: ignore
    from serial.tools import list_ports  # type: ignore
except ImportError:  # pragma: no cover - dependency guard (checked lazily on serial use)
    serial = None  # type: ignore[assignment]
    list_ports = None  # type: ignore[assignment]


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fgflipper  # noqa: E402
from flipper_serial_cli import FlipperSerialClient  # noqa: E402


APP_PATH = "/ext/apps/GPIO/flippergotchi.fap"
APP_DATA_ROOT = "/ext/apps_data/flippergotchi"
FILE_INDEX_RE = fgflipper.FILE_INDEX_RE
SERIAL_BAUD = 115200


@dataclass(frozen=True)
class RunArtifacts:
    session_log: str | None
    session_jsonl: str | None
    module_jsonl: str | None
    window_jsonl: str | None
    raw_frame_pcap: str | None
    start_debug: str | None


filename_index = fgflipper.filename_index


def _require_serial() -> None:
    if serial is None or list_ports is None:  # pragma: no cover - dependency guard
        raise SystemExit("pyserial is required: pip install pyserial")


def detect_flipper_ports() -> tuple[str | None, str | None]:
    _require_serial()
    control = None
    stream = None
    for port in list_ports.comports():
        vid = getattr(port, "vid", None)
        pid = getattr(port, "pid", None)
        hwid = (port.hwid or "").upper()
        if not ((vid == 0x0483 and pid == 0x5740) or ("VID:PID=0483:5740" in hwid)):
            continue
        location = (port.location or "").upper()
        if location.endswith("X.0") or "MI_00" in hwid:
            control = port.device
        elif location.endswith("X.2") or "MI_02" in hwid:
            stream = port.device
        elif control is None:
            control = port.device
    return control, stream


def _stream_port_present(port: str | None) -> bool:
    _require_serial()
    return bool(port) and any(info.device == port for info in list_ports.comports())


def wait_for_stream_port(current_port: str | None, timeout_s: float = 8.0) -> str | None:
    """Wait until the host-stream CDC interface is actually enumerated.

    A previously detected port is not sufficient: launching the app closes and
    reopens the USB CDC interfaces, so COM6 may disappear between detection and
    serial open.
    """
    deadline = time.monotonic() + timeout_s
    while True:
        _control, detected = detect_flipper_ports()
        if _stream_port_present(current_port):
            return current_port
        if _stream_port_present(detected):
            return detected
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(0.25, remaining))


def refresh_control_port(current_port: str) -> str:
    detected_control, _detected_stream = detect_flipper_ports()
    return detected_control or current_port


def open_storage_with_retry(port: str, retries: int = 12, delay_s: float = 0.5) -> FlipperSerialClient:
    return fgflipper.open_storage(port, attempts=retries, delay_s=delay_s)


def walk_files(storage: FlipperSerialClient, subdir: str) -> list[str]:
    remote_dir = f"{APP_DATA_ROOT}/{subdir}"
    for path, _dirs, files in storage.walk(remote_dir):
        if path == remote_dir:
            return sorted(files, key=filename_index)
    return []


def latest_newer_file(files: Iterable[str], prefix: str, min_index: int) -> str | None:
    candidates = [name for name in files if name.startswith(prefix) and filename_index(name) > min_index]
    if not candidates:
        return None
    return sorted(candidates, key=filename_index)[-1]


def snapshot_indices(storage: FlipperSerialClient) -> dict[str, int]:
    result: dict[str, int] = {}
    result["logs"] = max((filename_index(name) for name in walk_files(storage, "logs")), default=-1)
    result["telemetry"] = max((filename_index(name) for name in walk_files(storage, "telemetry")), default=-1)
    result["modules"] = max((filename_index(name) for name in walk_files(storage, "modules")), default=-1)
    result["windows"] = max((filename_index(name) for name in walk_files(storage, "windows")), default=-1)
    result["raw_frames"] = max(
        (filename_index(name) for name in walk_files(storage, "raw_frames")),
        default=-1,
    )
    return result


class NdjsonCapture(threading.Thread):
    def __init__(self, port: str, outfile: Path):
        super().__init__(daemon=True)
        self.port = port
        self.outfile = outfile
        self.stop_event = threading.Event()
        self.error: str | None = None
        self.lines_written = 0

    def run(self) -> None:
        _require_serial()
        self.outfile.parent.mkdir(parents=True, exist_ok=True)
        last_error: Exception | None = None
        while not self.stop_event.is_set():
            try:
                with serial.Serial(self.port, SERIAL_BAUD, timeout=0.5) as ser, self.outfile.open(
                    "a", encoding="utf-8"
                ) as output:
                    self.error = None
                    while not self.stop_event.is_set():
                        raw = ser.readline()
                        if not raw:
                            continue
                        line = raw.decode("utf-8", errors="replace").strip()
                        if not line or not line.startswith("{"):
                            continue
                        output.write(line + "\n")
                        output.flush()
                        self.lines_written += 1
                    return
            except Exception as exc:  # pragma: no cover - hardware/host dependent
                last_error = exc
                # The second CDC interface appears only after the app starts;
                # do not treat an early open failure as a terminal capture error.
                self.stop_event.wait(0.25)
        # A read failure after the app closes is expected teardown, not a
        # capture failure. Only report an error if nothing was ever captured.
        if last_error is not None and self.lines_written == 0:
            self.error = str(last_error)

    def stop(self) -> None:
        self.stop_event.set()


def launch_action(
    port: str,
    action: str,
    delay_ms: int,
    clear_start_debug: bool,
    channel: int | None,
    mark_ms: list[int],
    dwell_ms: int | None = None,
    stress_rate: int | None = None,
    stress_len: int | None = None,
) -> dict[str, str]:
    storage = open_storage_with_retry(port)
    try:
        if clear_start_debug:
            try:
                storage.remove(f"{APP_DATA_ROOT}/start_debug.txt")
            except Exception:
                pass

        before = snapshot_indices(storage)
        try:
            storage.send_and_wait_prompt("loader close\r")
        except Exception:
            pass
    finally:
        storage.stop()

    last_error: Exception | None = None
    for _ in range(8):
        try:
            storage = open_storage_with_retry(port, retries=3, delay_s=0.3)
            try:
                launch_args = f'action={action},start=1,delay={delay_ms}'
                if channel is not None:
                    launch_args += f",channel={channel}"
                if dwell_ms is not None:
                    launch_args += f",dwell={dwell_ms}"
                if stress_rate is not None:
                    launch_args += f",stress_rate={stress_rate}"
                if stress_len is not None:
                    launch_args += f",stress_len={stress_len}"
                for mark in mark_ms:
                    launch_args += f" mark={mark}"
                storage.send_and_wait_prompt(
                    f'loader open "{APP_PATH}" {launch_args}\r'
                )
                last_error = None
                break
            finally:
                storage.stop()
        except Exception as exc:  # pragma: no cover - device re-enumeration is host dependent
            last_error = exc
            time.sleep(0.5)

    if last_error:
        raise last_error

    return {
        "before_logs": str(before["logs"]),
        "before_telemetry": str(before["telemetry"]),
        "before_modules": str(before["modules"]),
        "before_windows": str(before["windows"]),
        "before_raw_frames": str(before["raw_frames"]),
    }


def pull_artifacts_once(
    port: str,
    output_dir: Path,
    before_indices: dict[str, str],
    pull_start_debug: bool,
) -> RunArtifacts:
    storage = open_storage_with_retry(port)
    try:
        try:
            storage.send_and_wait_prompt("loader close\r")
            time.sleep(0.5)
        except Exception:
            pass

        logs = walk_files(storage, "logs")
        telemetry = walk_files(storage, "telemetry")
        modules = walk_files(storage, "modules")
        windows = walk_files(storage, "windows")
        raw_frames = walk_files(storage, "raw_frames")

        session_log = latest_newer_file(logs, "session_", int(before_indices["before_logs"]))
        session_jsonl = latest_newer_file(
            telemetry, "session_", int(before_indices["before_telemetry"])
        )
        module_jsonl = latest_newer_file(modules, "module_", int(before_indices["before_modules"]))
        window_jsonl = latest_newer_file(windows, "windows_", int(before_indices["before_windows"]))
        raw_frame_pcap = latest_newer_file(
            raw_frames,
            "session_",
            int(before_indices["before_raw_frames"]),
        )

        local_root = output_dir / "flippergotchi"
        (local_root / "logs").mkdir(parents=True, exist_ok=True)
        (local_root / "telemetry").mkdir(parents=True, exist_ok=True)
        (local_root / "modules").mkdir(parents=True, exist_ok=True)
        (local_root / "windows").mkdir(parents=True, exist_ok=True)
        (local_root / "raw_frames").mkdir(parents=True, exist_ok=True)

        if session_log:
            storage.receive_file(
                f"{APP_DATA_ROOT}/logs/{session_log}",
                str(local_root / "logs" / session_log),
            )
        if session_jsonl:
            storage.receive_file(
                f"{APP_DATA_ROOT}/telemetry/{session_jsonl}",
                str(local_root / "telemetry" / session_jsonl),
            )
        if module_jsonl:
            storage.receive_file(
                f"{APP_DATA_ROOT}/modules/{module_jsonl}",
                str(local_root / "modules" / module_jsonl),
            )
        if window_jsonl:
            storage.receive_file(
                f"{APP_DATA_ROOT}/windows/{window_jsonl}",
                str(local_root / "windows" / window_jsonl),
            )
        if raw_frame_pcap:
            storage.receive_file(
                f"{APP_DATA_ROOT}/raw_frames/{raw_frame_pcap}",
                str(local_root / "raw_frames" / raw_frame_pcap),
            )

        start_debug_name = None
        if pull_start_debug and storage.exist_file(f"{APP_DATA_ROOT}/start_debug.txt"):
            start_debug_name = "start_debug.txt"
            storage.receive_file(
                f"{APP_DATA_ROOT}/start_debug.txt",
                str(local_root / start_debug_name),
            )

        return RunArtifacts(
            session_log=session_log,
            session_jsonl=session_jsonl,
            module_jsonl=module_jsonl,
            window_jsonl=window_jsonl,
            raw_frame_pcap=raw_frame_pcap,
            start_debug=start_debug_name,
        )
    finally:
        storage.stop()


def nudge_flipper_cli(port: str) -> None:
    if serial is None:
        return
    try:
        with serial.Serial(port, SERIAL_BAUD, timeout=0.2) as ser:
            ser.reset_input_buffer()
            ser.write(b"loader close\r")
            ser.flush()
            deadline = time.time() + 1.0
            while time.time() < deadline:
                if not ser.readline():
                    break
    except Exception:
        pass


def wait_for_cli_ready(port: str, timeout_s: float = 25.0) -> bool:
    """Close any running FAP and wait until the Flipper CLI prompt responds.

    Continuous-loop actions (Auto, missions) do not stop on their own, so the
    app may still own the USB CDC when the run window ends. Pulling storage
    artifacts at that point races the app and can wedge the port. This closes
    the app, then polls ``device_info`` until the CLI answers, so a pull only
    starts once the CLI is genuinely back.
    """
    _require_serial()
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with serial.Serial(port, SERIAL_BAUD, timeout=0.3) as ser:
                ser.reset_input_buffer()
                ser.write(b"loader close\r\n")
                ser.flush()
                time.sleep(0.5)
                ser.reset_input_buffer()
                ser.write(b"\r\n")
                ser.flush()
                time.sleep(0.2)
                ser.write(b"device_info\r\n")
                ser.flush()
                read_deadline = time.time() + 1.5
                buf = b""
                while time.time() < read_deadline:
                    chunk = ser.read(256)
                    if chunk:
                        buf += chunk
                        if b"device_info_major" in buf:
                            return True
                    else:
                        time.sleep(0.05)
        except Exception:
            pass
        time.sleep(0.5)
    return False


def pull_artifacts(
    port: str,
    output_dir: Path,
    before_indices: dict[str, str],
    pull_start_debug: bool,
    retries: int = 8,
    delay_s: float = 1.5,
) -> RunArtifacts:
    last_error: Exception | None = None
    current_port = port
    for attempt in range(1, retries + 1):
        # Make sure the CLI (not a running FAP) owns the port before pulling.
        if not wait_for_cli_ready(current_port, timeout_s=8.0):
            print(
                f"Artifact pull attempt {attempt}/{retries}: CLI not ready on {current_port}",
                file=sys.stderr,
            )
            time.sleep(delay_s)
            continue
        try:
            return pull_artifacts_once(
                port=current_port,
                output_dir=output_dir,
                before_indices=before_indices,
                pull_start_debug=pull_start_debug,
            )
        except Exception as exc:  # pragma: no cover - depends on Flipper USB recovery timing
            last_error = exc
            next_port = refresh_control_port(current_port)
            if next_port != current_port:
                print(
                    f"Artifact pull attempt {attempt}/{retries} failed on {current_port}: {exc}. "
                    f"Re-detected Flipper control port as {next_port}.",
                    file=sys.stderr,
                )
                current_port = next_port
            else:
                print(
                    f"Artifact pull attempt {attempt}/{retries} failed on {current_port}: {exc}",
                    file=sys.stderr,
                )
            nudge_flipper_cli(current_port)
            time.sleep(delay_s)

    raise RuntimeError(f"Unable to pull FlipperGotchi artifacts from {current_port}: {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action", required=True, help="FlipperGotchi action short name, for example APScan or CSIPSum")
    parser.add_argument("--control-port", default="auto", help="Flipper control/RPC USB CDC port, default: auto")
    parser.add_argument("--stream-port", default="auto", help="Flipper host-stream USB CDC port, default: auto")
    parser.add_argument("--delay-ms", type=int, default=300, help="Autostart delay passed to loader open")
    parser.add_argument(
        "--channel",
        type=int,
        help="Optional fixed channel override passed to the Flipper app launch config",
    )
    parser.add_argument(
        "--dwell-ms",
        type=int,
        help="Optional dwell/duration override in ms (100..60000) passed to loader open (e.g. SDRSpec 30000)",
    )
    parser.add_argument(
        "--stress-rate",
        type=int,
        help="Optional synthetic non-RF fgstress offered rate in B/s (100..100000) for StressSink",
    )
    parser.add_argument(
        "--stress-len",
        type=int,
        help="Optional synthetic non-RF fgstress payload length in bytes (16..4096) for StressSink",
    )
    parser.add_argument(
        "--mark-ms",
        type=int,
        action="append",
        default=[],
        help="Walk Survey MARK at this many ms after start; repeat up to 16 times",
    )
    parser.add_argument("--wait-seconds", type=float, default=20.0, help="How long to let the action run before pulling artifacts")
    parser.add_argument(
        "--destination-root",
        type=Path,
        default=REPO_ROOT / "experiments" / "flipper_sd",
        help="Destination root for pulled runs",
    )
    parser.add_argument(
        "--capture-stream",
        action="store_true",
        help="Capture NDJSON from the Flipper host-stream CDC port while the action runs",
    )
    parser.add_argument(
        "--keep-start-debug",
        action="store_true",
        help="Do not clear start_debug.txt before the run",
    )
    parser.add_argument(
        "--no-pull-start-debug",
        action="store_true",
        help="Skip pulling start_debug.txt after the run",
    )
    args = parser.parse_args()

    if len(args.mark_ms) > 16:
        parser.error("--mark-ms supports at most 16 marks per run")
    if any(mark <= 0 for mark in args.mark_ms):
        parser.error("--mark-ms values must be positive")
    if args.dwell_ms is not None and not (100 <= args.dwell_ms <= 60000):
        parser.error("--dwell-ms must be between 100 and 60000")
    if args.stress_rate is not None and not (100 <= args.stress_rate <= 100000):
        parser.error("--stress-rate must be between 100 and 100000")
    if args.stress_len is not None and not (16 <= args.stress_len <= 4096):
        parser.error("--stress-len must be between 16 and 4096")

    control_port = args.control_port
    stream_port = args.stream_port
    if control_port == "auto" or stream_port == "auto":
        detected_control, detected_stream = detect_flipper_ports()
        if control_port == "auto":
            if not detected_control:
                raise SystemExit("Could not auto-detect Flipper control port")
            control_port = detected_control
        if stream_port == "auto":
            stream_port = detected_stream or ""

    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    run_dir = args.destination_root / f"devrun_{timestamp}_{args.action}"
    run_dir.mkdir(parents=True, exist_ok=True)

    launched = launch_action(
        port=control_port,
        action=args.action,
        delay_ms=args.delay_ms,
        clear_start_debug=not args.keep_start_debug,
        channel=args.channel,
        mark_ms=args.mark_ms,
        dwell_ms=args.dwell_ms,
        stress_rate=args.stress_rate,
        stress_len=args.stress_len,
    )

    capture = None
    stream_error: str | None = None
    if args.capture_stream:
        # Start after launch: the host-stream CDC interface only exists while
        # the FlipperGotchi app is running, and it is re-enumerated on launch.
        ready_port = wait_for_stream_port(stream_port or None, timeout_s=8.0)
        if ready_port:
            stream_port = ready_port
            capture = NdjsonCapture(stream_port, run_dir / "host_stream.ndjson")
            capture.start()
        else:
            stream_port = ""
            stream_error = "host-stream port not available after launch"

    time.sleep(args.wait_seconds)

    # Continuous-loop actions (Auto, missions) do not self-stop, so the app may
    # still own the USB CDC when the run window ends. Wait for the CLI to be
    # genuinely back before pulling; pulling into a running app wedges the port.
    if not wait_for_cli_ready(control_port, timeout_s=25.0):
        raise RuntimeError(
            f"Flipper CLI did not become ready on {control_port} after the run; "
            "skipping artifact pull to avoid wedging the USB port"
        )

    # Keep listening through app teardown: stop-command, worker-idle and the
    # outcome record are written only after the runner requests loader close.
    if capture:
        capture.stop()
        capture.join(timeout=2.0)

    artifacts = pull_artifacts(
        port=control_port,
        output_dir=run_dir,
        before_indices=launched,
        pull_start_debug=not args.no_pull_start_debug,
    )

    metadata = {
        "action": args.action,
        "control_port": control_port,
        "stream_port": stream_port or None,
        "wait_seconds": args.wait_seconds,
        "delay_ms": args.delay_ms,
        "channel": args.channel,
        "dwell_ms": args.dwell_ms,
        "stress_rate": args.stress_rate,
        "stress_len": args.stress_len,
        "mark_ms": args.mark_ms,
        "capture_stream": args.capture_stream,
        "artifacts": {
            "session_log": artifacts.session_log,
            "session_jsonl": artifacts.session_jsonl,
            "module_jsonl": artifacts.module_jsonl,
            "window_jsonl": artifacts.window_jsonl,
            "raw_frame_pcap": artifacts.raw_frame_pcap,
            "start_debug": artifacts.start_debug,
        },
        "stream_error": stream_error or (capture.error if capture else None),
        "before_indices": launched,
    }
    (run_dir / "run_info.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    print(f"Run saved to {run_dir}")
    print(json.dumps(metadata, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
