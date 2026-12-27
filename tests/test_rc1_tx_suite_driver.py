"""Offline unit tests for tools/test_rc1_tx_suite.py (no serial hardware)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import test_rc1_tx_suite as rc1  # noqa: E402

PASSING_LINES = [
    "  < UINFO fw=unified-rc1-0 profile=public_unified target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0 ble=1 boot_id=82e07587",
    "  < UTX_STATUS build_enabled=1 armed=0 scope=none auto_arm=0 reason=boot",
    "  < USDR_TX ok=0 reason=build_disabled",
    "  < UTX_POWER_SELFTEST ok=1 wifi_cap=34 ble_cap=0",
    "  < UTX_POWER wifi_req_qdbm=8 wifi_actual_qdbm=8 ble_req_dbm=-9 ble_actual_dbm=-9 sdr_calibrated=0",
    "  < UTX_POWER_SET ok=0 err=258 reason=range",
    "  < UWIFI_TX_SELFTEST ok=1",
    "  < UBLE_GATT_SELFTEST ok=1",
    "  < UWIFI_ACTIVE ok=0 guard_ok=1 step=tx_gate err=259",
    "  < UBLE_ADV ok=0 guard_ok=1 step=tx_gate err=259",
    "  < UBLE_GATT_SRV ok=0 guard_ok=1 step=tx_gate err=259",
    "  < UWIFI_AP ok=0 ssid=FG-LAB-AP pass=LabTest1234 guard_ok=1 step=tx_gate err=259",
    "  < UESPNOW ok=0 guard_ok=1 step=tx_gate err=259",
    "  < UTX_ARM ok=1 scope=ble_gatt ms=10000",
    "  < UBLE_GATT_SRV ok=1 addr=02:00:00:00:00:AA ms=3000 ble_pwr_dbm=-9 guard_ok=1",
    "  < UTX_DISARM ok=1",
    "  < UTX_ARM ok=1 scope=wifi_ap ms=15000",
    "  < UWIFI_AP ok=1 ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=4000 tx_pwr_qdbm=8 guard_ok=1",
    "  < UTX_DISARM ok=1",
    "  < UTX_ARM ok=1 scope=espnow ms=10000",
    "  < UESPNOW ok=1 ch=11 count=5 tx_pwr_qdbm=8 guard_ok=1",
    "  < UTX_DISARM ok=1",
    "  < UCSI ok=1 channel=6 packets=12 ramp_detected=0 guard_ok=1",
    "  < UTX_STATUS build_enabled=1 armed=0 scope=none auto_arm=0 reason=manual",
]


class TestRc1TxSuiteDriver(unittest.TestCase):
    def test_passing_one_board_and_redaction(self) -> None:
        records = rc1.parse_rc1_transcript(PASSING_LINES)
        ev = rc1.evaluate_rc1_session(records)
        self.assertTrue(ev.passed, ev.failures)
        self.assertEqual(ev.summary["armed_ok_counts"]["wifi_ap"], 1)
        self.assertEqual(ev.summary["armed_ok_counts"]["ble_gatt_srv"], 1)
        self.assertEqual(ev.summary["armed_ok_counts"]["espnow"], 1)
        blob = json.dumps({"records": records, "summary": ev.summary})
        self.assertNotIn("FG-LAB-AP", blob)
        self.assertNotIn("LabTest1234", blob)
        self.assertNotIn("02:00:00:00:00:AA", blob)

    def test_passing_two_board_s2_check(self) -> None:
        lines = PASSING_LINES + [
            "  < S2_AP_CHECK freq=2462 base_peak=90.00 ap_peak=135.00 post_peak=88.00 delta_peak_codes=45.00 return_to_baseline=1",
        ]
        ev = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(lines), require_two_board=True)
        self.assertTrue(ev.passed, ev.failures)
        self.assertTrue(ev.checks["two_board_s2_rf_ok"])
        self.assertEqual(len(ev.summary["s2_checks"]), 1)
        self.assertEqual(ev.summary["s2_checks"][0]["base_peak"], 90.0)
        self.assertEqual(ev.summary["s2_checks"][0]["ap_peak"], 135.0)
        self.assertEqual(ev.summary["s2_checks"][0]["post_peak"], 88.0)
        self.assertEqual(ev.summary["s2_checks"][0]["delta_peak_codes"], 45.0)
        self.assertEqual(ev.summary["s2_checks"][0]["return_to_baseline"], 1)

        # Low delta stays strictly rejected with actual measured values in failure detail.
        low_lines = PASSING_LINES + [
            "  < S2_AP_CHECK freq=2462 base_peak=90.00 ap_peak=95.00 post_peak=89.00 delta_peak_codes=5.00 return_to_baseline=1",
        ]
        ev_low = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(low_lines), require_two_board=True)
        self.assertFalse(ev_low.passed)
        self.assertFalse(ev_low.checks["two_board_s2_rf_ok"])
        self.assertTrue(any("delta_peak_codes" in f and "5.0" in f and "return_to_baseline" in f for f in ev_low.failures))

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
        bad = [l.replace("profile=public_unified", "profile=private_lab").replace("sdr_tx=0", "sdr_tx=1") for l in PASSING_LINES]
        ev = rc1.evaluate_rc1_session(rc1.parse_rc1_transcript(bad))
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["uinfo_public_unified"])

    def test_dry_run_and_log_cli(self) -> None:
        self.assertEqual(rc1.main(["--dry-run", "--port", "COM5", "--s2-port", "COM11"]), 0)
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "rc1.log"
            out = Path(tmp) / "rc1.json"
            tr_out = Path(tmp) / "rc1_redacted.log"
            log.write_text("\n".join(PASSING_LINES) + "\n", encoding="utf-8")
            rc = rc1.main(["--log", str(log), "--out", str(out), "--transcript-out", str(tr_out)])
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(data["passed"])
            tr_text = tr_out.read_text(encoding="utf-8")
            self.assertNotIn("FG-LAB-AP", tr_text)
            self.assertNotIn("LabTest1234", tr_text)
            self.assertNotIn("02:00:00:00:00:AA", tr_text)
            self.assertIn("ssid=<redacted>", tr_text)

    def test_live_bridge_uses_confirm1_send_cli_and_reopen(self) -> None:
        class _FakeSer:
            def __init__(self) -> None:
                self.cmds: list[str] = []
                self.closed = False

            def reset_input_buffer(self) -> None:
                pass

            def write(self, data: bytes) -> None:
                self.cmds.append(data.decode("ascii").strip())

            def flush(self) -> None:
                pass

            def readline(self) -> bytes:
                return b""

            def close(self) -> None:
                self.closed = True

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
        fake_ser = _FakeSer()
        rc1.run_live(
            flipper_port="COM5",
            direct_port=None,
            s2_port=None,
            baud=115200,
            storage_opener=lambda p: st1,
            reopen_fn=lambda: st2,
            cdc1_wait_fn=lambda: "COM6",
            serial_opener=lambda p, baud=115200: fake_ser,
            sleep_fn=lambda s: None,
        )
        self.assertTrue(st1.stopped)
        self.assertTrue(st2.stopped)
        self.assertTrue(fake_ser.closed)
        self.assertTrue(any("loader open" in c and "bridge=1,baud=115200" in c for c in st1.cmds))
        self.assertIn("loader close", st2.cmds)
        self.assertFalse(any("power 5v 0" in c for c in st1.cmds + st2.cmds))

        arm_cmds = [c for c in fake_ser.cmds if c.startswith("UTX_ARM ")]
        self.assertEqual(len(arm_cmds), 3)
        for cmd in arm_cmds:
            self.assertIn("confirm=1", cmd, f"missing confirm=1 in {cmd!r}")
        self.assertFalse(any("ch=13" in c for c in fake_ser.cmds), fake_ser.cmds)
        self.assertTrue(any(c.startswith("UWIFI_AP ") and "ch=11" in c for c in fake_ser.cmds))
        self.assertTrue(any(c.startswith("UESPNOW ") and "ch=11" in c for c in fake_ser.cmds))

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
                        self._buf.append(b"UINFO fw=unified-rc1-0 profile=public_unified\n")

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
        self.assertTrue(any("UINFO fw=unified-rc1-0" in l for l in lines))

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


if __name__ == "__main__":
    unittest.main()
