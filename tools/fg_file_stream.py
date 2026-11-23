"""Framed SD file export over the Flipper Gotchi host-stream CDC port.

The Flipper app supports a launch token ``stream=<device-path>``. In that mode
it emits ``@FGC:FILE`` records over COM6 and exits. This module decodes those
records, verifies size and CRC32, and writes the local file atomically.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import queue
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, r"C:/Users/<user>/.ufbt/current/scripts")

import serial  # noqa: E402

from fgc_protocol import BEGIN_RE, DATA_RE, END_RE, ERROR_RE, crc32  # noqa: E402
from run_flippergotchi_action import (
    APP_PATH,
    SERIAL_BAUD,
    detect_flipper_ports,
    open_storage_with_retry,
)

class StreamError(RuntimeError):
    pass


class _LineReader(threading.Thread):
    def __init__(self, port: str, out: queue.Queue[str]) -> None:
        super().__init__(daemon=True)
        self.port = port
        self.out = out
        self.stop_event = threading.Event()

    def run(self) -> None:
        try:
            with serial.Serial(self.port, SERIAL_BAUD, timeout=0.2) as ser:
                while not self.stop_event.is_set():
                    raw = ser.readline()
                    if raw:
                        self.out.put(raw.decode("utf-8", "replace").strip())
        except Exception as exc:  # pragma: no cover - hardware dependent
            self.out.put(f"@FGC:FILE ERROR path=local code=READER_{type(exc).__name__}")

    def stop(self) -> None:
        self.stop_event.set()


def _next_line(lines: "queue.Queue[str]", deadline: float) -> str:
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise StreamError("timed out waiting for file stream")
        try:
            return lines.get(timeout=min(remaining, 0.5))
        except queue.Empty:
            continue


def stream_file(
    storage: object,
    stream_port: str,
    device_path: str,
    output_path: Path,
    timeout_s: float = 300.0,
) -> dict[str, object]:
    """Stream one device file and verify its size and CRC32."""
    if not stream_port:
        raise StreamError("stream port is required")
    if not device_path.startswith("/ext/"):
        raise StreamError(f"unsupported device path: {device_path}")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_name(output_path.name + ".part")

    lines: "queue.Queue[str]" = queue.Queue()
    reader = _LineReader(stream_port, lines)
    reader.start()
    deadline = time.monotonic() + timeout_s
    crc = 0
    written = 0
    expected_bytes = -1
    expected_path = ""
    expected_sequence = 0
    finished = False

    try:
        try:
            storage.send_and_wait_prompt("loader close\r")  # type: ignore[attr-defined]
        except Exception:
            pass
        storage.send_and_wait_prompt(  # type: ignore[attr-defined]
            f'loader open "{APP_PATH}" stream={device_path}\r'
        )

        with temp_path.open("wb") as sink:
            while not finished:
                line = _next_line(lines, deadline)
                if line.startswith("@FGC:FILE ERROR"):
                    match = ERROR_RE.match(line)
                    code = match.group(2) if match else "UNKNOWN"
                    raise StreamError(f"device stream error: {code}")

                begin = BEGIN_RE.match(line)
                if begin:
                    expected_path = begin.group(1)
                    expected_bytes = int(begin.group(2))
                    if begin.group(3) != "ieee":
                        raise StreamError(f"unknown CRC algorithm: {begin.group(3)}")
                    if expected_path != device_path:
                        raise StreamError(
                            f"path mismatch: requested {device_path}, got {expected_path}"
                        )
                    continue

                data = DATA_RE.match(line)
                if data:
                    if expected_bytes < 0:
                        raise StreamError("DATA frame before BEGIN")
                    sequence = int(data.group(1))
                    if sequence != expected_sequence:
                        raise StreamError(
                            f"sequence gap: expected {expected_sequence}, got {sequence}"
                        )
                    try:
                        chunk = base64.b64decode(data.group(2), validate=True)
                    except (binascii.Error, ValueError) as exc:
                        raise StreamError(f"bad base64 frame {sequence}: {exc}") from exc
                    if written + len(chunk) > expected_bytes:
                        raise StreamError("DATA frames exceed declared size")
                    sink.write(chunk)
                    sink.flush()
                    written += len(chunk)
                    crc = crc32(chunk, crc)
                    expected_sequence += 1
                    continue

                end = END_RE.match(line)
                if end:
                    if expected_bytes < 0:
                        raise StreamError("END frame before BEGIN")
                    if end.group(4) != "ok":
                        raise StreamError(f"device reported status={end.group(4)}")
                    if int(end.group(2)) != expected_bytes or written != expected_bytes:
                        raise StreamError(
                            f"size mismatch: declared={expected_bytes}, written={written}"
                        )
                    device_crc = int(end.group(3), 16)
                    host_crc = crc & 0xFFFFFFFF
                    if device_crc != host_crc:
                        raise StreamError(
                            f"CRC mismatch: device={device_crc:08x}, host={host_crc:08x}"
                        )
                    finished = True
                    break

        if not finished:
            raise StreamError("stream ended without END frame")
        temp_path.replace(output_path)
        return {
            "device_path": device_path,
            "local_path": str(output_path).replace("\\", "/"),
            "bytes": written,
            "crc32": f"{crc & 0xFFFFFFFF:08x}",
        }
    finally:
        reader.stop()
        if temp_path.exists():
            temp_path.unlink()


def _control_and_stream_port(control_port: str, stream_port: str) -> tuple[str, str]:
    detected_control, detected_stream = detect_flipper_ports()
    control = control_port if control_port != "auto" else (detected_control or "")
    stream = stream_port if stream_port != "auto" else (detected_stream or "")
    if not control or not stream:
        raise StreamError(f"missing ports: control={control!r}, stream={stream!r}")
    return control, stream


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control-port", default="auto")
    parser.add_argument("--stream-port", default="auto")
    parser.add_argument("--device-path", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--timeout", type=float, default=300.0)
    args = parser.parse_args(argv)

    control, stream = _control_and_stream_port(args.control_port, args.stream_port)
    storage = open_storage_with_retry(control)
    try:
        result = stream_file(storage, stream, args.device_path, args.output, args.timeout)
    finally:
        storage.stop()
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
