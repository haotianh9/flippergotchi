"""Unit tests for Gate G5 Flipper GPL import decoupling and MITNC SPDX hygiene.

SPDX-License-Identifier: LicenseRef-MITNC-1.0

Verifies:
1. ZERO in-process ``import flipper`` / ``from flipper`` / ``import_module("flipper...")``
   statements across all ``tools/*.py`` and ``analysis/*.py`` scripts.
2. All 5 decoupled Gate-G5 tools + ``tools/flipper_serial_cli.py`` +
   ``tools/package_rc1_release.py`` carry valid ``LicenseRef-MITNC-1.0`` SPDX
   headers (and zero malformed SPDX headers remain across the repository).
3. ``tools/flipper_serial_cli.py`` pure-pyserial Flipper CLI protocol handling
   (welcome banner & idle prompt sync, echo stripping, list/walk/stat/size/
   exist/mkdir/remove/md5, path validation, timeout/error handling) and clean
   external-process ``storage.py`` serial handoff (close before child, reopen
   after child even on failure).
4. Backwards compatibility of ``fgflipper``, ``run_flippergotchi_action``,
   ``archive_flipper_data``, ``blind_flash_v08_via_flipper``,
   ``push_v08_release_to_flipper``, and ``flash_s3_via_flipper`` with
   ``FlipperSerialClient`` and zero ``flipper`` package installed.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import archive_flipper_data  # noqa: E402
import blind_flash_v08_via_flipper  # noqa: E402
import check_source_provenance as prov  # noqa: E402
import fgflipper  # noqa: E402
import flash_s3_via_flipper as fs3  # noqa: E402
import flipper_serial_cli as fcli  # noqa: E402
import push_v08_release_to_flipper  # noqa: E402
import run_flippergotchi_action  # noqa: E402

DECOUPLED_G5_FILES = (
    "tools/fgflipper.py",
    "tools/archive_flipper_data.py",
    "tools/blind_flash_v08_via_flipper.py",
    "tools/push_v08_release_to_flipper.py",
    "tools/run_flippergotchi_action.py",
)


def _find_inprocess_flipper_imports(py_path: Path) -> list[str]:
    """Return any in-process ``flipper`` / ``flipper.*`` imports found by AST."""
    tree = ast.parse(py_path.read_text(encoding="utf-8", errors="replace"), filename=str(py_path))
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "flipper" or alias.name.startswith("flipper."):
                    hits.append(f"{py_path.relative_to(ROOT).as_posix()}:{node.lineno}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod == "flipper" or mod.startswith("flipper."):
                hits.append(f"{py_path.relative_to(ROOT).as_posix()}:{node.lineno}: from {mod} import ...")
        elif isinstance(node, ast.Call):
            fn = node.func
            is_import_call = (
                (isinstance(fn, ast.Name) and fn.id == "__import__")
                or (isinstance(fn, ast.Attribute) and fn.attr == "import_module")
            )
            if is_import_call and node.args:
                arg0 = node.args[0]
                if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                    target = arg0.value
                    if target == "flipper" or target.startswith("flipper."):
                        hits.append(
                            f"{py_path.relative_to(ROOT).as_posix()}:{node.lineno}: dynamic import {target!r}"
                        )
    return hits


class _FakeFlipperSerial:
    """In-memory fake serial port speaking Flipper Zero CLI ``>: `` protocol."""

    def __init__(
        self,
        *,
        banner: bytes = b"\x1b[31mWelcome to Flipper Zero!\x1b[0m\r\n\r\n>: ",
        handler: Any = None,
        echo: bool = True,
        silent_until_nudge: bool = False,
        fail_always: bool = False,
    ) -> None:
        self._rx = bytearray() if (silent_until_nudge or fail_always) else bytearray(banner)
        self._handler = handler
        self._echo = echo
        self._silent_until_nudge = silent_until_nudge
        self._fail_always = fail_always
        self.writes: list[bytes] = []
        self.closed = False
        self.reset_count = 0

    @property
    def in_waiting(self) -> int:
        return len(self._rx)

    def reset_input_buffer(self) -> None:
        self.reset_count += 1
        self._rx.clear()

    def flush(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    def write(self, data: bytes) -> int:
        if self.closed:
            raise OSError("port closed")
        self.writes.append(bytes(data))
        if self._fail_always:
            return len(data)
        if data in (b"\r", b"\x03\r", b"\r\n"):
            self._rx.extend(b"\r\n>: ")
            return len(data)
        cmd = data.decode("utf-8", errors="replace").rstrip("\r\n")
        resp = self._handler(cmd) if self._handler is not None else ""
        if self._echo:
            self._rx.extend((cmd + "\r\n").encode("utf-8"))
        if resp:
            resp_bytes = resp if isinstance(resp, bytes) else resp.encode("utf-8")
            self._rx.extend(resp_bytes)
            if not resp_bytes.endswith(b"\n"):
                self._rx.extend(b"\r\n")
        self._rx.extend(b"\r\n>: ")
        return len(data)

    def read(self, size: int = 1) -> bytes:
        if self.closed:
            raise OSError("port closed")
        if not self._rx:
            return b""
        take = min(size, len(self._rx))
        chunk = bytes(self._rx[:take])
        del self._rx[:take]
        return chunk


class TestGateG5InProcessDecoupling(unittest.TestCase):
    def test_zero_inprocess_flipper_imports_in_tools_and_analysis(self) -> None:
        violations: list[str] = []
        for directory in ("tools", "analysis"):
            for py_file in sorted((ROOT / directory).rglob("*.py")):
                violations.extend(_find_inprocess_flipper_imports(py_file))
        self.assertEqual(
            violations,
            [],
            f"Found prohibited in-process GPL flipper imports:\n" + "\n".join(violations),
        )

    def test_fgflipper_ensure_ufbt_scripts_does_not_mutate_sys_path(self) -> None:
        before = list(sys.path)
        self.assertIsNone(fgflipper.ensure_ufbt_scripts())
        self.assertEqual(sys.path, before)
        self.assertNotIn(str(fgflipper.UFBT_SCRIPTS), sys.path)

    def test_spdx_headers_on_g5_tools_and_package_rc1_release(self) -> None:
        expected_mitnc_files = (
            *DECOUPLED_G5_FILES,
            "tools/flipper_serial_cli.py",
            "tools/package_rc1_release.py",
            "tests/test_mitnc_g5_decoupling.py",
        )
        for rel in expected_mitnc_files:
            spdx, malformed = prov.extract_spdx_header(ROOT / rel)
            self.assertIsNone(malformed, f"Malformed SPDX in {rel}: {malformed!r}")
            self.assertEqual(spdx, "LicenseRef-MITNC-1.0", f"Missing/wrong SPDX in {rel}: {spdx!r}")

    def test_zero_malformed_spdx_across_repo(self) -> None:
        report = prov.audit_source_provenance(ROOT)
        self.assertEqual(
            report["spdx_malformed_total"],
            0,
            f"Malformed SPDX files remain: {report['spdx_malformed_files']}",
        )
        self.assertEqual(report["uninventoried_count"], 0)
        self.assertEqual(report["spdx_unexpected_total"], 0)


class TestFlipperSerialClientProtocol(unittest.TestCase):
    def test_startup_banner_and_idle_nudge_sync(self) -> None:
        ser_banner = _FakeFlipperSerial()
        client = fcli.FlipperSerialClient(
            "COM5",
            startup_timeout_s=0.5,
            serial_factory=lambda *a, **kw: ser_banner,
            sleep_fn=lambda _s: None,
        )
        client.start()
        self.assertTrue(client.is_open)
        self.assertEqual(ser_banner.writes, [])
        client.stop()
        self.assertFalse(client.is_open)
        self.assertTrue(ser_banner.closed)

        # Idle port without banner must elicit prompt via CR nudge.
        ser_idle = _FakeFlipperSerial(silent_until_nudge=True)
        client2 = fcli.FlipperSerialClient(
            "COM5",
            startup_timeout_s=0.1,
            serial_factory=lambda *a, **kw: ser_idle,
            sleep_fn=lambda _s: None,
        )
        with client2:
            self.assertTrue(client2.is_open)
            self.assertIn(b"\r", ser_idle.writes)
        self.assertTrue(ser_idle.closed)

    def test_startup_timeout_closes_port_cleanly(self) -> None:
        ser_dead = _FakeFlipperSerial(fail_always=True)
        client = fcli.FlipperSerialClient(
            "COM5",
            startup_timeout_s=0.02,
            serial_factory=lambda *a, **kw: ser_dead,
            sleep_fn=lambda _s: None,
        )
        with self.assertRaises(fcli.FlipperCLITimeoutError):
            client.start()
        self.assertFalse(client.is_open)
        self.assertTrue(ser_dead.closed)

    def test_storage_cli_commands_and_walk(self) -> None:
        responses = {
            'storage list "/ext/apps_data/flippergotchi"': (
                "\t[D] logs\r\n\t[D] empty_dir\r\n\t[F] start_debug.txt 42b\r\n"
            ),
            'storage list "/ext/apps_data/flippergotchi/logs"': (
                "\t[F] session_1.log 100b\r\n\t[F] my file 2.log 256b\r\n"
            ),
            'storage list "/ext/apps_data/flippergotchi/empty_dir"': "Empty\r\n",
            'storage list "/ext/apps_data/flippergotchi/missing"': "Storage error: file/dir not exist\r\n",
            'storage stat "/ext/apps_data/flippergotchi/start_debug.txt"': "File, size: 42b\r\n",
            'storage stat "/ext/apps_data/flippergotchi/logs"': "Directory\r\n",
            'storage stat "/ext/apps_data/flippergotchi/nope.txt"': "Storage error: file/dir not exist\r\n",
            'storage md5 "/ext/apps_data/flippergotchi/start_debug.txt"': "0123456789ABCDEF0123456789abcdef\r\n",
            'storage md5 "/ext/apps_data/flippergotchi/nope.txt"': "Storage error: file/dir not exist\r\n",
            'storage mkdir "/ext/apps/GPIO"': "",
            'storage mkdir "/ext/bad"': "Storage error: file/dir already exist\r\n",
            'storage remove "/ext/apps_data/flippergotchi/start_debug.txt"': "",
            'storage remove "/ext/nope"': "Storage error: file/dir not exist\r\n",
            "loader info": "No running app\r\n",
        }
        ser = _FakeFlipperSerial(handler=lambda cmd: responses[cmd])
        client = fcli.FlipperSerialClient(
            "COM5",
            serial_factory=lambda *a, **kw: ser,
            sleep_fn=lambda _s: None,
        )
        with client:
            raw = client.send_and_wait_prompt("loader info\r")
            self.assertIsInstance(raw, bytes)
            self.assertEqual(raw.decode("utf-8").strip(), "No running app")

            walked = list(client.walk("/ext/apps_data/flippergotchi"))
            self.assertEqual(
                walked,
                [
                    ("/ext/apps_data/flippergotchi", ["logs", "empty_dir"], ["start_debug.txt"]),
                    ("/ext/apps_data/flippergotchi/logs", [], ["session_1.log", "my file 2.log"]),
                    ("/ext/apps_data/flippergotchi/empty_dir", [], []),
                ],
            )
            # Missing optional folder yields nothing (matching os.walk).
            self.assertEqual(list(client.walk("/ext/apps_data/flippergotchi/missing")), [])

            self.assertTrue(client.exist_file("/ext/apps_data/flippergotchi/start_debug.txt"))
            self.assertFalse(client.exist_file("/ext/apps_data/flippergotchi/logs"))
            self.assertFalse(client.exist_file("/ext/apps_data/flippergotchi/nope.txt"))
            self.assertTrue(client.exist_dir("/ext/apps_data/flippergotchi/logs"))
            self.assertEqual(client.size("/ext/apps_data/flippergotchi/start_debug.txt"), 42)
            with self.assertRaises(fcli.FlipperStorageError):
                client.size("/ext/apps_data/flippergotchi/logs")

            self.assertEqual(
                client.hash_flipper("/ext/apps_data/flippergotchi/start_debug.txt"),
                "0123456789abcdef0123456789abcdef",
            )
            with self.assertRaises(fcli.FlipperStorageError):
                client.hash_flipper("/ext/apps_data/flippergotchi/nope.txt")

            client.mkdir("/ext/apps/GPIO")
            with self.assertRaises(fcli.FlipperStorageError):
                client.mkdir("/ext/bad")

            client.remove("/ext/apps_data/flippergotchi/start_debug.txt")
            with self.assertRaises(fcli.FlipperStorageError):
                client.remove("/ext/nope")

            with self.assertRaises(fcli.FlipperCLIError):
                client.send_and_wait_prompt("line1\nline2")
            with self.assertRaises(fcli.FlipperCLIError):
                client.remove('/ext/bad"quote')

    def test_external_storage_cli_send_receive_handoff_and_errors(self) -> None:
        opened_handles: list[_FakeFlipperSerial] = []

        def factory(*_a: Any, **_kw: Any) -> _FakeFlipperSerial:
            h = _FakeFlipperSerial(handler=lambda _cmd: "OK")
            opened_handles.append(h)
            return h

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_storage_py = root / "storage.py"
            fake_storage_py.write_text("# dummy external CLI\n", encoding="utf-8")
            src = root / "payload.bin"
            src.write_bytes(b"flippergotchi-payload")
            dst = root / "pulled" / "session_1.log"

            seen_calls: list[dict[str, Any]] = []

            def fake_runner(argv: list[str], **kwargs: Any) -> types.SimpleNamespace:
                # Serial handle MUST be closed while child process owns COM5.
                self.assertTrue(opened_handles[-1].closed)
                seen_calls.append({"argv": argv, "kwargs": kwargs})
                if "receive" in argv:
                    Path(argv[-1]).write_bytes(b"downloaded-bytes")
                return types.SimpleNamespace(returncode=0, stdout="Done\n", stderr="")

            client = fcli.FlipperSerialClient(
                "COM5",
                handoff_delay_s=0.0,
                serial_factory=factory,
                subprocess_runner=fake_runner,
                storage_script=fake_storage_py,
                storage_python="py-test",
                sleep_fn=lambda _s: None,
            )
            with client:
                self.assertEqual(client.hash_local(src), hashlib.md5(b"flippergotchi-payload").hexdigest())
                client.send_file(src, "/ext/apps/GPIO/flippergotchi.fap")
                self.assertTrue(client.is_open)
                self.assertEqual(len(opened_handles), 2)

                client.receive_file("/ext/apps_data/flippergotchi/logs/session_1.log", dst)
                self.assertTrue(client.is_open)
                self.assertEqual(len(opened_handles), 3)
                self.assertEqual(dst.read_bytes(), b"downloaded-bytes")

            self.assertEqual(
                seen_calls[0]["argv"],
                ["py-test", str(fake_storage_py), "-p", "COM5", "send", "-f", str(src), "/ext/apps/GPIO/flippergotchi.fap"],
            )
            self.assertEqual(
                seen_calls[1]["argv"],
                ["py-test", str(fake_storage_py), "-p", "COM5", "receive", "/ext/apps_data/flippergotchi/logs/session_1.log", str(dst)],
            )

            # Non-zero child exit raises FlipperStorageError and still reopens serial handle.
            def failing_runner(argv: list[str], **_kwargs: Any) -> types.SimpleNamespace:
                return types.SimpleNamespace(returncode=2, stdout="", stderr="Storage error: SD missing\n")

            client_fail = fcli.FlipperSerialClient(
                "COM5",
                handoff_delay_s=0.0,
                serial_factory=factory,
                subprocess_runner=failing_runner,
                storage_script=fake_storage_py,
                storage_python="py-test",
                sleep_fn=lambda _s: None,
            )
            with client_fail:
                with self.assertRaises(fcli.FlipperStorageError):
                    client_fail.send_file(src, "/ext/apps/GPIO/flippergotchi.fap")
                self.assertTrue(client_fail.is_open)

            # Missing storage.py raises explicit FlipperExternalToolError.
            client_missing = fcli.FlipperSerialClient(
                "COM5",
                handoff_delay_s=0.0,
                serial_factory=factory,
                storage_script=root / "nonexistent_storage.py",
                sleep_fn=lambda _s: None,
            )
            with self.assertRaises(fcli.FlipperExternalToolError):
                client_missing.send_file(src, "/ext/apps/GPIO/flippergotchi.fap")

    def test_open_flipper_cli_retries_then_succeeds(self) -> None:
        calls = {"n": 0}

        def flaky_factory(*_a: Any, **_kw: Any) -> _FakeFlipperSerial:
            calls["n"] += 1
            if calls["n"] < 3:
                raise OSError("COM5 busy")
            return _FakeFlipperSerial()

        client = fcli.open_flipper_cli(
            "COM5",
            attempts=5,
            delay_s=0.0,
            serial_factory=flaky_factory,
            sleep_fn=lambda _s: None,
        )
        self.assertEqual(calls["n"], 3)
        self.assertTrue(client.is_open)
        client.stop()

    def test_port_detection_helpers(self) -> None:
        fake_ports = [
            types.SimpleNamespace(device="COM3", vid=0x1A86, pid=0x55D3, hwid="USB VID:PID=1A86:55D3", location="1-1"),
            types.SimpleNamespace(device="COM5", vid=0x0483, pid=0x5740, hwid="USB VID:PID=0483:5740 MI_00", location="1-2.X.0"),
            types.SimpleNamespace(device="COM6", vid=0x0483, pid=0x5740, hwid="USB VID:PID=0483:5740 MI_02", location="1-2.X.2"),
        ]
        self.assertEqual(fcli.detect_flipper_control_port(fake_ports), "COM5")
        self.assertEqual(fcli.detect_flipper_ports(fake_ports), ("COM5", "COM6"))


class TestDecoupledToolsCompatibility(unittest.TestCase):
    def _make_client_with_tree(self, responses: dict[str, str], storage_py: Path, runner: Any) -> fcli.FlipperSerialClient:
        ser = _FakeFlipperSerial(handler=lambda cmd: responses.get(cmd, ""))
        client = fcli.FlipperSerialClient(
            "COM5",
            handoff_delay_s=0.0,
            serial_factory=lambda *a, **kw: ser,
            subprocess_runner=runner,
            storage_script=storage_py,
            storage_python="py-test",
            sleep_fn=lambda _s: None,
        )
        client.start()
        return client

    def test_run_flippergotchi_action_launch_and_pull(self) -> None:
        seen_cmds: list[str] = []

        def handler(cmd: str) -> str:
            seen_cmds.append(cmd)
            if cmd == 'storage list "/ext/apps_data/flippergotchi/logs"':
                return "[F] session_1.log 10b\r\n[F] session_2.log 20b\r\n"
            if cmd == 'storage list "/ext/apps_data/flippergotchi/telemetry"':
                return "[F] session_2.jsonl 30b\r\n"
            if cmd == 'storage list "/ext/apps_data/flippergotchi/modules"':
                return "[F] module_2.jsonl 40b\r\n"
            if cmd == 'storage list "/ext/apps_data/flippergotchi/windows"':
                return "Empty\r\n"
            if cmd == 'storage list "/ext/apps_data/flippergotchi/raw_frames"':
                return "Storage error: file/dir not exist\r\n"
            if cmd == 'storage stat "/ext/apps_data/flippergotchi/start_debug.txt"':
                return "File, size: 12b\r\n"
            return ""

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_storage_py = root / "storage.py"
            fake_storage_py.write_text("# stub\n", encoding="utf-8")

            def fake_runner(argv: list[str], **_kw: Any) -> types.SimpleNamespace:
                if "receive" in argv:
                    Path(argv[-1]).write_bytes(b"ok")
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")

            def make_client(_port: str, retries: int = 12, delay_s: float = 0.5) -> fcli.FlipperSerialClient:
                c = fcli.FlipperSerialClient(
                    "COM5",
                    handoff_delay_s=0.0,
                    serial_factory=lambda *a, **kw: _FakeFlipperSerial(handler=handler),
                    subprocess_runner=fake_runner,
                    storage_script=fake_storage_py,
                    storage_python="py-test",
                    sleep_fn=lambda _s: None,
                )
                c.start()
                return c

            with mock.patch.object(run_flippergotchi_action, "open_storage_with_retry", side_effect=make_client):
                before = run_flippergotchi_action.launch_action(
                    port="COM5",
                    action="CSIPSum",
                    delay_ms=300,
                    clear_start_debug=True,
                    channel=6,
                    mark_ms=[1000],
                    dwell_ms=5000,
                )
                self.assertEqual(before["before_logs"], "2")
                self.assertEqual(before["before_raw_frames"], "-1")
                self.assertTrue(
                    any(
                        'loader open "/ext/apps/GPIO/flippergotchi.fap" action=CSIPSum,start=1,delay=300,channel=6,dwell=5000 mark=1000'
                        in c
                        for c in seen_cmds
                    )
                )

                # Pull with before_logs=1 so session_2.log is pulled cleanly.
                before["before_logs"] = "1"
                before["before_telemetry"] = "1"
                before["before_modules"] = "1"
                artifacts = run_flippergotchi_action.pull_artifacts_once(
                    port="COM5",
                    output_dir=root / "out",
                    before_indices=before,
                    pull_start_debug=True,
                )
                self.assertEqual(artifacts.session_log, "session_2.log")
                self.assertEqual(artifacts.session_jsonl, "session_2.jsonl")
                self.assertEqual(artifacts.module_jsonl, "module_2.jsonl")
                self.assertEqual(artifacts.start_debug, "start_debug.txt")

    def test_archive_flipper_data_collect_and_reopen(self) -> None:
        responses = {
            'storage list "/ext/apps_data/flippergotchi/logs"': "[F] session_3.log 99b\r\n",
            'storage list "/ext/apps_data/flippergotchi/telemetry"': "Empty\r\n",
            'storage list "/ext/apps_data/flippergotchi/modules"': "Storage error: file/dir not exist\r\n",
            'storage list "/ext/apps_data/flippergotchi/windows"': "Storage error: file/dir not exist\r\n",
            'storage list "/ext/apps_data/flippergotchi/raw_frames"': "Storage error: file/dir not exist\r\n",
            'storage list "/ext/apps_data/flippergotchi/active_trials"': "Storage error: file/dir not exist\r\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            fake_storage_py = Path(tmp) / "storage.py"
            fake_storage_py.write_text("# stub\n", encoding="utf-8")
            client = self._make_client_with_tree(responses, fake_storage_py, lambda *a, **kw: None)
            try:
                found = archive_flipper_data.collect_device_files(client)
                self.assertEqual(found, [("logs", "/ext/apps_data/flippergotchi/logs/session_3.log")])
            finally:
                client.stop()

    def test_blind_flash_and_flash_s3_via_flipper_serial_cli(self) -> None:
        cmds: list[str] = []

        def handler(cmd: str) -> str:
            cmds.append(cmd)
            if cmd.startswith("storage list"):
                return "[D] flippergotchi_s3_unified\r\n[F] Firmware.bin 1234b\r\n"
            return "OK"

        client = fcli.FlipperSerialClient(
            "COM5",
            serial_factory=lambda *a, **kw: _FakeFlipperSerial(handler=handler),
            sleep_fn=lambda _s: None,
        )
        with client:
            with mock.patch.object(blind_flash_v08_via_flipper.time, "sleep", lambda _s: None):
                blind_flash_v08_via_flipper.send_key(client, "ok", "short", 0.0)
                blind_flash_v08_via_flipper.send_down(client, 2, 0.0)
            self.assertEqual(
                cmds[:3],
                ["input send ok press", "input send ok short", "input send ok release"],
            )
            listing = fs3.send_cli(client, 'storage list "/ext/apps_data/esp_flasher"', pause_s=0.0)
            self.assertEqual(fs3.parse_storage_list(listing), ["flippergotchi_s3_unified", "Firmware.bin"])

    def test_push_v08_release_to_flipper_uses_flipper_serial_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fap = root / "flippergotchi.fap"
            fap.write_bytes(b"fake-fap-binary")
            fap_md5 = hashlib.md5(b"fake-fap-binary").hexdigest()
            bundle = root / "bundle"
            bundle.mkdir()
            (bundle / "Firmware.bin").write_bytes(b"fw")
            fake_storage_py = root / "storage.py"
            fake_storage_py.write_text("# stub\n", encoding="utf-8")

            sent_args: list[list[str]] = []

            def fake_runner(argv: list[str], **_kw: Any) -> types.SimpleNamespace:
                sent_args.append(argv)
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")

            def handler(cmd: str) -> str:
                if cmd == 'storage md5 "/ext/apps/GPIO/flippergotchi.fap"':
                    return f"{fap_md5}\r\n"
                return ""

            client = fcli.FlipperSerialClient(
                "COM5",
                handoff_delay_s=0.0,
                serial_factory=lambda *a, **kw: _FakeFlipperSerial(handler=handler),
                subprocess_runner=fake_runner,
                storage_script=fake_storage_py,
                storage_python="py-test",
                sleep_fn=lambda _s: None,
            )
            client.start()

            with mock.patch.object(fgflipper, "open_storage", return_value=client):
                with mock.patch.object(
                    sys,
                    "argv",
                    [
                        "push_v08_release_to_flipper.py",
                        "--port",
                        "COM5",
                        "--fap",
                        str(fap),
                        "--bundle-dir",
                        str(bundle),
                        "--stage-blind-root",
                    ],
                ):
                    rc = push_v08_release_to_flipper.main()
            self.assertEqual(rc, 0)
            self.assertFalse(client.is_open)
            # FAP + Firmware.bin to bundle dir + Firmware.bin to blind root = 3 uploads
            self.assertEqual(len(sent_args), 3)


if __name__ == "__main__":
    unittest.main()
