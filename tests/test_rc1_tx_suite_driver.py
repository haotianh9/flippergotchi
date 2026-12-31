# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for tools/test_rc1_tx_suite.py (no serial hardware)."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import ble_gatt_peer_test as ble_peer  # noqa: E402
import test_rc1_tx_suite as rc1  # noqa: E402

PASSING_LINES = [
    "  < UINFO fw=unified-rc1-1 profile=public_unified target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0 ble=1 gatt=1 wifi_ap=1 espnow=1 boot_id=82e07587",
    "  < UTX_STATUS build_enabled=1 sdr_tx_enabled=0 gatt_enabled=1 armed=0 scope=none auto_arm=0 rf_owner=IDLE reason=boot",
    "  < USTATUS owner=IDLE lease_id=0 fault_count=0 tx_armed=0 uart_overflows=0 guard_ok=1",
    "  < USDR_TX ok=0 guard_ok=1 step=build_disabled stop_reason=build_disabled rf_owner=IDLE tx_armed=0 err=262",
    "  < UTX_POWER_SELFTEST ok=1 wifi_cap=34 ble_cap=0 conn_fail_closed=1 cap_exceed_rejected=1",
    "  < UTX_POWER wifi_req_qdbm=8 wifi_actual_qdbm=8 ble_req_dbm=-9 ble_actual_dbm=-9 sdr_calibrated=0",
    "  < UTX_POWER_SET ok=0 err=258 step=wifi_range",
    "  < UTX_POWER_SET ok=0 err=258 step=ble_range",
    "  < UWIFI_TX_SELFTEST ok=1 echo_crc_ok=1 espnow_frame_ok=1 espnow_auth_ok=1",
    "  < UBLE_GATT_SELFTEST ok=1 auth_policy_ok=1 unauth_rejected=1 pwr_fail_closed_ok=1",
    "  < UWIFI_ACTIVE ok=0 guard_ok=1 step=tx_gate stop_reason=tx_gate rf_owner=IDLE tx_armed=0 err=259",
    "  < UBLE_ADV ok=0 guard_ok=1 step=tx_gate stop_reason=tx_gate rf_owner=IDLE tx_armed=0 err=259",
    "  < UBLE_GATT_SRV ok=0 guard_ok=1 step=tx_gate stop_reason=tx_gate rf_owner=IDLE tx_armed=0 err=259",
    "  < UWIFI_AP ok=0 ssid=FG-LAB-AP pass=LabTest1234 guard_ok=1 step=tx_gate stop_reason=tx_gate rf_owner=IDLE tx_armed=0 err=259",
    "  < UESPNOW ok=0 guard_ok=1 step=tx_gate stop_reason=tx_gate rf_owner=IDLE tx_armed=0 err=259",
    "  < UTX_ARM ok=1 scope=ble_gatt ms=10000",
    "  < UBLE_GATT_PASSKEY pin=482913",
    "  < UBLE_GATT_SRV ok=1 connected=0 authenticated=0 auth_mode=enc unauth_rejects=0 addr=02:00:00:00:00:AA ms=3000 ble_pwr_dbm=-9 guard_ok=1 step=ok stop_reason=completed rf_owner=IDLE tx_armed=1 err=0",
    "  < UTX_DISARM ok=1 rf_owner=IDLE tx_armed=0",
    "  < UTX_ARM ok=1 scope=wifi_ap ms=15000",
    "  < UWIFI_AP ok=1 ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=4000 sta_joined=0 clients_connected=0 tx_pwr_qdbm=8 guard_ok=1 step=ok stop_reason=completed rf_owner=IDLE tx_armed=1 err=0",
    "  < UTX_DISARM ok=1 rf_owner=IDLE tx_armed=0",
    "  < UTX_ARM ok=1 scope=espnow ms=10000",
    "  < UESPNOW ok=1 mode=ping peer_bound=0 encrypted=0 ch=11 sent=5 req=5 rx_pkts=0 acks_ok=0 integrity_ok=0 peer=02:00:00:00:00:BB key=TestKey99 tx_pwr_qdbm=8 guard_ok=1 step=ok stop_reason=completed rf_owner=IDLE tx_armed=1 err=0",
    "  < UTX_DISARM ok=1 rf_owner=IDLE tx_armed=0",
    "  < UCSI ok=1 channel=6 packets=12 ramp_detected=0 guard_ok=1",
    "  < USTATUS owner=IDLE lease_id=5 fault_count=0 tx_armed=0 uart_overflows=0 guard_ok=1",
    "  < UTX_STATUS build_enabled=1 armed=0 scope=none auto_arm=0 rf_owner=IDLE reason=manual",
]


class TestRc1TxSuiteDriver(unittest.TestCase):
    def test_passing_one_board_redaction_and_honest_blocked_quals(self) -> None:
        records = rc1.parse_rc1_transcript(PASSING_LINES)
        ev = rc1.evaluate_rc1_session(records)
        self.assertTrue(ev.passed, ev.failures)
        self.assertEqual(ev.summary["armed_ok_counts"]["wifi_ap"], 1)
        self.assertEqual(ev.summary["armed_ok_counts"]["ble_gatt_srv"], 1)
        self.assertEqual(ev.summary["armed_ok_counts"]["espnow"], 1)

        # Service-init smoke (connected=0 / sta_joined=0 / send-only 5/5) MUST NOT be bidirectional PASS.
        self.assertFalse(ev.summary["bidirectional_verified"]["ble_gatt"])
        self.assertFalse(ev.summary["bidirectional_verified"]["wifi"])
        self.assertFalse(ev.summary["bidirectional_verified"]["espnow"])
        self.assertEqual(ev.qualifications["tx_d_ble_gatt_bidi"]["status"], rc1.QUAL_BLOCKED_NO_PEER)
        self.assertEqual(ev.qualifications["tx_c_wifi_bidi"]["status"], rc1.QUAL_BLOCKED_NO_PEER)
        self.assertEqual(ev.qualifications["tx_f_espnow_bidi"]["status"], rc1.QUAL_BLOCKED_NO_PEER)
        self.assertEqual(ev.qualifications["tx_b_calibrated_rf_power"]["status"], rc1.QUAL_BLOCKED_NO_INSTRUMENT)
        self.assertFalse(ev.release_qualified)

        # Secrets, MACs, keys, and ephemeral passkeys must never leak into parsed data.
        blob = json.dumps({"records": records, "summary": ev.summary, "qualifications": ev.qualifications})
        for secret in ("FG-LAB-AP", "LabTest1234", "02:00:00:00:00:AA", "02:00:00:00:00:BB", "TestKey99", "482913"):
            self.assertNotIn(secret, blob)

    def test_smoke_fails_when_real_peers_or_instrument_required(self) -> None:
        records = rc1.parse_rc1_transcript(PASSING_LINES)
        for flag in ("require_ble_peer", "require_wifi_peer", "require_espnow_peer", "require_calibrated_rf"):
            ev = rc1.evaluate_rc1_session(records, **{flag: True})
            self.assertFalse(ev.passed, f"{flag}=True must fail on smoke-only/uncalibrated run")

    def test_passing_two_board_s2_check_still_blocks_calibrated_rf_meter(self) -> None:
        lines = PASSING_LINES + [
            "  < S2_AP_CHECK freq=2462 base_peak=90.00 ap_peak=135.00 post_peak=88.00 delta_peak_codes=45.00 return_to_baseline=1",
        ]
        ev = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(lines), require_two_board=True)
        self.assertTrue(ev.passed, ev.failures)
        self.assertTrue(ev.checks["two_board_s2_rf_ok"])
        # S2 ambient codes do NOT substitute for a calibrated RF power meter!
        self.assertEqual(ev.qualifications["tx_b_calibrated_rf_power"]["status"], rc1.QUAL_BLOCKED_NO_INSTRUMENT)
        self.assertEqual(len(ev.summary["s2_checks"]), 1)
        self.assertEqual(ev.summary["s2_checks"][0]["delta_peak_codes"], 45.0)

        low_lines = PASSING_LINES + [
            "  < S2_AP_CHECK freq=2462 base_peak=90.00 ap_peak=95.00 post_peak=89.00 delta_peak_codes=5.00 return_to_baseline=1",
        ]
        ev_low = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(low_lines), require_two_board=True)
        self.assertFalse(ev_low.passed)
        self.assertFalse(ev_low.checks["two_board_s2_rf_ok"])
        self.assertTrue(any("delta_peak_codes" in f and "5.0" in f for f in ev_low.failures))

    def test_missing_disarmed_reject_or_ramp_fails(self) -> None:
        no_espnow_rej = [l for l in PASSING_LINES if not l.strip().startswith("< UESPNOW ok=0")]
        ev = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(no_espnow_rej))
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["disarmed_rejects_all_5"])

        with_ramp = [l.replace("ramp_detected=0", "ramp_detected=1") for l in PASSING_LINES]
        ev2 = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(with_ramp))
        self.assertFalse(ev2.passed)
        self.assertFalse(ev2.checks["post_tx_passive_restore"])

    def test_bad_profile_or_sdr_enabled_fails(self) -> None:
        bad = [
            l.replace("profile=public_unified", "profile=private_lab").replace("sdr_tx=0", "sdr_tx=1")
            for l in PASSING_LINES
        ]
        ev = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(bad))
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["uinfo_public_unified"])

    def test_dry_run_mock_serial_and_log_cli(self) -> None:
        self.assertEqual(rc1.main(["--dry-run", "--port", "COM5", "--s2-port", "COM11"]), 0)
        self.assertEqual(rc1.main(["--mock-serial", "--ble-peer", "--wifi-peer", "--require-ble-peer", "--require-wifi-peer"]), 0)
        self.assertEqual(rc1.main(["--mock-serial", "--profile", "rx_only"]), 0)

        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "rc1.log"
            out = Path(tmp) / "rc1.json"
            tr_out = Path(tmp) / "rc1_redacted.log"
            log.write_text("\n".join(PASSING_LINES) + "\n", encoding="utf-8")
            rc = rc1.main(["--log", str(log), "--out", str(out), "--transcript-out", str(tr_out)])
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(data["passed"])
            self.assertFalse(data["release_qualified"])
            tr_text = tr_out.read_text(encoding="utf-8")
            for secret in ("FG-LAB-AP", "LabTest1234", "02:00:00:00:00:AA", "02:00:00:00:00:BB", "TestKey99", "482913"):
                self.assertNotIn(secret, tr_text)
            self.assertIn("ssid=<redacted>", tr_text)

    def test_live_bridge_uses_confirm1_send_cli_and_reopen_fast(self) -> None:
        class _FakeSt:
            def __init__(self) -> None:
                self.cmds: list[str] = []
                self.stopped = False

            def send_and_wait_prompt(self, cmd: str) -> str:
                self.cmds.append(cmd.strip())
                return "OK"

            def stop(self) -> None:
                self.stopped = True

        st1 = _FakeSt()
        st2 = _FakeSt()
        sim = rc1.FakeRadioSerial(profile="public_unified")
        lines = rc1.run_live(
            flipper_port="COM5",
            direct_port=None,
            s2_port=None,
            baud=115200,
            storage_opener=lambda p: st1,
            reopen_fn=lambda: st2,
            cdc1_wait_fn=lambda: "COM6",
            serial_opener=lambda p, baud=115200: sim,
            sleep_fn=lambda s: None,
        )
        self.assertTrue(st1.stopped)
        self.assertTrue(st2.stopped)
        self.assertTrue(sim.closed)
        self.assertTrue(any("loader open" in c and "bridge=1,baud=115200" in c for c in st1.cmds))
        self.assertIn("loader close", st2.cmds)
        self.assertFalse(any("power 5v 0" in c for c in st1.cmds + st2.cmds))

        arm_cmds = [c for c in sim.cmds_received if c.startswith("UTX_ARM ")]
        self.assertEqual(len(arm_cmds), 3)
        for cmd in arm_cmds:
            self.assertIn("confirm=1", cmd, f"missing confirm=1 in {cmd!r}")
        self.assertFalse(any("ch=13" in c for c in sim.cmds_received), sim.cmds_received)
        self.assertTrue(any(c.startswith("UWIFI_AP ") and "ch=11" in c for c in sim.cmds_received))
        self.assertTrue(any(c.startswith("UESPNOW ") and "ch=11" in c for c in sim.cmds_received))

        ev = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(lines))
        self.assertTrue(ev.passed, ev.failures)
        self.assertTrue(ev.checks["wrong_scope_rejected"])

    def test_drain_and_fetch_uinfo_retries_after_miss(self) -> None:
        class _RetrySer:
            def __init__(self) -> None:
                self.writes: list[bytes] = []
                self.uinfo_calls = 0
                self._buf: list[bytes] = []

            def write(self, data: bytes) -> None:
                self.writes.append(data)
                if data.strip() == b"UINFO":
                    self.uinfo_calls += 1
                    if self.uinfo_calls >= 2:
                        self._buf.append(b"UINFO fw=unified-rc1-1 profile=public_unified\n")

            def flush(self) -> None:
                pass

            def readline(self) -> bytes:
                return self._buf.pop(0) if self._buf else b""

        s = _RetrySer()
        lines: list[str] = []
        ok = rc1._drain_and_fetch_uinfo(s, lines, attempts=3, wait_s=0.05)
        self.assertTrue(ok)
        self.assertEqual(s.uinfo_calls, 2)
        self.assertEqual(s.writes[0], b"\r\n")
        self.assertTrue(any("UINFO fw=unified-rc1-1" in l for l in lines))

    def test_s2_sync_retry_nudges_out_of_mid_spec(self) -> None:
        class _FakeS2Ser:
            def __init__(self) -> None:
                self.writes: list[bytes] = []

            def write(self, data: bytes) -> None:
                self.writes.append(data)

            def flush(self) -> None:
                pass

            def read(self, n: int) -> bytes:
                return b""

        class _FakeProbe:
            def __init__(self) -> None:
                self.ser = _FakeS2Ser()
                self.buf = b"stale"
                self.sync_calls = 0

            def sync(self) -> None:
                self.sync_calls += 1
                if self.sync_calls == 1:
                    raise TimeoutError("mid-SPEC")

        p = _FakeProbe()
        rc1._sync_s2_with_retry(p, attempts=3, drain_s=0.01)
        self.assertEqual(p.sync_calls, 2)
        self.assertEqual(p.buf, b"")
        self.assertIn(b"\nSTOP\n", p.ser.writes)

    def test_ble_peer_single_window_readvertise_timing_and_3of3_roundtrip(self) -> None:
        # Simulate live single-window UBLE_GATT_SRV: unauth probe disconnects,
        # S3 restarts connectable advertising after a brief settle delay (2 empty scans),
        # Step 3 reconnect scan finds it, pairs, and completes 3/3 FGECHO/FGACK round-trips.
        adapter = ble_peer.MockBleAdapter(
            advertising=False,
            readvertise_after_unauth_disconnect=True,
            readvertise_settle_scans=2,
        )
        started = threading.Event()
        done = threading.Event()
        sim = rc1.FakeRadioSerial(
            profile="public_unified",
            ble_window_adapter=adapter,
            ble_window_started=started,
            ble_window_done=done,
        )

        def _peer_runner() -> str:
            try:
                self.assertTrue(started.wait(timeout=3.0), "UBLE_GATT_SRV window never started")
                rep = ble_peer.run_ble_gatt_peer_test_sync(
                    adapter,
                    rounds=3,
                    reconnect_attempts=5,
                    reconnect_delay_s=0.0,
                    check_stop_rescan=False,
                )
                self.assertEqual(rep.status, ble_peer.STATUS_PASS, rep.failures)
                self.assertTrue(rep.checks.get("auth_rediscovered"))
                self.assertEqual(rep.reconnect_attempts, 3)  # 2 settle misses + 1 hit
                self.assertEqual(rep.writes_ok, 3)
                self.assertEqual(rep.notifies_ok, 3)
                self.assertEqual(rep.reads_ok, 3)
                return rep.to_transcript_line()
            finally:
                done.set()

        lines: list[str] = []
        rc1._run_live_commands(sim, lines, ble_peer_fn=_peer_runner)

        # Verify default --ble-peer arm lease (60000 ms) and server window (45000 ms)
        self.assertIn("UTX_ARM scope=ble_gatt ms=60000 confirm=1", sim.cmds_received)
        armed_gatt_cmds = [c for c in sim.cmds_received if c.startswith("UBLE_GATT_SRV auth=enc")]
        self.assertEqual(armed_gatt_cmds, ["UBLE_GATT_SRV auth=enc ms=45000"])
        self.assertFalse(adapter.advertising, "advertising must stop when UBLE_GATT_SRV window exits")
        self.assertGreaterEqual(adapter.unauth_rejects, 2)
        self.assertEqual(adapter.auth_connect_count, 1)
        self.assertEqual(adapter.unpair_calls, 2)  # before Step 2 and after Step 4

        ev = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(lines), require_ble_peer=True)
        self.assertTrue(ev.passed, ev.failures)
        self.assertEqual(ev.qualifications["tx_d_ble_gatt_bidi"]["status"], rc1.QUAL_PASS)
        self.assertTrue(ev.summary["bidirectional_verified"]["ble_gatt"])

    def test_ble_peer_ms_configurable_and_bounds_checked(self) -> None:
        sim = rc1.FakeRadioSerial(profile="public_unified", ble_peer_connected=True)
        lines: list[str] = []

        def _fast_peer() -> str:
            m = ble_peer.MockBleAdapter()
            return ble_peer.run_ble_gatt_peer_test_sync(m, rounds=3, check_stop_rescan=False).to_transcript_line()

        rc1._run_live_commands(sim, lines, ble_peer_fn=_fast_peer, ble_peer_ms=25000)
        self.assertIn("UTX_ARM scope=ble_gatt ms=60000 confirm=1", sim.cmds_received)
        self.assertIn("UBLE_GATT_SRV auth=enc ms=25000", sim.cmds_received)

        # CLI --ble-peer-ms accepted up to 45000 in dry-run and mock-serial, rejected out of bounds
        self.assertEqual(rc1.main(["--dry-run", "--ble-peer", "--ble-peer-ms", "45000"]), 0)
        self.assertEqual(rc1.main(["--mock-serial", "--ble-peer", "--ble-peer-ms", "45000", "--require-ble-peer"]), 0)
        with self.assertRaises(SystemExit):
            rc1.main(["--dry-run", "--ble-peer", "--ble-peer-ms", "500"])
        with self.assertRaises(SystemExit):
            rc1.main(["--dry-run", "--ble-peer", "--ble-peer-ms", "50000"])

    def test_bleak_adapter_early_exit_discovery_returns_immediately(self) -> None:
        class _FakeDev:
            name = "FG-GATT-LAB"
            address = "02:AA:BB:CC:DD:EE"
            rssi = -52

        class _FakeAdv:
            local_name = "FG-GATT-LAB"
            service_uuids = [ble_peer.DEFAULT_SVC_UUID]
            rssi = -52

        class _FakeScanner:
            def __init__(self, *, detection_callback=None, **kwargs) -> None:
                del kwargs
                self._cb = detection_callback
                self._task: asyncio.Task[None] | None = None

            async def __aenter__(self) -> _FakeScanner:
                async def _emit() -> None:
                    await asyncio.sleep(0.01)
                    if self._cb is not None:
                        self._cb(_FakeDev(), _FakeAdv())

                self._task = asyncio.create_task(_emit())
                return self

            async def __aexit__(self, exc_type, exc, tb) -> None:
                del exc_type, exc, tb
                if self._task is not None and not self._task.done():
                    self._task.cancel()

        fake_bleak = types.ModuleType("bleak")
        fake_bleak.BleakScanner = _FakeScanner  # type: ignore[attr-defined]
        fake_bleak.__version__ = "3.1.0"  # type: ignore[attr-defined]

        with mock.patch.dict(sys.modules, {"bleak": fake_bleak}):
            adapter = ble_peer.BleakBleAdapter()
            t0 = time.monotonic()
            advs = asyncio.run(
                adapter.discover(
                    5.0,
                    name=ble_peer.DEFAULT_DEVICE_NAME,
                    service_uuid=ble_peer.DEFAULT_SVC_UUID,
                )
            )
            dt = time.monotonic() - t0
            self.assertEqual(len(advs), 1)
            self.assertEqual(advs[0].name, "FG-GATT-LAB")
            self.assertEqual(advs[0].rssi, -52)
            self.assertLess(dt, 1.0, f"early-exit scan took too long: {dt:.3f}s")

    def test_windows_unpair_helper_and_lifecycle_hooks(self) -> None:
        # 1. Non-Windows platform or invalid address gracefully no-ops.
        with mock.patch.object(ble_peer.sys, "platform", "linux"):
            self.assertFalse(asyncio.run(ble_peer._try_unpair_windows_ble("02:11:22:33:44:55")))
        self.assertFalse(asyncio.run(ble_peer._try_unpair_windows_ble("")))
        self.assertFalse(asyncio.run(ble_peer._try_unpair_windows_ble("not-a-mac")))

        # 2. Mocked WinRT paired -> unpairs & closes; already unpaired -> skips unpair_async.
        class _Status:
            UNPAIRED = 1
            ALREADY_UNPAIRED = 2

        class _UnpairRes:
            status = _Status.UNPAIRED

        def _make_winrt_modules(is_paired: bool) -> tuple[dict[str, types.ModuleType], dict[str, int]]:
            counters = {"unpair": 0, "close": 0}

            class _Pairing:
                def __init__(self) -> None:
                    self.is_paired = is_paired

                async def unpair_async(self) -> _UnpairRes:
                    counters["unpair"] += 1
                    return _UnpairRes()

            class _Info:
                pairing = _Pairing()

            class _Dev:
                device_information = _Info()

                def close(self) -> None:
                    counters["close"] += 1

            class _BtLeDev:
                @staticmethod
                async def from_bluetooth_address_async(addr_int: int) -> _Dev:
                    assert addr_int == 0x021122334455
                    return _Dev()

            m_winrt = types.ModuleType("winrt")
            m_win = types.ModuleType("winrt.windows")
            m_dev = types.ModuleType("winrt.windows.devices")
            m_bt = types.ModuleType("winrt.windows.devices.bluetooth")
            m_en = types.ModuleType("winrt.windows.devices.enumeration")
            m_bt.BluetoothLEDevice = _BtLeDev  # type: ignore[attr-defined]
            m_en.DeviceUnpairingResultStatus = _Status  # type: ignore[attr-defined]
            mods = {
                "winrt": m_winrt,
                "winrt.windows": m_win,
                "winrt.windows.devices": m_dev,
                "winrt.windows.devices.bluetooth": m_bt,
                "winrt.windows.devices.enumeration": m_en,
            }
            return mods, counters

        mods_paired, cnt_paired = _make_winrt_modules(is_paired=True)
        with mock.patch.object(ble_peer.sys, "platform", "win32"), mock.patch.dict(sys.modules, mods_paired):
            self.assertTrue(asyncio.run(ble_peer._try_unpair_windows_ble("02:11:22:33:44:55")))
        self.assertEqual(cnt_paired["unpair"], 1)
        self.assertEqual(cnt_paired["close"], 1)

        mods_unpaired, cnt_unpaired = _make_winrt_modules(is_paired=False)
        with mock.patch.object(ble_peer.sys, "platform", "win32"), mock.patch.dict(sys.modules, mods_unpaired):
            self.assertFalse(asyncio.run(ble_peer._try_unpair_windows_ble("02:11:22:33:44:55")))
        self.assertEqual(cnt_unpaired["unpair"], 0)
        self.assertEqual(cnt_unpaired["close"], 1)

        # 3. Unpair hook runs before Step 2 and after Step 4, and never fails the run on error.
        events: list[str] = []

        async def _flaky_unpair(addr: str) -> bool:
            events.append(f"unpair:{len(events)}")
            raise RuntimeError("transient winrt unpair error")

        adapter = ble_peer.MockBleAdapter(address="02:11:22:33:44:55")
        rep = ble_peer.run_ble_gatt_peer_test_sync(
            adapter,
            rounds=2,
            check_stop_rescan=True,
            on_stop_server=adapter.stop_advertising,
            unpair_fn=_flaky_unpair,
        )
        self.assertTrue(rep.passed, rep.failures)
        self.assertEqual(len(events), 2)

    def test_rc1_2_fault_selftest_and_rf_uncertain_gates(self) -> None:
        # 1. unified-rc1-2 mock-serial runs UFAULT_SELFTEST and passes on both public_unified and rx_only.
        for prof in ("public_unified", "rx_only"):
            sim = rc1.FakeRadioSerial(profile=prof, fw_version="unified-rc1-2")
            lines: list[str] = []
            rc1._run_live_commands(sim, lines, expected_profile=prof)
            self.assertIn("UFAULT_SELFTEST", sim.cmds_received)
            ev = rc1.evaluate_rc1_session(
                rc1.parse_rc1_transcript(lines),
                expected_profile=prof,
                require_fault_selftest=True,
            )
            self.assertTrue(ev.passed, f"{prof} failed: {ev.failures}")
            self.assertTrue(ev.checks["fault_selftest_ok"])
            self.assertTrue(ev.checks["rf_uncertain_clear"])

        # 2. unified-rc1-2 transcript MISSING UFAULT_SELFTEST MUST FAIL!
        rc12_no_fault = [l.replace("fw=unified-rc1-1", "fw=unified-rc1-2") for l in PASSING_LINES]
        ev_missing = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(rc12_no_fault))
        self.assertFalse(ev_missing.passed)
        self.assertFalse(ev_missing.checks["fault_selftest_ok"])

        # 3. Failing UFAULT_SELFTEST (restore_ok=0 / rf_uncertain=1) MUST FAIL and lock out subsequent RF ops!
        sim_fail = rc1.FakeRadioSerial(profile="public_unified", fw_version="unified-rc1-2", inject_fault_selftest_fail=True)
        lines_fail: list[str] = []
        rc1._run_live_commands(sim_fail, lines_fail)
        ev_fail = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(lines_fail), require_fault_selftest=True)
        self.assertFalse(ev_fail.passed)
        self.assertFalse(ev_fail.checks["fault_selftest_ok"])
        self.assertFalse(ev_fail.checks["rf_uncertain_clear"])
        self.assertGreater(ev_fail.summary["rf_uncertain_hits"], 0)
        self.assertTrue(any("step=rf_uncertain" in l and "err=259" in l for l in lines_fail))

        # 4. Mid-suite rf_uncertain=1 + teardown_faults=1 MUST FAIL rf_uncertain_clear!
        sim_unc = rc1.FakeRadioSerial(profile="public_unified", fw_version="unified-rc1-2", inject_rf_uncertain_on_cmd=16)
        lines_unc: list[str] = []
        rc1._run_live_commands(sim_unc, lines_unc)
        ev_unc = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(lines_unc))
        self.assertFalse(ev_unc.passed)
        self.assertFalse(ev_unc.checks["rf_uncertain_clear"])
        self.assertGreater(ev_unc.summary["rf_uncertain_hits"], 0)
        self.assertGreater(ev_unc.summary["teardown_faults_delta"], 0)

    def test_ble_client_peer_svc1_with_mock_peripheral_and_cli(self) -> None:
        # 1. End-to-end --mock-serial --ble-client-peer --require-ble-client-peer --require-fault-selftest -> PASS!
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "rc12_ble_cli.json"
            tr_out = Path(tmp) / "rc12_ble_cli.log"
            rc = rc1.main(
                [
                    "--mock-serial",
                    "--ble-peer",
                    "--ble-client-peer",
                    "--require-ble-peer",
                    "--require-ble-client-peer",
                    "--require-fault-selftest",
                    "--out",
                    str(out_json),
                    "--transcript-out",
                    str(tr_out),
                ]
            )
            self.assertEqual(rc, 0)
            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertTrue(data["passed"], data["failures"])
            self.assertTrue(data["checks"]["fault_selftest_ok"])
            self.assertTrue(data["checks"]["rf_uncertain_clear"])
            self.assertTrue(data["checks"]["ble_gatt_client_peer_bidi"])
            self.assertEqual(data["qualifications"]["tx_d_ble_gatt_cli_bidi"]["status"], rc1.QUAL_PASS)
            self.assertTrue(data["summary"]["bidirectional_verified"]["ble_gatt_client"])
            self.assertEqual(data["summary"]["armed_ok_counts"]["ble_gatt_cli"], 1)

            tr_text = tr_out.read_text(encoding="utf-8")
            self.assertIn("UBLE_GATT_CLI svc=1 auth=enc", tr_text)
            self.assertIn("discovered=1", tr_text)
            self.assertIn("BLE_PERIPH_CHECK status=PASS ok=1", tr_text)
            self.assertIn("UFAULT_SELFTEST ok=1", tr_text)
            # Zero raw MACs leaked anywhere in transcript or JSON
            self.assertNotRegex(tr_text + json.dumps(data), r"\b[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}\b")

        # 2. When peripheral is NOT advertising, UBLE_GATT_CLI reports scan_not_found -> BLOCKED_NO_PEER -> FAILS if required!
        periph_down = ble_peer.MockBlePeripheralAdapter(fail_start=True)
        sim_miss = rc1.FakeRadioSerial(profile="public_unified", ble_cli_peripheral_adapter=periph_down)

        def _failing_periph(ready_ev: threading.Event, stop_ev: threading.Event) -> str:
            return ble_peer.run_ble_gatt_peripheral_sync(
                periph_down,
                duration_s=1.0,
                expect_rounds=1,
                ready_event=ready_ev,
                stop_event=stop_ev,
                poll_interval_s=0.01,
            ).to_transcript_line()

        lines_miss: list[str] = []
        rc1._run_live_commands(sim_miss, lines_miss, ble_client_peer_fn=_failing_periph, ble_client_ms=5000)
        self.assertTrue(any("step=scan_not_found" in l for l in lines_miss))
        ev_miss = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(lines_miss), require_ble_client_peer=True)
        self.assertFalse(ev_miss.passed)
        self.assertEqual(ev_miss.qualifications["tx_d_ble_gatt_cli_bidi"]["status"], rc1.QUAL_FAIL)

        # 3. CLI --dry-run and --ble-client-ms bounds checks
        self.assertEqual(rc1.main(["--dry-run", "--ble-client-peer", "--ble-client-ms", "12000"]), 0)
        with self.assertRaises(SystemExit):
            rc1.main(["--dry-run", "--ble-client-peer", "--ble-client-ms", "500"])
        with self.assertRaises(SystemExit):
            rc1.main(["--dry-run", "--ble-client-peer", "--ble-client-ms", "20000"])

    def test_winrt_peripheral_waits_for_async_aborted_to_started_race(self) -> None:
        # Regression test for Win11 GattServiceProvider.advertisement_status transient
        # ABORTED -> STARTED (~50-150 ms) async race caught during M26 Phase 2A.
        class _StatusEnum:
            def __init__(self, val: int, name: str) -> None:
                self.value = val
                self.name = name

        _CREATED = _StatusEnum(0, "CREATED")
        _STOPPED = _StatusEnum(1, "STOPPED")
        _STARTED = _StatusEnum(2, "STARTED")
        _ABORTED = _StatusEnum(3, "ABORTED")

        class _AdvStatus:
            CREATED = _CREATED
            STOPPED = _STOPPED
            STARTED = _STARTED
            ABORTED = _ABORTED
            STARTED_WITHOUT_ALL_ADVERTISEMENT_DATA = _StatusEnum(4, "STARTED_WITHOUT_ALL_ADVERTISEMENT_DATA")

        class _BtErr:
            SUCCESS = 0

        class _CharProps:
            READ = 1
            WRITE = 2
            NOTIFY = 4

        class _ProtLevel:
            PLAIN = 0
            ENCRYPTION_REQUIRED = 2

        class _WriteOpt:
            WRITE_WITH_RESPONSE = 0

        class _CommStatus:
            SUCCESS = 0

        class _CharParams:
            characteristic_properties = 0
            read_protection_level = 0
            write_protection_level = 0
            user_description = ""

        class _LocalChar:
            def add_read_requested(self, _cb: object) -> int:
                return 1

            def remove_read_requested(self, _tok: int) -> None:
                pass

            def add_write_requested(self, _cb: object) -> int:
                return 2

            def remove_write_requested(self, _tok: int) -> None:
                pass

            def add_subscribed_clients_changed(self, _cb: object) -> int:
                return 3

            def remove_subscribed_clients_changed(self, _tok: int) -> None:
                pass

        class _LocalService:
            async def create_characteristic_async(self, _u: object, _p: object) -> object:
                return types.SimpleNamespace(error=_BtErr.SUCCESS, characteristic=_LocalChar())

        class _AdvParams:
            is_connectable = False
            is_discoverable = False

        class _BtAdapter:
            is_low_energy_supported = True
            is_peripheral_role_supported = True

            @staticmethod
            async def get_default_async() -> _BtAdapter:
                return _BtAdapter()

        def _make_mods(provider_cls: type) -> dict[str, types.ModuleType]:
            m_winrt = types.ModuleType("winrt")
            m_win = types.ModuleType("winrt.windows")
            m_dev = types.ModuleType("winrt.windows.devices")
            m_bt = types.ModuleType("winrt.windows.devices.bluetooth")
            m_gatt = types.ModuleType("winrt.windows.devices.bluetooth.genericattributeprofile")
            m_stor = types.ModuleType("winrt.windows.storage")
            m_streams = types.ModuleType("winrt.windows.storage.streams")
            m_bt.BluetoothAdapter = _BtAdapter  # type: ignore[attr-defined]
            m_bt.BluetoothError = _BtErr  # type: ignore[attr-defined]
            m_gatt.GattServiceProvider = provider_cls  # type: ignore[attr-defined]
            m_gatt.GattServiceProviderAdvertisingParameters = _AdvParams  # type: ignore[attr-defined]
            m_gatt.GattServiceProviderAdvertisementStatus = _AdvStatus  # type: ignore[attr-defined]
            m_gatt.GattLocalCharacteristicParameters = _CharParams  # type: ignore[attr-defined]
            m_gatt.GattCharacteristicProperties = _CharProps  # type: ignore[attr-defined]
            m_gatt.GattProtectionLevel = _ProtLevel  # type: ignore[attr-defined]
            m_gatt.GattWriteOption = _WriteOpt  # type: ignore[attr-defined]
            m_gatt.GattCommunicationStatus = _CommStatus  # type: ignore[attr-defined]
            m_streams.DataWriter = object  # type: ignore[attr-defined]
            m_streams.DataReader = object  # type: ignore[attr-defined]
            return {
                "winrt": m_winrt,
                "winrt.windows": m_win,
                "winrt.windows.devices": m_dev,
                "winrt.windows.devices.bluetooth": m_bt,
                "winrt.windows.devices.bluetooth.genericattributeprofile": m_gatt,
                "winrt.windows.storage": m_stor,
                "winrt.windows.storage.streams": m_streams,
            }

        # Case 1: Async event fires ABORTED -> STARTED from a WinRT callback thread after 30 ms.
        ev_state = {"removed": False, "stopped": False}

        class _AsyncEventProvider:
            def __init__(self) -> None:
                self.service = _LocalService()
                self.advertisement_status = _CREATED
                self._status_cb = None

            def add_advertisement_status_changed(self, cb: object) -> int:
                self._status_cb = cb
                return 99

            def remove_advertisement_status_changed(self, _tok: int) -> None:
                ev_state["removed"] = True
                self._status_cb = None

            def start_advertising_with_parameters(self, _params: _AdvParams) -> None:
                self.advertisement_status = _ABORTED

                def _fire() -> None:
                    time.sleep(0.03)
                    self.advertisement_status = _STARTED
                    if callable(self._status_cb):
                        self._status_cb(self, types.SimpleNamespace(status=_STARTED))

                threading.Thread(target=_fire, daemon=True).start()

            def stop_advertising(self) -> None:
                ev_state["stopped"] = True
                self.advertisement_status = _STOPPED

            @staticmethod
            async def create_async(_u: object) -> object:
                return types.SimpleNamespace(error=_BtErr.SUCCESS, service_provider=_AsyncEventProvider())

        # Case 2: Poll-only provider (no event API) transitions ABORTED -> STARTED on 3rd status read.
        class _PollOnlyProvider:
            def __init__(self) -> None:
                self.service = _LocalService()
                self._reads = 0
                self._stopped = False

            @property
            def advertisement_status(self) -> _StatusEnum:
                if self._stopped:
                    return _STOPPED
                self._reads += 1
                return _STARTED if self._reads >= 3 else _ABORTED

            def start_advertising_with_parameters(self, _params: _AdvParams) -> None:
                self._reads = 0

            def stop_advertising(self) -> None:
                self._stopped = True

            @staticmethod
            async def create_async(_u: object) -> object:
                return types.SimpleNamespace(error=_BtErr.SUCCESS, service_provider=_PollOnlyProvider())

        # Case 3: Persistent ABORTED past timeout raises BlePeerError and cleans up via stop().
        fail_state = {"stopped": False}

        class _AlwaysAbortedProvider:
            def __init__(self) -> None:
                self.service = _LocalService()
                self.advertisement_status = _CREATED

            def start_advertising_with_parameters(self, _params: _AdvParams) -> None:
                self.advertisement_status = _ABORTED

            def stop_advertising(self) -> None:
                fail_state["stopped"] = True
                self.advertisement_status = _STOPPED

            @staticmethod
            async def create_async(_u: object) -> object:
                return types.SimpleNamespace(error=_BtErr.SUCCESS, service_provider=_AlwaysAbortedProvider())

        handler = ble_peer.BlePeripheralHandler()

        with mock.patch.object(ble_peer, "check_winrt_peripheral_available", return_value=(True, "ok")):
            with mock.patch.dict(sys.modules, _make_mods(_AsyncEventProvider)):
                ad1 = ble_peer.WinRtBlePeripheralAdapter(adv_start_timeout_s=0.5, adv_poll_interval_s=0.01)
                res1 = asyncio.run(
                    ad1.start(
                        svc_uuid=ble_peer.DEFAULT_SVC_UUID,
                        echo_uuid=ble_peer.DEFAULT_ECHO_UUID,
                        status_uuid=ble_peer.DEFAULT_STATUS_UUID,
                        handler=handler,
                    )
                )
                self.assertTrue(res1["advertising_started"])
                self.assertEqual(res1["advertisement_status"], "STARTED")
                self.assertTrue(ad1.is_advertising())
                asyncio.run(ad1.stop())
                self.assertTrue(ev_state["removed"])
                self.assertTrue(ev_state["stopped"])

            with mock.patch.dict(sys.modules, _make_mods(_PollOnlyProvider)):
                ad2 = ble_peer.WinRtBlePeripheralAdapter(adv_start_timeout_s=0.5, adv_poll_interval_s=0.005)
                res2 = asyncio.run(
                    ad2.start(
                        svc_uuid=ble_peer.DEFAULT_SVC_UUID,
                        echo_uuid=ble_peer.DEFAULT_ECHO_UUID,
                        status_uuid=ble_peer.DEFAULT_STATUS_UUID,
                        handler=handler,
                    )
                )
                self.assertTrue(res2["advertising_started"])
                self.assertEqual(res2["advertisement_status"], "STARTED")
                asyncio.run(ad2.stop())

            with mock.patch.dict(sys.modules, _make_mods(_AlwaysAbortedProvider)):
                ad3 = ble_peer.WinRtBlePeripheralAdapter(adv_start_timeout_s=0.05, adv_poll_interval_s=0.01)
                with self.assertRaises(ble_peer.BlePeerError) as ctx:
                    asyncio.run(
                        ad3.start(
                            svc_uuid=ble_peer.DEFAULT_SVC_UUID,
                            echo_uuid=ble_peer.DEFAULT_ECHO_UUID,
                            status_uuid=ble_peer.DEFAULT_STATUS_UUID,
                            handler=handler,
                        )
                    )
                self.assertIn("ABORTED", str(ctx.exception))
                self.assertTrue(fail_state["stopped"])
                self.assertFalse(ad3.is_advertising())

    def test_direct_port_uses_reset_safe_open_s3_serial_for_rx_only_and_rollback(self) -> None:
        """--direct-port uses s3_iq_capture.open_s3_serial (dtr=False, rts=False) for rx_only and rollback checks."""
        import s3_iq_capture as s3_cap  # noqa: E402

        events: list[tuple[str, object]] = []
        fail_once = {"remaining": 1}

        class _ResetSafeFakeSerial:
            def __init__(self, *args: object, **kwargs: object) -> None:
                if args or kwargs:
                    raise AssertionError(f"direct open must construct Serial() closed without args: {args} {kwargs}")
                self.is_open = False
                events.append(("init", None))

            def __setattr__(self, name: str, value: object) -> None:
                if name in ("port", "baudrate", "timeout", "rtscts", "dsrdtr", "dtr", "rts"):
                    events.append((f"set:{name}", value))
                super().__setattr__(name, value)

            def open(self) -> None:
                if fail_once["remaining"] > 0:
                    fail_once["remaining"] -= 1
                    events.append(("open_fail", getattr(self, "port", None)))
                    raise OSError("transient busy")
                events.append(("open", getattr(self, "port", None)))
                self.is_open = True

            def set_buffer_size(self, rx_size: int = 4096, tx_size: int | None = None) -> None:
                events.append(("set_buffer_size", (rx_size, tx_size)))

            def close(self) -> None:
                self.is_open = False

        class _ResetSafeFakeSerialModule:
            Serial = _ResetSafeFakeSerial

        sleeps: list[float] = []
        ser = rc1._open_serial_with_retry(
            "COM12",
            baud=115200,
            timeout=0.2,
            direct=True,
            serial_module=_ResetSafeFakeSerialModule,
            sleep_fn=sleeps.append,
        )
        self.assertTrue(ser.is_open)
        self.assertEqual(sleeps, [0.25])
        open_idx = max(i for i, ev_item in enumerate(events) if ev_item[0] == "open")
        last_init_idx = max(i for i, ev_item in enumerate(events[:open_idx]) if ev_item[0] == "init")
        before_open = dict(ev_item for ev_item in events[last_init_idx:open_idx] if ev_item[0].startswith("set:"))
        self.assertEqual(before_open["set:port"], "COM12")
        self.assertEqual(before_open["set:baudrate"], 115200)
        self.assertEqual(before_open["set:timeout"], 0.2)
        self.assertIs(before_open["set:rtscts"], False)
        self.assertIs(before_open["set:dsrdtr"], False)
        self.assertIs(before_open["set:dtr"], False)
        self.assertIs(before_open["set:rts"], False)
        self.assertIn(("set_buffer_size", (524288, 8192)), events[open_idx + 1 :])

        # Flipper CDC1 bridge path (direct=False default) stays backwards-compatible.
        bridge_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

        class _BridgeFakeSerial:
            def __init__(self, *args: object, **kwargs: object) -> None:
                bridge_calls.append((args, kwargs))

        class _BridgeFakeSerialModule:
            Serial = _BridgeFakeSerial

        bser = rc1._open_serial_with_retry(
            "COM6",
            baud=115200,
            timeout=0.2,
            serial_module=_BridgeFakeSerialModule,
            sleep_fn=lambda _s: None,
        )
        self.assertIsInstance(bser, _BridgeFakeSerial)
        self.assertEqual(bridge_calls, [((), {"port": "COM6", "baudrate": 115200, "timeout": 0.2})])

        # 1. Live --direct-port COM12 rx_only fail-closed check via open_s3_serial
        open_calls_rx: list[tuple[tuple[object, ...], dict[str, object]]] = []
        sim_rx = rc1.FakeRadioSerial(profile="rx_only", fw_version="unified-rc1-2", console="usb_jtag")

        def _fake_open_rx(*args: object, **kwargs: object) -> rc1.FakeRadioSerial:
            open_calls_rx.append((args, kwargs))
            return sim_rx

        with mock.patch.object(s3_cap, "open_s3_serial", side_effect=_fake_open_rx):
            lines_rx = rc1.run_live(
                flipper_port=None,
                direct_port="COM12",
                s2_port=None,
                baud=115200,
                expected_profile="rx_only",
            )
        self.assertEqual(open_calls_rx, [(("COM12",), {"baudrate": 115200, "timeout_s": 0.2})])
        self.assertTrue(sim_rx.closed)
        ev_rx = rc1.evaluate_rc1_session(
            rc1.parse_rc1_transcript(lines_rx),
            expected_profile="rx_only",
            require_fault_selftest=True,
        )
        self.assertTrue(ev_rx.passed, ev_rx.failures)
        self.assertEqual(ev_rx.summary["console"], "usb_jtag")
        self.assertEqual(ev_rx.summary["tx_admitted_count"], 0)
        self.assertTrue(ev_rx.checks["fault_selftest_ok"])
        self.assertTrue(ev_rx.checks["rf_uncertain_clear"])

        # 2. Live --direct-port COM12 post-rollback public_unified check via open_s3_serial
        open_calls_pub: list[tuple[tuple[object, ...], dict[str, object]]] = []
        sim_pub = rc1.FakeRadioSerial(profile="public_unified", fw_version="unified-rc1-2", console="usb_jtag")

        def _fake_open_pub(*args: object, **kwargs: object) -> rc1.FakeRadioSerial:
            open_calls_pub.append((args, kwargs))
            return sim_pub

        with mock.patch.object(s3_cap, "open_s3_serial", side_effect=_fake_open_pub):
            lines_pub = rc1.run_live(
                flipper_port=None,
                direct_port="COM12",
                s2_port=None,
                baud=115200,
                expected_profile="public_unified",
            )
        self.assertEqual(open_calls_pub, [(("COM12",), {"baudrate": 115200, "timeout_s": 0.2})])
        self.assertTrue(sim_pub.closed)
        ev_pub = rc1.evaluate_rc1_session(
            rc1.parse_rc1_transcript(lines_pub),
            expected_profile="public_unified",
            require_fault_selftest=True,
        )
        self.assertTrue(ev_pub.passed, ev_pub.failures)
        self.assertEqual(ev_pub.summary["console"], "usb_jtag")
        self.assertTrue(ev_pub.checks["fault_selftest_ok"])
        self.assertTrue(ev_pub.checks["rf_uncertain_clear"])

        # 3. Live Flipper dual-CDC bridge path (without custom serial_opener) keeps direct=False.
        class _FakeSt:
            def send_and_wait_prompt(self, _cmd: str) -> str:
                return "OK"

            def stop(self) -> None:
                pass

        sim_br = rc1.FakeRadioSerial(profile="public_unified", fw_version="unified-rc1-2")
        br_open_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

        def _record_br_open(*args: object, **kwargs: object) -> rc1.FakeRadioSerial:
            br_open_calls.append((args, kwargs))
            return sim_br

        with mock.patch.object(rc1, "_open_serial_with_retry", side_effect=_record_br_open):
            lines_br = rc1.run_live(
                flipper_port="COM5",
                direct_port=None,
                s2_port=None,
                baud=115200,
                storage_opener=lambda _p: _FakeSt(),
                reopen_fn=lambda: _FakeSt(),
                cdc1_wait_fn=lambda: "COM6",
                sleep_fn=lambda _s: None,
            )
        self.assertEqual(br_open_calls, [(("COM6",), {"baud": 115200})])
        self.assertFalse(br_open_calls[0][1].get("direct", False))
        self.assertTrue(sim_br.closed)
        ev_br = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(lines_br), require_fault_selftest=True)
        self.assertTrue(ev_br.passed, ev_br.failures)


if __name__ == "__main__":
    unittest.main()
