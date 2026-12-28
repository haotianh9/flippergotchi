# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Framed SD file export over the Flipper Gotchi host-stream CDC port.

The Flipper app supports a launch token ``stream=<device-path>``. In that mode
it emits ``@FGC:FILE`` records over COM6 and exits. This module decodes those
records, verifies size, prefix CRC32 and full-file CRC32, and writes the local
file atomically.

Protocol v2 adds ``HELLO version`` and absolute byte ``offset`` on DATA frames,
so an interrupted transfer can resume from a verified local prefix.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import queue
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import fgflipper  # noqa: E402

fgflipper.ensure_ufbt_scripts()

import serial  # noqa: E402

from fgc_protocol import (  # noqa: E402
    BEGIN_RE,
    DATA_RE,
    END_RE,
    ERROR_RE,
    HELLO_RE,
    PROTOCOL_VERSION,
    crc32,
)
from run_flippergotchi_action import (  # noqa: E402
    APP_PATH,
    SERIAL_BAUD,
    detect_flipper_ports,
    open_storage_with_retry,
)


class StreamError(RuntimeError):
    pass


def _debug(message: str) -> None:
    if os.environ.get("FGC_DEBUG_STREAM"):
        print(f"[fg-file-stream] {message}", file=sys.stderr)


class _LineReader(threading.Thread):
    def __init__(self, port: str | None, out: queue.Queue[str]) -> None:
        super().__init__(daemon=True)
        self.port = port or ""
        self.out = out
        self.stop_event = threading.Event()

    def run(self) -> None:
        # The host-stream CDC interface only exists while the app is running,
        # and this tool launches that app itself. Rediscover/retry instead of
        # failing before the interface has been enumerated.
        port = self.port
        deadline = time.monotonic() + 15.0
        last_error: Exception | None = None
        while not self.stop_event.is_set():
            if not port:
                _control, detected = detect_flipper_ports()
                if detected:
                    port = detected
                    _debug(f"discovered stream port {port}")
                elif time.monotonic() >= deadline:
                    self.out.put("@FGC:FILE ERROR path=local code=STREAM_PORT_TIMEOUT")
                    return
                else:
                    self.stop_event.wait(0.1)
                    continue
            try:
                _debug(f"opening {port}")
                with serial.Serial(port, SERIAL_BAUD, timeout=0.2) as ser:
                    _debug(f"opened {port}")
                    last_error = None
                    while not self.stop_event.is_set():
                        raw = ser.readline()
                        if raw:
                            line = raw.decode("utf-8", "replace").strip()
                            _debug(f"line: {line[:120]}")
                            self.out.put(line)
                    return
            except Exception as exc:  # pragma: no cover - hardware dependent
                last_error = exc
                _debug(f"open/read failed on {port}: {exc}")
                port = ""
                if time.monotonic() >= deadline:
                    self.out.put(
                        f"@FGC:FILE ERROR path=local code=READER_{type(exc).__name__}"
                    )
                    return
                self.stop_event.wait(0.25)
        if last_error is not None:
            self.out.put(f"@FGC:FILE ERROR path=local code=READER_{type(last_error).__name__}")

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


def _local_prefix_crc(path: Path, length: int) -> int:
    state = 0
    remaining = length
    with path.open("rb") as handle:
        while remaining > 0:
            chunk = handle.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise StreamError(f"local prefix shorter than {length} bytes")
            state = crc32(chunk, state)
            remaining -= len(chunk)
    return state


def stream_file(
    storage: object,
    stream_port: str,
    device_path: str,
    output_path: Path,
    timeout_s: float = 300.0,
    offset: int = 0,
    resume: bool = False,
) -> dict[str, object]:
    """Stream one device file, optionally resuming from a verified prefix."""
    # An empty stream port means auto-discover after the stream-mode app launch.
    stream_port = stream_port or ""
    if not device_path.startswith("/ext/"):
        raise StreamError(f"unsupported device path: {device_path}")
    if offset < 0:
        raise StreamError("offset must be non-negative")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_name(output_path.name + ".part")

    if resume and offset == 0 and temp_path.is_file():
        offset = temp_path.stat().st_size
    if offset > 0 and not temp_path.is_file():
        raise StreamError("resume offset requested but no local partial file exists")

    lines: "queue.Queue[str]" = queue.Queue()
    reader = _LineReader(stream_port, lines)
    reader.start()
    deadline = time.monotonic() + timeout_s
    expected_bytes = -1
    expected_path = ""
    expected_position = offset
    finished = False
    protocol_version = ""
    stream_offset = 0
    protocol_v2 = False

    try:
        try:
            storage.send_and_wait_prompt("loader close\r")  # type: ignore[attr-defined]
        except Exception:
            pass
        launch = f'loader open "{APP_PATH}" stream={device_path}'
        if offset > 0:
            launch += f" stream_offset={offset}"

        # Closing the running app re-enumerates the control CDC interface.
        # Reopen the CLI channel before sending the stream launch, with retries.
        launch_error: Exception | None = None
        for _attempt in range(8):
            try:
                storage.stop()  # type: ignore[attr-defined]
                storage.start()  # type: ignore[attr-defined]
                storage.send_and_wait_prompt(launch + "\r")  # type: ignore[attr-defined]
                launch_error = None
                break
            except Exception as exc:  # pragma: no cover - hardware dependent
                launch_error = exc
                time.sleep(0.4)
        if launch_error is not None:
            raise StreamError(f"unable to launch stream mode: {launch_error}")

        if offset > 0:
            if temp_path.stat().st_size != offset:
                raise StreamError(
                    f"local prefix size {temp_path.stat().st_size} != requested {offset}"
                )
            sink = temp_path.open("r+b")
        else:
            sink = temp_path.open("w+b")

        with sink:
            sink.seek(offset)
            while not finished:
                line = _next_line(lines, deadline)
                if line.startswith("@FGC:FILE ERROR"):
                    match = ERROR_RE.match(line)
                    code = match.group(2) if match else "UNKNOWN"
                    raise StreamError(f"device stream error: {code}")

                hello = HELLO_RE.match(line)
                if hello:
                    protocol_version = hello.group(1)
                    if protocol_version not in (PROTOCOL_VERSION, "fgc-file-v1"):
                        raise StreamError(f"unknown protocol version: {protocol_version}")
                    protocol_v2 = protocol_version == PROTOCOL_VERSION
                    continue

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
                    if begin.group(4):
                        if not protocol_v2:
                            raise StreamError("v2 BEGIN received without v2 HELLO")
                        begin_offset = int(begin.group(5))
                        prefix_crc = int(begin.group(6), 16)
                        if begin_offset != offset:
                            raise StreamError(
                                f"offset mismatch: requested {offset}, device {begin_offset}"
                            )
                        local_prefix_crc = _local_prefix_crc(temp_path, offset)
                        if local_prefix_crc != prefix_crc:
                            raise StreamError(
                                "resume prefix CRC mismatch: "
                                f"local={local_prefix_crc:08x}, device={prefix_crc:08x}"
                            )
                        stream_offset = begin_offset
                    elif protocol_v2:
                        raise StreamError("v2 HELLO requires v2 BEGIN offset fields")
                    continue

                data = DATA_RE.match(line)
                if data:
                    if expected_bytes < 0:
                        raise StreamError("DATA frame before BEGIN")
                    position = int(data.group(1))
                    try:
                        chunk = base64.b64decode(data.group(2), validate=True)
                    except (binascii.Error, ValueError) as exc:
                        raise StreamError(f"bad base64 frame {position}: {exc}") from exc
                    if position < expected_position:
                        # Idempotent replay after a CDC retry: accept only if
                        # the already-written bytes are identical.
                        write_position = sink.tell()
                        sink.seek(position)
                        prior = sink.read(len(chunk))
                        sink.seek(write_position)
                        if prior != chunk:
                            raise StreamError(
                                f"duplicate frame mismatch at {position}"
                            )
                        continue
                    if position != expected_position:
                        raise StreamError(
                            f"offset gap: expected {expected_position}, got {position}"
                        )
                    if sink.tell() != position:
                        raise StreamError(
                            f"local write position {sink.tell()} != frame offset {position}"
                        )
                    if sink.tell() + len(chunk) > expected_bytes:
                        raise StreamError("DATA frames exceed declared size")
                    sink.write(chunk)
                    sink.flush()
                    expected_position += len(chunk)
                    continue

                end = END_RE.match(line)
                if end:
                    if expected_bytes < 0:
                        raise StreamError("END frame before BEGIN")
                    if end.group(4) != "ok":
                        raise StreamError(f"device reported status={end.group(4)}")
                    if int(end.group(2)) != expected_bytes:
                        raise StreamError(
                            f"size mismatch: declared={expected_bytes}, end={end.group(2)}"
                        )
                    if sink.tell() != expected_bytes:
                        raise StreamError(
                            f"size mismatch: declared={expected_bytes}, written={sink.tell()}"
                        )
                    sink.flush()
                    host_crc = crc32(temp_path.read_bytes())
                    device_crc = int(end.group(3), 16)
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
            "bytes": expected_bytes,
            "crc32": f"{crc32(output_path.read_bytes()):08x}",
            "protocol_version": protocol_version or "fgc-file-v1",
            "resumed_from": stream_offset,
        }
    finally:
        reader.stop()
        # Give the reader thread time to release COM6. Without the join, a
        # rapid sequence of files can start the next reader while the previous
        # one still owns the CDC interface, which surfaces as
        # STREAM_PORT_TIMEOUT on Windows.
        reader.join(timeout=2.0)
        time.sleep(0.3)
        # Keep a failed transfer's contiguous prefix. The next attempt can
        # resume from this offset, and the device verifies its prefix CRC32
        # before sending any DATA frames. A successful transfer has already
        # renamed temp_path to output_path, so this is failure-only.


def _control_and_stream_port(control_port: str, stream_port: str) -> tuple[str, str]:
    detected_control, detected_stream = detect_flipper_ports()
    control = control_port if control_port != "auto" else (detected_control or "")
    stream = stream_port if stream_port != "auto" else (detected_stream or "")
    if not control:
        raise StreamError(f"missing control port: control={control!r}")
    return control, stream


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control-port", default="auto")
    parser.add_argument("--stream-port", default="auto")
    parser.add_argument("--device-path", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args(argv)

    control, stream = _control_and_stream_port(args.control_port, args.stream_port)
    storage = open_storage_with_retry(control)
    try:
        result = stream_file(
            storage,
            stream,
            args.device_path,
            args.output,
            args.timeout,
            offset=args.offset,
            resume=args.offset > 0,
        )
    finally:
        storage.stop()
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
