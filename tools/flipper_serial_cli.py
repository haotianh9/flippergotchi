#!/usr/bin/env python3
"""Independent pyserial Flipper Zero CLI and external-process storage client.

SPDX-License-Identifier: LicenseRef-MITNC-1.0

Provides a clean-room host transport for Flipper Zero's standard USB CDC serial
Command Line Interface (``>: `` prompt) with zero in-process ``import flipper``
or ``sys.path`` coupling to uFBT/Flipper GPL Python modules.

- Control, directory listing, stat, mkdir, remove, and MD5 commands execute
  directly over ``pyserial`` against the documented Flipper Zero serial CLI.
- Binary file transfer (``send_file`` / ``receive_file``) invokes the user's
  separately installed external CLI tool (``~/.ufbt/current/scripts/storage.py``)
  in a child process while cleanly releasing and reopening the serial port.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

FLIPPER_USB_VID = 0x0483
FLIPPER_USB_PID = 0x5740
DEFAULT_BAUD = 115200
CLI_PROMPT = b">: "

STORAGE_DIR_RE = re.compile(r"^\[D\]\s+(.+?)\s*$")
STORAGE_FILE_RE = re.compile(r"^\[F\]\s+(.+?)\s+(\d+)b\s*$")
STORAGE_STAT_FILE_RE = re.compile(r"^File,\s*size:\s*(\d+)b?\b", re.IGNORECASE)
STORAGE_STAT_DIR_RE = re.compile(r"^(?:Directory|Storage)\b", re.IGNORECASE)
MD5_HEX_RE = re.compile(r"^[0-9a-fA-F]{32}$")
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class FlipperCLIError(RuntimeError):
    """Base error for Flipper Zero serial CLI operations."""


class FlipperCLITimeoutError(FlipperCLIError):
    """Raised when the Flipper Zero serial CLI prompt does not arrive in time."""


class FlipperStorageError(FlipperCLIError):
    """Raised when a Flipper Zero storage CLI or external transfer fails."""


class FlipperExternalToolError(FlipperStorageError):
    """Raised when the external user-installed uFBT storage CLI is unavailable."""


def _require_pyserial() -> Any:
    try:
        import serial  # type: ignore
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise SystemExit("pyserial is required: pip install pyserial") from exc
    return serial


def detect_flipper_ports(ports: Iterable[Any] | None = None) -> tuple[str | None, str | None]:
    """Return ``(control_port, stream_port)`` for an attached Flipper Zero.

    Matches the STM32 USB CDC VID/PID (``0483:5740``) and separates the
    control interface (``MI_00`` / ``X.0``) from the secondary host-stream
    interface (``MI_02`` / ``X.2``).
    """
    if ports is None:
        try:
            from serial.tools import list_ports  # type: ignore
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise SystemExit("pyserial is required: pip install pyserial") from exc
        ports = list_ports.comports()

    control: str | None = None
    stream: str | None = None
    for port in ports:
        vid = getattr(port, "vid", None)
        pid = getattr(port, "pid", None)
        hwid = (getattr(port, "hwid", "") or "").upper()
        if not ((vid == FLIPPER_USB_VID and pid == FLIPPER_USB_PID) or ("VID:PID=0483:5740" in hwid)):
            continue
        location = (getattr(port, "location", "") or "").upper()
        device = str(port.device)
        if location.endswith("X.0") or "MI_00" in hwid:
            control = device
        elif location.endswith("X.2") or "MI_02" in hwid:
            stream = device
        elif control is None:
            control = device
    return control, stream


def detect_flipper_control_port(ports: Iterable[Any] | None = None) -> str | None:
    """Return the Flipper Zero USB CDC control-port device name, if present."""
    if ports is None:
        try:
            from serial.tools import list_ports  # type: ignore
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise SystemExit("pyserial is required: pip install pyserial") from exc
        ports = list_ports.comports()

    for port in ports:
        vid = getattr(port, "vid", None)
        pid = getattr(port, "pid", None)
        hwid = (getattr(port, "hwid", "") or "").upper()
        location = (getattr(port, "location", "") or "").upper()
        if not ((vid == FLIPPER_USB_VID and pid == FLIPPER_USB_PID) or ("VID:PID=0483:5740" in hwid)):
            continue
        if location.endswith("X.0") or "MI_00" in hwid:
            return str(port.device)
    return None


def find_ufbt_storage_script(explicit: Path | str | None = None) -> Path | None:
    """Locate the user-installed external ``storage.py`` CLI script, if present."""
    if explicit is not None:
        candidate = Path(explicit).expanduser()
        return candidate if candidate.is_file() else None
    env_override = os.environ.get("FLIPPERGOTCHI_UFBT_STORAGE_SCRIPT", "").strip()
    if env_override:
        candidate = Path(env_override).expanduser()
        return candidate if candidate.is_file() else None
    default = Path.home() / ".ufbt" / "current" / "scripts" / "storage.py"
    return default if default.is_file() else None


def find_ufbt_python(explicit: str | None = None) -> str:
    """Locate the Python interpreter for running the external ``storage.py`` CLI."""
    if explicit:
        return str(explicit)
    env_override = os.environ.get("FLIPPERGOTCHI_UFBT_PYTHON", "").strip()
    if env_override:
        return env_override
    win_py = Path.home() / ".ufbt" / "toolchain" / "x86_64-windows" / "python" / "python.exe"
    if win_py.is_file():
        return str(win_py)
    toolchain_root = Path.home() / ".ufbt" / "toolchain"
    if toolchain_root.is_dir():
        for candidate in sorted(toolchain_root.glob("*/python/bin/python3")):
            if candidate.is_file():
                return str(candidate)
    return sys.executable


def md5_file(path: Path | str, chunk_size: int = 1 << 20) -> str:
    """Return lowercase hex MD5 digest of a local file."""
    digest = hashlib.md5()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _quote_cli_path(remote_path: str) -> str:
    if not remote_path or any(ch in remote_path for ch in ("\r", "\n", '"')):
        raise FlipperCLIError(f"Invalid Flipper storage path: {remote_path!r}")
    return f'"{remote_path}"'


def _strip_ansi(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", text)


def _check_storage_error(text: str, operation: str, remote_path: str) -> None:
    cleaned = _strip_ansi(text)
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if line.lower().startswith("storage error:"):
            raise FlipperStorageError(f"{operation} {remote_path}: {line}")


def parse_storage_list(text: str, remote_path: str = "") -> tuple[list[str], list[str]]:
    """Parse Flipper ``storage list`` output into ``(dirs, files)``."""
    _check_storage_error(text, "storage list", remote_path)
    dirs: list[str] = []
    files: list[str] = []
    for raw_line in _strip_ansi(text).splitlines():
        line = raw_line.strip()
        if not line or line.lower() == "empty":
            continue
        m_dir = STORAGE_DIR_RE.match(line)
        if m_dir:
            dirs.append(m_dir.group(1).strip())
            continue
        m_file = STORAGE_FILE_RE.match(line)
        if m_file:
            files.append(m_file.group(1).strip())
    return dirs, files


def parse_storage_stat(text: str, remote_path: str = "") -> dict[str, Any]:
    """Parse Flipper ``storage stat`` output into ``{'kind': ..., 'size': ...}``."""
    _check_storage_error(text, "storage stat", remote_path)
    cleaned = _strip_ansi(text).strip()
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m_file = STORAGE_STAT_FILE_RE.match(line)
        if m_file:
            return {"kind": "file", "size": int(m_file.group(1))}
        if STORAGE_STAT_DIR_RE.match(line):
            return {"kind": "dir", "size": 0}
    raise FlipperStorageError(f"Unexpected storage stat output for {remote_path}: {cleaned!r}")


def parse_storage_md5(text: str, remote_path: str = "") -> str:
    """Parse Flipper ``storage md5`` output and return lowercase 32-hex digest."""
    _check_storage_error(text, "storage md5", remote_path)
    cleaned = _strip_ansi(text)
    for raw_line in cleaned.splitlines():
        token = raw_line.strip()
        if MD5_HEX_RE.fullmatch(token):
            return token.lower()
    raise FlipperStorageError(f"Unexpected storage md5 output for {remote_path}: {cleaned.strip()!r}")


def _has_prompt(buf: bytes | bytearray) -> bool:
    return (
        buf == CLI_PROMPT
        or buf.endswith(b"\r\n" + CLI_PROMPT)
        or buf.endswith(b"\n" + CLI_PROMPT)
        or buf.endswith(b"\r" + CLI_PROMPT)
    )


def _extract_response_body(raw: bytes, sent_command: str) -> bytes:
    body = raw
    if body.endswith(CLI_PROMPT):
        body = body[: -len(CLI_PROMPT)]
    # Strip echoed command line if Flipper echoed it back.
    expected_echo = sent_command.encode("utf-8")
    first, sep, rest = body.partition(b"\n")
    if sep and first.rstrip(b"\r") == expected_echo:
        body = rest
    elif not sep and body.rstrip(b"\r") == expected_echo:
        body = b""
    # Remove the single line ending that immediately preceded the prompt.
    if body.endswith(b"\r\n"):
        body = body[:-2]
    elif body.endswith(b"\n") or body.endswith(b"\r"):
        body = body[:-1]
    return body


class FlipperSerialClient:
    """Pure-pyserial Flipper Zero CLI client with external-process file transfer.

    Exposes the full host-tool surface (``start``, ``stop``,
    ``send_and_wait_prompt``, ``walk``, ``size``, ``exist_file``, ``mkdir``,
    ``remove``, ``hash_local``, ``hash_flipper``, ``send_file``,
    ``receive_file``) without importing any GPL ``flipper.*`` Python module.
    """

    def __init__(
        self,
        port: str,
        *,
        baudrate: int = DEFAULT_BAUD,
        timeout_s: float = 10.0,
        read_timeout_s: float = 0.15,
        write_timeout_s: float = 5.0,
        startup_timeout_s: float = 4.0,
        handoff_delay_s: float = 0.15,
        serial_factory: Callable[..., Any] | None = None,
        subprocess_runner: Callable[..., Any] | None = None,
        storage_script: Path | str | None = None,
        storage_python: str | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout_s = timeout_s
        self.read_timeout_s = read_timeout_s
        self.write_timeout_s = write_timeout_s
        self.startup_timeout_s = startup_timeout_s
        self.handoff_delay_s = handoff_delay_s
        self._serial_factory = serial_factory
        self._subprocess_runner = subprocess_runner or subprocess.run
        self._storage_script = storage_script
        self._storage_python = storage_python
        self._sleep = sleep_fn
        self._ser: Any = None

    @property
    def is_open(self) -> bool:
        return self._ser is not None

    def __enter__(self) -> "FlipperSerialClient":
        self.start()
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.stop()

    def _open_serial(self) -> Any:
        if self._serial_factory is not None:
            return self._serial_factory(
                self.port,
                baudrate=self.baudrate,
                timeout=self.read_timeout_s,
                write_timeout=self.write_timeout_s,
            )
        serial_mod = _require_pyserial()
        return serial_mod.Serial(
            self.port,
            baudrate=self.baudrate,
            timeout=self.read_timeout_s,
            write_timeout=self.write_timeout_s,
        )

    def _read_until_prompt(self, timeout_s: float) -> bytes:
        ser = self._ser
        if ser is None:
            raise FlipperCLIError("Flipper serial CLI is not open")
        buf = bytearray()
        deadline = time.monotonic() + timeout_s
        while True:
            waiting = int(getattr(ser, "in_waiting", 0) or 0)
            read_size = max(1, min(waiting, 4096))
            chunk = ser.read(read_size)
            if chunk:
                buf.extend(chunk)
                if _has_prompt(buf):
                    return bytes(buf)
                continue
            if time.monotonic() >= deadline:
                preview = bytes(buf[-120:]).decode("utf-8", errors="replace")
                raise FlipperCLITimeoutError(
                    f"Timed out waiting for Flipper CLI prompt on {self.port} "
                    f"after {timeout_s:.1f}s (tail={preview!r})"
                )

    def _drain_input(self) -> None:
        ser = self._ser
        if ser is None:
            return
        reset_fn = getattr(ser, "reset_input_buffer", None)
        if callable(reset_fn):
            try:
                reset_fn()
            except Exception:
                pass
        waiting = int(getattr(ser, "in_waiting", 0) or 0)
        if waiting > 0:
            try:
                ser.read(waiting)
            except Exception:
                pass

    def start(self) -> None:
        """Open the serial port and synchronize with the Flipper CLI ``>: `` prompt."""
        if self._ser is not None:
            return
        ser = self._open_serial()
        self._ser = ser
        try:
            # First listen briefly for an automatic welcome banner on fresh CDC open.
            initial_window = min(0.35, self.startup_timeout_s)
            try:
                self._read_until_prompt(initial_window)
                self._drain_input()
                return
            except FlipperCLITimeoutError:
                pass

            # Session already open/idle: elicit prompt with CR (and Ctrl-C on retry).
            deadline = time.monotonic() + max(0.5, self.startup_timeout_s)
            nudges = (b"\r", b"\x03\r", b"\r")
            last_err: Exception | None = None
            for seq in nudges:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                ser.write(seq)
                flush_fn = getattr(ser, "flush", None)
                if callable(flush_fn):
                    flush_fn()
                try:
                    self._read_until_prompt(min(1.5, remaining))
                    self._drain_input()
                    return
                except FlipperCLITimeoutError as exc:
                    last_err = exc
            raise last_err or FlipperCLITimeoutError(
                f"Flipper CLI prompt not detected on {self.port}"
            )
        except Exception:
            self.stop()
            raise

    def stop(self) -> None:
        """Close the serial port cleanly (idempotent)."""
        ser = self._ser
        self._ser = None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass

    def send_and_wait_prompt(
        self,
        command: str | bytes,
        timeout_s: float | None = None,
    ) -> bytes:
        """Send one Flipper CLI command and return raw response bytes up to ``>: ``."""
        ser = self._ser
        if ser is None:
            raise FlipperCLIError("Flipper serial CLI is not open; call start() first")
        if isinstance(command, (bytes, bytearray)):
            text = bytes(command).decode("utf-8", errors="strict")
        else:
            text = str(command)
        cleaned = text.rstrip("\r\n")
        if "\r" in cleaned or "\n" in cleaned:
            raise FlipperCLIError(f"Flipper CLI command must be single-line: {cleaned!r}")

        self._drain_input()
        ser.write((cleaned + "\r").encode("utf-8"))
        flush_fn = getattr(ser, "flush", None)
        if callable(flush_fn):
            flush_fn()

        raw = self._read_until_prompt(self.timeout_s if timeout_s is None else timeout_s)
        return _extract_response_body(raw, cleaned)

    def send_command(self, command: str, timeout_s: float | None = None) -> str:
        """Send one Flipper CLI command and decode the response as UTF-8 text."""
        return self.send_and_wait_prompt(command, timeout_s=timeout_s).decode(
            "utf-8", errors="replace"
        )

    def list_dir(self, remote_path: str) -> tuple[list[str], list[str]]:
        """List direct child ``(dirs, files)`` under ``remote_path``."""
        out = self.send_command(f"storage list {_quote_cli_path(remote_path)}")
        return parse_storage_list(out, remote_path)

    def walk(self, remote_path: str) -> Iterator[tuple[str, list[str], list[str]]]:
        """Recursively yield ``(dirpath, dirnames, filenames)`` from Flipper storage.

        If ``remote_path`` does not exist on the device, yields nothing (matching
        ``os.walk`` semantics so optional folders such as ``raw_frames`` do not
        fail callers).
        """
        root = remote_path.rstrip("/") or "/"
        visited: set[str] = set()

        def _walk_recursive(current: str) -> Iterator[tuple[str, list[str], list[str]]]:
            if current in visited:
                return
            visited.add(current)
            try:
                dirs, files = self.list_dir(current)
            except FlipperStorageError as exc:
                if "not exist" in str(exc).lower():
                    return
                raise
            yield current, list(dirs), list(files)
            prefix = "" if current == "/" else current
            for dirname in dirs:
                yield from _walk_recursive(f"{prefix}/{dirname}")

        yield from _walk_recursive(root)

    def stat(self, remote_path: str) -> dict[str, Any]:
        """Return ``{'kind': 'file'|'dir', 'size': int}`` for ``remote_path``."""
        out = self.send_command(f"storage stat {_quote_cli_path(remote_path)}")
        return parse_storage_stat(out, remote_path)

    def exist_file(self, remote_path: str) -> bool:
        """Return ``True`` iff ``remote_path`` exists and is a regular file."""
        try:
            return self.stat(remote_path)["kind"] == "file"
        except FlipperStorageError:
            return False

    def exist_dir(self, remote_path: str) -> bool:
        """Return ``True`` iff ``remote_path`` exists and is a directory/storage root."""
        try:
            return self.stat(remote_path)["kind"] == "dir"
        except FlipperStorageError:
            return False

    def size(self, remote_path: str) -> int:
        """Return byte size of regular file ``remote_path``."""
        info = self.stat(remote_path)
        if info["kind"] != "file":
            raise FlipperStorageError(f"Not a file: {remote_path}")
        return int(info["size"])

    def mkdir(self, remote_path: str) -> None:
        """Create directory ``remote_path`` on Flipper storage."""
        out = self.send_command(f"storage mkdir {_quote_cli_path(remote_path)}")
        _check_storage_error(out, "storage mkdir", remote_path)

    def remove(self, remote_path: str) -> None:
        """Remove file or directory ``remote_path`` from Flipper storage."""
        out = self.send_command(f"storage remove {_quote_cli_path(remote_path)}")
        _check_storage_error(out, "storage remove", remote_path)

    def hash_local(self, local_path: str | Path) -> str:
        """Return lowercase hex MD5 digest of ``local_path``."""
        return md5_file(local_path)

    def hash_flipper(self, remote_path: str, timeout_s: float = 30.0) -> str:
        """Return lowercase hex MD5 digest of ``remote_path`` via ``storage md5``."""
        out = self.send_command(
            f"storage md5 {_quote_cli_path(remote_path)}", timeout_s=timeout_s
        )
        return parse_storage_md5(out, remote_path)

    def _run_external_storage_cli(
        self,
        subcommand: list[str],
        *,
        timeout_s: float = 180.0,
    ) -> Any:
        script = find_ufbt_storage_script(self._storage_script)
        if script is None:
            raise FlipperExternalToolError(
                "Binary file transfer requires user-installed uFBT CLI tool at "
                f"{Path.home() / '.ufbt' / 'current' / 'scripts' / 'storage.py'} "
                "(override with FLIPPERGOTCHI_UFBT_STORAGE_SCRIPT). "
                "For downloads without uFBT, use FlipperGotchi's framed host stream "
                "(tools/fg_file_stream.py or archive_flipper_data.py --stream)."
            )
        py_exe = find_ufbt_python(self._storage_python)
        argv = [py_exe, str(script), "-p", self.port, *subcommand]

        was_open = self.is_open
        if was_open:
            self.stop()
            if self.handoff_delay_s > 0:
                self._sleep(self.handoff_delay_s)

        try:
            proc = self._subprocess_runner(
                argv,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout_s,
            )
            rc = int(getattr(proc, "returncode", 1))
            stdout = getattr(proc, "stdout", "") or ""
            stderr = getattr(proc, "stderr", "") or ""
            combined = "\n".join(part.strip() for part in (stdout, stderr) if part.strip())
            if rc != 0:
                raise FlipperStorageError(
                    f"External storage.py {' '.join(subcommand)} failed (rc={rc}): {combined}"
                )
            if "storage error:" in combined.lower():
                raise FlipperStorageError(
                    f"External storage.py {' '.join(subcommand)} reported error: {combined}"
                )
            return proc
        finally:
            if was_open:
                self._reopen_after_handoff()

    def _reopen_after_handoff(self, attempts: int = 12, delay_s: float = 0.25) -> None:
        last_error: Exception | None = None
        for _ in range(attempts):
            try:
                self.start()
                return
            except Exception as exc:
                last_error = exc
                if delay_s > 0:
                    self._sleep(delay_s)
        raise FlipperCLIError(
            f"Unable to reopen Flipper CLI on {self.port} after external storage transfer: {last_error}"
        )

    def send_file(
        self,
        local_path: str | Path,
        remote_path: str,
        *,
        force: bool = True,
        timeout_s: float = 180.0,
    ) -> None:
        """Upload ``local_path`` to ``remote_path`` via external ``storage.py send``."""
        src = Path(local_path)
        if not src.is_file():
            raise FileNotFoundError(f"Local file not found: {src}")
        _quote_cli_path(remote_path)
        args = ["send", "-f", str(src), remote_path] if force else ["send", str(src), remote_path]
        self._run_external_storage_cli(args, timeout_s=timeout_s)

    def receive_file(
        self,
        remote_path: str,
        local_path: str | Path,
        *,
        timeout_s: float = 180.0,
    ) -> None:
        """Download ``remote_path`` to ``local_path`` via external ``storage.py receive``."""
        _quote_cli_path(remote_path)
        dst = Path(local_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        self._run_external_storage_cli(["receive", remote_path, str(dst)], timeout_s=timeout_s)
        if not dst.is_file():
            raise FlipperStorageError(
                f"External storage.py receive succeeded but local file missing: {dst}"
            )


def open_flipper_cli(
    port: str,
    attempts: int = 12,
    delay_s: float = 0.5,
    **kwargs: Any,
) -> FlipperSerialClient:
    """Open and start a :class:`FlipperSerialClient` on ``port``, retrying briefly.

    The Flipper's USB CDC control interface re-enumerates when an app switches
    USB modes, so initial opens may fail transiently. Raises ``RuntimeError``
    after ``attempts`` failed tries.
    """
    sleep_fn = kwargs.get("sleep_fn", time.sleep)
    last_error: Exception | None = None
    for _ in range(attempts):
        client = FlipperSerialClient(port, **kwargs)
        try:
            client.start()
            return client
        except Exception as exc:  # pragma: no cover - hardware/host dependent
            last_error = exc
            client.stop()
            if delay_s > 0:
                sleep_fn(delay_s)
    raise RuntimeError(f"Unable to open Flipper serial CLI on {port}: {last_error}")
