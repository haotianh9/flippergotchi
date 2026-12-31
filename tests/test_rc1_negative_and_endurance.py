# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline fake-radio negative tests, BLE/Wi-Fi peer driver tests, and RC1 endurance grader tests."""

from __future__ import annotations

import asyncio
import json
import socket
import sys
import tempfile
import threading
import types
import unittest
import uuid as uuid_mod
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import ble_gatt_peer_test as ble_peer  # noqa: E402
import run_rc1_endurance as endur  # noqa: E402
import test_rc1_tx_suite as rc1  # noqa: E402
import wifi_softap_peer_test as wifi_peer  # noqa: E402


class _VirtualClock:
    def __init__(self, step_s: float = 15.0) -> None:
        self.now = 0.0
        self.step_s = step_s

    def peek(self) -> float:
        return self.now

    def __call__(self) -> float:
        val = self.now
        self.now += self.step_s
        return val


class TestFakeRadioNegativeSuite(unittest.TestCase):
    """TX-A/B/C/D/F negative verification using stateful FakeRadioSerial."""

    def _run_base_sim(self, sim: rc1.FakeRadioSerial, *, extra_cmds: list[str] | None = None, **eval_kw: object) -> rc1.Rc1Evaluation:
        lines: list[str] = []
        rc1._run_live_commands(sim, lines, include_negative_suite=True, expected_profile=sim.profile if sim.profile == "rx_only" else "public_unified")
        for cmd in extra_cmds or []:
            rc1._send_and_collect(sim, cmd, 0.2, lines, settle_s=0.01)
        return rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(lines), **eval_kw)

    def test_full_negative_suite_with_power_fault_and_mid_op_expiry(self) -> None:
        sim = rc1.FakeRadioSerial(profile="public_unified", ble_peer_connected=True, wifi_peer_connected=True, espnow_peer_ack=True)
        lines: list[str] = []
        rc1._run_live_commands(sim, lines, include_negative_suite=True)

        # Inject simulated power-set failure fail-closed abort on UWIFI_AP
        sim.inject_power_fail_on.add("UWIFI_AP")
        rc1._send_and_collect(sim, "UTX_ARM scope=wifi_ap ms=10000 confirm=1", 0.2, lines, settle_s=0.01)
        rc1._send_and_collect(sim, "UWIFI_AP ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=2000", 0.2, lines, settle_s=0.01)
        rc1._send_and_collect(sim, "UTX_STATUS", 0.2, lines, settle_s=0.01)
        sim.inject_power_fail_on.clear()

        # Inject mid-operation lease expiry stop on UBLE_GATT_SRV
        sim.inject_mid_op_expiry_on.add("UBLE_GATT_SRV")
        rc1._send_and_collect(sim, "UTX_ARM scope=ble_gatt ms=2000 confirm=1", 0.2, lines, settle_s=0.01)
        rc1._send_and_collect(sim, "UBLE_GATT_SRV ms=4000 auth=enc", 0.2, lines, settle_s=0.01)
        rc1._send_and_collect(sim, "UTX_STATUS", 0.2, lines, settle_s=0.01)
        sim.inject_mid_op_expiry_on.clear()

        # Inject explicit STOP cancel check and post-error passive restoration + calibrated RF meter proof
        rc1._send_and_collect(sim, "UTX_ARM scope=ble_adv ms=5000 confirm=1", 0.2, lines, settle_s=0.01)
        rc1._send_and_collect(sim, "STOP", 0.2, lines, settle_s=0.01)
        rc1._send_and_collect(sim, "fgcap", 0.2, lines, settle_s=0.01)
        rc1._send_and_collect(sim, "UCSI channel=6 ms=1000", 0.2, lines, settle_s=0.01)
        rc1._send_and_collect(sim, "USTATUS", 0.2, lines, settle_s=0.01)
        rc1._send_and_collect(sim, "UTX_STATUS", 0.2, lines, settle_s=0.01)
        lines.append("  < RF_METER_CHECK calibrated=1 within_cap=1 stop_verified=1 peak_dbm=1.8")

        ev = rc1.evaluate_rc1_session(
            rc1.parse_rc1_transcript(lines),
            require_negative_suite=True,
            require_ble_peer=True,
            require_wifi_peer=True,
            require_espnow_peer=True,
            require_calibrated_rf=True,
        )
        self.assertTrue(ev.passed, ev.failures)
        self.assertTrue(ev.release_qualified, ev.qualifications)
        self.assertTrue(ev.checks["wrong_scope_rejected"])
        self.assertTrue(ev.checks["fgcap_public_unified"])
        self.assertTrue(ev.checks["power_out_of_cap_wifi_and_ble_rejected"])
        self.assertTrue(ev.checks["power_set_failure_fail_closed"])
        self.assertTrue(ev.checks["mid_op_expiry_or_cancel_stop"])
        self.assertTrue(ev.checks["post_tx_passive_restore"])
        self.assertEqual(ev.qualifications["tx_d_ble_gatt_bidi"]["status"], rc1.QUAL_PASS)
        self.assertEqual(ev.qualifications["tx_c_wifi_bidi"]["status"], rc1.QUAL_PASS)
        self.assertEqual(ev.qualifications["tx_f_espnow_bidi"]["status"], rc1.QUAL_PASS)
        self.assertEqual(ev.qualifications["tx_b_calibrated_rf_power"]["status"], rc1.QUAL_PASS)

    def test_wrong_scope_leak_fails_strictly(self) -> None:
        lines = [
            "UINFO fw=unified-rc1-1 profile=public_unified rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0",
            "UTX_STATUS armed=0 scope=none rf_owner=IDLE",
            "USDR_TX ok=0 step=build_disabled stop_reason=build_disabled rf_owner=IDLE tx_armed=0 err=262",
            "UTX_POWER_SELFTEST ok=1",
            "UTX_POWER wifi_req_qdbm=8 ble_req_dbm=-9 sdr_calibrated=0",
            "UTX_POWER_SET ok=0 step=wifi_range",
            "UWIFI_TX_SELFTEST ok=1",
            "UBLE_GATT_SELFTEST ok=1",
            "UWIFI_ACTIVE ok=0 step=tx_gate err=259",
            "UBLE_ADV ok=0 step=tx_gate err=259",
            "UBLE_GATT_SRV ok=0 step=tx_gate err=259",
            "UWIFI_AP ok=0 step=tx_gate err=259",
            "UESPNOW ok=0 step=tx_gate err=259",
            "UTX_ARM ok=1 scope=ble_gatt ms=10000",
            # Buggy firmware admits UWIFI_AP while armed only for ble_gatt!
            "UWIFI_AP ok=1 ch=11 tx_pwr_qdbm=8 guard_ok=1",
            "UBLE_GATT_SRV ok=1 connected=0 ble_pwr_dbm=-9 guard_ok=1",
            "UTX_DISARM ok=1 rf_owner=IDLE tx_armed=0",
            "UTX_ARM ok=1 scope=espnow ms=10000",
            "UESPNOW ok=1 ch=11 sent=5 req=5 guard_ok=1",
            "UTX_DISARM ok=1 rf_owner=IDLE tx_armed=0",
            "UCSI ok=1 ramp_detected=0 guard_ok=1",
            "UTX_STATUS armed=0 scope=none rf_owner=IDLE",
        ]
        ev = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(lines))
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["wrong_scope_rejected"])
        self.assertEqual(ev.summary["negative_checks"]["wrong_scope_leaks"], 1)

    def test_power_fail_not_fail_closed_fails(self) -> None:
        lines = [
            "UINFO fw=unified-rc1-1 profile=public_unified rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0",
            "UTX_STATUS armed=0 scope=none rf_owner=IDLE",
            "USDR_TX ok=0 step=build_disabled stop_reason=build_disabled",
            "UTX_POWER_SELFTEST ok=1",
            "UTX_POWER wifi_req_qdbm=8 ble_req_dbm=-9 sdr_calibrated=0",
            "UTX_POWER_SET ok=0 step=wifi_range",
            "UWIFI_TX_SELFTEST ok=1",
            "UBLE_GATT_SELFTEST ok=1",
            "UWIFI_ACTIVE ok=0 step=tx_gate err=259",
            "UBLE_ADV ok=0 step=tx_gate err=259",
            "UBLE_GATT_SRV ok=0 step=tx_gate err=259",
            "UWIFI_AP ok=0 step=tx_gate err=259",
            "UESPNOW ok=0 step=tx_gate err=259",
            "UTX_ARM ok=1 scope=ble_gatt ms=10000",
            # Buggy firmware logs tx_power_fault but keeps tx_armed=1 and rf_owner=BLE_RX!
            "UBLE_GATT_SRV ok=0 step=tx_power stop_reason=tx_power_fault rf_owner=BLE_RX tx_armed=1 err=-1",
            "UTX_STATUS armed=1 scope=ble_gatt rf_owner=BLE_RX",
            "UTX_DISARM ok=1 rf_owner=IDLE tx_armed=0",
            "UCSI ok=1 ramp_detected=0 guard_ok=1",
            "UTX_STATUS armed=0 scope=none rf_owner=IDLE",
        ]
        ev = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(lines))
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["power_set_failure_fail_closed"])

    def test_unauthenticated_ble_leak_fails_strictly(self) -> None:
        sim = rc1.FakeRadioSerial(profile="public_unified", ble_peer_connected=True, inject_unauth_ble_leak=True)
        ev = self._run_base_sim(sim)
        self.assertFalse(ev.passed)
        self.assertEqual(ev.qualifications["tx_d_ble_gatt_bidi"]["status"], rc1.QUAL_FAIL)
        self.assertFalse(ev.checks["ble_gatt_peer_security_and_bidi"])

    def test_rx_only_profile_fail_closed_and_wrong_profile_rejection(self) -> None:
        rx_sim = rc1.FakeRadioSerial(profile="rx_only")
        lines: list[str] = []
        rc1._run_live_commands(rx_sim, lines, expected_profile="rx_only")
        recs = rc1.parse_rc1_transcript(lines)

        ev_rx = rc1.evaluate_rc1_session(recs, expected_profile="rx_only")
        self.assertTrue(ev_rx.passed, ev_rx.failures)
        self.assertEqual(ev_rx.summary["tx_admitted_count"], 0)
        self.assertGreaterEqual(ev_rx.summary["tx_rejected_count"], 6)

        # Grading an rx_only transcript against public_unified must FAIL fail-closed.
        ev_wrong = rc1.evaluate_rc1_session(recs, expected_profile="public_unified")
        self.assertFalse(ev_wrong.passed)
        self.assertFalse(ev_wrong.checks["uinfo_public_unified"])

    def test_post_error_csi_ramp_or_stuck_rf_owner_fails(self) -> None:
        sim_ramp = rc1.FakeRadioSerial(profile="public_unified", inject_csi_ramp=True)
        ev = self._run_base_sim(sim_ramp)
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["post_tx_passive_restore"])

        sim_stuck = rc1.FakeRadioSerial(profile="public_unified")
        lines: list[str] = []
        rc1._run_live_commands(sim_stuck, lines)
        lines = [l.replace("owner=IDLE", "owner=WIFI_RX") for l in lines]
        ev2 = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(lines))
        self.assertFalse(ev2.passed)
        self.assertFalse(ev2.checks["post_tx_passive_restore"])


class TestBleGattPeerDriver(unittest.TestCase):
    """Unit tests for tools/ble_gatt_peer_test.py using MockBleAdapter."""

    def test_passing_auth_roundtrip_and_no_mac_leak(self) -> None:
        adapter = ble_peer.MockBleAdapter(address="02:11:22:33:44:55")
        rep = ble_peer.run_ble_gatt_peer_test_sync(
            adapter,
            rounds=3,
            check_stop_rescan=True,
            on_stop_server=adapter.stop_advertising,
        )
        self.assertEqual(rep.status, ble_peer.STATUS_PASS)
        self.assertTrue(rep.passed, rep.failures)
        self.assertTrue(rep.bidirectional_verified)
        self.assertTrue(rep.unauth_read_rejected)
        self.assertTrue(rep.unauth_write_rejected)
        self.assertTrue(rep.authenticated)
        self.assertEqual(rep.writes_ok, 3)
        self.assertEqual(rep.reads_ok, 3)
        self.assertEqual(rep.notifies_ok, 3)
        self.assertEqual(rep.integrity_errors, 0)
        self.assertTrue(rep.clean_disconnect)
        self.assertTrue(rep.rf_stopped_confirmed)
        self.assertGreaterEqual(adapter.unauth_rejects, 2)

        blob = json.dumps(rep.__dict__) + rep.to_transcript_line()
        self.assertNotIn("02:11:22:33:44:55", blob)

    def test_unauthenticated_access_allowed_fails_security_gate(self) -> None:
        adapter = ble_peer.MockBleAdapter(require_auth=False)
        rep = ble_peer.run_ble_gatt_peer_test_sync(adapter, rounds=2, check_stop_rescan=False)
        self.assertEqual(rep.status, ble_peer.STATUS_FAIL)
        self.assertFalse(rep.passed)
        self.assertFalse(rep.bidirectional_verified)
        self.assertFalse(rep.unauth_read_rejected)
        self.assertFalse(rep.unauth_write_rejected)

    def test_corrupt_echo_dropped_notify_pair_fail_and_sticky_adv_fail(self) -> None:
        rep_corrupt = ble_peer.run_ble_gatt_peer_test_sync(
            ble_peer.MockBleAdapter(corrupt_echo=True), rounds=2, check_stop_rescan=False
        )
        self.assertFalse(rep_corrupt.passed)
        self.assertGreater(rep_corrupt.integrity_errors, 0)

        rep_drop = ble_peer.run_ble_gatt_peer_test_sync(
            ble_peer.MockBleAdapter(drop_notify=True), rounds=1, notify_timeout_s=0.05, check_stop_rescan=False
        )
        self.assertFalse(rep_drop.passed)
        self.assertEqual(rep_drop.notifies_ok, 0)

        rep_pair = ble_peer.run_ble_gatt_peer_test_sync(
            ble_peer.MockBleAdapter(fail_pair=True), rounds=1, check_stop_rescan=False
        )
        self.assertFalse(rep_pair.passed)
        self.assertFalse(rep_pair.authenticated)

        sticky = ble_peer.MockBleAdapter(sticky_advertising=True)
        rep_sticky = ble_peer.run_ble_gatt_peer_test_sync(
            sticky, rounds=1, check_stop_rescan=True, on_stop_server=sticky.stop_advertising
        )
        self.assertFalse(rep_sticky.passed)
        self.assertFalse(rep_sticky.rf_stopped_confirmed)

    def test_peer_absent_fgnack_and_missing_bleak_status(self) -> None:
        rep_none = ble_peer.run_ble_gatt_peer_test_sync(
            ble_peer.MockBleAdapter(advertising=False), rounds=1
        )
        self.assertEqual(rep_none.status, ble_peer.STATUS_BLOCKED_NO_PEER)
        self.assertFalse(rep_none.passed)

        sent = ble_peer.build_echo_payload(1, nonce="t")
        ok, why = ble_peer.verify_echo_payload(sent, b"FGNACK seq=1 err=crc")
        self.assertFalse(ok)
        self.assertIn("server_nack", why)

        with mock.patch.object(ble_peer, "check_bleak_available", return_value=(False, "bleak missing")):
            rep_dep = ble_peer.run_live_ble_peer_test(rounds=2)
            self.assertEqual(rep_dep.status, ble_peer.STATUS_BLOCKED_NO_DEPENDENCY)
            self.assertFalse(rep_dep.passed)

    def test_step3_reconnect_retry_recovers_from_readvertise_settle_and_transient_connect_err(self) -> None:
        # Re-advertisement settles after 2 empty scans, plus 1 transient WinRT connect error -> recovers cleanly.
        adapter = ble_peer.MockBleAdapter(
            readvertise_after_unauth_disconnect=True,
            readvertise_settle_scans=2,
            connect_fail_once_after_unauth=True,
        )
        rep = ble_peer.run_ble_gatt_peer_test_sync(
            adapter,
            rounds=3,
            reconnect_attempts=5,
            reconnect_delay_s=0.0,
            check_stop_rescan=True,
            on_stop_server=adapter.stop_advertising,
        )
        self.assertEqual(rep.status, ble_peer.STATUS_PASS, rep.failures)
        self.assertTrue(rep.bidirectional_verified)
        self.assertTrue(rep.checks["auth_rediscovered"])
        self.assertEqual(rep.reconnect_attempts, 4)  # 2 empty scans + 1 transient connect fail + 1 success
        self.assertEqual(rep.writes_ok, 3)
        self.assertEqual(rep.notifies_ok, 3)
        self.assertEqual(rep.reads_ok, 3)
        self.assertTrue(rep.rf_stopped_confirmed)

        # Single-connection server exit bug (no re-advertise after unauth disconnect) MUST fail cleanly.
        no_readv = ble_peer.MockBleAdapter(readvertise_after_unauth_disconnect=False)
        rep_fail = ble_peer.run_ble_gatt_peer_test_sync(
            no_readv,
            rounds=3,
            reconnect_attempts=3,
            reconnect_delay_s=0.0,
            check_stop_rescan=False,
        )
        self.assertEqual(rep_fail.status, ble_peer.STATUS_FAIL)
        self.assertFalse(rep_fail.passed)
        self.assertFalse(rep_fail.checks["auth_rediscovered"])
        self.assertEqual(rep_fail.reconnect_attempts, 3)


class TestBleGattPeripheralServer(unittest.TestCase):
    """Unit tests for ``serve-peripheral`` (BlePeripheralAdapter, Mock & mocked WinRT)."""

    def test_mock_peripheral_fgecho_crc32_notify_read_status_and_clean_stop(self) -> None:
        adapter = ble_peer.MockBlePeripheralAdapter()
        ready = threading.Event()
        stop = threading.Event()
        client_results: dict[str, object] = {}

        def _client() -> None:
            self.assertTrue(ready.wait(timeout=2.0))
            # Unencrypted access MUST be rejected when require_encryption=True.
            with self.assertRaises(ble_peer.BleAuthRejectedError):
                adapter.simulate_read(encrypted=False)
            with self.assertRaises(ble_peer.BleAuthRejectedError):
                adapter.simulate_write(ble_peer.build_echo_payload(1, nonce="u"), encrypted=False)
            with self.assertRaises(ble_peer.BleAuthRejectedError):
                adapter.simulate_status_read(encrypted=False)

            status_val = adapter.simulate_status_read(encrypted=True).decode("ascii")
            client_results["status"] = status_val
            adapter.simulate_subscribe(1)
            for seq in (1, 2):
                req = ble_peer.build_echo_payload(seq, nonce="s3cli")
                reply, ok_w, why = adapter.simulate_write(req, encrypted=True)
                self.assertTrue(ok_w, why)
                ok_n, why_n = ble_peer.verify_echo_payload(req, reply)
                self.assertTrue(ok_n, why_n)
                rb = adapter.simulate_read(encrypted=True)
                ok_r, why_r = ble_peer.verify_echo_payload(req, rb)
                self.assertTrue(ok_r, why_r)
            stop.set()

        t = threading.Thread(target=_client, daemon=True)
        t.start()
        rep = ble_peer.run_ble_gatt_peripheral_sync(
            adapter,
            duration_s=3.0,
            expect_rounds=2,
            ready_event=ready,
            stop_event=stop,
            poll_interval_s=0.01,
        )
        t.join(timeout=2.0)

        self.assertEqual(rep.status, ble_peer.STATUS_PASS, rep.failures)
        self.assertTrue(rep.passed)
        self.assertTrue(rep.advertising_started)
        self.assertTrue(rep.advertising_stopped)
        self.assertFalse(adapter.is_advertising())
        self.assertEqual(client_results["status"], "host-winrt-periph sec=enc")
        self.assertEqual(rep.writes, 2)
        self.assertEqual(rep.echo_reads, 2)
        self.assertEqual(rep.status_reads, 1)
        self.assertEqual(rep.reads, 3)
        self.assertEqual(rep.notifies, 2)
        self.assertEqual(rep.crc_err, 0)
        self.assertTrue(rep.integrity_ok)
        self.assertEqual(rep.subscribed_clients_peak, 1)
        self.assertEqual(adapter.svc_uuid, ble_peer.DEFAULT_SVC_UUID)
        self.assertEqual(adapter.echo_uuid, ble_peer.DEFAULT_ECHO_UUID)
        self.assertEqual(adapter.status_uuid, ble_peer.DEFAULT_STATUS_UUID)
        self.assertIn("BLE_PERIPH_CHECK status=PASS ok=1", rep.to_transcript_line())
        blob = json.dumps(rep.__dict__) + rep.to_transcript_line()
        self.assertNotRegex(blob, r"\b[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}\b")

    def test_peripheral_bad_crc_oversize_no_peer_and_missing_winrt_fail_closed(self) -> None:
        # 1. Bad CRC -> FGNACK + crc_err > 0 + FAIL
        bad_adapter = ble_peer.MockBlePeripheralAdapter(auto_client_rounds=1, corrupt_client_crc=True)
        rep_bad = ble_peer.run_ble_gatt_peripheral_sync(
            bad_adapter, duration_s=0.05, expect_rounds=1, poll_interval_s=0.01
        )
        self.assertEqual(rep_bad.status, ble_peer.STATUS_FAIL)
        self.assertFalse(rep_bad.passed)
        self.assertEqual(rep_bad.crc_err, 1)
        self.assertFalse(rep_bad.integrity_ok)
        self.assertTrue(rep_bad.advertising_stopped)

        # 2. Oversized payload (> 64 B) & invalid format -> crc_err incremented
        h = ble_peer.BlePeripheralHandler()
        reply_len, ok_len, why_len = h.handle_echo_write(b"X" * 65)
        self.assertFalse(ok_len)
        self.assertEqual(why_len, "invalid_len")
        self.assertIn(b"FGNACK", reply_len)
        reply_fmt, ok_fmt, why_fmt = h.handle_echo_write(b"NOT_FGECHO")
        self.assertFalse(ok_fmt)
        self.assertEqual(why_fmt, "invalid_format")
        self.assertIn(b"FGNACK", reply_fmt)
        self.assertEqual(h.crc_err, 2)

        # 3. No client connects -> honest BLOCKED_NO_PEER, advertising still stopped cleanly
        idle_adapter = ble_peer.MockBlePeripheralAdapter(auto_client_rounds=0)
        rep_idle = ble_peer.run_ble_gatt_peripheral_sync(
            idle_adapter, duration_s=0.03, expect_rounds=1, poll_interval_s=0.01
        )
        self.assertEqual(rep_idle.status, ble_peer.STATUS_BLOCKED_NO_PEER)
        self.assertFalse(rep_idle.passed)
        self.assertTrue(rep_idle.advertising_started)
        self.assertTrue(rep_idle.advertising_stopped)

        # 4. Non-Windows -> honest BLOCKED_NO_DEPENDENCY
        with mock.patch.object(ble_peer.sys, "platform", "linux"):
            rep_dep = ble_peer.run_live_ble_peripheral(duration_s=0.1)
            self.assertEqual(rep_dep.status, ble_peer.STATUS_BLOCKED_NO_DEPENDENCY)
            self.assertFalse(rep_dep.passed)

        # 5. CLI serve-peripheral --dry-run and --mock --out
        self.assertEqual(ble_peer.main(["serve-peripheral", "--dry-run"]), 0)
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "periph.json"
            rc = ble_peer.main(["serve-peripheral", "--mock", "--expect-rounds", "2", "--out", str(out_json)])
            self.assertEqual(rc, 0)
            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], ble_peer.STATUS_PASS)
            self.assertEqual(data["writes"], 2)
            self.assertEqual(data["notifies"], 2)
            self.assertEqual(data["crc_err"], 0)
            self.assertTrue(data["integrity_ok"])
            self.assertTrue(data["advertising_stopped"])

    def test_winrt_peripheral_adapter_mocked_modules_full_lifecycle(self) -> None:
        """Exercise WinRtBlePeripheralAdapter end-to-end with mocked WinRT modules (cross-platform)."""
        state: dict[str, object] = {
            "chars": {},
            "adv_params": None,
            "notified_buffers": [],
            "stopped": False,
        }

        class _BtErr:
            SUCCESS = 0

        class _AdvStatus:
            CREATED = 0
            STOPPED = 1
            STARTED = 2
            STARTED_WITHOUT_ALL_ADVERTISEMENT_DATA = 4

        class _CommStatus:
            SUCCESS = 0

        class _CharProps:
            READ = 0x02
            WRITE = 0x08
            NOTIFY = 0x10

        class _ProtLevel:
            PLAIN = 0
            ENCRYPTION_REQUIRED = 2

        class _WriteOpt:
            WRITE_WITH_RESPONSE = 0
            WRITE_WITHOUT_RESPONSE = 1

        class _FakeBuffer:
            def __init__(self, data: bytes) -> None:
                self.data = bytes(data)

        class _DataWriter:
            def __init__(self) -> None:
                self._buf = bytearray()

            def write_bytes(self, data: bytes) -> None:
                self._buf.extend(data)

            def detach_buffer(self) -> _FakeBuffer:
                return _FakeBuffer(bytes(self._buf))

        class _DataReader:
            def __init__(self, data: bytes) -> None:
                self._data = bytes(data)
                self.unconsumed_buffer_length = len(self._data)

            @staticmethod
            def from_buffer(buf: _FakeBuffer) -> _DataReader:
                return _DataReader(buf.data)

            def read_bytes(self, out_arr: bytearray) -> None:
                out_arr[:] = self._data[: len(out_arr)]
                self.unconsumed_buffer_length = 0

        class _Deferral:
            def __init__(self) -> None:
                self.completed = False

            def complete(self) -> None:
                self.completed = True

        class _ReadReq:
            def __init__(self) -> None:
                self.response: bytes | None = None

            def respond_with_value(self, buf: _FakeBuffer) -> None:
                self.response = buf.data

        class _WriteReq:
            def __init__(self, raw: bytes) -> None:
                self.value = _FakeBuffer(raw)
                self.option = _WriteOpt.WRITE_WITH_RESPONSE
                self.responded = False
                self.proto_err: int | None = None

            def respond(self) -> None:
                self.responded = True

            def respond_with_protocol_error(self, code: int) -> None:
                self.proto_err = code

        class _EventArgs:
            def __init__(self, req: object) -> None:
                self._req = req
                self.deferral = _Deferral()

            def get_deferral(self) -> _Deferral:
                return self.deferral

            async def get_request_async(self) -> object:
                return self._req

        class _CharParams:
            def __init__(self) -> None:
                self.characteristic_properties = 0
                self.read_protection_level = _ProtLevel.PLAIN
                self.write_protection_level = _ProtLevel.PLAIN
                self.user_description = ""

        class _NotifyRes:
            status = _CommStatus.SUCCESS

        class _LocalChar:
            def __init__(self, u: uuid_mod.UUID, params: _CharParams) -> None:
                self.uuid = u
                self.params = params
                self.subscribed_clients: list[object] = []
                self.read_cb = None
                self.write_cb = None
                self.sub_cb = None

            def add_read_requested(self, cb: object) -> int:
                self.read_cb = cb
                return 1

            def remove_read_requested(self, _tok: int) -> None:
                self.read_cb = None

            def add_write_requested(self, cb: object) -> int:
                self.write_cb = cb
                return 2

            def remove_write_requested(self, _tok: int) -> None:
                self.write_cb = None

            def add_subscribed_clients_changed(self, cb: object) -> int:
                self.sub_cb = cb
                return 3

            def remove_subscribed_clients_changed(self, _tok: int) -> None:
                self.sub_cb = None

            async def notify_value_async(self, buf: _FakeBuffer) -> list[_NotifyRes]:
                state["notified_buffers"].append(buf.data)  # type: ignore[union-attr]
                return [_NotifyRes() for _ in self.subscribed_clients]

        class _LocalCharRes:
            def __init__(self, ch: _LocalChar) -> None:
                self.error = _BtErr.SUCCESS
                self.characteristic = ch

        class _LocalService:
            async def create_characteristic_async(self, u: uuid_mod.UUID, params: _CharParams) -> _LocalCharRes:
                ch = _LocalChar(u, params)
                state["chars"][str(u).lower()] = ch  # type: ignore[index]
                return _LocalCharRes(ch)

        class _AdvParams:
            def __init__(self) -> None:
                self.is_connectable = False
                self.is_discoverable = False

        class _Provider:
            def __init__(self) -> None:
                self.service = _LocalService()
                self.advertisement_status = _AdvStatus.CREATED

            def start_advertising_with_parameters(self, params: _AdvParams) -> None:
                state["adv_params"] = params
                self.advertisement_status = _AdvStatus.STARTED

            def stop_advertising(self) -> None:
                state["stopped"] = True
                self.advertisement_status = _AdvStatus.STOPPED

            @staticmethod
            async def create_async(u: uuid_mod.UUID) -> object:
                assert str(u).lower() == ble_peer.DEFAULT_SVC_UUID
                res = types.SimpleNamespace(error=_BtErr.SUCCESS, service_provider=_Provider())
                return res

        class _BtAdapter:
            is_low_energy_supported = True
            is_peripheral_role_supported = True

            @staticmethod
            async def get_default_async() -> _BtAdapter:
                return _BtAdapter()

        m_winrt = types.ModuleType("winrt")
        m_win = types.ModuleType("winrt.windows")
        m_dev = types.ModuleType("winrt.windows.devices")
        m_bt = types.ModuleType("winrt.windows.devices.bluetooth")
        m_gatt = types.ModuleType("winrt.windows.devices.bluetooth.genericattributeprofile")
        m_stor = types.ModuleType("winrt.windows.storage")
        m_streams = types.ModuleType("winrt.windows.storage.streams")
        m_bt.BluetoothAdapter = _BtAdapter  # type: ignore[attr-defined]
        m_bt.BluetoothError = _BtErr  # type: ignore[attr-defined]
        m_gatt.GattServiceProvider = _Provider  # type: ignore[attr-defined]
        m_gatt.GattServiceProviderAdvertisingParameters = _AdvParams  # type: ignore[attr-defined]
        m_gatt.GattServiceProviderAdvertisementStatus = _AdvStatus  # type: ignore[attr-defined]
        m_gatt.GattLocalCharacteristicParameters = _CharParams  # type: ignore[attr-defined]
        m_gatt.GattCharacteristicProperties = _CharProps  # type: ignore[attr-defined]
        m_gatt.GattProtectionLevel = _ProtLevel  # type: ignore[attr-defined]
        m_gatt.GattWriteOption = _WriteOpt  # type: ignore[attr-defined]
        m_gatt.GattCommunicationStatus = _CommStatus  # type: ignore[attr-defined]
        m_streams.DataWriter = _DataWriter  # type: ignore[attr-defined]
        m_streams.DataReader = _DataReader  # type: ignore[attr-defined]
        fake_mods = {
            "winrt": m_winrt,
            "winrt.windows": m_win,
            "winrt.windows.devices": m_dev,
            "winrt.windows.devices.bluetooth": m_bt,
            "winrt.windows.devices.bluetooth.genericattributeprofile": m_gatt,
            "winrt.windows.storage": m_stor,
            "winrt.windows.storage.streams": m_streams,
        }

        async def _drive() -> ble_peer.BlePeripheralReport:
            adapter = ble_peer.WinRtBlePeripheralAdapter()
            ready = threading.Event()
            stop = threading.Event()

            async def _sim_winrt_callbacks() -> None:
                while not ready.is_set():
                    await asyncio.sleep(0.01)
                echo_ch = state["chars"][ble_peer.DEFAULT_ECHO_UUID]  # type: ignore[index]
                status_ch = state["chars"][ble_peer.DEFAULT_STATUS_UUID]  # type: ignore[index]
                self.assertEqual(echo_ch.params.read_protection_level, _ProtLevel.ENCRYPTION_REQUIRED)
                self.assertEqual(echo_ch.params.write_protection_level, _ProtLevel.ENCRYPTION_REQUIRED)
                self.assertEqual(status_ch.params.read_protection_level, _ProtLevel.ENCRYPTION_REQUIRED)
                self.assertTrue(state["adv_params"].is_connectable)  # type: ignore[union-attr]
                self.assertTrue(state["adv_params"].is_discoverable)  # type: ignore[union-attr]

                # Subscribe 1 client
                echo_ch.subscribed_clients = [object()]
                echo_ch.sub_cb(echo_ch, None)

                # STATUS read
                st_req = _ReadReq()
                st_args = _EventArgs(st_req)
                status_ch.read_cb(status_ch, st_args)
                for _ in range(50):
                    if st_args.deferral.completed:
                        break
                    await asyncio.sleep(0.005)
                self.assertEqual(st_req.response, b"host-winrt-periph sec=enc")

                # ECHO write (FGECHO -> FGACK via Notify + updated Read value)
                sent = ble_peer.build_echo_payload(1, nonce="winrt")
                w_req = _WriteReq(sent)
                w_args = _EventArgs(w_req)
                echo_ch.write_cb(echo_ch, w_args)
                for _ in range(50):
                    if w_args.deferral.completed:
                        break
                    await asyncio.sleep(0.005)
                self.assertTrue(w_req.responded)
                self.assertEqual(len(state["notified_buffers"]), 1)  # type: ignore[arg-type]
                ok_n, why_n = ble_peer.verify_echo_payload(sent, state["notified_buffers"][0])  # type: ignore[index]
                self.assertTrue(ok_n, why_n)

                # ECHO read back
                r_req = _ReadReq()
                r_args = _EventArgs(r_req)
                echo_ch.read_cb(echo_ch, r_args)
                for _ in range(50):
                    if r_args.deferral.completed:
                        break
                    await asyncio.sleep(0.005)
                self.assertIsNotNone(r_req.response)
                ok_r, why_r = ble_peer.verify_echo_payload(sent, r_req.response or b"")
                self.assertTrue(ok_r, why_r)
                stop.set()

            driver_task = asyncio.create_task(_sim_winrt_callbacks())
            rep = await ble_peer.run_ble_gatt_peripheral(
                adapter,
                duration_s=3.0,
                expect_rounds=1,
                ready_event=ready,
                stop_event=stop,
                poll_interval_s=0.01,
            )
            await driver_task
            return rep

        with mock.patch.object(ble_peer.sys, "platform", "win32"), mock.patch.dict(sys.modules, fake_mods):
            rep = asyncio.run(_drive())

        self.assertEqual(rep.status, ble_peer.STATUS_PASS, rep.failures)
        self.assertTrue(rep.passed)
        self.assertEqual(rep.backend, "winrt")
        self.assertTrue(rep.advertising_started)
        self.assertTrue(rep.advertising_stopped)
        self.assertTrue(state["stopped"])
        self.assertEqual(rep.writes, 1)
        self.assertEqual(rep.notifies, 1)
        self.assertEqual(rep.echo_reads, 1)
        self.assertEqual(rep.status_reads, 1)
        self.assertEqual(rep.crc_err, 0)
        self.assertTrue(rep.integrity_ok)


class TestWifiSoftapPeerDriver(unittest.TestCase):
    """Unit tests for tools/wifi_softap_peer_test.py (loopback & mock sockets)."""

    def test_real_loopback_udp_and_tcp_fgecho_with_stop_verification(self) -> None:
        for proto in ("udp", "tcp"):
            with wifi_peer.LocalEchoServer(proto=proto) as srv:
                rep = wifi_peer.run_wifi_client_exchange(
                    host=srv.host,
                    port=srv.port,
                    proto=proto,
                    packets=5,
                    verify_stop=True,
                    on_stop_server=srv.stop,
                )
                self.assertEqual(rep.status, wifi_peer.STATUS_PASS, rep.failures)
                self.assertTrue(rep.bidirectional_verified)
                self.assertEqual(rep.packets_tx, 5)
                self.assertEqual(rep.packets_rx, 5)
                self.assertEqual(rep.integrity_errors, 0)
                self.assertTrue(rep.clean_disconnect)
                self.assertTrue(rep.endpoint_stopped_confirmed)
                self.assertIn("WIFI_PEER_CHECK status=PASS", rep.to_transcript_line())

    def test_corrupt_loopback_server_fails_integrity(self) -> None:
        with wifi_peer.LocalEchoServer(proto="udp", corrupt=True) as srv:
            rep = wifi_peer.run_wifi_client_exchange(host=srv.host, port=srv.port, proto="udp", packets=3)
            self.assertEqual(rep.status, wifi_peer.STATUS_FAIL)
            self.assertFalse(rep.bidirectional_verified)
            self.assertEqual(rep.integrity_errors, 3)

    def test_sta_peer_echo_server_handles_valid_and_bad_crc(self) -> None:
        for proto in ("udp", "tcp"):
            ready = threading.Event()
            bound_port = [0]
            result: list[wifi_peer.WifiPeerReport] = []

            def _srv() -> None:
                rep = wifi_peer.run_sta_peer_echo_server(
                    bind_host="127.0.0.1",
                    port=0,
                    proto=proto,
                    expected_packets=2,
                    serve_timeout_s=3.0,
                    on_ready=lambda p: (bound_port.__setitem__(0, p), ready.set()),
                )
                result.append(rep)

            t = threading.Thread(target=_srv, daemon=True)
            t.start()
            self.assertTrue(ready.wait(timeout=2.0))
            cli = wifi_peer.run_wifi_client_exchange(
                host="127.0.0.1", port=bound_port[0], proto=proto, role="sta-client", packets=2
            )
            t.join(timeout=3.0)
            self.assertTrue(cli.passed, cli.failures)
            self.assertTrue(result[0].passed, result[0].failures)
            self.assertTrue(result[0].bidirectional_verified)

        ok, reply, why = wifi_peer.format_fgecho_reply(b"FGECHO seq=7 crc=00000000 data=hello\n", 1)
        self.assertFalse(ok)
        self.assertIn(b"FGNACK seq=7 err=crc", reply)
        self.assertIn("crc_mismatch", why)

    def test_mock_socket_partial_tcp_chunks_and_unreachable_peer(self) -> None:
        class _ChunkedTcpSock:
            def __init__(self) -> None:
                self._buf = bytearray()
                self.closed = False
                self.rx_count = 0

            def settimeout(self, _t: float) -> None:
                pass

            def connect(self, _addr: tuple[str, int]) -> None:
                pass

            def sendall(self, data: bytes) -> None:
                self.rx_count += 1
                _, reply, _ = wifi_peer.format_fgecho_reply(data, self.rx_count)
                self._buf.extend(reply)

            def recv(self, n: int) -> bytes:
                # Return 3 bytes at a time to verify partial-read assembly.
                k = min(3, n, len(self._buf))
                out = bytes(self._buf[:k])
                del self._buf[:k]
                return out

            def shutdown(self, _how: int) -> None:
                pass

            def close(self) -> None:
                self.closed = True

        rep = wifi_peer.run_wifi_client_exchange(
            host="192.168.4.1",
            port=3333,
            proto="tcp",
            packets=3,
            socket_factory=lambda _f, _t: _ChunkedTcpSock(),
        )
        self.assertTrue(rep.passed, rep.failures)
        self.assertEqual(rep.packets_rx, 3)

        class _RefusedSock:
            def settimeout(self, _t: float) -> None:
                pass

            def connect(self, _addr: tuple[str, int]) -> None:
                raise ConnectionRefusedError("refused")

            def close(self) -> None:
                pass

        rep_refused = wifi_peer.run_wifi_client_exchange(
            host="192.168.4.1",
            port=3333,
            proto="tcp",
            packets=2,
            socket_factory=lambda _f, _t: _RefusedSock(),
        )
        self.assertEqual(rep_refused.status, wifi_peer.STATUS_BLOCKED_NO_PEER)
        self.assertFalse(rep_refused.passed)
        self.assertEqual(wifi_peer.sanitize_host_for_report("8.8.8.8"), "<redacted_ip>")


class TestRc1EnduranceRunnerAndGrader(unittest.TestCase):
    """RC3 / TX-E passive vs mixed endurance runner & strict non-relaxing grader tests."""

    def test_full_60min_passive_endurance_passes_and_never_claims_mixed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "passive_60m"
            dummy_s3 = Path(tmp) / "Firmware.bin"
            dummy_s3.write_bytes(b"s3-rc1-1-image")
            clock = _VirtualClock(step_s=10.0)
            sim = rc1.FakeRadioSerial(profile="public_unified", heap_int_min=61800, clock_fn=clock.peek)
            ev = endur.run_endurance_on_serial(
                sim,
                mode="passive",
                duration_s=3600.0,
                min_transitions=100,
                out_dir=out_dir,
                s3_bin=dummy_s3,
                clock_fn=clock,
            )
            self.assertTrue(ev.passed, ev.failures)
            self.assertEqual(ev.verdict, "PASS")
            self.assertEqual(ev.qualification_kind, "PASSIVE_60MIN_QUALIFIED")
            self.assertTrue(ev.session_complete)
            self.assertTrue(ev.full_60min_qualified)
            self.assertFalse(ev.mixed_tx_qualified)
            self.assertTrue(ev.checks["no_unanswered_commands"])
            self.assertTrue(ev.checks["s3_uptime_covered"])
            self.assertTrue(ev.checks["final_probe_answered"])
            self.assertTrue(ev.checks["no_watchdog_resets"])
            self.assertTrue(ev.checks["rf_uncertain_never_set"])
            self.assertTrue(ev.checks["observations_present"])
            self.assertEqual(ev.metrics["unanswered_cmd_count"], 0)
            self.assertEqual(ev.metrics["max_consecutive_unanswered"], 0)
            self.assertEqual(ev.metrics["s3_uptime_required_s"], 3600.0)
            self.assertGreaterEqual(ev.metrics["s3_uptime_delta_s"], 3600.0)
            self.assertGreaterEqual(ev.metrics["elapsed_s"], 3600.0)
            self.assertTrue(ev.metrics["final_probe_answered"])
            self.assertTrue(ev.metrics["tx_always_disarmed"])
            self.assertEqual(ev.metrics["tx_ops_admitted"], 0)
            self.assertGreaterEqual(ev.metrics["actual_cross_service_transitions"], 100)
            self.assertGreaterEqual(ev.metrics["heap_int_min_floor"], 60000)

            self.assertTrue((out_dir / "endurance_raw.jsonl").is_file())
            self.assertTrue((out_dir / "endurance_summary.json").is_file())
            self.assertTrue((out_dir / "endurance_report.md").is_file())
            self.assertIsNotNone(ev.artifacts["raw_jsonl_sha256"])
            self.assertIsNotNone(ev.artifacts["s3_firmware_sha256"])

            # Refusing to relabel the passive raw JSONL as mixed-TX!
            events = endur.load_endurance_jsonl(out_dir / "endurance_raw.jsonl")
            ev_relabel = endur.evaluate_endurance_events(events, mode="mixed", target_duration_s=3600.0, min_transitions=100)
            self.assertFalse(ev_relabel.passed)
            self.assertFalse(ev_relabel.checks["mode_matches_recording"])
            self.assertFalse(ev_relabel.checks["mixed_has_admitted_wifi_tx"])
            self.assertFalse(ev_relabel.checks["mixed_has_admitted_ble_tx"])

    def test_full_60min_mixed_endurance_with_peer_hooks_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "mixed_60m"
            clock = _VirtualClock(step_s=8.0)
            sim = rc1.FakeRadioSerial(
                profile="public_unified",
                heap_int_min=61500,
                ble_peer_connected=True,
                wifi_peer_connected=True,
                clock_fn=clock.peek,
            )

            def _mock_ble() -> str:
                m = ble_peer.MockBleAdapter()
                return ble_peer.run_ble_gatt_peer_test_sync(m, rounds=1, check_stop_rescan=False).to_transcript_line()

            def _mock_wifi() -> str:
                return (
                    "WIFI_PEER_CHECK status=PASS ok=1 bidi=1 role=softap-client proto=udp "
                    "connected=1 tx_pkts=3 rx_pkts=3 tx_bytes=120 rx_bytes=120 "
                    "integrity_ok=1 integrity_errors=0 clean_disconnect=1 stopped=1"
                )

            ev = endur.run_endurance_on_serial(
                sim,
                mode="mixed",
                duration_s=3600.0,
                min_transitions=100,
                out_dir=out_dir,
                ble_peer_hook=_mock_ble,
                wifi_peer_hook=_mock_wifi,
                clock_fn=clock,
            )
            self.assertTrue(ev.passed, ev.failures)
            self.assertEqual(ev.verdict, "PASS")
            self.assertEqual(ev.qualification_kind, "MIXED_60MIN_QUALIFIED")
            self.assertTrue(ev.full_60min_qualified)
            self.assertTrue(ev.mixed_tx_qualified)
            self.assertEqual(ev.metrics["s3_uptime_required_s"], 3600.0)
            self.assertGreaterEqual(ev.metrics["s3_uptime_delta_s"], 3600.0)
            self.assertGreaterEqual(ev.metrics["elapsed_s"], 3600.0)
            self.assertTrue(ev.checks["no_watchdog_resets"])
            self.assertTrue(ev.checks["rf_uncertain_never_set"])
            self.assertTrue(ev.checks["observations_present"])
            self.assertGreaterEqual(ev.metrics["actual_cross_service_transitions"], 100)
            self.assertGreaterEqual(ev.metrics["wifi_tx_ops_admitted"], 1)
            self.assertGreaterEqual(ev.metrics["ble_tx_ops_admitted"], 1)
            self.assertEqual(ev.metrics["sdr_tx_admitted"], 0)
            self.assertGreaterEqual(ev.metrics["ble_peer_bidi_passes"], 1)
            self.assertGreaterEqual(ev.metrics["wifi_peer_bidi_passes"], 1)

            # Grading a mixed run as passive MUST FAIL!
            events = endur.load_endurance_jsonl(out_dir / "endurance_raw.jsonl")
            ev_as_passive = endur.evaluate_endurance_events(events, mode="passive", target_duration_s=3600.0, min_transitions=100)
            self.assertFalse(ev_as_passive.passed)
            self.assertFalse(ev_as_passive.checks["tx_always_disarmed"])

            # Verify no passphrases or MACs leaked into raw JSONL or Markdown report
            raw_text = (out_dir / "endurance_raw.jsonl").read_text(encoding="utf-8")
            md_text = (out_dir / "endurance_report.md").read_text(encoding="utf-8")
            self.assertNotIn("LabTest1234", raw_text)
            self.assertNotIn("FG-LAB-ENDUR", raw_text)
            self.assertIn("MIXED_60MIN_QUALIFIED", md_text)

    def test_hard_gates_never_relaxed_heap_transitions_repeats_rejections_and_incomplete(self) -> None:
        # 1. Refusing to relax 60,000 B floor via parameter
        with self.assertRaises(ValueError):
            endur.evaluate_endurance_events([], mode="passive", heap_min_floor=59999)

        # 2. Heap floor at 59,999 B MUST FAIL
        with tempfile.TemporaryDirectory() as tmp:
            clock_low = _VirtualClock(step_s=15.0)
            sim_low_heap = rc1.FakeRadioSerial(profile="public_unified", heap_int_min=59999, clock_fn=clock_low.peek)
            ev_low = endur.run_endurance_on_serial(
                sim_low_heap,
                mode="passive",
                duration_s=3600.0,
                min_transitions=100,
                out_dir=Path(tmp) / "low_heap",
                clock_fn=clock_low,
            )
            self.assertFalse(ev_low.passed)
            self.assertFalse(ev_low.checks["heap_int_min_floor_60k"])
            self.assertEqual(ev_low.metrics["heap_int_min_floor"], 59999)

        # 3. Same-service repeats, rejections, and retries MUST NOT count as cross-service transitions!
        events: list[dict[str, object]] = [
            {"kind": "session_start", "mono_s": 0.0, "mode": "passive", "git_commit": "abc123"},
            {"kind": "cmd", "mono_s": 1.0, "phase": "passive", "retry": False, "lines": [
                "UINFO fw=unified-rc1-1 profile=public_unified boot_id=11223344 guard_ok=1",
                "UMEM iram_margin=99000 bss_margin=56000 heap_int_free=126000 heap_int_min=62000 heap_int_largest=48000 stack_hwm=2048 guard_ok=1",
                "USTATUS owner=IDLE fault_count=0 uart_overflows=0 obs_drops=0 guard_ok=1",
                "UTX_STATUS armed=0 scope=none rf_owner=IDLE",
            ]},
        ]
        # 120 same-service UWIFI repeats + 50 rejected UBLE attempts + 30 retries => ONLY 2 real transitions (wifi->sdr->ble)!
        for i in range(120):
            events.append({"kind": "cmd", "mono_s": 10.0 + i, "phase": "passive", "retry": (i < 30), "lines": [
                "UWIFI ok=1 channel=6 ms=200 frames=5 guard_ok=1",
            ]})
        for i in range(50):
            events.append({"kind": "cmd", "mono_s": 200.0 + i, "phase": "passive", "retry": False, "lines": [
                "UBLE ok=0 guard_ok=1 err=259",
            ]})
        events.extend([
            {"kind": "cmd", "mono_s": 300.0, "phase": "passive", "retry": False, "lines": ["USDR ok=1 freq=2437 samples=4096 guard_ok=1"]},
            {"kind": "cmd", "mono_s": 310.0, "phase": "passive", "retry": False, "lines": ["UBLE ok=1 ms=300 adv=4 guard_ok=1"]},
            {"kind": "cmd", "mono_s": 320.0, "phase": "passive", "retry": False, "lines": ["UCSI ok=1 frames=10 ramp_detected=0 guard_ok=1"]},
            {"kind": "session_end", "mono_s": 3605.0, "elapsed_s": 3605.0, "completed_cycles": 120, "complete": True},
        ])
        ev_tr = endur.evaluate_endurance_events(events, mode="passive", target_duration_s=3600.0, min_transitions=100)
        self.assertFalse(ev_tr.passed)
        self.assertFalse(ev_tr.checks["cross_service_transitions_met"])
        self.assertEqual(ev_tr.metrics["actual_cross_service_transitions"], 3)  # wifi->sdr, sdr->ble, ble->csi
        self.assertEqual(ev_tr.metrics["same_service_repeats"], 119)
        self.assertEqual(ev_tr.metrics["rejected_operations"], 50)
        self.assertEqual(ev_tr.metrics["retries"], 30)

        # 4. Missing session_end => INCOMPLETE
        ev_inc = endur.evaluate_endurance_events(events[:-1], mode="passive", target_duration_s=100.0, min_transitions=1)
        self.assertFalse(ev_inc.session_complete)
        self.assertEqual(ev_inc.verdict, "INCOMPLETE")
        self.assertFalse(ev_inc.passed)

        # 5. Short smoke run passes smoke but NEVER claims 60-min qualification
        with tempfile.TemporaryDirectory() as tmp:
            clock_smoke = _VirtualClock(step_s=2.0)
            sim_smoke = rc1.FakeRadioSerial(profile="public_unified", heap_int_min=62000, clock_fn=clock_smoke.peek)
            ev_smoke = endur.run_endurance_on_serial(
                sim_smoke,
                mode="passive",
                duration_s=60.0,
                min_transitions=4,
                out_dir=Path(tmp) / "smoke",
                clock_fn=clock_smoke,
            )
            self.assertTrue(ev_smoke.passed, ev_smoke.failures)
            self.assertEqual(ev_smoke.verdict, "PASS_SMOKE_ONLY")
            self.assertFalse(ev_smoke.full_60min_qualified)

    def test_reboot_ramp_obs_drop_uart_overflow_and_heap_leak_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Reboot (boot_id changes)
            clk_rb = _VirtualClock(step_s=5.0)
            sim_rb = rc1.FakeRadioSerial(profile="public_unified", inject_reboot_after_cmds=10, clock_fn=clk_rb.peek)
            ev_rb = endur.run_endurance_on_serial(
                sim_rb, mode="passive", duration_s=60.0, min_transitions=4, out_dir=Path(tmp) / "rb", clock_fn=clk_rb
            )
            self.assertFalse(ev_rb.passed)
            self.assertFalse(ev_rb.checks["single_boot_id"])

            # CSI ramp
            clk_ramp = _VirtualClock(step_s=5.0)
            sim_ramp = rc1.FakeRadioSerial(profile="public_unified", inject_csi_ramp=True, clock_fn=clk_ramp.peek)
            ev_ramp = endur.run_endurance_on_serial(
                sim_ramp, mode="passive", duration_s=60.0, min_transitions=4, out_dir=Path(tmp) / "ramp", clock_fn=clk_ramp
            )
            self.assertFalse(ev_ramp.passed)
            self.assertFalse(ev_ramp.checks["zero_csi_ramps"])

            # Observation ring drop
            clk_obs = _VirtualClock(step_s=5.0)
            sim_obs = rc1.FakeRadioSerial(profile="public_unified", inject_obs_drops=2, clock_fn=clk_obs.peek)
            ev_obs = endur.run_endurance_on_serial(
                sim_obs, mode="passive", duration_s=60.0, min_transitions=4, out_dir=Path(tmp) / "obs", clock_fn=clk_obs
            )
            self.assertFalse(ev_obs.passed)
            self.assertFalse(ev_obs.checks["zero_obs_drops"])

            # Heap leak
            clk_leak = _VirtualClock(step_s=5.0)
            sim_leak = rc1.FakeRadioSerial(profile="public_unified", inject_heap_leak_per_cmd=500, clock_fn=clk_leak.peek)
            ev_leak = endur.run_endurance_on_serial(
                sim_leak, mode="passive", duration_s=60.0, min_transitions=4, out_dir=Path(tmp) / "leak", clock_fn=clk_leak
            )
            self.assertFalse(ev_leak.passed)
            self.assertFalse(ev_leak.checks["heap_net_delta_bounded"])

            # In-soak UART overflow in offline log (baseline starts at 0, later USTATUS jumps to 3 => delta=3)
            raw_lines = (Path(tmp) / "obs" / "endurance_raw.jsonl").read_text(encoding="utf-8").splitlines()
            mutated_lines: list[str] = []
            saw_baseline_ustatus = False
            for line in raw_lines:
                clean = line.replace("obs_drops=2", "obs_drops=0")
                if "uart_overflows=0" in clean:
                    if not saw_baseline_ustatus:
                        saw_baseline_ustatus = True
                    else:
                        clean = clean.replace("uart_overflows=0", "uart_overflows=3")
                mutated_lines.append(clean)
            ovf_path = Path(tmp) / "ovf.jsonl"
            ovf_path.write_text("\n".join(mutated_lines) + "\n", encoding="utf-8")
            ev_ovf = endur.evaluate_endurance_events(
                endur.load_endurance_jsonl(ovf_path), mode="passive", target_duration_s=60.0, min_transitions=4
            )
            self.assertFalse(ev_ovf.passed)
            self.assertFalse(ev_ovf.checks["zero_transport_errors"])
            self.assertEqual(ev_ovf.metrics["uart_overflows_start"], 0)
            self.assertEqual(ev_ovf.metrics["uart_overflows_end"], 3)
            self.assertEqual(ev_ovf.metrics["uart_overflows_delta"], 3)

            # CLI --mock-serial smoke check for mixed mode with peer hooks
            cli_out = Path(tmp) / "cli_mixed"
            rc = endur.main(
                [
                    "--mode",
                    "mixed",
                    "--mock-serial",
                    "--ble-peer",
                    "--wifi-peer",
                    "--duration-s",
                    "3600",
                    "--out-dir",
                    str(cli_out),
                ]
            )
            self.assertEqual(rc, 0)
            cli_summary = json.loads((cli_out / "endurance_summary.json").read_text(encoding="utf-8"))
            self.assertTrue(cli_summary["mixed_tx_qualified"])
            self.assertGreaterEqual(cli_summary["metrics"]["actual_cross_service_transitions"], 100)

    def test_bridge_open_junk_drain_and_uinfo_retry_before_seq1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "bridge_drain"
            # Simulates Phase 4b: pre-queued bridge junk + 2-byte stale RX buffer glitch
            # (produces UERR on first \r\n) + 1 missed initial UINFO probe (recovered on retry).
            clock_drain = _VirtualClock(step_s=2.0)
            sim = rc1.FakeRadioSerial(
                profile="public_unified",
                heap_int_min=76708,
                inject_pre_rx_junk=["[boot] stale cdc line"],
                inject_bridge_glitch_on_first_line=True,
                inject_uinfo_miss_count=1,
                clock_fn=clock_drain.peek,
            )
            sleeps: list[float] = []
            ev = endur.run_endurance_on_serial(
                sim,
                mode="passive",
                duration_s=60.0,
                min_transitions=4,
                out_dir=out_dir,
                clock_fn=clock_drain,
                sleep_fn=sleeps.append,
                bridge_drain_wait_s=0.15,
            )
            self.assertTrue(ev.passed, ev.failures)
            self.assertIn(0.15, sleeps)
            self.assertEqual(ev.metrics["rejected_operations"], 0)
            self.assertEqual(ev.metrics["parser_errors"], 0)
            self.assertEqual(ev.metrics["heap_int_min_session_kind"], "fresh_boot")
            self.assertTrue(ev.metrics["heap_int_min_fresh_boot"])

            events = endur.load_endurance_jsonl(out_dir / "endurance_raw.jsonl")
            start_evt = next(e for e in events if e.get("kind") == "session_start")
            self.assertTrue(start_evt["bridge_uinfo_ok"])
            self.assertEqual(start_evt["bridge_uinfo_attempts"], 2)
            self.assertGreaterEqual(start_evt["bridge_drained_lines"], 1)

            seq1_evt = next(e for e in events if e.get("kind") == "cmd" and e.get("seq") == 1)
            self.assertEqual(seq1_evt["cmd"], "UTX_DISARM")
            self.assertTrue(
                any(line.startswith("UTX_DISARM ok=1") for line in seq1_evt["lines"]),
                f"seq 1 hit glitch instead of clean UTX_DISARM: {seq1_evt['lines']}",
            )

    def test_preexisting_counters_delta_grading_catches_in_soak_faults_and_overflows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Pre-existing historical fault_count=2, uart_overflows=36, uptime_ms=420000
            # with ZERO new faults/overflows during the soak -> PASSES while honestly reporting raw start/end.
            clk_ok = _VirtualClock(step_s=2.0)
            sim_inherited = rc1.FakeRadioSerial(
                profile="public_unified",
                heap_int_min=61200,
                initial_fault_count=2,
                initial_uart_overflows=36,
                initial_uptime_ms=420000,
                clock_fn=clk_ok.peek,
            )
            out_ok = Path(tmp) / "inherited_clean"
            ev_ok = endur.run_endurance_on_serial(
                sim_inherited,
                mode="passive",
                duration_s=60.0,
                min_transitions=4,
                out_dir=out_ok,
                clock_fn=clk_ok,
            )
            self.assertTrue(ev_ok.passed, ev_ok.failures)
            self.assertEqual(ev_ok.metrics["fault_count_start"], 2)
            self.assertEqual(ev_ok.metrics["fault_count_end"], 2)
            self.assertEqual(ev_ok.metrics["fault_count_delta"], 0)
            self.assertEqual(ev_ok.metrics["uart_overflows_start"], 36)
            self.assertEqual(ev_ok.metrics["uart_overflows_end"], 36)
            self.assertEqual(ev_ok.metrics["uart_overflows_delta"], 0)
            self.assertEqual(ev_ok.metrics["heap_int_min_session_kind"], "inherited_boot_session")
            self.assertFalse(ev_ok.metrics["heap_int_min_fresh_boot"])
            self.assertGreaterEqual(ev_ok.metrics["uptime_ms_start"], 420000)

            md = (out_ok / "endurance_report.md").read_text(encoding="utf-8")
            self.assertIn("2 -> 2 (delta=0)", md)
            self.assertIn("36 -> 36 (delta=0)", md)
            self.assertIn("inherited_boot_session", md)

            # 2. In-soak fault on inherited boot (2 -> 3 => delta=1) MUST FAIL!
            clk_fault = _VirtualClock(step_s=2.0)
            sim_fault = rc1.FakeRadioSerial(
                profile="public_unified",
                heap_int_min=61200,
                initial_fault_count=2,
                initial_uart_overflows=36,
                initial_uptime_ms=420000,
                inject_fault_on_cmd=12,
                clock_fn=clk_fault.peek,
            )
            ev_fault = endur.run_endurance_on_serial(
                sim_fault,
                mode="passive",
                duration_s=60.0,
                min_transitions=4,
                out_dir=Path(tmp) / "inherited_in_soak_fault",
                clock_fn=clk_fault,
            )
            self.assertFalse(ev_fault.passed)
            self.assertFalse(ev_fault.checks["rf_owner_idle_and_zero_faults"])
            self.assertEqual(ev_fault.metrics["fault_count_start"], 2)
            self.assertEqual(ev_fault.metrics["fault_count_end"], 3)
            self.assertEqual(ev_fault.metrics["fault_count_delta"], 1)

            # 3. In-soak UART overflow on inherited boot (36 -> 37 => delta=1) MUST FAIL!
            clk_ovf = _VirtualClock(step_s=2.0)
            sim_ovf = rc1.FakeRadioSerial(
                profile="public_unified",
                heap_int_min=61200,
                initial_fault_count=2,
                initial_uart_overflows=36,
                initial_uptime_ms=420000,
                inject_uart_overflow_on_cmd=12,
                clock_fn=clk_ovf.peek,
            )
            ev_ovf = endur.run_endurance_on_serial(
                sim_ovf,
                mode="passive",
                duration_s=60.0,
                min_transitions=4,
                out_dir=Path(tmp) / "inherited_in_soak_ovf",
                clock_fn=clk_ovf,
            )
            self.assertFalse(ev_ovf.passed)
            self.assertFalse(ev_ovf.checks["zero_transport_errors"])
            self.assertEqual(ev_ovf.metrics["uart_overflows_start"], 36)
            self.assertEqual(ev_ovf.metrics["uart_overflows_end"], 37)
            self.assertEqual(ev_ovf.metrics["uart_overflows_delta"], 1)

            # 4. Inherited boot NEVER relaxes heap_int_min_floor >= 60000!
            clk_low = _VirtualClock(step_s=2.0)
            sim_low = rc1.FakeRadioSerial(
                profile="public_unified",
                heap_int_min=59999,
                initial_uptime_ms=420000,
                clock_fn=clk_low.peek,
            )
            ev_low = endur.run_endurance_on_serial(
                sim_low,
                mode="passive",
                duration_s=60.0,
                min_transitions=4,
                out_dir=Path(tmp) / "inherited_low_heap",
                clock_fn=clk_low,
            )
            self.assertFalse(ev_low.passed)
            self.assertFalse(ev_low.checks["heap_int_min_floor_60k"])
            self.assertEqual(ev_low.metrics["heap_int_min_session_kind"], "inherited_boot_session")

            # 5. Mid-soak reboot with post-reboot fault (2 -> 0 -> 1) MUST still yield delta=1!
            self.assertEqual(endur._counter_in_soak_delta([2, 2, 0, 1]), 1)
            self.assertEqual(endur._counter_in_soak_delta([2, 2, 3, 3]), 1)
            self.assertEqual(endur._counter_in_soak_delta([2, 2, 2]), 0)
            self.assertEqual(endur._counter_in_soak_delta([2]), 2)

    def _build_passive_hang_events(
        self,
        *,
        active_cycles: int = 271,
        extra_active_ops_before_hang: int = 4,
        unanswered_cmds_after_hang: int = 129,
        uptime_start_ms: int = 9385,
        uptime_end_ms: int = 3219989,
        hang_mono_s: float = 3215.439,
        end_mono_s: float = 3612.543,
        boot_id: str = "06ded3f1",
    ) -> list[dict[str, object]]:
        """Build a synthetic passive 60-min log matching the Phase 4A 53.6-min hang shape."""
        events: list[dict[str, object]] = [
            {
                "kind": "session_start",
                "mono_s": 0.0,
                "mode": "passive",
                "target_duration_s": 3600.0,
                "min_transitions": 100,
                "git_commit": "78dced9",
            }
        ]
        seq = 0

        def _add_cmd(phase: str, cmd: str, mono_s: float, lines: list[str]) -> None:
            nonlocal seq
            seq += 1
            events.append(
                {
                    "kind": "cmd",
                    "seq": seq,
                    "mono_s": round(mono_s, 3),
                    "phase": phase,
                    "cmd": cmd,
                    "retry": False,
                    "lines": lines,
                    "uart_drops": 0,
                    "uart_crc_err": 0,
                    "uart_seq_err": 0,
                    "parse_err": 0,
                }
            )

        # Baseline (6 cmds: seq 1..6)
        _add_cmd("baseline", "UTX_DISARM", 0.4, ["UTX_DISARM ok=1 rf_owner=IDLE tx_armed=0"])
        _add_cmd("baseline", "UINFO", 0.7, [f"UINFO fw=unified-rc1-1 profile=public_unified boot_id={boot_id} uptime_ms={uptime_start_ms}"])
        _add_cmd(
            "baseline",
            "UMEM",
            1.0,
            ["UMEM iram_margin=99072 bss_margin=57264 heap_int_free=127108 heap_int_min=127020 heap_int_largest=55296 stack_hwm=3464 guard_ok=1"],
        )
        _add_cmd(
            "baseline",
            "USTATUS",
            1.3,
            [f"USTATUS owner=IDLE lease_id=0 fault_count=0 uart_overflows=0 obs_drops=0 guard_ok=1 uptime_ms={uptime_start_ms + 564} tx_armed=0"],
        )
        _add_cmd("baseline", "UTX_STATUS", 1.6, ["UTX_STATUS armed=0 scope=none rf_owner=IDLE"])
        _add_cmd("baseline", "UTASK stats", 1.8, ["UTASK stats deadline_misses=0"])

        # Active cycles (10 cmds per cycle => 271 * 10 = 2710 cmds, seq 7..2716)
        span_ms = max(0, uptime_end_ms - uptime_start_ms)
        for cyc in range(1, active_cycles + 1):
            frac = cyc / max(1, active_cycles)
            cur_mono = 2.0 + (hang_mono_s - 6.0) * frac
            cur_up = uptime_start_ms + int(span_ms * frac)
            if cyc == active_cycles:
                cur_up = uptime_end_ms
            _add_cmd("passive", "UWIFI channel=6 ms=600", cur_mono - 3.0, ["UWIFI ok=1 channel=6 ms=600 frames=30 guard_ok=1"])
            _add_cmd("passive", "USDR freq=2437 samples=4096 rate=80 gain=auto", cur_mono - 2.5, ["USDR ok=1 freq=2437 samples=4096 guard_ok=1"])
            _add_cmd("passive", "UBLE ms=600", cur_mono - 2.0, ["UBLE ok=1 ms=600 adv=25 guard_ok=1"])
            _add_cmd("passive", "UCSI channel=6 ms=1200", cur_mono - 1.5, ["UCSI ok=1 frames=12 amp_mean_x100=1100 amp_std_x100=500 ramp_detected=0 guard_ok=1"])
            _add_cmd("passive", "USCHED policy=rr budget_ms=6000 profile=4service", cur_mono - 0.5, ["USCHED ok=1 steps=20 misses=0 ramp_hits=0 guard_ok=1"])
            _add_cmd("passive", "UINFO", cur_mono - 0.3, [f"UINFO fw=unified-rc1-1 profile=public_unified boot_id={boot_id} uptime_ms={max(uptime_start_ms, cur_up - 500)}"])
            _add_cmd(
                "passive",
                "UMEM",
                cur_mono - 0.2,
                ["UMEM iram_margin=99072 bss_margin=57264 heap_int_free=126496 heap_int_min=80428 heap_int_largest=55296 stack_hwm=1960 guard_ok=1"],
            )
            _add_cmd(
                "passive",
                "USTATUS",
                cur_mono - 0.1,
                [f"USTATUS owner=IDLE fault_count=0 uart_overflows=0 obs_drops=0 guard_ok=1 uptime_ms={cur_up} tx_armed=0"],
            )
            _add_cmd("passive", "UTX_STATUS", cur_mono - 0.05, ["UTX_STATUS armed=0 scope=none rf_owner=IDLE"])
            _add_cmd("passive", "UTASK stats", cur_mono, ["UTASK stats deadline_misses=0"])
            events.append({"kind": "checkpoint", "cycle": cyc, "mono_s": round(cur_mono, 3)})

        # Final 4 answered passive commands of cycle 272 (seq 2717..2720) before USCHED hangs at seq 2721
        extra_ops = [
            ("UWIFI channel=6 ms=600", ["UWIFI ok=1 channel=6 ms=600 frames=32 guard_ok=1"]),
            ("USDR freq=2437 samples=4096 rate=80 gain=auto", ["USDR ok=1 freq=2437 samples=4096 guard_ok=1"]),
            ("UBLE ms=600", ["UBLE ok=1 ms=600 adv=28 guard_ok=1"]),
            ("UCSI channel=6 ms=1200", ["UCSI ok=1 frames=10 amp_mean_x100=1100 amp_std_x100=500 ramp_detected=0 guard_ok=1"]),
        ]
        for idx, (cmd_txt, resp) in enumerate(extra_ops[:extra_active_ops_before_hang], start=1):
            _add_cmd("passive", cmd_txt, hang_mono_s - 4.0 + idx, resp)

        # Unanswered commands after hang (e.g. 129 empty-line commands: seq 2721..2849, last 3 in teardown)
        dead_cycle_cmds = [
            "USCHED policy=rr budget_ms=6000 profile=4service",
            "UINFO",
            "UMEM",
            "USTATUS",
            "UTX_STATUS",
            "UTASK stats",
            "UWIFI channel=6 ms=600",
            "USDR freq=2437 samples=4096 rate=80 gain=auto",
            "UBLE ms=600",
            "UCSI channel=6 ms=1200",
        ]
        teardown_cmds = ["UTX_DISARM", "USTATUS", "UTX_STATUS"]
        dead_body = max(0, unanswered_cmds_after_hang - len(teardown_cmds))
        dead_span = max(1.0, end_mono_s - hang_mono_s)
        for j in range(dead_body):
            t_dead = hang_mono_s + dead_span * ((j + 1) / max(1, unanswered_cmds_after_hang))
            _add_cmd("passive", dead_cycle_cmds[j % len(dead_cycle_cmds)], t_dead, [])
        for k, td_cmd in enumerate(teardown_cmds[:unanswered_cmds_after_hang], start=1):
            t_dead = end_mono_s - (len(teardown_cmds) - k) * 1.5
            _add_cmd("teardown", td_cmd, t_dead, [])

        events.append(
            {
                "kind": "session_end",
                "mono_s": round(end_mono_s, 3),
                "elapsed_s": round(end_mono_s, 3),
                "completed_cycles": active_cycles + 13,
                "complete": True,
                "stop_reason": "target_duration_reached",
            }
        )
        return events

    def test_phase4a_53min_hang_with_empty_lines_fails_closed(self) -> None:
        """Regression test for Phase 4A live hang: 2720 valid cmds then 129 empty lines to 3612s MUST FAIL."""
        events = self._build_passive_hang_events(
            active_cycles=271,
            extra_active_ops_before_hang=4,
            unanswered_cmds_after_hang=129,
            uptime_start_ms=9385,
            uptime_end_ms=3219989,
            hang_mono_s=3215.439,
            end_mono_s=3612.543,
            boot_id="06ded3f1",
        )
        ev = endur.evaluate_endurance_events(
            events,
            mode="passive",
            target_duration_s=3600.0,
            min_transitions=100,
        )
        self.assertFalse(ev.passed)
        self.assertEqual(ev.verdict, "FAIL")
        self.assertEqual(ev.qualification_kind, "FAIL")
        self.assertFalse(ev.full_60min_qualified)
        self.assertFalse(ev.checks["no_unanswered_commands"])
        self.assertFalse(ev.checks["s3_uptime_covered"])
        self.assertFalse(ev.checks["final_probe_answered"])
        self.assertFalse(ev.checks["duration_target_met"])
        self.assertFalse(ev.checks["observations_present"])
        self.assertEqual(ev.metrics["s3_uptime_required_s"], 3600.0)
        self.assertEqual(ev.metrics["total_cmd_count"], 2849)
        self.assertEqual(ev.metrics["answered_cmd_count"], 2720)
        self.assertEqual(ev.metrics["unanswered_cmd_count"], 129)
        self.assertEqual(ev.metrics["max_consecutive_unanswered"], 129)
        self.assertEqual(ev.metrics["first_unanswered_seq"], 2721)
        self.assertEqual(ev.metrics["s3_uptime_start_ms"], 9385)
        self.assertEqual(ev.metrics["s3_uptime_end_ms"], 3219989)
        self.assertAlmostEqual(ev.metrics["s3_uptime_delta_s"], 3210.604, places=3)
        self.assertFalse(ev.metrics["final_probe_answered"])
        # Existing metrics remain accurately tracked alongside the failure.
        self.assertEqual(ev.metrics["actual_cross_service_transitions"], 1087)
        self.assertEqual(ev.metrics["heap_int_min_floor"], 80428)
        self.assertTrue(ev.checks["heap_int_min_floor_60k"])
        self.assertTrue(ev.checks["single_boot_id"])
        self.assertTrue(ev.checks["tx_always_disarmed"])

    def test_unanswered_single_cmd_nonmatching_noise_and_final_probe_hang_fail_closed(self) -> None:
        # 1. Start with a clean passing 60-min passive run from FakeRadioSerial.
        with tempfile.TemporaryDirectory() as tmp:
            clk = _VirtualClock(step_s=10.0)
            sim = rc1.FakeRadioSerial(profile="public_unified", heap_int_min=62400, clock_fn=clk.peek)
            out_ok = Path(tmp) / "clean_60m"
            ev_ok = endur.run_endurance_on_serial(
                sim,
                mode="passive",
                duration_s=3600.0,
                min_transitions=100,
                out_dir=out_ok,
                clock_fn=clk,
            )
            self.assertTrue(ev_ok.passed, ev_ok.failures)
            self.assertEqual(ev_ok.verdict, "PASS")
            base_events = endur.load_endurance_jsonl(out_ok / "endurance_raw.jsonl")

            # 2. A single mid-soak unanswered command MUST fail even when full uptime and final probes recover.
            mid_drop = json.loads(json.dumps(base_events))
            mid_cmd_idx = next(i for i, e in enumerate(mid_drop) if e.get("kind") == "cmd" and e.get("cmd", "").startswith("USCHED"))
            mid_drop[mid_cmd_idx]["lines"] = []
            ev_mid = endur.evaluate_endurance_events(mid_drop, mode="passive", target_duration_s=3600.0, min_transitions=100)
            self.assertFalse(ev_mid.passed)
            self.assertEqual(ev_mid.verdict, "FAIL")
            self.assertFalse(ev_mid.checks["no_unanswered_commands"])
            self.assertTrue(ev_mid.checks["s3_uptime_covered"])
            self.assertTrue(ev_mid.checks["final_probe_answered"])
            self.assertEqual(ev_mid.metrics["unanswered_cmd_count"], 1)
            self.assertEqual(ev_mid.metrics["max_consecutive_unanswered"], 1)

            # 3. Non-matching noise or stale unrelated reply on a command counts as unanswered and FAILS.
            noise_events = json.loads(json.dumps(base_events))
            noise_events[mid_cmd_idx]["lines"] = ["I (12345) esp_log: unrelated debug noise"]
            ev_noise = endur.evaluate_endurance_events(noise_events, mode="passive", target_duration_s=3600.0, min_transitions=100)
            self.assertFalse(ev_noise.passed)
            self.assertFalse(ev_noise.checks["no_unanswered_commands"])
            self.assertEqual(ev_noise.metrics["unanswered_cmd_count"], 1)

            stale_events = json.loads(json.dumps(base_events))
            stale_events[mid_cmd_idx]["lines"] = ["UWIFI ok=1 channel=6 ms=600 frames=10 guard_ok=1"]
            ev_stale = endur.evaluate_endurance_events(stale_events, mode="passive", target_duration_s=3600.0, min_transitions=100)
            self.assertFalse(ev_stale.passed)
            self.assertFalse(ev_stale.checks["no_unanswered_commands"])

            # 4. S3 survives past 3600s uptime, then hangs on final teardown UINFO/UMEM/USTATUS -> MUST FAIL!
            for probe in ("UINFO", "UMEM", "USTATUS"):
                td_hung = json.loads(json.dumps(base_events))
                td_idx = max(
                    i for i, e in enumerate(td_hung)
                    if e.get("kind") == "cmd" and e.get("phase") == "teardown" and e.get("cmd") == probe
                )
                td_hung[td_idx]["lines"] = []
                ev_td = endur.evaluate_endurance_events(td_hung, mode="passive", target_duration_s=3600.0, min_transitions=100)
                self.assertFalse(ev_td.passed, f"hanging final {probe} must fail")
                self.assertEqual(ev_td.verdict, "FAIL")
                self.assertFalse(ev_td.checks["final_probe_answered"])
                self.assertFalse(ev_td.checks["no_unanswered_commands"])
                self.assertFalse(ev_td.metrics["final_probes_detail"][probe])

            # 5. Live runner encountering a mid-soak silent hang writes FAIL verdict to summary and report.
            clk_hang = _VirtualClock(step_s=10.0)
            inner_sim = rc1.FakeRadioSerial(profile="public_unified", heap_int_min=62400, clock_fn=clk_hang.peek)

            class _HangAfterNCmdsSerial:
                def __init__(self, inner: rc1.FakeRadioSerial, hang_after: int) -> None:
                    self._inner = inner
                    self._hang_after = hang_after
                    self._writes = 0

                def reset_input_buffer(self) -> None:
                    self._inner.reset_input_buffer()

                def flush(self) -> None:
                    self._inner.flush()

                def write(self, data: bytes) -> None:
                    self._writes += 1
                    if self._writes <= self._hang_after:
                        self._inner.write(data)

                def readline(self) -> bytes:
                    if self._writes > self._hang_after:
                        return b""
                    return self._inner.readline()

            hung_out = Path(tmp) / "live_hang"
            ev_live_hang = endur.run_endurance_on_serial(
                _HangAfterNCmdsSerial(inner_sim, hang_after=250),
                mode="passive",
                duration_s=3600.0,
                min_transitions=100,
                out_dir=hung_out,
                clock_fn=clk_hang,
            )
            self.assertFalse(ev_live_hang.passed)
            self.assertEqual(ev_live_hang.verdict, "FAIL")
            self.assertFalse(ev_live_hang.full_60min_qualified)
            self.assertFalse(ev_live_hang.checks["no_unanswered_commands"])
            self.assertFalse(ev_live_hang.checks["s3_uptime_covered"])
            self.assertFalse(ev_live_hang.checks["final_probe_answered"])
            self.assertGreater(ev_live_hang.metrics["unanswered_cmd_count"], 10)
            self.assertGreater(ev_live_hang.metrics["max_consecutive_unanswered"], 10)
            summary_json = json.loads((hung_out / "endurance_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary_json["verdict"], "FAIL")
            self.assertFalse(summary_json["checks"]["no_unanswered_commands"])
            self.assertFalse(summary_json["checks"]["s3_uptime_covered"])
            md_report = (hung_out / "endurance_report.md").read_text(encoding="utf-8")
            self.assertIn("`[FAIL]` `no_unanswered_commands`", md_report)
            self.assertIn("`[FAIL]` `s3_uptime_covered`", md_report)
            self.assertIn("`[FAIL]` `final_probe_answered`", md_report)

    def test_strict_3600s_uptime_no_tolerant_lower_bound_and_live_overrun_cap(self) -> None:
        """No tolerant lower bound: 3550 s or 3599 s device uptime on 3600 s target MUST FAIL."""
        # 1. Exact threshold helper must return 3600.0 with zero slack.
        self.assertEqual(endur._required_s3_uptime_s(3600.0), 3600.0)

        # 2. Build a clean passing 3600 s trace, then test exact boundary failures.
        with tempfile.TemporaryDirectory() as tmp:
            clk = _VirtualClock(step_s=10.0)
            sim = rc1.FakeRadioSerial(profile="public_unified", heap_int_min=62400, clock_fn=clk.peek)
            out_ok = Path(tmp) / "strict_60m"
            ev_ok = endur.run_endurance_on_serial(
                sim,
                mode="passive",
                duration_s=3600.0,
                min_transitions=100,
                out_dir=out_ok,
                clock_fn=clk,
            )
            self.assertTrue(ev_ok.passed, ev_ok.failures)
            self.assertGreaterEqual(ev_ok.metrics["s3_uptime_delta_s"], 3600.0)
            self.assertGreaterEqual(ev_ok.metrics["elapsed_s"], 3600.0)
            base_events = endur.load_endurance_jsonl(out_ok / "endurance_raw.jsonl")

            # 3. Synthesize 3550.0 s device uptime with 3610.0 s host elapsed, 0 unanswered, all probes OK -> FAIL!
            def _scale_uptime(src_events: list[dict[str, object]], target_s3_delta_s: float) -> list[dict[str, object]]:
                cloned = json.loads(json.dumps(src_events))
                ups: list[int] = []
                for e in cloned:
                    if e.get("kind") != "cmd":
                        continue
                    for l in e.get("lines") or []:
                        rec = endur.parse_endurance_line(l)
                        if rec and rec[0] in ("UINFO", "USTATUS") and "uptime_ms" in rec[1]:
                            ups.append(int(rec[1]["uptime_ms"]))
                u0, u1 = ups[0], ups[-1]
                orig_span = max(1, u1 - u0)
                new_span = int(round(target_s3_delta_s * 1000.0))
                import re as _re

                for e in cloned:
                    if e.get("kind") != "cmd":
                        continue
                    new_lines = []
                    for l in e.get("lines") or []:
                        m = _re.search(r"uptime_ms=(\d+)", l)
                        if m:
                            old_u = int(m.group(1))
                            scaled_u = u0 + int(round(((old_u - u0) / orig_span) * new_span))
                            l = _re.sub(r"uptime_ms=\d+", f"uptime_ms={scaled_u}", l)
                        new_lines.append(l)
                    e["lines"] = new_lines
                return cloned

            ev_3550 = endur.evaluate_endurance_events(
                _scale_uptime(base_events, 3550.0),
                mode="passive",
                target_duration_s=3600.0,
                min_transitions=100,
                max_clock_skew_s=1000.0,  # isolate strict uptime gate from skew gate
            )
            self.assertFalse(ev_3550.passed)
            self.assertEqual(ev_3550.verdict, "FAIL")
            self.assertFalse(ev_3550.full_60min_qualified)
            self.assertFalse(ev_3550.checks["s3_uptime_covered"])
            self.assertFalse(ev_3550.checks["duration_target_met"])
            self.assertTrue(ev_3550.checks["no_unanswered_commands"])
            self.assertTrue(ev_3550.checks["final_probe_answered"])
            self.assertAlmostEqual(ev_3550.metrics["s3_uptime_delta_s"], 3550.0, delta=0.5)
            self.assertEqual(ev_3550.metrics["s3_uptime_required_s"], 3600.0)

            ev_3599 = endur.evaluate_endurance_events(
                _scale_uptime(base_events, 3599.0),
                mode="passive",
                target_duration_s=3600.0,
                min_transitions=100,
                max_clock_skew_s=1000.0,
            )
            self.assertFalse(ev_3599.passed)
            self.assertFalse(ev_3599.checks["s3_uptime_covered"])
            self.assertFalse(ev_3599.full_60min_qualified)

            # 4. Short host wall-clock (3590 s) even with >=3600 s device uptime MUST ALSO FAIL!
            short_host = json.loads(json.dumps(base_events))
            short_host[-1]["elapsed_s"] = 3590.0
            ev_short_host = endur.evaluate_endurance_events(
                short_host,
                mode="passive",
                target_duration_s=3600.0,
                min_transitions=100,
            )
            self.assertFalse(ev_short_host.passed)
            self.assertFalse(ev_short_host.checks["duration_target_met"])
            self.assertFalse(ev_short_host.full_60min_qualified)

            # 5. Live runner overrun cap cleanly terminates when S3 uptime stalls (never hangs forever).
            clk_stall = _VirtualClock(step_s=10.0)
            sim_stall = rc1.FakeRadioSerial(
                profile="public_unified",
                heap_int_min=62400,
                clock_fn=lambda: 0.0,  # frozen S3 uptime clock
            )
            ev_stall = endur.run_endurance_on_serial(
                sim_stall,
                mode="passive",
                duration_s=60.0,
                min_transitions=4,
                out_dir=Path(tmp) / "stall_overrun",
                clock_fn=clk_stall,
                uptime_overrun_cap_s=30.0,
            )
            self.assertFalse(ev_stall.passed)
            self.assertFalse(ev_stall.checks["s3_uptime_covered"])
            stall_events = endur.load_endurance_jsonl(Path(tmp) / "stall_overrun" / "endurance_raw.jsonl")
            self.assertEqual(stall_events[-1]["stop_reason"], "s3_uptime_overrun_cap_reached")

    def test_synthetic_missing_and_late_records_fail_closed(self) -> None:
        """Missing cycle obs/telemetry, seq gaps, late misaligned replies, backward mono_s, skew, and blackout MUST FAIL."""
        with tempfile.TemporaryDirectory() as tmp:
            clk = _VirtualClock(step_s=2.0)
            sim = rc1.FakeRadioSerial(profile="public_unified", heap_int_min=62400, clock_fn=clk.peek)
            out_ok = Path(tmp) / "base_60s"
            ev_ok = endur.run_endurance_on_serial(
                sim,
                mode="passive",
                duration_s=60.0,
                min_transitions=4,
                out_dir=out_ok,
                clock_fn=clk,
            )
            self.assertTrue(ev_ok.passed, ev_ok.failures)
            base = endur.load_endurance_jsonl(out_ok / "endurance_raw.jsonl")

            # 1. Delete UWIFI observation from cycle 1 (renumbering seq cleanly so only missing-obs triggers!)
            miss_obs = json.loads(json.dumps(base))
            drop_idx = next(i for i, e in enumerate(miss_obs) if e.get("kind") == "cmd" and e.get("cmd", "").startswith("UWIFI"))
            del miss_obs[drop_idx]
            new_seq = 0
            for e in miss_obs:
                if e.get("kind") in ("cmd", "peer") and "seq" in e:
                    new_seq += 1
                    e["seq"] = new_seq
            ev_mo = endur.evaluate_endurance_events(miss_obs, mode="passive", target_duration_s=60.0, min_transitions=4)
            self.assertFalse(ev_mo.passed)
            self.assertFalse(ev_mo.checks["observations_present"])
            self.assertIn(1, ev_mo.metrics["cycles_missing_observations"])

            # 2. Delete UMEM telemetry from cycle 1 (renumbering seq cleanly)
            miss_tel = json.loads(json.dumps(base))
            tel_idx = next(
                i for i, e in enumerate(miss_tel)
                if e.get("kind") == "cmd" and e.get("phase") == "passive" and e.get("cmd") == "UMEM"
            )
            del miss_tel[tel_idx]
            new_seq = 0
            for e in miss_tel:
                if e.get("kind") in ("cmd", "peer") and "seq" in e:
                    new_seq += 1
                    e["seq"] = new_seq
            ev_mt = endur.evaluate_endurance_events(miss_tel, mode="passive", target_duration_s=60.0, min_transitions=4)
            self.assertFalse(ev_mt.passed)
            self.assertFalse(ev_mt.checks["observations_present"])
            self.assertIn(1, ev_mt.metrics["cycles_missing_telemetry"])

            # 3. Sequence gap (missing record between seq 8 and seq 10)
            seq_gap = json.loads(json.dumps(base))
            for e in seq_gap:
                if e.get("kind") == "cmd" and int(e.get("seq", 0)) >= 9:
                    e["seq"] = int(e["seq"]) + 1
            ev_sg = endur.evaluate_endurance_events(seq_gap, mode="passive", target_duration_s=60.0, min_transitions=4)
            self.assertFalse(ev_sg.passed)
            self.assertFalse(ev_sg.checks["observations_present"])
            self.assertGreater(ev_sg.metrics["seq_continuity_errors"], 0)

            # 4. Late/stray UBLE record arriving inside UCSI response lines
            late_rec = json.loads(json.dumps(base))
            ucsi_idx = next(i for i, e in enumerate(late_rec) if e.get("kind") == "cmd" and e.get("cmd", "").startswith("UCSI"))
            late_rec[ucsi_idx]["lines"].insert(0, "UBLE ok=1 ms=600 adv=10 guard_ok=1")
            ev_lr = endur.evaluate_endurance_events(late_rec, mode="passive", target_duration_s=60.0, min_transitions=4)
            self.assertFalse(ev_lr.passed)
            self.assertFalse(ev_lr.checks["observations_present"])
            self.assertEqual(ev_lr.metrics["late_misaligned_records"], 1)

            # 5. Backward mono_s (late out-of-order timestamp)
            back_mono = json.loads(json.dumps(base))
            back_mono[ucsi_idx]["mono_s"] = 0.01
            ev_bm = endur.evaluate_endurance_events(back_mono, mode="passive", target_duration_s=60.0, min_transitions=4)
            self.assertFalse(ev_bm.passed)
            self.assertFalse(ev_bm.checks["observations_present"])
            self.assertGreater(ev_bm.metrics["non_monotonic_mono_s"], 0)

            # 6. Stale/late buffered telemetry clock skew (> 60 s skew between mono_s and S3 uptime_ms)
            skewed = json.loads(json.dumps(base))
            import re as _re

            last_ustatus_idx = max(
                i for i, e in enumerate(skewed) if e.get("kind") == "cmd" and e.get("cmd") == "USTATUS"
            )
            skewed[last_ustatus_idx]["mono_s"] = float(skewed[last_ustatus_idx]["mono_s"]) + 120.0
            skewed[-1]["mono_s"] = float(skewed[last_ustatus_idx]["mono_s"]) + 10.0
            skewed[-1]["elapsed_s"] = float(skewed[-1]["mono_s"])
            for idx_after in range(last_ustatus_idx + 1, len(skewed) - 1):
                if "mono_s" in skewed[idx_after]:
                    skewed[idx_after]["mono_s"] = float(skewed[last_ustatus_idx]["mono_s"]) + 2.0
            ev_sk = endur.evaluate_endurance_events(skewed, mode="passive", target_duration_s=60.0, min_transitions=4)
            self.assertFalse(ev_sk.passed)
            self.assertFalse(ev_sk.checks["observations_present"])
            self.assertGreater(ev_sk.metrics["max_uptime_mono_skew_s"], 60.0)

            # 7. Long observation gap (> 300 s blackout before late final probe)
            blackout = json.loads(json.dumps(base))
            last_obs_idx = max(
                i for i, e in enumerate(blackout)
                if e.get("kind") == "cmd" and str(e.get("cmd", "")).split()[0] in endur.OBSERVATION_CMDS
            )
            for idx_tail in range(last_obs_idx + 1, len(blackout)):
                if "mono_s" in blackout[idx_tail]:
                    blackout[idx_tail]["mono_s"] = float(blackout[idx_tail]["mono_s"]) + 400.0
                if blackout[idx_tail].get("kind") == "session_end":
                    blackout[idx_tail]["elapsed_s"] = float(blackout[idx_tail]["mono_s"])
                if blackout[idx_tail].get("kind") == "cmd":
                    blackout[idx_tail]["lines"] = [
                        _re.sub(
                            r"uptime_ms=(\d+)",
                            lambda m: f"uptime_ms={int(m.group(1)) + 400000}",
                            l,
                        )
                        for l in blackout[idx_tail].get("lines") or []
                    ]
            ev_bo = endur.evaluate_endurance_events(blackout, mode="passive", target_duration_s=60.0, min_transitions=4)
            self.assertFalse(ev_bo.passed)
            self.assertFalse(ev_bo.checks["observations_present"])
            self.assertGreater(ev_bo.metrics["obs_tail_gap_s"], 300.0)

    def test_rf_uncertain_and_watchdog_reset_fail_closed_and_never_count_as_transition(self) -> None:
        """rf_uncertain=1, teardown_faults_delta>0, TWDT reboot, and prev_fault_stage change MUST FAIL."""
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Live FakeRadioSerial injecting rf_uncertain=1 mid-run -> FAIL
            clk_unc = _VirtualClock(step_s=5.0)
            sim_unc = rc1.FakeRadioSerial(
                profile="public_unified",
                heap_int_min=62400,
                inject_rf_uncertain_on_cmd=12,
                clock_fn=clk_unc.peek,
            )
            ev_unc = endur.run_endurance_on_serial(
                sim_unc,
                mode="passive",
                duration_s=60.0,
                min_transitions=4,
                out_dir=Path(tmp) / "rf_uncertain",
                clock_fn=clk_unc,
            )
            self.assertFalse(ev_unc.passed)
            self.assertEqual(ev_unc.verdict, "FAIL")
            self.assertFalse(ev_unc.checks["rf_uncertain_never_set"])
            self.assertGreater(ev_unc.metrics["rf_uncertain_hits"], 0)
            self.assertGreater(ev_unc.metrics["teardown_faults_delta"], 0)

            # 2. Live FakeRadioSerial injecting TWDT reset mid-run -> single_boot_id=False & no_watchdog_resets=False
            clk_wdt = _VirtualClock(step_s=5.0)
            sim_wdt = rc1.FakeRadioSerial(
                profile="public_unified",
                heap_int_min=62400,
                inject_wdt_reboot_after_cmds=12,
                clock_fn=clk_wdt.peek,
            )
            ev_wdt = endur.run_endurance_on_serial(
                sim_wdt,
                mode="passive",
                duration_s=60.0,
                min_transitions=4,
                out_dir=Path(tmp) / "wdt_reset",
                clock_fn=clk_wdt,
                uptime_overrun_cap_s=30.0,
            )
            self.assertFalse(ev_wdt.passed)
            self.assertEqual(ev_wdt.verdict, "FAIL")
            self.assertFalse(ev_wdt.checks["single_boot_id"])
            self.assertFalse(ev_wdt.checks["no_watchdog_resets"])
            self.assertIn("TASK_WDT", ev_wdt.metrics["boot_reasons"])
            self.assertTrue(ev_wdt.metrics["prev_fault_stage_changed"])

            # 3. Synthetic prev_fault_stage change WITHOUT boot_id change MUST STILL FAIL no_watchdog_resets,
            #    and MUST NOT credit the post-fault service as a cross-service transition!
            events_pfs: list[dict[str, object]] = [
                {"kind": "session_start", "mono_s": 0.0, "mode": "passive", "git_commit": "abc"},
                {"kind": "cmd", "seq": 1, "mono_s": 1.0, "phase": "baseline", "cmd": "UINFO", "lines": [
                    "UINFO fw=unified-rc1-2 profile=public_unified boot_id=11223344 boot_reason=POWERON uptime_ms=1000 stage=idle rf_uncertain=0 teardown_faults=0 prev_fault_svc=none prev_fault_stage=none prev_fault_uptime_ms=0 prev_fault_lease=0"
                ]},
                {"kind": "cmd", "seq": 2, "mono_s": 2.0, "phase": "passive", "cmd": "UWIFI channel=6 ms=600", "lines": [
                    "UWIFI ok=1 channel=6 ms=600 frames=10 guard_ok=1"
                ]},
                {"kind": "cmd", "seq": 3, "mono_s": 3.0, "phase": "passive", "cmd": "USTATUS", "lines": [
                    "USTATUS owner=IDLE fault_count=0 uart_overflows=0 obs_drops=0 uptime_ms=3000 stage=idle rf_uncertain=0 teardown_faults=0 prev_fault_svc=ble_rx prev_fault_stage=ble_deinit prev_fault_uptime_ms=2500 prev_fault_lease=1 guard_ok=1"
                ]},
                {"kind": "cmd", "seq": 4, "mono_s": 4.0, "phase": "passive", "cmd": "USDR freq=2437 samples=4096 rate=80 gain=auto", "lines": [
                    "USDR ok=1 freq=2437 samples=4096 guard_ok=1"
                ]},
                {"kind": "session_end", "mono_s": 5.0, "elapsed_s": 5.0, "completed_cycles": 1, "complete": True},
            ]
            ev_pfs = endur.evaluate_endurance_events(events_pfs, mode="passive", target_duration_s=1.0, min_transitions=1)
            self.assertFalse(ev_pfs.passed)
            self.assertFalse(ev_pfs.checks["no_watchdog_resets"])
            # Reset chain cleared prev_valid_service across the fault -> 0 transitions credited!
            self.assertEqual(ev_pfs.metrics["actual_cross_service_transitions"], 0)

            # 4. Synthetic USTATUS rf_uncertain=1 or teardown_faults jump (0 -> 1) MUST FAIL rf_uncertain_never_set
            clk_clean = _VirtualClock(step_s=2.0)
            sim_clean = rc1.FakeRadioSerial(profile="public_unified", heap_int_min=62400, clock_fn=clk_clean.peek)
            out_clean = Path(tmp) / "clean_for_unc"
            ev_clean = endur.run_endurance_on_serial(
                sim_clean, mode="passive", duration_s=60.0, min_transitions=4, out_dir=out_clean, clock_fn=clk_clean
            )
            self.assertTrue(ev_clean.passed, ev_clean.failures)
            clean_ev = endur.load_endurance_jsonl(out_clean / "endurance_raw.jsonl")
            unc_ev = json.loads(json.dumps(clean_ev))
            ust_idx = max(i for i, e in enumerate(unc_ev) if e.get("kind") == "cmd" and e.get("cmd") == "USTATUS")
            unc_ev[ust_idx]["lines"] = [
                l.replace("rf_uncertain=0", "rf_uncertain=1") for l in unc_ev[ust_idx]["lines"]
            ]
            ev_u1 = endur.evaluate_endurance_events(unc_ev, mode="passive", target_duration_s=60.0, min_transitions=4)
            self.assertFalse(ev_u1.passed)
            self.assertFalse(ev_u1.checks["rf_uncertain_never_set"])
            self.assertEqual(ev_u1.metrics["rf_uncertain_hits"], 1)

            tf_ev = json.loads(json.dumps(clean_ev))
            tf_ev[ust_idx]["lines"] = [
                l.replace("teardown_faults=0", "teardown_faults=1") for l in tf_ev[ust_idx]["lines"]
            ]
            ev_tf = endur.evaluate_endurance_events(tf_ev, mode="passive", target_duration_s=60.0, min_transitions=4)
            self.assertFalse(ev_tf.passed)
            self.assertFalse(ev_tf.checks["rf_uncertain_never_set"])
            self.assertEqual(ev_tf.metrics["teardown_faults_delta"], 1)

    def test_direct_port_open_uses_reset_safe_open_s3_serial_and_preserves_bridge(self) -> None:
        """Direct --direct-port COM12 uses reset-safe open_s3_serial; Flipper bridge stays backwards-compatible."""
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
        ser = endur._open_serial_with_retry(
            "COM12",
            115200,
            timeout=0.25,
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
        self.assertEqual(before_open["set:timeout"], 0.25)
        self.assertIs(before_open["set:rtscts"], False)
        self.assertIs(before_open["set:dsrdtr"], False)
        self.assertIs(before_open["set:dtr"], False)
        self.assertIs(before_open["set:rts"], False)
        self.assertIn(("set_buffer_size", (524288, 8192)), events[open_idx + 1 :])

        # Flipper CDC1 bridge path (direct=False default) keeps direct Serial(port, baud, timeout=...) behavior.
        bridge_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

        class _BridgeFakeSerial:
            def __init__(self, *args: object, **kwargs: object) -> None:
                bridge_calls.append((args, kwargs))

        class _BridgeFakeSerialModule:
            Serial = _BridgeFakeSerial

        bser = endur._open_serial_with_retry(
            "COM6",
            115200,
            timeout=0.25,
            serial_module=_BridgeFakeSerialModule,
            sleep_fn=lambda _s: None,
        )
        self.assertIsInstance(bser, _BridgeFakeSerial)
        self.assertEqual(bridge_calls, [(("COM6", 115200), {"timeout": 0.25})])

        # End-to-end run_live_endurance(--direct-port COM12) delegates to s3_iq_capture.open_s3_serial and closes port.
        open_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
        with tempfile.TemporaryDirectory() as tmp:
            clk = _VirtualClock(step_s=2.0)
            sim = rc1.FakeRadioSerial(
                profile="public_unified",
                console="usb_jtag",
                heap_int_min=76708,
                clock_fn=clk.peek,
            )

            def _fake_open_s3(*args: object, **kwargs: object) -> rc1.FakeRadioSerial:
                open_calls.append((args, kwargs))
                return sim

            orig_run = endur.run_endurance_on_serial

            def _run_with_vclock(ser_obj: object, **kw: object) -> endur.EnduranceEvaluation:
                return orig_run(ser_obj, clock_fn=clk, sleep_fn=lambda _s: None, **kw)

            with (
                mock.patch.object(s3_cap, "open_s3_serial", side_effect=_fake_open_s3),
                mock.patch.object(endur, "run_endurance_on_serial", side_effect=_run_with_vclock),
            ):
                ev = endur.run_live_endurance(
                    port=None,
                    direct_port="COM12",
                    baud=115200,
                    mode="passive",
                    duration_s=60.0,
                    min_transitions=4,
                    out_dir=Path(tmp) / "direct_com12",
                )
            self.assertEqual(open_calls, [(("COM12",), {"baudrate": 115200, "timeout_s": 0.25})])
            self.assertTrue(sim.closed)
            self.assertTrue(ev.passed, ev.failures)
            self.assertEqual(ev.identity.get("console"), "usb_jtag")

            # Flipper bridge path in run_live_endurance calls _open_serial_with_retry without direct=True.
            bridge_open_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
            clk_b = _VirtualClock(step_s=2.0)
            sim_b = rc1.FakeRadioSerial(profile="public_unified", heap_int_min=76708, clock_fn=clk_b.peek)

            class _FakeStorage:
                def __init__(self) -> None:
                    self.stopped = False

            fake_st = _FakeStorage()
            cli_cmds: list[str] = []

            fake_fs3 = types.ModuleType("flash_s3_via_flipper")
            fake_fs3.FAP_PATH = "/ext/apps/GPIO/flippergotchi.fap"  # type: ignore[attr-defined]
            fake_fs3.reopen_control_storage = lambda port=None: fake_st  # type: ignore[attr-defined]
            fake_fs3.send_cli = lambda st, cmd, *a, **k: cli_cmds.append(cmd)  # type: ignore[attr-defined]
            fake_fs3._safe_stop_storage = lambda st: setattr(st, "stopped", True)  # type: ignore[attr-defined]
            fake_fs3.wait_for_cdc1 = lambda timeout_s=12.0: "COM6"  # type: ignore[attr-defined]

            def _record_bridge_open(*args: object, **kwargs: object) -> rc1.FakeRadioSerial:
                bridge_open_calls.append((args, kwargs))
                return sim_b

            def _run_with_vclock_b(ser_obj: object, **kw: object) -> endur.EnduranceEvaluation:
                return orig_run(ser_obj, clock_fn=clk_b, sleep_fn=lambda _s: None, **kw)

            with (
                mock.patch.dict(sys.modules, {"flash_s3_via_flipper": fake_fs3}),
                mock.patch.object(endur, "_open_serial_with_retry", side_effect=_record_bridge_open),
                mock.patch.object(endur, "run_endurance_on_serial", side_effect=_run_with_vclock_b),
                mock.patch.object(endur.time, "sleep", lambda _s: None),
            ):
                ev_b = endur.run_live_endurance(
                    port="COM5",
                    direct_port=None,
                    baud=115200,
                    mode="passive",
                    duration_s=60.0,
                    min_transitions=4,
                    out_dir=Path(tmp) / "bridge_com5",
                )
            self.assertEqual(bridge_open_calls, [(("COM6", 115200), {"timeout": 0.25})])
            self.assertFalse(bridge_open_calls[0][1].get("direct", False))
            self.assertTrue(sim_b.closed)
            self.assertTrue(ev_b.passed, ev_b.failures)
            self.assertIn("loader close", cli_cmds)

    def test_direct_port_usb_jtag_passive_and_mixed_ble_peer_telemetry_parsing(self) -> None:
        """console=usb_jtag UINFO/UMEM/USTATUS/UTX_STATUS parse and grade cleanly in passive and mixed+ble-peer modes."""
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Passive 60-min qualification over usb_jtag console
            clk_p = _VirtualClock(step_s=10.0)
            sim_p = rc1.FakeRadioSerial(
                profile="public_unified",
                fw_version="unified-rc1-2",
                console="usb_jtag",
                heap_int_min=76708,
                clock_fn=clk_p.peek,
            )
            out_p = Path(tmp) / "usb_jtag_passive"
            ev_p = endur.run_endurance_on_serial(
                sim_p,
                mode="passive",
                duration_s=3600.0,
                min_transitions=100,
                out_dir=out_p,
                clock_fn=clk_p,
            )
            self.assertTrue(ev_p.passed, ev_p.failures)
            self.assertEqual(ev_p.verdict, "PASS")
            self.assertTrue(ev_p.full_60min_qualified)
            self.assertFalse(ev_p.mixed_tx_qualified)
            self.assertEqual(ev_p.identity.get("console"), "usb_jtag")
            self.assertEqual(ev_p.metrics["parser_errors"], 0)
            self.assertEqual(ev_p.metrics["late_misaligned_records"], 0)
            self.assertEqual(ev_p.metrics["unanswered_cmd_count"], 0)
            self.assertTrue(ev_p.metrics["tx_always_disarmed"])
            p_events = endur.load_endurance_jsonl(out_p / "endurance_raw.jsonl")
            p_start = next(e for e in p_events if e.get("kind") == "session_start")
            self.assertEqual(p_start.get("console"), "usb_jtag")
            self.assertIn("| Console | `usb_jtag` |", (out_p / "endurance_report.md").read_text(encoding="utf-8"))

            # 2. Mixed + BLE peer 60-min qualification over usb_jtag console
            clk_m = _VirtualClock(step_s=8.0)
            sim_m = rc1.FakeRadioSerial(
                profile="public_unified",
                fw_version="unified-rc1-2",
                console="usb_jtag",
                heap_int_min=76708,
                ble_peer_connected=True,
                clock_fn=clk_m.peek,
            )

            def _mock_ble_peer() -> str:
                m = ble_peer.MockBleAdapter()
                return ble_peer.run_ble_gatt_peer_test_sync(m, rounds=1, check_stop_rescan=False).to_transcript_line()

            out_m = Path(tmp) / "usb_jtag_mixed_ble"
            ev_m = endur.run_endurance_on_serial(
                sim_m,
                mode="mixed",
                duration_s=3600.0,
                min_transitions=100,
                out_dir=out_m,
                ble_peer_hook=_mock_ble_peer,
                clock_fn=clk_m,
            )
            self.assertTrue(ev_m.passed, ev_m.failures)
            self.assertEqual(ev_m.verdict, "PASS")
            self.assertTrue(ev_m.full_60min_qualified)
            self.assertTrue(ev_m.mixed_tx_qualified)
            self.assertEqual(ev_m.identity.get("console"), "usb_jtag")
            self.assertEqual(ev_m.metrics["parser_errors"], 0)
            self.assertEqual(ev_m.metrics["late_misaligned_records"], 0)
            self.assertEqual(ev_m.metrics["unanswered_cmd_count"], 0)
            self.assertGreaterEqual(ev_m.metrics["ble_peer_bidi_passes"], 1)
            self.assertGreaterEqual(ev_m.metrics["ble_tx_ops_admitted"], 1)
            self.assertGreaterEqual(ev_m.metrics["wifi_tx_ops_admitted"], 1)
            m_summary = json.loads((out_m / "endurance_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(m_summary["identity"]["console"], "usb_jtag")
            self.assertIn("| Console | `usb_jtag` |", (out_m / "endurance_report.md").read_text(encoding="utf-8"))

    def test_uinfo_rx_desc_drops_health_tracking_preserves_rc3_gates(self) -> None:
        """UINFO rx_desc_drops reports max/delta health stats without altering RC3 pass/fail gates."""
        with tempfile.TemporaryDirectory() as tmp:
            clk = _VirtualClock(step_s=10.0)
            sim = rc1.FakeRadioSerial(
                profile="public_unified",
                fw_version="unified-rc1-2",
                console="usb_jtag",
                heap_int_min=75104,
                clock_fn=clk.peek,
            )
            out_dir = Path(tmp) / "base_60m"
            ev_base = endur.run_endurance_on_serial(
                sim,
                mode="passive",
                duration_s=3600.0,
                min_transitions=100,
                out_dir=out_dir,
                clock_fn=clk,
            )
            self.assertTrue(ev_base.passed, ev_base.failures)
            self.assertFalse(ev_base.metrics["rx_desc_drops_reported"])
            self.assertIsNone(ev_base.metrics["rx_desc_drops_start"])
            self.assertIsNone(ev_base.metrics["rx_desc_drops_end"])
            self.assertEqual(ev_base.metrics["rx_desc_drops_max"], 0)
            self.assertEqual(ev_base.metrics["rx_desc_drops_delta"], 0)

            base_events = endur.load_endurance_jsonl(out_dir / "endurance_raw.jsonl")

            # Inject non-zero baseline (2) growing monotonically to 12 during the 60-min soak (delta=10, max=12).
            events_with_drops = json.loads(json.dumps(base_events))
            uinfo_idxs = [
                i
                for i, e in enumerate(events_with_drops)
                if e.get("kind") == "cmd" and e.get("cmd") == "UINFO"
            ]
            self.assertGreaterEqual(len(uinfo_idxs), 3)
            for pos, ev_idx in enumerate(uinfo_idxs):
                val = 2 if pos == 0 else (7 if pos < len(uinfo_idxs) - 1 else 12)
                events_with_drops[ev_idx]["lines"] = [
                    (f"{line} rx_desc_drops={val}" if line.startswith("UINFO ") else line)
                    for line in events_with_drops[ev_idx].get("lines") or []
                ]

            ev_drops = endur.evaluate_endurance_events(
                events_with_drops,
                mode="passive",
                target_duration_s=3600.0,
                min_transitions=100,
            )
            self.assertTrue(ev_drops.passed, ev_drops.failures)
            self.assertTrue(ev_drops.full_60min_qualified)
            self.assertEqual(ev_drops.verdict, "PASS")
            self.assertEqual(ev_drops.checks, ev_base.checks)
            self.assertTrue(ev_drops.metrics["rx_desc_drops_reported"])
            self.assertEqual(ev_drops.metrics["rx_desc_drops_start"], 2)
            self.assertEqual(ev_drops.metrics["rx_desc_drops_end"], 12)
            self.assertEqual(ev_drops.metrics["rx_desc_drops_max"], 12)
            self.assertEqual(ev_drops.metrics["rx_desc_drops_delta"], 10)

            md = endur.render_markdown_report(ev_drops)
            self.assertIn(
                "| CSI RX-Descriptor Guard Drops (start -> end, max, delta) | `2 -> 12 (max=12, delta=10)` | informational (guard active) |",
                md,
            )

            # Verify RC3 hard gate is NEVER relaxed even when rx_desc_drops is reported (e.g., heap below 60,000 B still FAILS).
            bad_heap_events = json.loads(json.dumps(events_with_drops))
            for e in bad_heap_events:
                if e.get("kind") == "cmd" and e.get("cmd") == "UMEM":
                    e["lines"] = [
                        line.replace("heap_int_min=75104", "heap_int_min=59999")
                        for line in e.get("lines") or []
                    ]
            ev_fail = endur.evaluate_endurance_events(
                bad_heap_events,
                mode="passive",
                target_duration_s=3600.0,
                min_transitions=100,
            )
            self.assertFalse(ev_fail.passed)
            self.assertFalse(ev_fail.checks["heap_int_min_floor_60k"])
            self.assertEqual(ev_fail.metrics["rx_desc_drops_max"], 12)
            self.assertEqual(ev_fail.metrics["rx_desc_drops_delta"], 10)


if __name__ == "__main__":
    unittest.main()
