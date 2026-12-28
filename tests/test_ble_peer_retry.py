# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for hardened initial BLE discovery retry loop in tools/ble_gatt_peer_test.py."""

from __future__ import annotations

import asyncio
import json
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import ble_gatt_peer_test as ble_peer  # noqa: E402


class TestBleInitialDiscoveryRetry(unittest.TestCase):
    """Verify Step 1 initial discovery retries recover transient scan misses without weakening security."""

    def test_recovers_from_transient_initial_scan_misses(self) -> None:
        for misses in (1, 2):
            with self.subTest(initial_discover_misses=misses):
                adapter = ble_peer.MockBleAdapter(
                    address="02:AA:BB:CC:DD:11",
                    initial_discover_misses=misses,
                )
                rep = ble_peer.run_ble_gatt_peer_test_sync(
                    adapter,
                    rounds=3,
                    discovery_attempts=3,
                    discovery_retry_delay_s=0.0,
                    check_stop_rescan=True,
                    on_stop_server=adapter.stop_advertising,
                )
                self.assertEqual(rep.status, ble_peer.STATUS_PASS, rep.failures)
                self.assertTrue(rep.passed)
                self.assertTrue(rep.bidirectional_verified)
                self.assertTrue(rep.discovered)
                self.assertEqual(rep.discovery_attempts, misses + 1)
                self.assertTrue(rep.unauth_read_rejected)
                self.assertTrue(rep.unauth_write_rejected)
                self.assertTrue(rep.authenticated)
                self.assertEqual(rep.writes_ok, 3)
                self.assertEqual(rep.reads_ok, 3)
                self.assertEqual(rep.notifies_ok, 3)
                self.assertEqual(rep.integrity_errors, 0)
                self.assertTrue(rep.clean_disconnect)
                self.assertTrue(rep.rf_stopped_confirmed)
                # Raw MAC address must never leak into JSON or transcript line.
                blob = json.dumps(rep.__dict__) + rep.to_transcript_line()
                self.assertNotIn("02:AA:BB:CC:DD:11", blob)

    def test_recovers_from_transient_initial_adapter_error(self) -> None:
        adapter = ble_peer.MockBleAdapter(initial_discover_errors=1, initial_discover_misses=1)
        rep = ble_peer.run_ble_gatt_peer_test_sync(
            adapter,
            rounds=2,
            discovery_attempts=3,
            discovery_retry_delay_s=0.0,
            check_stop_rescan=True,
            on_stop_server=adapter.stop_advertising,
        )
        self.assertEqual(rep.status, ble_peer.STATUS_PASS, rep.failures)
        self.assertTrue(rep.bidirectional_verified)
        self.assertEqual(rep.discovery_attempts, 3)  # 1 error + 1 empty + 1 hit

    def test_recovers_from_both_initial_and_step3_reconnect_misses(self) -> None:
        adapter = ble_peer.MockBleAdapter(
            initial_discover_misses=2,
            readvertise_settle_scans=2,
            connect_fail_once_after_unauth=True,
        )
        rep = ble_peer.run_ble_gatt_peer_test_sync(
            adapter,
            rounds=3,
            discovery_attempts=3,
            discovery_retry_delay_s=0.0,
            reconnect_attempts=5,
            reconnect_delay_s=0.0,
            check_stop_rescan=True,
            on_stop_server=adapter.stop_advertising,
        )
        self.assertEqual(rep.status, ble_peer.STATUS_PASS, rep.failures)
        self.assertEqual(rep.discovery_attempts, 3)
        self.assertEqual(rep.reconnect_attempts, 4)
        self.assertTrue(rep.bidirectional_verified)

    def test_exhausting_discovery_attempts_fails_closed_blocked_no_peer(self) -> None:
        # Empty scans across all attempts
        adapter_miss = ble_peer.MockBleAdapter(initial_discover_misses=5)
        rep_miss = ble_peer.run_ble_gatt_peer_test_sync(
            adapter_miss,
            rounds=2,
            discovery_attempts=3,
            discovery_retry_delay_s=0.0,
            check_stop_rescan=False,
        )
        self.assertEqual(rep_miss.status, ble_peer.STATUS_BLOCKED_NO_PEER)
        self.assertFalse(rep_miss.passed)
        self.assertFalse(rep_miss.bidirectional_verified)
        self.assertFalse(rep_miss.discovered)
        self.assertEqual(rep_miss.discovery_attempts, 3)
        self.assertEqual(adapter_miss.discover_count, 3)
        self.assertFalse(rep_miss.checks["peer_discovered"])

        # Persistent adapter errors across all attempts
        adapter_err = ble_peer.MockBleAdapter(initial_discover_errors=5)
        rep_err = ble_peer.run_ble_gatt_peer_test_sync(
            adapter_err,
            rounds=2,
            discovery_attempts=3,
            discovery_retry_delay_s=0.0,
            check_stop_rescan=False,
        )
        self.assertEqual(rep_err.status, ble_peer.STATUS_BLOCKED_NO_PEER)
        self.assertFalse(rep_err.passed)
        self.assertEqual(rep_err.discovery_attempts, 3)
        self.assertIn("transient_initial_discovery_error", rep_err.detail)

    def test_retry_recovery_never_weakens_auth_pair_crc_or_stop_gates(self) -> None:
        # 1. Unauthenticated read/write allowed -> MUST STILL FAIL
        rep_unauth = ble_peer.run_ble_gatt_peer_test_sync(
            ble_peer.MockBleAdapter(initial_discover_misses=2, require_auth=False),
            rounds=2,
            discovery_attempts=3,
            check_stop_rescan=False,
        )
        self.assertEqual(rep_unauth.status, ble_peer.STATUS_FAIL)
        self.assertFalse(rep_unauth.passed)
        self.assertFalse(rep_unauth.unauth_read_rejected)
        self.assertFalse(rep_unauth.unauth_write_rejected)

        # 2. Pairing failure -> MUST STILL FAIL
        rep_pair = ble_peer.run_ble_gatt_peer_test_sync(
            ble_peer.MockBleAdapter(initial_discover_misses=2, fail_pair=True),
            rounds=2,
            discovery_attempts=3,
            check_stop_rescan=False,
        )
        self.assertEqual(rep_pair.status, ble_peer.STATUS_FAIL)
        self.assertFalse(rep_pair.passed)
        self.assertFalse(rep_pair.authenticated)

        # 3. Corrupted CRC/echo -> MUST STILL FAIL
        rep_crc = ble_peer.run_ble_gatt_peer_test_sync(
            ble_peer.MockBleAdapter(initial_discover_misses=2, corrupt_echo=True),
            rounds=2,
            discovery_attempts=3,
            check_stop_rescan=False,
        )
        self.assertEqual(rep_crc.status, ble_peer.STATUS_FAIL)
        self.assertFalse(rep_crc.passed)
        self.assertGreater(rep_crc.integrity_errors, 0)

        # 4. Dropped notification -> MUST STILL FAIL
        rep_notify = ble_peer.run_ble_gatt_peer_test_sync(
            ble_peer.MockBleAdapter(initial_discover_misses=1, drop_notify=True),
            rounds=1,
            notify_timeout_s=0.05,
            discovery_attempts=3,
            check_stop_rescan=False,
        )
        self.assertEqual(rep_notify.status, ble_peer.STATUS_FAIL)
        self.assertFalse(rep_notify.passed)
        self.assertEqual(rep_notify.notifies_ok, 0)

        # 5. Sticky advertising after stop -> MUST STILL FAIL
        sticky = ble_peer.MockBleAdapter(initial_discover_misses=1, sticky_advertising=True)
        rep_sticky = ble_peer.run_ble_gatt_peer_test_sync(
            sticky,
            rounds=1,
            discovery_attempts=3,
            check_stop_rescan=True,
            on_stop_server=sticky.stop_advertising,
        )
        self.assertEqual(rep_sticky.status, ble_peer.STATUS_FAIL)
        self.assertFalse(rep_sticky.passed)
        self.assertFalse(rep_sticky.rf_stopped_confirmed)

    def test_retry_delay_called_only_between_failed_attempts_and_cli_flags(self) -> None:
        sleeps: list[float] = []

        async def _fake_sleep(delay: float) -> None:
            sleeps.append(delay)

        adapter = ble_peer.MockBleAdapter(initial_discover_misses=2)
        with mock.patch.object(ble_peer.asyncio, "sleep", side_effect=_fake_sleep):
            rep = ble_peer.run_ble_gatt_peer_test_sync(
                adapter,
                rounds=1,
                discovery_attempts=3,
                discovery_retry_delay_s=0.25,
                reconnect_delay_s=0.0,
                check_stop_rescan=False,
            )
        self.assertEqual(rep.status, ble_peer.STATUS_PASS, rep.failures)
        self.assertEqual(sleeps, [0.25, 0.25])

        # CLI argument parsing and --mock / --dry-run execution
        args = ble_peer.parse_args(["--discovery-attempts", "4", "--discovery-delay", "0.2", "--mock"])
        self.assertEqual(args.discovery_attempts, 4)
        self.assertAlmostEqual(args.discovery_delay, 0.2)
        self.assertEqual(ble_peer.main(["--dry-run", "--discovery-attempts", "4"]), 0)
        self.assertEqual(ble_peer.main(["--mock", "--discovery-attempts", "4", "--discovery-delay", "0"]), 0)

    def test_bleak_adapter_recovers_when_first_scan_window_misses(self) -> None:
        scan_calls = {"n": 0}

        class _FakeDev:
            name = "FG-GATT-LAB"
            address = "02:55:44:33:22:11"
            rssi = -50

        class _FakeAdv:
            local_name = "FG-GATT-LAB"
            service_uuids = [ble_peer.DEFAULT_SVC_UUID]
            rssi = -50

        class _FlakyScanner:
            def __init__(self, *, detection_callback=None, **kwargs) -> None:
                del kwargs
                self._cb = detection_callback
                self._task: asyncio.Task[None] | None = None

            async def __aenter__(self) -> _FlakyScanner:
                scan_calls["n"] += 1
                if scan_calls["n"] >= 2:
                    async def _emit() -> None:
                        await asyncio.sleep(0.005)
                        if self._cb is not None:
                            self._cb(_FakeDev(), _FakeAdv())

                    self._task = asyncio.create_task(_emit())
                return self

            async def __aexit__(self, exc_type, exc, tb) -> None:
                del exc_type, exc, tb
                if self._task is not None and not self._task.done():
                    self._task.cancel()

        fake_bleak = types.ModuleType("bleak")
        fake_bleak.BleakScanner = _FlakyScanner  # type: ignore[attr-defined]
        fake_bleak.__version__ = "3.1.0"  # type: ignore[attr-defined]

        mock_conn_adapter = ble_peer.MockBleAdapter(address="02:55:44:33:22:11")

        with mock.patch.dict(sys.modules, {"bleak": fake_bleak}):
            live_adapter = ble_peer.BleakBleAdapter()
            with (
                mock.patch.object(live_adapter, "open_connection", side_effect=mock_conn_adapter.open_connection),
                mock.patch.object(live_adapter, "unpair", return_value=False),
            ):
                rep = ble_peer.run_ble_gatt_peer_test_sync(
                    live_adapter,
                    rounds=2,
                    scan_timeout_s=0.05,
                    discovery_attempts=3,
                    discovery_retry_delay_s=0.01,
                    reconnect_attempts=2,
                    reconnect_scan_timeout_s=0.05,
                    reconnect_delay_s=0.0,
                    check_stop_rescan=False,
                )
        self.assertEqual(rep.status, ble_peer.STATUS_PASS, rep.failures)
        self.assertEqual(rep.discovery_attempts, 2)
        self.assertGreaterEqual(scan_calls["n"], 3)
        self.assertTrue(rep.bidirectional_verified)


if __name__ == "__main__":
    unittest.main()
