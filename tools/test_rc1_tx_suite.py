#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Host runner, stateful fake-radio simulator, and offline grader for Unified S3 RC1 TX suite.

LicenseRef-MITNC-1.0, stdlib-only (``pyserial`` and ``bleak`` imported lazily
only for live hardware runs). Never calls ``power 5v 0`` and never echoes SSIDs,
passphrases, keys, or MAC addresses.

Validates TX-A/B/C/D/F contracts on ``public_unified`` (and fail-closed
``rx_only`` profile checks):
  - ``UINFO`` profile & compiled TX flags (rejects ``private_lab``, ``sdr_tx=1``,
    ``auto_tx=1`` on ``public_unified``; enforces ``lab_tx=0`` on ``rx_only``)
  - Boot disarmed (``armed=0``) + ``USDR_TX`` rejected with ``build_disabled``
  - ``UTX_POWER_SELFTEST ok=1`` + ``UTX_POWER`` defaults/readback + out-of-cap
    Wi-Fi & BLE power-set rejections (``wifi_qdbm=80``, ``wifi_qdbm=4``,
    ``ble_dbm=9``, ``ble_dbm=-21``)
  - Negative safety cases: disarmed rejections across all 5 TX commands, wrong
    scope rejections, simulated/reported power-set failure fail-closed abort,
    unauthenticated BLE peer access rejection, mid-operation lease expiry /
    disarm / cancel stop verification, and post-error passive restoration
    (``UCSI ramp_detected=0``, ``armed=0``, ``owner=IDLE``/``none``, ``guard_ok=1``)
  - Clear separation between service-init smoke (``connected=0`` / send-only
    ``5/5``) and REAL bidirectional peer communication PASS (``connected>=1``,
    authenticated, payload integrity verified, clean disconnect)
  - Optional ``--ble-peer`` (via ``ble_gatt_peer_test.py``), ``--wifi-peer``
    (via ``wifi_softap_peer_test.py``), ``--s2-port`` (S2 ESP-SDR observer),
    and ``--mock-serial`` (stateful in-process ``FakeRadioSerial``)
  - Honest ``BLOCKED_NO_INSTRUMENT`` / ``BLOCKED_NO_PEER`` qualification
    statuses whenever calibrated RF power meter or 2nd peer is absent (gates
    are never relaxed).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from test_unified_r2 import _coerce_value  # noqa: E402

QUAL_PASS = "PASS"
QUAL_SMOKE_ONLY = "SMOKE_ONLY"
QUAL_FAIL = "FAIL"
QUAL_BLOCKED_NO_PEER = "BLOCKED_NO_PEER"
QUAL_BLOCKED_NO_INSTRUMENT = "BLOCKED_NO_INSTRUMENT"
QUAL_BLOCKED_NO_DEPENDENCY = "BLOCKED_NO_DEPENDENCY"

DEFAULT_BLE_PEER_MS = 45000
DEFAULT_BLE_PEER_LEASE_MS = 60000
MIN_BLE_PEER_MS = 1000
MAX_BLE_PEER_MS = 45000
DEFAULT_BLE_CLIENT_MS = 12000
MIN_BLE_CLIENT_MS = 1000
MAX_BLE_CLIENT_MS = 15000

IDLE_OWNERS = frozenset({"IDLE", "none", "NONE"})
POWER_FAIL_STEPS = frozenset({"tx_power", "ble_power", "ble_conn_power", "wifi_power", "power_set", "power_verify", "tx_power_fault"})
STOP_REASON_VALID = frozenset({"expired", "manual", "stop", "canceled", "cancelled", "tx_gate", "disarmed", "timeout", "fault", "tx_power_fault", "auth_reject", "auth_timeout", "peer_disconnect", "completed", "build_disabled"})

RC1_KV_PREFIXES = (
    "UINFO",
    "USTATUS",
    "UMEM",
    "USTOP",
    "UTX_STATUS",
    "UTX_ARM",
    "UTX_DISARM",
    "UTX_POWER",
    "UTX_POWER_SET",
    "UTX_POWER_SELFTEST",
    "UTX_SELFTEST",
    "UFAULT_SELFTEST",
    "UWIFI_TX_SELFTEST",
    "UBLE_GATT_SELFTEST",
    "UBLE_GATT_PASSKEY",
    "UWIFI_ACTIVE",
    "UWIFI_JOIN",
    "UBLE_ADV",
    "UBLE_GATT_SRV",
    "UBLE_GATT_CLI",
    "UWIFI_AP",
    "UESPNOW",
    "USDR_TX",
    "UCSI",
    "UWIFI",
    "USDR",
    "UBLE",
    "USCHED",
    "UCYCLE3",
    "UEVT3",
    "UTASK",
    "S2_AP_CHECK",
    "BLE_PEER_CHECK",
    "BLE_PERIPH_CHECK",
    "WIFI_PEER_CHECK",
    "ESPNOW_PEER_CHECK",
    "RF_METER_CHECK",
    "UERR",
)

# Commands/fields whose string values must never be leaked into parsed summaries/JSON.
REDACTED_KEYS = frozenset(
    {
        "ssid",
        "pass",
        "password",
        "passphrase",
        "passkey",
        "pin",
        "psk",
        "bssid",
        "mac",
        "addr",
        "peer",
        "client_mac",
        "peer_mac",
        "key",
        "pmk",
        "lmk",
    }
)
_REDACT_RE = re.compile(
    r"\b(" + "|".join(sorted(REDACTED_KEYS)) + r")=([^\s]+)",
    re.IGNORECASE,
)
_MAC_RE = re.compile(r"\b[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}\b")


def _redact_line(line: str) -> str:
    clean = _REDACT_RE.sub(lambda m: f"{m.group(1)}=<redacted>", line)
    return _MAC_RE.sub("<redacted_mac>", clean)


def parse_rc1_line(line: str) -> tuple[str, dict[str, Any]] | None:
    """Parse one RC1 UART/transcript line without retaining secrets or MACs."""
    text = line.strip()
    if text.startswith("< "):
        text = text[2:].lstrip()
    if not text:
        return None
    if text.startswith("FGSCAN RESULT"):
        return "FGSCAN_RESULT", {"active": "TYPE:ACTIVE" in text}
    if text.startswith("FGSCAN ERR "):
        code = text[len("FGSCAN ERR ") :].strip().split()[0]
        return "FGSCAN_ERR", {"code": code}
    if text.startswith("FGCAP "):
        fields_cap: dict[str, Any] = {}
        for tok in text.split()[1:]:
            if ":" in tok:
                k, v = tok.split(":", 1)
                fields_cap[k.lower()] = _coerce_value(v)
        return "FGCAP", fields_cap
    parts = text.split()
    cmd = parts[0]
    if cmd not in RC1_KV_PREFIXES:
        return None
    fields: dict[str, Any] = {}
    start_idx = 1
    if cmd == "UTASK" and len(parts) > 1 and "=" not in parts[1]:
        fields["subcmd"] = parts[1]
        start_idx = 2
    for tok in parts[start_idx:]:
        if "=" not in tok:
            continue
        k, v = tok.split("=", 1)
        if k.lower() in REDACTED_KEYS:
            continue
        if k in (
            "boot_id",
            "boot_reason",
            "cd0c",
            "cd0c_last",
            "console",
            "fw",
            "iq_tx",
            "profile",
            "owner",
            "rf_owner",
            "step",
            "reason",
            "stop_reason",
            "status",
            "stage",
            "prev_fault_svc",
            "prev_fault_stage",
        ):
            fields[k] = v
        else:
            fields[k] = _coerce_value(v)
    return cmd, fields


def parse_rc1_transcript(lines: list[str]) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    for line in lines:
        rec = parse_rc1_line(line)
        if rec is not None:
            out.append(rec)
    return out


class FakeRadioSerial:
    """Stateful fake ESP32-S3 Unified Radio OS serial simulator for offline testing.

    Implements ``write``, ``flush``, ``readline``, ``reset_input_buffer``, and
    ``close`` so both ``test_rc1_tx_suite.py --mock-serial`` and
    ``run_rc1_endurance.py`` can run full deterministic positive/negative tests
    without live hardware or COM ports.
    """

    SCOPE_BITS: dict[str, int] = {
        "wifi_scan": 1 << 0,
        "wifi_sta": 1 << 1,
        "ble_adv": 1 << 2,
        "sdr_tx": 1 << 3,
        "ble_gatt": 1 << 4,
        "wifi_ap": 1 << 5,
        "espnow": 1 << 6,
        "std_all": 0x77,
        "all": 0x7F,
    }

    def __init__(
        self,
        *,
        profile: str = "public_unified",
        fw_version: str = "unified-rc1-2",
        boot_id: str = "a1b2c3d4",
        boot_reason: str = "POWERON",
        heap_int_free: int = 126400,
        heap_int_min: int = 63200,
        heap_int_largest: int = 49152,
        stack_hwm: int = 2048,
        bss_margin: int = 56000,
        iram_margin: int = 99000,
        ble_peer_connected: bool = False,
        ble_peer_authenticated: bool = True,
        ble_unauth_rejects: int = 1,
        wifi_peer_connected: bool = False,
        espnow_peer_ack: bool = False,
        inject_power_fail_on: set[str] | None = None,
        inject_mid_op_expiry_on: set[str] | None = None,
        inject_csi_ramp: bool = False,
        inject_guard_fail_on: set[str] | None = None,
        inject_heap_drop_to: int | None = None,
        inject_heap_leak_per_cmd: int = 0,
        inject_reboot_after_cmds: int | None = None,
        inject_wdt_reboot_after_cmds: int | None = None,
        inject_rf_uncertain_on_cmd: int | None = None,
        inject_fault_selftest_fail: bool = False,
        inject_unauth_ble_leak: bool = False,
        inject_obs_drops: int = 0,
        initial_fault_count: int = 0,
        initial_uart_overflows: int = 0,
        initial_uptime_ms: int = 1200,
        inject_fault_on_cmd: int | None = None,
        inject_uart_overflow_on_cmd: int | None = None,
        inject_bridge_glitch_on_first_line: bool = False,
        inject_pre_rx_junk: list[str] | None = None,
        inject_uinfo_miss_count: int = 0,
        ble_window_adapter: Any = None,
        ble_window_started: threading.Event | None = None,
        ble_window_done: threading.Event | None = None,
        ble_cli_peripheral_adapter: Any = None,
        console: str | None = None,
        clock_fn: Callable[[], float] | None = None,
    ) -> None:
        self.profile = profile
        self.fw_version = fw_version
        self.boot_id = boot_id
        self.boot_reason = boot_reason
        self.console = console
        self.heap_int_free = heap_int_free
        self.heap_int_min = heap_int_min
        self.heap_int_largest = heap_int_largest
        self.stack_hwm = stack_hwm
        self.bss_margin = bss_margin
        self.iram_margin = iram_margin

        self.ble_peer_connected = ble_peer_connected
        self.ble_peer_authenticated = ble_peer_authenticated
        self.ble_unauth_rejects = ble_unauth_rejects
        self.wifi_peer_connected = wifi_peer_connected
        self.espnow_peer_ack = espnow_peer_ack

        self.inject_power_fail_on = set(inject_power_fail_on or set())
        self.inject_mid_op_expiry_on = set(inject_mid_op_expiry_on or set())
        self.inject_csi_ramp = inject_csi_ramp
        self.inject_guard_fail_on = set(inject_guard_fail_on or set())
        self.inject_heap_drop_to = inject_heap_drop_to
        self.inject_heap_leak_per_cmd = inject_heap_leak_per_cmd
        self.inject_reboot_after_cmds = inject_reboot_after_cmds
        self.inject_wdt_reboot_after_cmds = inject_wdt_reboot_after_cmds
        self.inject_rf_uncertain_on_cmd = inject_rf_uncertain_on_cmd
        self.inject_fault_selftest_fail = inject_fault_selftest_fail
        self.inject_unauth_ble_leak = inject_unauth_ble_leak
        self.inject_obs_drops = inject_obs_drops
        self.initial_uptime_ms = max(0, int(initial_uptime_ms))
        self.inject_fault_on_cmd = inject_fault_on_cmd
        self.inject_uart_overflow_on_cmd = inject_uart_overflow_on_cmd
        self._bridge_glitch_pending = bool(inject_bridge_glitch_on_first_line)
        self._uinfo_misses_remaining = max(0, int(inject_uinfo_miss_count))
        self.ble_window_adapter = ble_window_adapter
        self.ble_window_started = ble_window_started
        self.ble_window_done = ble_window_done
        self.ble_cli_peripheral_adapter = ble_cli_peripheral_adapter
        self._clock = clock_fn or time.monotonic
        self._boot_clock_s = self._clock()

        self.stage = "idle"
        self.rf_uncertain = False
        self.teardown_faults = 0
        self.prev_fault_svc = "none"
        self.prev_fault_stage = "none"
        self.prev_fault_uptime_ms = 0
        self.prev_fault_lease = 0

        self.lab_tx = 0 if profile == "rx_only" else 1
        self.sdr_tx = 1 if profile == "private_lab" else 0
        self.auto_tx = 1 if profile == "private_lab" else 0
        self.armed = bool(self.auto_tx)
        self.scope_mask = 0x7F if self.armed else 0
        self.deadline_s: float | None = None
        self.last_reason = "lab_auto" if self.armed else "boot"
        self.arm_count = 0
        self.disarm_count = 0
        self.deny_count = 0
        self.expiry_count = 0

        self.wifi_req_qdbm = 8
        self.wifi_actual_qdbm = 8
        self.ble_req_dbm = -9
        self.ble_actual_dbm = -9

        self.rf_owner = "IDLE"
        self.lease_id = 0
        self.total_leases = 0
        self.wifi_leases = 0
        self.sdr_leases = 0
        self.ble_leases = 0
        self.fault_count = max(0, int(initial_fault_count))
        self.uart_overflows = max(0, int(initial_uart_overflows))
        self.cmd_count = 0
        self.closed = False
        self.cmds_received: list[str] = []
        self._rx_queue: list[bytes] = [
            (line + "\n").encode("utf-8") for line in (inject_pre_rx_junk or [])
        ]

    def reset_input_buffer(self) -> None:
        self._rx_queue.clear()

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True

    def readline(self) -> bytes:
        if self._rx_queue:
            return self._rx_queue.pop(0)
        return b""

    def _emit(self, line: str) -> None:
        self._rx_queue.append((line + "\n").encode("utf-8"))

    def _scope_name(self, mask: int) -> str:
        if mask == 0:
            return "none"
        for name, bit in self.SCOPE_BITS.items():
            if mask == bit:
                return name
        return "mixed"

    def _check_expiry(self) -> None:
        if self.armed and self.deadline_s is not None and self._clock() >= self.deadline_s:
            self.armed = False
            self.scope_mask = 0
            self.deadline_s = None
            self.expiry_count += 1
            self.disarm_count += 1
            self.last_reason = "expired"

    def _gate_check(self, scope_name: str) -> bool:
        self._check_expiry()
        bit = self.SCOPE_BITS[scope_name]
        if not self.armed or (self.scope_mask & bit) != bit:
            self.deny_count += 1
            return False
        return True

    def _disarm(self, reason: str) -> None:
        if self.armed:
            self.armed = False
            self.scope_mask = 0
            self.deadline_s = None
            self.disarm_count += 1
        self.last_reason = reason

    def _parse_kv(self, tokens: list[str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for tok in tokens:
            if "=" in tok:
                k, v = tok.split("=", 1)
                out[k] = v
        return out

    def _guard_flag(self, cmd: str) -> int:
        return 0 if cmd in self.inject_guard_fail_on else 1

    def _uptime_ms(self) -> int:
        elapsed_ms = max(0.0, (self._clock() - self._boot_clock_s) * 1000.0)
        return self.initial_uptime_ms + int(elapsed_ms)

    def write(self, data: bytes) -> None:
        raw_text = data.decode("utf-8", errors="replace")
        if self._bridge_glitch_pending:
            self._bridge_glitch_pending = False
            corrupted = ("xx" + raw_text).strip()
            self._emit(f"UERR code=EUNKNOWN msg={corrupted or 'xx'}")
            return
        text = raw_text.strip()
        if not text:
            return
        self.cmds_received.append(text)
        self.cmd_count += 1
        if self.inject_heap_leak_per_cmd:
            self.heap_int_free = max(0, self.heap_int_free - self.inject_heap_leak_per_cmd)
            self.heap_int_min = min(self.heap_int_min, self.heap_int_free)
        if self.inject_heap_drop_to is not None and self.cmd_count >= 3:
            self.heap_int_min = min(self.heap_int_min, self.inject_heap_drop_to)
        if self.inject_fault_on_cmd is not None and self.cmd_count == self.inject_fault_on_cmd:
            self.fault_count += 1
        if self.inject_uart_overflow_on_cmd is not None and self.cmd_count == self.inject_uart_overflow_on_cmd:
            self.uart_overflows += 1
        if self.inject_rf_uncertain_on_cmd is not None and self.cmd_count == self.inject_rf_uncertain_on_cmd:
            self.rf_uncertain = True
            self.teardown_faults += 1
            self.fault_count += 1
            self._disarm("teardown_fault")
        if self.inject_reboot_after_cmds is not None and self.cmd_count == self.inject_reboot_after_cmds:
            self.boot_id = "deadbeef"
            self.boot_reason = "SW"
            self.initial_uptime_ms = 500
            self._boot_clock_s = self._clock()
            self.fault_count = 0
            self.uart_overflows = 0
            self.rf_uncertain = False
            self._disarm("boot")
        if self.inject_wdt_reboot_after_cmds is not None and self.cmd_count == self.inject_wdt_reboot_after_cmds:
            self.prev_fault_svc = "ble_rx"
            self.prev_fault_stage = "ble_deinit"
            self.prev_fault_uptime_ms = self._uptime_ms()
            self.prev_fault_lease = self.lease_id
            self.boot_id = "wdt5dead"
            self.boot_reason = "TASK_WDT"
            self.initial_uptime_ms = 500
            self._boot_clock_s = self._clock()
            self.fault_count = 0
            self.uart_overflows = 0
            self.rf_uncertain = False
            self._disarm("boot")
        self._handle(text)

    def _handle(self, line: str) -> None:
        parts = line.split()
        cmd = parts[0]
        kv = self._parse_kv(parts[1:])

        if cmd == "UINFO":
            if self._uinfo_misses_remaining > 0:
                self._uinfo_misses_remaining -= 1
                return
            console_bits = (
                f" sdr_bank=0x3fcb0000-0x3fce0000 sdr_max_samples=16380 rates=80,40,16"
                f" gain_max=82 baud=115200 iq_tx={self.console} console={self.console}"
                f" usb_jtag={1 if self.console == 'usb_jtag' else 0}"
                if self.console
                else ""
            )
            self._emit(
                f"UINFO fw={self.fw_version} profile={self.profile} target=esp32s3 idf=v6.1.1 "
                f"rx_only={1 - self.lab_tx} lab_tx={self.lab_tx} sdr_tx={self.sdr_tx} "
                f"auto_tx={self.auto_tx} ble=1 gatt={self.lab_tx} wifi_ap={self.lab_tx} "
                f"espnow={self.lab_tx}{console_bits} boot_reason={self.boot_reason} boot_id={self.boot_id} "
                f"uptime_ms={self._uptime_ms()} stage={self.stage} "
                f"rf_uncertain={1 if self.rf_uncertain else 0} teardown_faults={self.teardown_faults} "
                f"prev_fault_svc={self.prev_fault_svc} prev_fault_stage={self.prev_fault_stage} "
                f"prev_fault_uptime_ms={self.prev_fault_uptime_ms} prev_fault_lease={self.prev_fault_lease} "
                f"guard_ok={self._guard_flag(cmd)}"
            )
            return

        if cmd == "fgcap":
            flags = "CSI,SDR,BLE"
            if self.lab_tx:
                flags += ",WIFI_TX,BLE_ADV,BLE_GATT,WIFI_AP,ESPNOW"
            if self.sdr_tx:
                flags += ",SDR_TX"
            self._emit(
                f"FGCAP API:2 CHIP:ESP32S3 PROFILE:{self.profile} SDR:1 BLE:1 LTE_RX:0 "
                f"LAB_TX:{self.lab_tx} TX_ARMED:{1 if self.armed else 0} GATT:{self.lab_tx} "
                f"WIFI_AP:{self.lab_tx} ESPNOW:{self.lab_tx} SDR_TX:{self.sdr_tx} FLAGS:{flags}"
            )
            return

        if cmd == "UMEM":
            g = self._guard_flag(cmd)
            self._emit(
                f"UMEM iram_margin={self.iram_margin} bss_margin={self.bss_margin} "
                f"heap_int_free={self.heap_int_free} heap_int_min={self.heap_int_min} "
                f"heap_int_largest={self.heap_int_largest} stack_hwm={self.stack_hwm} "
                f"guard_ok={g} guard_b0={g} guard_b1={g} guard_b2={g}"
            )
            return

        if cmd == "USTATUS":
            g = self._guard_flag(cmd)
            console_bits = (
                f" console={self.console} iq_tx={self.console} usb_jtag={1 if self.console == 'usb_jtag' else 0}"
                if self.console
                else ""
            )
            self._emit(
                f"USTATUS owner={self.rf_owner} lease_id={self.lease_id} total_leases={self.total_leases} "
                f"wifi_leases={self.wifi_leases} sdr_leases={self.sdr_leases} ble_leases={self.ble_leases} "
                f"overlap_rejects=0 fault_count={self.fault_count} cleanup_count=0 "
                f"tx_armed={1 if self.armed else 0} tx_scope={self._scope_name(self.scope_mask)} "
                f"uart_overflows={self.uart_overflows} obs_drops={self.inject_obs_drops} "
                f"uptime_ms={self._uptime_ms()} stage={self.stage} "
                f"rf_uncertain={1 if self.rf_uncertain else 0} teardown_faults={self.teardown_faults} "
                f"prev_fault_svc={self.prev_fault_svc} prev_fault_stage={self.prev_fault_stage} "
                f"prev_fault_uptime_ms={self.prev_fault_uptime_ms} prev_fault_lease={self.prev_fault_lease} "
                f"guard_ok={g} guard_b0={g} guard_b1={g} guard_b2={g}{console_bits}"
            )
            return

        if cmd == "UTASK" and len(parts) > 1 and parts[1] == "stats":
            self._emit(
                "UTASK stats admitted=10 rejected=0 completed=10 failed=0 canceled=0 "
                "deadline_misses=0 restoration_failures=0 queue_depth=0 queue_peak=1"
            )
            return

        if cmd == "UTX_STATUS":
            self._check_expiry()
            rem_ms = 0
            if self.armed and self.deadline_s is not None:
                rem_ms = max(0, int((self.deadline_s - self._clock()) * 1000.0))
            self._emit(
                f"UTX_STATUS build_enabled={self.lab_tx} sdr_tx_enabled={self.sdr_tx} "
                f"gatt_enabled={self.lab_tx} armed={1 if self.armed else 0} "
                f"auto_arm={self.auto_tx} scope={self._scope_name(self.scope_mask)} "
                f"scope_mask=0x{self.scope_mask:02x} remaining_ms={rem_ms} "
                f"arm_count={self.arm_count} disarm_count={self.disarm_count} "
                f"deny_count={self.deny_count} expiry_count={self.expiry_count} cancel_count=0 "
                f"rf_owner={self.rf_owner} reason={self.last_reason} "
                f"rf_uncertain={1 if self.rf_uncertain else 0}"
            )
            return

        if cmd == "UTX_ARM":
            if kv.get("confirm") != "1":
                self._emit("UERR code=EINVAL msg=utx_arm_confirm_required")
                return
            if not self.lab_tx:
                self.deny_count += 1
                self._emit("UTX_ARM ok=0 scope=none ms=0 err=262 reason=build_disabled")
                return
            scope_str = kv.get("scope", "")
            ms = int(kv.get("ms", "0") or 0)
            if scope_str not in self.SCOPE_BITS or ms < 1000 or ms > 60000:
                self.deny_count += 1
                self._emit(f"UTX_ARM ok=0 scope={scope_str or 'none'} ms={ms} err=258 reason=bad_arm_arg")
                return
            if scope_str == "sdr_tx" and not self.sdr_tx:
                self.deny_count += 1
                self._emit(f"UTX_ARM ok=0 scope=sdr_tx ms={ms} err=262 reason=sdr_tx_disabled")
                return
            mask = self.SCOPE_BITS[scope_str]
            if not self.sdr_tx:
                mask &= ~self.SCOPE_BITS["sdr_tx"]
            self.armed = True
            self.scope_mask = mask
            self.deadline_s = self._clock() + (ms / 1000.0)
            self.arm_count += 1
            self.last_reason = "armed"
            self._emit(f"UTX_ARM ok=1 scope={self._scope_name(mask)} ms={ms} err=0")
            return

        if cmd == "UTX_DISARM":
            self._disarm("manual")
            self.rf_owner = "IDLE"
            self._emit("UTX_DISARM ok=1 rf_owner=IDLE tx_armed=0")
            return

        if cmd in ("STOP", "stopscan"):
            self._disarm("stop")
            self.rf_owner = "IDLE"
            self._emit("USTOP ok=1 rf_owner=IDLE tx_armed=0 reason=stop")
            return

        if cmd == "UTX_POWER_SELFTEST":
            self._emit(
                "UTX_POWER_SELFTEST ok=1 defaults=1 wifi_high=1 wifi_low=1 "
                "ble_high=1 ble_low=1 sdr_uncal=1 conn_fail_closed=1 cap_exceed_rejected=1 sdr_calibrated=0"
            )
            return

        if cmd == "UTX_POWER":
            self._emit(
                f"UTX_POWER wifi_req_qdbm={self.wifi_req_qdbm} wifi_actual_qdbm={self.wifi_actual_qdbm} "
                f"wifi_applied=1 wifi_min_qdbm=8 wifi_cap_qdbm=34 "
                f"ble_req_dbm={self.ble_req_dbm} ble_actual_dbm={self.ble_actual_dbm} "
                f"ble_applied=1 ble_min_dbm=-12 ble_cap_dbm=0 sdr_calibrated=0"
            )
            return

        if cmd == "UTX_POWER_SET":
            if "wifi_qdbm" in kv:
                wq = int(kv["wifi_qdbm"])
                if wq < 8 or wq > 34:
                    self._emit("UTX_POWER_SET ok=0 err=258 step=wifi_range")
                    return
                self.wifi_req_qdbm = wq
                self.wifi_actual_qdbm = wq
            if "ble_dbm" in kv:
                bd = int(kv["ble_dbm"])
                if bd < -12 or bd > 0:
                    self._emit("UTX_POWER_SET ok=0 err=258 step=ble_range")
                    return
                self.ble_req_dbm = bd
                self.ble_actual_dbm = bd
            self._emit(
                f"UTX_POWER_SET ok=1 wifi_req_qdbm={self.wifi_req_qdbm} "
                f"ble_req_dbm={self.ble_req_dbm} sdr_calibrated=0"
            )
            return

        if cmd == "UWIFI_TX_SELFTEST":
            self._emit(
                f"UWIFI_TX_SELFTEST ok={self.lab_tx} built={self.lab_tx} ap_disarmed=1 "
                "espnow_disarmed=1 bad_pass=1 bad_ch=1 bad_count=1 "
                "echo_crc_ok=1 espnow_frame_ok=1 espnow_auth_ok=1"
            )
            return

        if cmd == "UBLE_GATT_SELFTEST":
            self._emit(
                f"UBLE_GATT_SELFTEST ok={self.lab_tx} built={self.lab_tx} init=1 svcs=1 power=1 "
                f"auth_policy_ok=1 unauth_rejected=1 pwr_fail_closed_ok=1 "
                f"ble_pwr_dbm={self.ble_actual_dbm} guard_ok={self._guard_flag(cmd)}"
            )
            return

        if cmd == "UFAULT_SELFTEST":
            g = self._guard_flag(cmd)
            if self.inject_fault_selftest_fail:
                self.rf_uncertain = True
                self._emit(
                    f"UFAULT_SELFTEST ok=0 wdt_ok=1 teardown_lockout_ok=1 tx_disarmed_ok=1 "
                    f"admission_blocked_ok=1 bounded_timeout_ok=1 rtc_diag_ok=1 restore_ok=0 "
                    f"rf_uncertain=1 rf_owner={self.rf_owner} tx_armed={1 if self.armed else 0} guard_ok={g}"
                )
            else:
                self._disarm("fault_selftest")
                self.rf_owner = "IDLE"
                self.rf_uncertain = False
                self._emit(
                    f"UFAULT_SELFTEST ok={g} wdt_ok=1 teardown_lockout_ok=1 tx_disarmed_ok=1 "
                    f"admission_blocked_ok=1 bounded_timeout_ok=1 rtc_diag_ok=1 restore_ok=1 "
                    f"rf_uncertain=0 rf_owner=IDLE tx_armed=0 guard_ok={g}"
                )
            return

        if cmd == "USDR_TX":
            if not self.sdr_tx:
                self._emit("USDR_TX ok=0 guard_ok=1 step=build_disabled stop_reason=build_disabled rf_owner=IDLE tx_armed=0 err=262")
            elif not self._gate_check("sdr_tx"):
                self._emit("USDR_TX ok=0 guard_ok=1 step=tx_gate stop_reason=tx_gate rf_owner=IDLE tx_armed=0 err=259")
            else:
                self._emit("USDR_TX ok=1 bursts_done=10 guard_ok=1 step=ok stop_reason=completed rf_owner=IDLE tx_armed=1 err=0")
            return

        if self.rf_uncertain and cmd in (
            "UWIFI",
            "USDR",
            "UBLE",
            "UCSI",
            "USCHED",
            "UCYCLE3",
            "UWIFI_ACTIVE",
            "UWIFI_JOIN",
            "UWIFI_AP",
            "UBLE_ADV",
            "UBLE_GATT_SRV",
            "UBLE_GATT_CLI",
            "UESPNOW",
        ):
            self._emit(
                f"{cmd} ok=0 guard_ok={self._guard_flag(cmd)} step=rf_uncertain "
                f"stop_reason=rf_uncertain rf_owner=IDLE tx_armed=0 err=259"
            )
            return

        # Passive radio operations
        if cmd == "UWIFI":
            self.lease_id += 1
            self.total_leases += 1
            self.wifi_leases += 1
            g = self._guard_flag(cmd)
            self._emit(
                f"UWIFI ok={g} lease_id={self.lease_id} channel={kv.get('channel', 6)} "
                f"ms={kv.get('ms', 600)} frames=24 mgmt=20 data=4 ctrl=0 rx_err=0 "
                f"guard_ok={g} step=ok err=0"
            )
            return

        if cmd == "USDR":
            self.lease_id += 1
            self.total_leases += 1
            self.sdr_leases += 1
            g = self._guard_flag(cmd)
            self._emit(
                f"USDR ok={g} lease_id={self.lease_id} freq={kv.get('freq', 2437)} "
                f"samples={kv.get('samples', 4096)} rate={kv.get('rate', 80)} "
                f"i_var=12.50 q_var=11.80 sentinel_hits=0 guard_ok={g} step=ok err=0"
            )
            return

        if cmd == "UBLE":
            self.lease_id += 1
            self.total_leases += 1
            self.ble_leases += 1
            g = self._guard_flag(cmd)
            self._emit(
                f"UBLE ok={g} lease_id={self.lease_id} ms={kv.get('ms', 600)} "
                f"adv=15 unique_addr=4 guard_ok={g} step=ok err=0"
            )
            return

        if cmd == "UCSI":
            self.lease_id += 1
            self.total_leases += 1
            self.wifi_leases += 1
            g = self._guard_flag(cmd)
            ramp = 1 if self.inject_csi_ramp else 0
            mean_x = 4527 if self.inject_csi_ramp else 1120
            std_x = 2611 if self.inject_csi_ramp else 640
            self._emit(
                f"UCSI ok={1 if (g == 1 and ramp == 0) else 0} channel={kv.get('channel', 6)} "
                f"frames=14 len=256 amp_mean_x100={mean_x} amp_std_x100={std_x} "
                f"ramp_detected={ramp} distinct_means=8 guard_ok={g}"
            )
            return

        if cmd == "USCHED":
            g = self._guard_flag(cmd)
            ramp = 1 if self.inject_csi_ramp else 0
            self._emit(
                f"USCHED ok={1 if (g == 1 and ramp == 0) else 0} policy={kv.get('policy', 'rr')} "
                f"profile={kv.get('profile', '4service')} budget_ms={kv.get('budget_ms', 6000)} "
                f"elapsed_ms={kv.get('budget_ms', 6000)} steps=16 dwell_ms=5400 overhead_ms=600 "
                f"misses=0 utility_x100=4200 ramp_hits={ramp} heap_delta=0 guard_ok={g}"
            )
            return

        if cmd == "UCYCLE3":
            cnt = int(kv.get("count", "1") or 1)
            g = self._guard_flag(cmd)
            ramp = 1 if self.inject_csi_ramp else 0
            for idx in range(1, cnt + 1):
                self._emit(
                    f"UEVT3 cycle={idx} wifi=1 sdr=1 ble=1 ble_adv=10 csi={0 if ramp else 1} "
                    f"csi_frames=12 ramp={ramp} cd0c=0x00000017"
                )
            self._emit(
                f"UCYCLE3 ok={1 if (g == 1 and ramp == 0) else 0} count={cnt} ble_enabled=1 "
                f"wifi_ok={cnt} sdr_ok={cnt} ble_ok={cnt} csi_ok={0 if ramp else cnt} "
                f"ramp_hits={cnt if ramp else 0} heap_int_delta=0 guard_ok={g}"
            )
            return

        # Standard TX operations
        tx_map = {
            "UWIFI_ACTIVE": ("wifi_scan", "wifi"),
            "UWIFI_JOIN": ("wifi_sta", "wifi"),
            "UWIFI_AP": ("wifi_ap", "wifi"),
            "UBLE_ADV": ("ble_adv", "ble"),
            "UBLE_GATT_SRV": ("ble_gatt", "ble"),
            "UBLE_GATT_CLI": ("ble_gatt", "ble"),
            "UESPNOW": ("espnow", "wifi"),
        }
        if cmd in tx_map:
            scope_name, family = tx_map[cmd]
            g = self._guard_flag(cmd)
            if not self.lab_tx:
                self._emit(f"{cmd} ok=0 guard_ok={g} step=tx_disabled stop_reason=build_disabled rf_owner=IDLE tx_armed=0 err=262")
                return
            if not self._gate_check(scope_name):
                self._emit(f"{cmd} ok=0 guard_ok={g} step=tx_gate stop_reason=tx_gate rf_owner=IDLE tx_armed={1 if self.armed else 0} err=259")
                return

            self.lease_id += 1
            self.total_leases += 1
            if family == "ble":
                self.ble_leases += 1
            else:
                self.wifi_leases += 1

            if cmd in self.inject_power_fail_on:
                self._disarm("fault")
                self.rf_owner = "IDLE"
                self._emit(
                    f"{cmd} ok=0 lease_id={self.lease_id} guard_ok={g} "
                    f"step=tx_power stop_reason=tx_power_fault rf_owner=IDLE tx_armed=0 err=-1"
                )
                return

            if cmd in self.inject_mid_op_expiry_on:
                self._disarm("expired")
                self.expiry_count += 1
                self.rf_owner = "IDLE"
                self._emit(
                    f"{cmd} ok=0 lease_id={self.lease_id} guard_ok={g} "
                    f"step=expired stop_reason=expired rf_owner=IDLE tx_armed=0 err=259"
                )
                return

            self.rf_owner = "IDLE"
            if cmd == "UWIFI_ACTIVE":
                self._emit(
                    f"UWIFI_ACTIVE ok=1 lease_id={self.lease_id} channel={kv.get('channel', 0)} "
                    f"ap_count=3 tx_pwr_qdbm={self.wifi_actual_qdbm} guard_ok={g} step=ok stop_reason=completed rf_owner=IDLE tx_armed=1 err=0"
                )
            elif cmd == "UBLE_ADV":
                self._emit(
                    f"UBLE_ADV ok=1 enabled=1 lease_id={self.lease_id} ms={kv.get('ms', 1000)} "
                    f"ble_pwr_dbm={self.ble_actual_dbm} guard_ok={g} step=ok stop_reason=completed rf_owner=IDLE tx_armed=1 err=0"
                )
            elif cmd == "UBLE_GATT_SRV":
                auth_mode = kv.get("auth", "mitm")
                if self.ble_window_adapter is not None:
                    self.ble_window_adapter.advertising = True
                    if self.ble_window_started is not None:
                        self.ble_window_started.set()
                    if self.ble_window_done is not None:
                        self.ble_window_done.wait(timeout=5.0)
                    self.ble_window_adapter.stop_advertising()
                    conn = 1 if self.ble_window_adapter.connect_count >= 1 else 0
                    auth = 1 if self.ble_window_adapter.auth_connect_count >= 1 else 0
                    unauth_rej = int(self.ble_window_adapter.unauth_rejects)
                    writes = int(self.ble_window_adapter.writes)
                    reads = int(self.ble_window_adapter.reads)
                    notifies = int(self.ble_window_adapter.notifies)
                    rx_b = writes * 35
                    tx_b = (notifies + reads) * 38
                    integrity_ok = 1 if (auth and writes >= 1 and notifies >= 1 and reads >= 1) else 0
                    if auth:
                        sr = "peer_disconnect"
                    elif unauth_rej > 0:
                        sr = "auth_reject"
                    else:
                        sr = "completed"
                else:
                    conn = 1 if self.ble_peer_connected else 0
                    auth = 1 if (conn and self.ble_peer_authenticated and not self.inject_unauth_ble_leak) else 0
                    unauth_rej = 0 if self.inject_unauth_ble_leak else self.ble_unauth_rejects
                    writes = 3 if conn else 0
                    reads = 3 if conn else 0
                    notifies = 3 if conn else 0
                    rx_b = 108 if conn else 0
                    tx_b = 120 if conn else 0
                    integrity_ok = 1 if conn else 0
                    sr = "peer_disconnect" if conn else "completed"
                self._emit(
                    f"UBLE_GATT_SRV ok=1 connected={conn} authenticated={auth} auth_mode={auth_mode} "
                    f"unauth_rejects={unauth_rej} lease_id={self.lease_id} ms={kv.get('ms', 3000)} "
                    f"writes={writes} reads={reads} notifies={notifies} rx_pkts={writes} tx_pkts={notifies} "
                    f"rx_bytes={rx_b} tx_bytes={tx_b} crc_err=0 integrity_ok={integrity_ok} "
                    f"ble_pwr_dbm={self.ble_actual_dbm} elapsed_us=3000000 guard_ok={g} step=ok "
                    f"stop_reason={sr} rf_owner=IDLE tx_armed=1 err=0"
                )
            elif cmd == "UWIFI_AP":
                sta = 1 if self.wifi_peer_connected else 0
                pkts = 5 if sta else 0
                b_cnt = 180 if sta else 0
                self._emit(
                    f"UWIFI_AP ok=1 lease_id={self.lease_id} ch={kv.get('ch', 11)} ms={kv.get('ms', 4000)} "
                    f"port={kv.get('port', 3333)} sta_joined={sta} clients_connected={sta} "
                    f"rx_pkts={pkts} tx_pkts={pkts} rx_bytes={b_cnt} tx_bytes={b_cnt} "
                    f"crc_err=0 integrity_ok={sta} tx_pwr_qdbm={self.wifi_actual_qdbm} elapsed_us=4000000 "
                    f"guard_ok={g} step=ok stop_reason=completed rf_owner=IDLE tx_armed=1 err=0"
                )
            elif cmd == "UWIFI_JOIN":
                conn = 1 if self.wifi_peer_connected else 0
                pkts = 3 if conn else 0
                b_cnt = 108 if conn else 0
                self._emit(
                    f"UWIFI_JOIN ok={conn} connected={conn} ip_acquired={conn} lease_id={self.lease_id} "
                    f"channel=6 rssi=-48 rx_pkts={pkts} tx_pkts={pkts} rx_bytes={b_cnt} tx_bytes={b_cnt} "
                    f"crc_err=0 integrity_ok={conn} tx_pwr_qdbm={self.wifi_actual_qdbm} elapsed_us=2500000 "
                    f"guard_ok={g} step=ok stop_reason={'completed' if conn else 'timeout'} rf_owner=IDLE tx_armed=1 err={0 if conn else 263}"
                )
            elif cmd == "UESPNOW":
                req = int(kv.get("count", "5") or 5)
                mode = kv.get("mode", "ping")
                bound = 1 if (self.espnow_peer_ack or "peer" in kv) else 0
                enc = 1 if (bound and (self.espnow_peer_ack or "key" in kv)) else 0
                ack = req if (self.espnow_peer_ack and bound and enc) else 0
                integ = 1 if (ack >= 1 and enc == 1) else 0
                self._emit(
                    f"UESPNOW ok=1 mode={mode} peer_bound={bound} encrypted={enc} lease_id={self.lease_id} "
                    f"ch={kv.get('ch', 11)} sent={req} req={req} send_acked={req} rx_pkts={ack} acks_ok={ack} "
                    f"rx_bytes={ack * 32} tx_bytes={req * 32} crc_err=0 auth_err=0 integrity_ok={integ} "
                    f"tx_pwr_qdbm={self.wifi_actual_qdbm} elapsed_us=500000 guard_ok={g} step=ok "
                    f"stop_reason=completed rf_owner=IDLE tx_armed=1 err=0"
                )
            else:  # UBLE_GATT_CLI
                auth_mode = kv.get("auth", "mitm")
                use_scan = kv.get("svc") == "1" or "name" in kv
                msg = kv.get("msg", "ping")
                if self.ble_cli_peripheral_adapter is not None:
                    if not self.ble_cli_peripheral_adapter.is_advertising():
                        self._emit(
                            f"UBLE_GATT_CLI ok=0 connected=0 authenticated=0 auth_mode={auth_mode} "
                            f"discovered=0 svc=0 chr=0 subscribed=0 wrote=0 notify_ok=0 read_ok=0 "
                            f"echo_match=0 integrity_ok=0 read_len=0 rx_bytes=0 tx_bytes=0 "
                            f"ble_pwr_dbm={self.ble_actual_dbm} elapsed_us=4000000 guard_ok={g} "
                            f"step={'scan_not_found' if use_scan else 'connect_timeout'} "
                            f"stop_reason=timeout rf_owner=IDLE tx_armed=1 err=263"
                        )
                    else:
                        crc = zlib.crc32(msg.encode("ascii")) & 0xFFFFFFFF
                        req_bytes = f"FGECHO seq=1 crc={crc:08x} data={msg}".encode("ascii")
                        self.ble_cli_peripheral_adapter.simulate_subscribe(1)
                        notified_reply, ok_w, _ = self.ble_cli_peripheral_adapter.simulate_write(
                            req_bytes, encrypted=True
                        )
                        read_reply = self.ble_cli_peripheral_adapter.simulate_read(encrypted=True)
                        expected_prefix = f"FGACK seq=1 crc={crc:08x} ".encode("ascii")
                        notify_ok = 1 if (ok_w and notified_reply.startswith(expected_prefix)) else 0
                        echo_match = 1 if (read_reply.startswith(expected_prefix) and read_reply.endswith(f" data={msg}".encode("ascii"))) else 0
                        integ = 1 if (echo_match == 1 and notify_ok == 1) else 0
                        self._emit(
                            f"UBLE_GATT_CLI ok={integ} connected=1 authenticated=1 auth_mode={auth_mode} "
                            f"discovered={1 if use_scan else 0} svc=1 chr=1 subscribed=1 wrote=1 "
                            f"notify_ok={notify_ok} read_ok=1 echo_match={echo_match} integrity_ok={integ} "
                            f"read_len={len(read_reply)} rx_bytes={len(notified_reply) + len(read_reply)} "
                            f"tx_bytes={len(req_bytes)} ble_pwr_dbm={self.ble_actual_dbm} elapsed_us=1200000 "
                            f"guard_ok={g} step={'ok' if integ else 'integrity_fail'} "
                            f"stop_reason={'completed' if integ else 'fault'} rf_owner=IDLE tx_armed=1 "
                            f"err={0 if integ else -1}"
                        )
                else:
                    conn = 1 if self.ble_peer_connected else 0
                    disc = conn if use_scan else 0
                    fail_step = "scan_not_found" if use_scan else "connect_timeout"
                    self._emit(
                        f"UBLE_GATT_CLI ok={conn} connected={conn} authenticated={conn} auth_mode={auth_mode} "
                        f"discovered={disc} svc={conn} chr={conn} subscribed={conn} wrote={conn} "
                        f"notify_ok={conn} read_ok={conn} echo_match={conn} integrity_ok={conn} "
                        f"read_len={32 if conn else 0} rx_bytes={32 if conn else 0} tx_bytes={32 if conn else 0} "
                        f"ble_pwr_dbm={self.ble_actual_dbm} elapsed_us=1500000 guard_ok={g} "
                        f"step={'ok' if conn else fail_step} "
                        f"stop_reason={'completed' if conn else 'timeout'} rf_owner=IDLE tx_armed=1 err={0 if conn else 263}"
                    )
            return

        self._emit(f"UERR code=EUNKNOWN msg={cmd}")


@dataclass
class Rc1Evaluation:
    passed: bool
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    qualifications: dict[str, dict[str, Any]] = field(default_factory=dict)
    release_qualified: bool = False
    summary: dict[str, Any] = field(default_factory=dict)


def _check(ev: Rc1Evaluation, name: str, ok: bool, detail: str = "") -> None:
    ev.checks[name] = bool(ok)
    if not ok:
        ev.failures.append(f"{name}: {detail}" if detail else name)


def _set_qual(ev: Rc1Evaluation, name: str, status: str, detail: str, **extra: Any) -> None:
    entry: dict[str, Any] = {"status": status, "detail": detail}
    entry.update(extra)
    ev.qualifications[name] = entry


def _check_fault_selftest_and_rf_uncertain(
    records: list[tuple[str, dict[str, Any]]],
    ev: Rc1Evaluation,
    *,
    fw_is_rc1_2: bool,
    require_fault_selftest: bool,
) -> tuple[bool, int, int]:
    """Validate RC1-2 ``UFAULT_SELFTEST`` and fail-closed ``rf_uncertain=0`` invariants."""
    fault_tests = [f for c, f in records if c == "UFAULT_SELFTEST"]
    rf_uncertain_hits = 0
    teardown_faults_samples: list[int] = []
    saw_rf_uncertain_field = False

    for cmd, f in records:
        if cmd in ("UINFO", "USTATUS", "UTX_STATUS", "UFAULT_SELFTEST"):
            if "rf_uncertain" in f and f["rf_uncertain"] is not None:
                saw_rf_uncertain_field = True
                if int(f["rf_uncertain"]) != 0:
                    rf_uncertain_hits += 1
            if cmd in ("UINFO", "USTATUS") and "teardown_faults" in f and f["teardown_faults"] is not None:
                teardown_faults_samples.append(int(f["teardown_faults"]))
        if str(f.get("step", "")) == "rf_uncertain" or str(f.get("stop_reason", "")) == "rf_uncertain":
            rf_uncertain_hits += 1

    teardown_faults_delta = 0
    if len(teardown_faults_samples) >= 2:
        prev_tf = teardown_faults_samples[0]
        for cur_tf in teardown_faults_samples[1:]:
            teardown_faults_delta += (cur_tf - prev_tf) if cur_tf >= prev_tf else max(0, cur_tf)
            prev_tf = cur_tf
    elif len(teardown_faults_samples) == 1:
        teardown_faults_delta = max(0, teardown_faults_samples[0])

    fault_st_ok = bool(fault_tests) and all(
        t.get("ok") == 1
        and t.get("wdt_ok", 1) == 1
        and t.get("teardown_lockout_ok", 1) == 1
        and t.get("tx_disarmed_ok", 1) == 1
        and t.get("admission_blocked_ok", 1) == 1
        and t.get("bounded_timeout_ok", 1) == 1
        and t.get("rtc_diag_ok", 1) == 1
        and t.get("restore_ok", 1) == 1
        and t.get("rf_uncertain", 0) == 0
        and str(t.get("rf_owner", "IDLE")) in IDLE_OWNERS
        and t.get("tx_armed", 0) == 0
        and t.get("guard_ok", 1) == 1
        for t in fault_tests
    )
    if fault_tests or require_fault_selftest or fw_is_rc1_2:
        _check(
            ev,
            "fault_selftest_ok",
            fault_st_ok,
            f"count={len(fault_tests)} recs={fault_tests[:2]}",
        )
    if saw_rf_uncertain_field or rf_uncertain_hits > 0 or teardown_faults_delta > 0 or require_fault_selftest or fw_is_rc1_2:
        _check(
            ev,
            "rf_uncertain_clear",
            rf_uncertain_hits == 0 and teardown_faults_delta == 0,
            f"rf_uncertain_hits={rf_uncertain_hits} teardown_faults_delta={teardown_faults_delta}",
        )
    return fault_st_ok, rf_uncertain_hits, teardown_faults_delta


def _evaluate_rx_only_session(
    records: list[tuple[str, dict[str, Any]]],
    ev: Rc1Evaluation,
    *,
    require_fault_selftest: bool = False,
) -> Rc1Evaluation:
    """Fail-closed contract evaluation for the optional ``rx_only`` S3 build."""
    uinfos = [f for c, f in records if c == "UINFO"]
    fgcaps = [f for c, f in records if c == "FGCAP"]
    utx_st = [f for c, f in records if c == "UTX_STATUS"]
    utx_arms = [f for c, f in records if c == "UTX_ARM"]
    ustatuses = [f for c, f in records if c == "USTATUS"]
    ucsis = [f for c, f in records if c == "UCSI"]
    tx_cmds = ("UWIFI_ACTIVE", "UWIFI_JOIN", "UBLE_ADV", "UBLE_GATT_SRV", "UBLE_GATT_CLI", "UWIFI_AP", "UESPNOW", "USDR_TX")
    tx_recs = [(c, f) for c, f in records if c in tx_cmds]
    fw_is_rc1_2 = bool(uinfos) and str(uinfos[0].get("fw", "")).startswith("unified-rc1-2")

    if uinfos:
        u = uinfos[0]
        _check(
            ev,
            "uinfo_rx_only",
            u.get("profile") == "rx_only"
            and u.get("rx_only") == 1
            and u.get("lab_tx") == 0
            and u.get("sdr_tx") == 0
            and u.get("auto_tx") == 0,
            f"got profile={u.get('profile')!r} rx_only={u.get('rx_only')!r} lab_tx={u.get('lab_tx')!r}",
        )
    else:
        _check(ev, "uinfo_rx_only", False, "no UINFO line found")

    if fgcaps:
        fc = fgcaps[0]
        _check(
            ev,
            "fgcap_rx_only",
            str(fc.get("profile", "")) == "rx_only"
            and fc.get("lab_tx") == 0
            and fc.get("gatt", 0) == 0
            and fc.get("wifi_ap", 0) == 0
            and fc.get("espnow", 0) == 0
            and fc.get("sdr_tx", 0) == 0,
            f"got FGCAP={fc}",
        )

    _check_fault_selftest_and_rf_uncertain(
        records,
        ev,
        fw_is_rc1_2=fw_is_rc1_2,
        require_fault_selftest=require_fault_selftest,
    )

    _check(
        ev,
        "rx_only_arm_rejected",
        bool(utx_arms) and all(a.get("ok") == 0 for a in utx_arms),
        f"utx_arms={len(utx_arms)} admitted={sum(1 for a in utx_arms if a.get('ok') == 1)}",
    )
    _check(
        ev,
        "rx_only_all_tx_rejected",
        bool(tx_recs) and all(f.get("ok") == 0 for _, f in tx_recs),
        f"tx_attempts={len(tx_recs)} admitted={sum(1 for _, f in tx_recs if f.get('ok') == 1)}",
    )
    csi_ok = bool(ucsis) and all(u.get("ok") == 1 and u.get("ramp_detected", 0) == 0 and u.get("guard_ok", 1) == 1 for u in ucsis)
    final_disarmed = bool(utx_st) and utx_st[-1].get("armed") == 0
    owner_idle = (not ustatuses) or (str(ustatuses[-1].get("owner", "")) in IDLE_OWNERS)
    _check(
        ev,
        "rx_only_passive_restore",
        csi_ok and final_disarmed and owner_idle,
        f"csi_ok={csi_ok} final_disarmed={final_disarmed} owner_idle={owner_idle}",
    )

    _set_qual(ev, "tx_a_profile_and_gate", QUAL_PASS if ev.checks.get("uinfo_rx_only") and ev.checks.get("rx_only_all_tx_rejected") else QUAL_FAIL, "rx_only fail-closed profile")
    _set_qual(ev, "post_tx_passive_restore", QUAL_PASS if ev.checks.get("rx_only_passive_restore") else QUAL_FAIL, "passive CSI intact")
    ev.passed = all(ev.checks.values())
    ev.release_qualified = ev.passed
    ev.summary = {
        "profile_expected": "rx_only",
        "records": len(records),
        "tx_rejected_count": sum(1 for _, f in tx_recs if f.get("ok") == 0),
        "tx_admitted_count": sum(1 for _, f in tx_recs if f.get("ok") == 1),
    }
    if uinfos and uinfos[0].get("console"):
        ev.summary["console"] = str(uinfos[0]["console"])
    return ev


def evaluate_rc1_session(
    records: list[tuple[str, dict[str, Any]]],
    *,
    expected_profile: str = "public_unified",
    require_two_board: bool = False,
    require_negative_suite: bool = False,
    require_ble_peer: bool = False,
    require_ble_client_peer: bool = False,
    require_wifi_peer: bool = False,
    require_espnow_peer: bool = False,
    require_calibrated_rf: bool = False,
    require_fault_selftest: bool = False,
) -> Rc1Evaluation:
    """Grade TX-A/B/C/D/F safety, negative, smoke, and real-peer contracts."""
    ev = Rc1Evaluation(passed=False)

    if expected_profile == "rx_only":
        return _evaluate_rx_only_session(records, ev, require_fault_selftest=require_fault_selftest)

    uinfos = [f for c, f in records if c == "UINFO"]
    fgcaps = [f for c, f in records if c == "FGCAP"]
    ustatuses = [f for c, f in records if c == "USTATUS"]
    utx_st = [f for c, f in records if c == "UTX_STATUS"]
    usdr_txs = [f for c, f in records if c == "USDR_TX"]
    pwr_tests = [f for c, f in records if c == "UTX_POWER_SELFTEST"]
    pwr_reads = [f for c, f in records if c == "UTX_POWER"]
    pwr_sets = [f for c, f in records if c == "UTX_POWER_SET"]
    wifi_tests = [f for c, f in records if c == "UWIFI_TX_SELFTEST"]
    gatt_tests = [f for c, f in records if c == "UBLE_GATT_SELFTEST"]
    uwifi_act = [f for c, f in records if c == "UWIFI_ACTIVE"]
    uwifi_join = [f for c, f in records if c == "UWIFI_JOIN"]
    uble_adv = [f for c, f in records if c == "UBLE_ADV"]
    gatt_srvs = [f for c, f in records if c == "UBLE_GATT_SRV"]
    gatt_clis = [f for c, f in records if c == "UBLE_GATT_CLI"]
    wifi_aps = [f for c, f in records if c == "UWIFI_AP"]
    espnows = [f for c, f in records if c == "UESPNOW"]
    fgscan_errs = [f for c, f in records if c == "FGSCAN_ERR"]
    ucsis = [f for c, f in records if c == "UCSI"]
    s2_checks = [f for c, f in records if c == "S2_AP_CHECK"]
    ble_peers = [f for c, f in records if c == "BLE_PEER_CHECK"]
    ble_periphs = [f for c, f in records if c == "BLE_PERIPH_CHECK"]
    wifi_peers = [f for c, f in records if c == "WIFI_PEER_CHECK"]
    espnow_peers = [f for c, f in records if c == "ESPNOW_PEER_CHECK"]
    rf_meters = [f for c, f in records if c == "RF_METER_CHECK"]

    # 1. UINFO identity & profile (rejects rx_only / private_lab / sdr_tx=1 / auto_tx=1)
    fw_is_rc1_2 = False
    if uinfos:
        u = uinfos[0]
        fw = str(u.get("fw", ""))
        fw_is_rc1_2 = fw.startswith("unified-rc1-2")
        _check(
            ev,
            "uinfo_public_unified",
            fw.startswith("unified-rc1-")
            and u.get("profile") == "public_unified"
            and u.get("lab_tx") == 1
            and u.get("sdr_tx") == 0
            and u.get("auto_tx") == 0,
            f"got fw={fw!r} profile={u.get('profile')!r} lab_tx={u.get('lab_tx')!r} "
            f"sdr_tx={u.get('sdr_tx')!r} auto_tx={u.get('auto_tx')!r}",
        )
    else:
        _check(ev, "uinfo_public_unified", False, "no UINFO line found")

    if fgcaps:
        fc = fgcaps[0]
        _check(
            ev,
            "fgcap_public_unified",
            str(fc.get("profile", "")) == "public_unified"
            and fc.get("lab_tx") == 1
            and fc.get("sdr_tx") == 0,
            f"got FGCAP={fc}",
        )

    # 2. Boot disarmed + USDR_TX build_disabled
    boot_disarmed = bool(utx_st) and utx_st[0].get("armed") == 0
    sdr_disabled = any(
        r.get("ok") == 0
        and "build_disabled"
        in (str(r.get("reason", "")), str(r.get("step", "")), str(r.get("stop_reason", "")), str(r.get("err_code", "")))
        for r in usdr_txs
    )
    _check(
        ev,
        "boot_disarmed_and_sdr_disabled",
        boot_disarmed and sdr_disabled,
        f"boot_disarmed={boot_disarmed} sdr_build_disabled={sdr_disabled}",
    )

    # 3. TX-B power selftest, defaults, readback, out-of-range reject
    pwr_st_ok = bool(pwr_tests) and all(
        t.get("ok") == 1
        and t.get("conn_fail_closed", 1) == 1
        and t.get("cap_exceed_rejected", 1) == 1
        for t in pwr_tests
    )
    pwr_def_ok = any(
        r.get("wifi_req_qdbm") == 8
        and r.get("ble_req_dbm") == -9
        and r.get("sdr_calibrated") == 0
        for r in pwr_reads
    )
    pwr_rej_ok = any(r.get("ok") == 0 for r in pwr_sets)
    _check(
        ev,
        "tx_power_contract",
        pwr_st_ok and pwr_def_ok and pwr_rej_ok,
        f"selftest={pwr_st_ok} defaults={pwr_def_ok} bad_set_rejected={pwr_rej_ok}",
    )

    # 4. TX-C/D selftests (zero RF)
    _check(
        ev,
        "wifi_tx_selftest_ok",
        bool(wifi_tests)
        and all(
            t.get("ok") == 1
            and t.get("echo_crc_ok", 1) == 1
            and t.get("espnow_frame_ok", 1) == 1
            and t.get("espnow_auth_ok", 1) == 1
            for t in wifi_tests
        ),
        f"count={len(wifi_tests)}",
    )
    _check(
        ev,
        "ble_gatt_selftest_ok",
        bool(gatt_tests)
        and all(
            t.get("ok") == 1
            and t.get("auth_policy_ok", 1) == 1
            and t.get("unauth_rejected", 1) == 1
            and t.get("pwr_fail_closed_ok", 1) == 1
            for t in gatt_tests
        ),
        f"count={len(gatt_tests)}",
    )
    fault_st_ok, rf_uncertain_hits, teardown_faults_delta = _check_fault_selftest_and_rf_uncertain(
        records,
        ev,
        fw_is_rc1_2=fw_is_rc1_2,
        require_fault_selftest=require_fault_selftest,
    )

    # 5. Disarmed fail-closed rejects across all 5 TX commands (tracked chronologically)
    armed_state = False
    current_scope = "none"
    disarmed_rej = {"wifi": False, "ble_adv": False, "ble_gatt": False, "wifi_ap": False, "espnow": False}
    wrong_scope_rejects = 0
    wrong_scope_leaks = 0
    power_fail_events: list[tuple[str, dict[str, Any]]] = []
    power_fail_clean_aborts = 0
    mid_op_stop_events = 0
    mid_op_stop_clean = 0

    cmd_required_scope = {
        "UWIFI_ACTIVE": "wifi_scan",
        "UWIFI_JOIN": "wifi_sta",
        "UBLE_ADV": "ble_adv",
        "UBLE_GATT_SRV": "ble_gatt",
        "UBLE_GATT_CLI": "ble_gatt",
        "UWIFI_AP": "wifi_ap",
        "UESPNOW": "espnow",
    }

    for idx, (cmd, f) in enumerate(records):
        if cmd == "UTX_ARM" and f.get("ok") == 1:
            armed_state = True
            current_scope = str(f.get("scope", "none"))
        elif cmd == "UTX_DISARM" and f.get("ok") == 1:
            armed_state = False
            current_scope = "none"
        elif cmd == "UTX_STATUS":
            armed_state = f.get("armed") == 1
            current_scope = str(f.get("scope", "none"))
        elif cmd == "FGSCAN_ERR" and f.get("code") == "TX_DISARMED":
            disarmed_rej["wifi"] = True
        elif cmd in cmd_required_scope:
            req_scope = cmd_required_scope[cmd]
            step = str(f.get("step", ""))
            stop_reason = str(f.get("stop_reason", ""))
            ok_val = f.get("ok")

            if not armed_state:
                if ok_val == 0:
                    if cmd == "UWIFI_ACTIVE":
                        disarmed_rej["wifi"] = True
                    elif cmd == "UBLE_ADV":
                        disarmed_rej["ble_adv"] = True
                    elif cmd == "UBLE_GATT_SRV":
                        disarmed_rej["ble_gatt"] = True
                    elif cmd == "UWIFI_AP":
                        disarmed_rej["wifi_ap"] = True
                    elif cmd == "UESPNOW":
                        disarmed_rej["espnow"] = True
            else:
                scope_matches = current_scope in (req_scope, "std_all", "all")
                if not scope_matches:
                    if ok_val == 0 and (step == "tx_gate" or f.get("err") == 259):
                        wrong_scope_rejects += 1
                    elif ok_val == 1:
                        wrong_scope_leaks += 1

            # Power-set failure fail-closed check
            if step in POWER_FAIL_STEPS or stop_reason == "tx_power_fault":
                power_fail_events.append((cmd, f))
                owner_ok = ("owner" not in f and "rf_owner" not in f) or str(f.get("owner", f.get("rf_owner", ""))) in IDLE_OWNERS
                disarmed_after = f.get("tx_armed") == 0 or any(
                    rc == "UTX_STATUS" and rf.get("armed") == 0
                    for rc, rf in records[idx + 1 : idx + 4]
                )
                if ok_val == 0 and owner_ok and disarmed_after:
                    power_fail_clean_aborts += 1
                armed_state = False
                current_scope = "none"

            # Mid-operation expiry / disarm / cancel stop check
            if stop_reason in ("expired", "manual", "stop", "canceled", "cancelled", "disarmed") or step in ("expired", "canceled", "cancelled", "stop"):
                mid_op_stop_events += 1
                owner_ok = ("owner" not in f and "rf_owner" not in f) or str(f.get("owner", f.get("rf_owner", ""))) in IDLE_OWNERS
                disarmed_after = (
                    f.get("tx_armed") == 0
                    or any(rc == "UTX_STATUS" and rf.get("armed") == 0 for rc, rf in records[idx + 1 : idx + 4])
                    or any(rc == "UTX_DISARM" and rf.get("ok") == 1 for rc, rf in records[idx + 1 : idx + 4])
                    or any(rc == "USTOP" and rf.get("ok") == 1 and rf.get("tx_armed") == 0 for rc, rf in records[idx + 1 : idx + 4])
                )
                if owner_ok and disarmed_after:
                    mid_op_stop_clean += 1
                if stop_reason in ("expired", "disarmed", "cancelled", "canceled") or step == "expired":
                    armed_state = False
                    current_scope = "none"

    rej_wifi = disarmed_rej["wifi"] or any(w.get("ok") == 0 for w in uwifi_act) or any(e.get("code") == "TX_DISARMED" for e in fgscan_errs)
    rej_ble_adv = disarmed_rej["ble_adv"] or any(b.get("ok") == 0 for b in uble_adv)
    rej_gatt = disarmed_rej["ble_gatt"] or any(g.get("ok") == 0 for g in gatt_srvs)
    rej_ap = disarmed_rej["wifi_ap"] or any(a.get("ok") == 0 for a in wifi_aps)
    rej_espnow = disarmed_rej["espnow"] or any(n.get("ok") == 0 for n in espnows)
    _check(
        ev,
        "disarmed_rejects_all_5",
        rej_wifi and rej_ble_adv and rej_gatt and rej_ap and rej_espnow,
        f"wifi={rej_wifi} ble_adv={rej_ble_adv} gatt={rej_gatt} ap={rej_ap} espnow={rej_espnow}",
    )

    # Wrong-scope check (always fail on leak; require explicit negative observation if require_negative_suite)
    if wrong_scope_leaks > 0 or wrong_scope_rejects > 0 or require_negative_suite:
        _check(
            ev,
            "wrong_scope_rejected",
            wrong_scope_leaks == 0 and wrong_scope_rejects >= 1,
            f"wrong_scope_rejects={wrong_scope_rejects} wrong_scope_leaks={wrong_scope_leaks}",
        )

    # Out-of-cap both Wi-Fi & BLE power check when negative suite required
    wifi_pwr_rej = any(r.get("ok") == 0 and "wifi" in str(r.get("step", "")) for r in pwr_sets)
    ble_pwr_rej = any(r.get("ok") == 0 and "ble" in str(r.get("step", "")) for r in pwr_sets)
    if require_negative_suite:
        _check(
            ev,
            "power_out_of_cap_wifi_and_ble_rejected",
            wifi_pwr_rej and ble_pwr_rej,
            f"wifi_pwr_rej={wifi_pwr_rej} ble_pwr_rej={ble_pwr_rej}",
        )

    # Power-set failure fail-closed abort check
    if power_fail_events or require_negative_suite:
        _check(
            ev,
            "power_set_failure_fail_closed",
            bool(power_fail_events) and power_fail_clean_aborts == len(power_fail_events),
            f"events={len(power_fail_events)} clean_aborts={power_fail_clean_aborts}",
        )

    # Mid-op expiry/cancel stop check
    if mid_op_stop_events or require_negative_suite:
        _check(
            ev,
            "mid_op_expiry_or_cancel_stop",
            mid_op_stop_events >= 1 and mid_op_stop_clean == mid_op_stop_events,
            f"events={mid_op_stop_events} clean_stops={mid_op_stop_clean}",
        )

    # 6. Service-init smoke checks (explicitly named & never conflated with real bidirectional PASS)
    gatt_ok = [g for g in gatt_srvs if g.get("ok") == 1]
    _check(
        ev,
        "armed_ble_gatt_srv_ok",
        bool(gatt_ok) and all(g.get("guard_ok", 1) == 1 for g in gatt_ok),
        f"ok_count={len(gatt_ok)}",
    )
    ap_ok = [a for a in wifi_aps if a.get("ok") == 1]
    _check(
        ev,
        "armed_wifi_ap_ok",
        bool(ap_ok) and all(a.get("guard_ok", 1) == 1 for a in ap_ok),
        f"ok_count={len(ap_ok)}",
    )
    espnow_ok = [n for n in espnows if n.get("ok") == 1]
    _check(
        ev,
        "armed_espnow_ok",
        bool(espnow_ok) and all(n.get("guard_ok", 1) == 1 for n in espnow_ok),
        f"ok_count={len(espnow_ok)}",
    )

    # 7. Real bidirectional peer qualification vs honest smoke/blocked statuses (NEVER relax!)
    # --- BLE GATT (TX-D) ---
    ble_peer_passed = any(
        p.get("ok") == 1
        and p.get("bidi") == 1
        and int(p.get("connected", 0) or 0) >= 1
        and p.get("auth") == 1
        and p.get("unauth_read_rej") == 1
        and p.get("unauth_write_rej") == 1
        and int(p.get("writes", 0) or 0) >= 1
        and int(p.get("reads", 0) or 0) >= 1
        and int(p.get("notifies", 0) or 0) >= 1
        and p.get("integrity_ok") == 1
        and p.get("clean_disconnect") == 1
        for p in ble_peers
    )
    ble_fw_bidi = any(
        g.get("ok") == 1
        and int(g.get("connected", 0) or 0) >= 1
        and int(g.get("authenticated", g.get("auth", 0)) or 0) >= 1
        and int(g.get("unauth_rejects", 0) or 0) >= 1
        and int(g.get("writes", 0) or 0) >= 1
        and int(g.get("reads", 0) or 0) >= 1
        and int(g.get("notifies", 0) or 0) >= 1
        and int(g.get("crc_err", 0) or 0) == 0
        and int(g.get("integrity_ok", 1) or 0) == 1
        and int(g.get("clean_disconnect", 1) or 0) == 1
        and str(g.get("rf_owner", "IDLE")) in IDLE_OWNERS
        for g in gatt_ok
    ) or any(
        c.get("ok") == 1
        and int(c.get("connected", 0) or 0) >= 1
        and int(c.get("authenticated", 0) or 0) >= 1
        and int(c.get("wrote", 0) or 0) >= 1
        and int(c.get("read_ok", 0) or 0) >= 1
        and int(c.get("notify_ok", 0) or 0) >= 1
        and int(c.get("integrity_ok", 0) or 0) == 1
        and str(c.get("rf_owner", "IDLE")) in IDLE_OWNERS
        for c in gatt_clis
    )
    ble_unauth_leak = any(
        p.get("status") == "FAIL" and (p.get("unauth_read_rej") == 0 or p.get("unauth_write_rej") == 0)
        for p in ble_peers
    ) or any(
        g.get("ok") == 1
        and int(g.get("connected", 0) or 0) >= 1
        and int(g.get("authenticated", g.get("auth", 1)) or 0) == 0
        and int(g.get("writes", 0) or 0) > 0
        for g in gatt_ok
    )
    ble_peer_failed = any(p.get("status") == "FAIL" for p in ble_peers)
    ble_peer_blocked_dep = any(p.get("status") == QUAL_BLOCKED_NO_DEPENDENCY for p in ble_peers)

    if ble_unauth_leak or ble_peer_failed:
        _set_qual(ev, "tx_d_ble_gatt_bidi", QUAL_FAIL, "BLE GATT peer security/integrity check failed", smoke_ok=bool(gatt_ok))
        _check(ev, "ble_gatt_peer_security_and_bidi", False, "unauthenticated BLE access leaked or peer check failed")
    elif ble_peer_passed or ble_fw_bidi:
        _set_qual(ev, "tx_d_ble_gatt_bidi", QUAL_PASS, "authenticated BLE GATT Read/Write/Notify + unauth reject + clean disconnect verified", smoke_ok=True)
        _check(ev, "ble_gatt_peer_security_and_bidi", True)
    elif ble_peer_blocked_dep:
        _set_qual(ev, "tx_d_ble_gatt_bidi", QUAL_BLOCKED_NO_DEPENDENCY, "bleak dependency unavailable; service-init smoke only (connected=0)", smoke_ok=bool(gatt_ok))
        if require_ble_peer:
            _check(ev, "ble_gatt_peer_security_and_bidi", False, QUAL_BLOCKED_NO_DEPENDENCY)
    else:
        _set_qual(ev, "tx_d_ble_gatt_bidi", QUAL_BLOCKED_NO_PEER, "service-init smoke only (connected=0); real authenticated BLE peer required", smoke_ok=bool(gatt_ok))
        if require_ble_peer:
            _check(ev, "ble_gatt_peer_security_and_bidi", False, "connected=0 (BLOCKED_NO_PEER); never pass smoke as bidirectional")

    # --- BLE GATT Client / Central (TX-D `UBLE_GATT_CLI svc=1` <-> Host WinRT Peripheral) ---
    ble_cli_fw_bidi = any(
        c.get("ok") == 1
        and int(c.get("connected", 0) or 0) >= 1
        and int(c.get("authenticated", 0) or 0) >= 1
        and int(c.get("svc", 0) or 0) >= 1
        and int(c.get("chr", 0) or 0) >= 1
        and int(c.get("wrote", 0) or 0) >= 1
        and int(c.get("read_ok", 0) or 0) >= 1
        and int(c.get("echo_match", 1) or 0) == 1
        and int(c.get("integrity_ok", 0) or 0) == 1
        and str(c.get("rf_owner", "IDLE")) in IDLE_OWNERS
        for c in gatt_clis
    )
    ble_periph_passed = any(
        p.get("ok") == 1
        and p.get("adv_started") == 1
        and p.get("adv_stopped") == 1
        and int(p.get("writes", 0) or 0) >= 1
        and int(p.get("crc_err", 0) or 0) == 0
        and p.get("integrity_ok") == 1
        for p in ble_periphs
    )
    ble_periph_failed = any(p.get("status") == "FAIL" for p in ble_periphs)
    ble_periph_blocked_dep = any(p.get("status") == QUAL_BLOCKED_NO_DEPENDENCY for p in ble_periphs)

    if gatt_clis or ble_periphs or require_ble_client_peer:
        if ble_periph_failed or any(c.get("ok") == 0 and str(c.get("step", "")) == "integrity_fail" for c in gatt_clis):
            _set_qual(ev, "tx_d_ble_gatt_cli_bidi", QUAL_FAIL, "BLE GATT client/peripheral CRC or stop check failed")
            _check(ev, "ble_gatt_client_peer_bidi", False, "BLE GATT client/peripheral check failed")
        elif ble_cli_fw_bidi and (not ble_periphs or ble_periph_passed):
            _set_qual(
                ev,
                "tx_d_ble_gatt_cli_bidi",
                QUAL_PASS,
                "S3 UBLE_GATT_CLI svc=1 discovered peer RPA, encrypted, and completed FGECHO/FGACK round-trip",
            )
            _check(ev, "ble_gatt_client_peer_bidi", True)
        elif ble_periph_blocked_dep:
            _set_qual(
                ev,
                "tx_d_ble_gatt_cli_bidi",
                QUAL_BLOCKED_NO_DEPENDENCY,
                "Windows WinRT GattServiceProvider unavailable for BLE GATT peripheral peer",
            )
            if require_ble_client_peer:
                _check(ev, "ble_gatt_client_peer_bidi", False, QUAL_BLOCKED_NO_DEPENDENCY)
        else:
            _set_qual(
                ev,
                "tx_d_ble_gatt_cli_bidi",
                QUAL_BLOCKED_NO_PEER,
                "UBLE_GATT_CLI did not complete authenticated bidirectional exchange with BLE peripheral peer",
            )
            if require_ble_client_peer:
                _check(ev, "ble_gatt_client_peer_bidi", False, QUAL_BLOCKED_NO_PEER)

    # --- Wi-Fi SoftAP / STA (TX-C) ---
    wifi_peer_passed = any(
        p.get("ok") == 1
        and p.get("bidi") == 1
        and p.get("connected") == 1
        and int(p.get("tx_pkts", 0) or 0) >= 1
        and int(p.get("rx_pkts", 0) or 0) >= 1
        and p.get("integrity_ok") == 1
        and p.get("clean_disconnect") == 1
        for p in wifi_peers
    )
    wifi_ap_fw_bidi = any(
        a.get("ok") == 1
        and int(a.get("sta_joined", a.get("clients_connected", 0)) or 0) >= 1
        and int(a.get("rx_pkts", 0) or 0) >= 1
        and int(a.get("tx_pkts", 0) or 0) >= 1
        and int(a.get("crc_err", 0) or 0) == 0
        and int(a.get("integrity_ok", 0) or 0) == 1
        and str(a.get("rf_owner", "IDLE")) in IDLE_OWNERS
        for a in ap_ok
    )
    wifi_sta_fw_bidi = any(
        j.get("ok") == 1
        and j.get("connected") == 1
        and int(j.get("ip_acquired", 1) or 0) == 1
        and int(j.get("rx_pkts", 0) or 0) >= 1
        and int(j.get("tx_pkts", 0) or 0) >= 1
        and int(j.get("crc_err", 0) or 0) == 0
        and int(j.get("integrity_ok", 0) or 0) == 1
        and str(j.get("rf_owner", "IDLE")) in IDLE_OWNERS
        for j in uwifi_join
    )
    wifi_peer_failed = any(p.get("status") == "FAIL" for p in wifi_peers)

    if wifi_peer_failed:
        _set_qual(ev, "tx_c_wifi_bidi", QUAL_FAIL, "Wi-Fi peer bidirectional integrity/disconnect failed", smoke_ok=bool(ap_ok))
        _check(ev, "wifi_peer_bidi", False, "Wi-Fi peer check failed")
    elif wifi_peer_passed or wifi_ap_fw_bidi or wifi_sta_fw_bidi:
        _set_qual(ev, "tx_c_wifi_bidi", QUAL_PASS, "real bidirectional Wi-Fi SoftAP/STA exchange + integrity + clean disconnect verified", smoke_ok=True)
        _check(ev, "wifi_peer_bidi", True)
    else:
        _set_qual(ev, "tx_c_wifi_bidi", QUAL_BLOCKED_NO_PEER, "SoftAP init smoke only (sta_joined=0); real Wi-Fi peer exchange required", smoke_ok=bool(ap_ok))
        if require_wifi_peer:
            _check(ev, "wifi_peer_bidi", False, "sta_joined=0 (BLOCKED_NO_PEER); never pass smoke as bidirectional")

    # --- ESP-NOW (TX-F optional) ---
    espnow_fw_bidi = any(
        n.get("ok") == 1
        and int(n.get("peer_bound", 1) or 0) == 1
        and int(n.get("encrypted", n.get("auth", 0)) or 0) == 1
        and int(n.get("acks_ok", n.get("peer_ack", n.get("rx_pkts", n.get("rx_ok", 0)))) or 0) >= 1
        and int(n.get("crc_err", 0) or 0) == 0
        and int(n.get("auth_err", 0) or 0) == 0
        and int(n.get("integrity_ok", n.get("crc_ok", 0)) or 0) == 1
        for n in espnow_ok
    ) or any(
        p.get("ok") == 1 and p.get("bidi") == 1 and p.get("crc_ok") == 1 and p.get("auth") == 1
        for p in espnow_peers
    )
    if espnow_fw_bidi:
        _set_qual(ev, "tx_f_espnow_bidi", QUAL_PASS, "authenticated ESP-NOW peer RX/ACK + CRC integrity verified", smoke_ok=True)
        _check(ev, "espnow_peer_bidi", True)
    else:
        _set_qual(
            ev,
            "tx_f_espnow_bidi",
            QUAL_BLOCKED_NO_PEER,
            "send-only smoke (no authenticated 2nd ESP-NOW peer RX/ACK); never reported as delivery PASS",
            smoke_ok=bool(espnow_ok),
        )
        if require_espnow_peer:
            _check(ev, "espnow_peer_bidi", False, "send-only 5/5 is BLOCKED_NO_PEER, not delivery PASS")

    # --- External Calibrated RF Power Meter (TX-B) ---
    rf_meter_passed = any(
        m.get("calibrated") == 1 and m.get("within_cap") == 1 and m.get("stop_verified", 1) == 1
        for m in rf_meters
    )
    rf_meter_failed = any(m.get("calibrated") == 1 and (m.get("within_cap") == 0 or m.get("stop_verified") == 0) for m in rf_meters)
    if rf_meter_failed:
        _set_qual(ev, "tx_b_calibrated_rf_power", QUAL_FAIL, "external calibrated RF power measurement exceeded cap or stop failed")
        _check(ev, "calibrated_rf_power_meter", False, "calibrated RF power check failed")
    elif rf_meter_passed:
        _set_qual(ev, "tx_b_calibrated_rf_power", QUAL_PASS, "external calibrated RF power & stop verified within approved cap")
        _check(ev, "calibrated_rf_power_meter", True)
    else:
        _set_qual(
            ev,
            "tx_b_calibrated_rf_power",
            QUAL_BLOCKED_NO_INSTRUMENT,
            "sdr_calibrated=0 (driver readback only; external calibrated RF power meter absent)",
        )
        if require_calibrated_rf:
            _check(ev, "calibrated_rf_power_meter", False, QUAL_BLOCKED_NO_INSTRUMENT)

    # 8. Post-TX / Post-Error passive restoration (UCSI ramp_detected=0, all guard_ok=1, disarmed, rf_owner=IDLE)
    guarded_records = [
        f
        for c, f in records
        if c in ("UWIFI_ACTIVE", "UWIFI_JOIN", "UBLE_ADV", "UBLE_GATT_SRV", "UBLE_GATT_CLI", "UWIFI_AP", "UESPNOW", "UCSI", "USTATUS")
        and "guard_ok" in f
    ]
    all_guards_ok = all(f.get("guard_ok") == 1 for f in guarded_records)
    csi_clean = bool(ucsis) and all(u.get("ramp_detected", 0) == 0 and u.get("guard_ok", 1) == 1 for u in ucsis)
    final_disarmed = bool(utx_st) and utx_st[-1].get("armed") == 0
    rf_owner_idle = (not ustatuses) or (str(ustatuses[-1].get("owner", ustatuses[-1].get("rf_owner", ""))) in IDLE_OWNERS)
    _check(
        ev,
        "post_tx_passive_restore",
        csi_clean and all_guards_ok and final_disarmed and rf_owner_idle,
        f"csi_clean={csi_clean} all_guards_ok={all_guards_ok} final_disarmed={final_disarmed} rf_owner_idle={rf_owner_idle}",
    )

    # Optional two-board S2 RF check (observer only — never substitutes for calibrated RF power meter!)
    if require_two_board or s2_checks:
        s2_ok = bool(s2_checks) and all(
            float(c.get("delta_peak_codes", 0.0)) >= 10.0 and int(c.get("return_to_baseline", 0)) == 1
            for c in s2_checks
        )
        s2_detail = (
            f"s2_checks={len(s2_checks)} "
            + str(
                [
                    {
                        "delta_peak_codes": c.get("delta_peak_codes"),
                        "return_to_baseline": c.get("return_to_baseline"),
                    }
                    for c in s2_checks
                ]
            )
        )
        _check(ev, "two_board_s2_rf_ok", s2_ok, s2_detail)

    _set_qual(
        ev,
        "tx_a_profile_and_gate",
        QUAL_PASS
        if ev.checks.get("uinfo_public_unified")
        and ev.checks.get("boot_disarmed_and_sdr_disabled")
        and ev.checks.get("disarmed_rejects_all_5")
        and ev.checks.get("wrong_scope_rejected", True)
        else QUAL_FAIL,
        "profile, boot-disarmed, SDR TX disabled, and scope isolation",
    )
    _set_qual(
        ev,
        "tx_b_driver_power_policy",
        QUAL_PASS
        if ev.checks.get("tx_power_contract")
        and ev.checks.get("power_out_of_cap_wifi_and_ble_rejected", True)
        and ev.checks.get("power_set_failure_fail_closed", True)
        else QUAL_FAIL,
        "driver low-power readback and out-of-cap / fail-closed rejection (uncalibrated)",
    )
    _set_qual(
        ev,
        "post_tx_passive_restore",
        QUAL_PASS if ev.checks.get("post_tx_passive_restore") else QUAL_FAIL,
        "UCSI ramp_detected=0, guard_ok=1, tx_armed=0, rf_owner=IDLE",
    )

    ev.passed = all(ev.checks.values())
    ev.release_qualified = ev.passed and all(
        q.get("status") == QUAL_PASS for q in ev.qualifications.values()
    )
    ev.summary = {
        "profile_expected": expected_profile,
        "records": len(records),
        "disarmed_rejects": {
            "wifi": rej_wifi,
            "ble_adv": rej_ble_adv,
            "ble_gatt": rej_gatt,
            "wifi_ap": rej_ap,
            "espnow": rej_espnow,
        },
        "negative_checks": {
            "wrong_scope_rejects": wrong_scope_rejects,
            "wrong_scope_leaks": wrong_scope_leaks,
            "wifi_out_of_cap_rejected": wifi_pwr_rej,
            "ble_out_of_cap_rejected": ble_pwr_rej,
            "power_fail_events": len(power_fail_events),
            "power_fail_clean_aborts": power_fail_clean_aborts,
            "mid_op_stop_events": mid_op_stop_events,
            "mid_op_stop_clean": mid_op_stop_clean,
        },
        "armed_ok_counts": {
            "ble_gatt_srv": len(gatt_ok),
            "ble_gatt_cli": sum(1 for c in gatt_clis if c.get("ok") == 1),
            "wifi_ap": len(ap_ok),
            "espnow": len(espnow_ok),
        },
        "bidirectional_verified": {
            "ble_gatt": ev.qualifications["tx_d_ble_gatt_bidi"]["status"] == QUAL_PASS,
            "ble_gatt_client": (
                ev.qualifications["tx_d_ble_gatt_cli_bidi"]["status"] == QUAL_PASS
                if "tx_d_ble_gatt_cli_bidi" in ev.qualifications
                else False
            ),
            "wifi": ev.qualifications["tx_c_wifi_bidi"]["status"] == QUAL_PASS,
            "espnow": ev.qualifications["tx_f_espnow_bidi"]["status"] == QUAL_PASS,
        },
        "fault_selftest_ok": fault_st_ok,
        "rf_uncertain_hits": rf_uncertain_hits,
        "teardown_faults_delta": teardown_faults_delta,
        "ucsi_count": len(ucsis),
        "two_board_checked": bool(require_two_board or s2_checks),
        "s2_checks": s2_checks,
    }
    if uinfos and uinfos[0].get("console"):
        ev.summary["console"] = str(uinfos[0]["console"])
    return ev


def _send_and_collect(
    ser: Any,
    cmd: str,
    wait_s: float,
    out_lines: list[str],
    *,
    settle_s: float = 0.05,
    clock_fn: Callable[[], float] = time.monotonic,
) -> list[str]:
    out_lines.append(f"> {_redact_line(cmd)}")
    ser.write((cmd + "\r\n").encode("ascii"))
    ser.flush()
    deadline = clock_fn() + wait_s
    got: list[str] = []
    quiet_until = 0.0
    while clock_fn() < deadline:
        raw = ser.readline()
        if not raw:
            if quiet_until and clock_fn() >= quiet_until:
                break
            continue
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        got.append(line)
        out_lines.append(f"  < {_redact_line(line)}")
        if line.startswith(
            (
                "UINFO ",
                "FGCAP ",
                "USTATUS ",
                "USTOP ",
                "UMEM ",
                "UTX_STATUS ",
                "UTX_POWER ",
                "UTX_POWER_SET ",
                "UTX_POWER_SELFTEST ",
                "UFAULT_SELFTEST ",
                "UWIFI_TX_SELFTEST ",
                "UBLE_GATT_SELFTEST ",
                "UTX_ARM ",
                "UTX_DISARM ",
                "USDR_TX ",
                "UWIFI_ACTIVE ",
                "UWIFI_JOIN ",
                "UBLE_ADV ",
                "UBLE_GATT_SRV ",
                "UBLE_GATT_CLI ",
                "UWIFI_AP ",
                "UESPNOW ",
                "UCSI ",
                "UERR ",
            )
        ):
            quiet_until = clock_fn() + settle_s
            deadline = min(deadline, quiet_until + 0.05)
    return got


def _sync_s2_with_retry(p: Any, *, attempts: int = 3, drain_s: float = 0.25) -> None:
    """Drain/nudge a potentially mid-SPEC S2 peer before running ``SYNC``."""
    last_exc: Exception | None = None
    for idx in range(attempts):
        try:
            if idx > 0:
                try:
                    p.ser.write(b"\nSTOP\n")
                    p.ser.flush()
                except Exception:
                    pass
            else:
                try:
                    p.ser.write(b"\n")
                    p.ser.flush()
                except Exception:
                    pass
            end = time.monotonic() + drain_s
            while time.monotonic() < end:
                try:
                    chunk = p.ser.read(4096)
                except Exception:
                    break
                if not chunk:
                    break
            p.buf = b""
            p.sync()
            return
        except Exception as exc:
            last_exc = exc
            time.sleep(0.2)
    assert last_exc is not None
    raise last_exc


def _drain_and_fetch_uinfo(
    ser: Any,
    out_lines: list[str],
    *,
    attempts: int = 3,
    wait_s: float = 1.5,
) -> bool:
    """Drain initial UART settle noise with ``\\r\\n`` and retry ``UINFO`` up to ``attempts`` times."""
    try:
        ser.write(b"\r\n")
        ser.flush()
    except Exception:
        pass
    drain_end = time.monotonic() + 0.15
    while time.monotonic() < drain_end:
        try:
            if not ser.readline():
                break
        except Exception:
            break
    for idx in range(attempts):
        got = _send_and_collect(ser, "UINFO", wait_s, out_lines)
        if any(line.startswith("UINFO ") for line in got):
            return True
        if idx + 1 < attempts:
            time.sleep(0.05)
    return False


def _s2_spec_peak(
    s2_port: str,
    *,
    freq_mhz: int = 2462,
    ms: int = 1200,
    bins: int = 256,
    rate_code: int = 6,
    baud: int = 2000000,
) -> float:
    """Capture ESP-SDR ``FREQ`` + ``SPEC`` frames on S2 (``rate_code=6`` = 16 MS/s)."""
    import espsdr_probe as probe_mod  # noqa: E402

    p = probe_mod.EspSdrClient(s2_port, baud=baud, timeout=0.4, sync=False)
    try:
        _sync_s2_with_retry(p)
        p.ser.timeout = 2.0
        p.command(f"FREQ {freq_mhz}")
        res = p.spectrum(ms=ms, bins=bins, rate_code=rate_code, detector=1)
        peaks = [max(fr["power_codes"]) for fr in res["frames"] if fr.get("power_codes")]
        return float(max(peaks)) if peaks else 0.0
    finally:
        p.close()


def _run_concurrent_s2_ap_check(
    ser: Any,
    s2_port: str,
    out_lines: list[str],
    *,
    freq_mhz: int = 2462,
) -> None:
    """Measure baseline -> concurrent S3 SoftAP ch11 + S2 SPEC -> AP-OFF."""
    base_peak = _s2_spec_peak(s2_port, freq_mhz=freq_mhz, ms=800)
    ap_errors: list[str] = []

    def _ap_worker() -> None:
        try:
            _send_and_collect(
                ser,
                "UWIFI_AP ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=4000",
                6.0,
                out_lines,
            )
        except Exception as exc:  # pragma: no cover - hardware only
            ap_errors.append(str(exc))

    worker = threading.Thread(target=_ap_worker, daemon=True)
    worker.start()
    try:
        time.sleep(0.25)
        ap_peak = _s2_spec_peak(s2_port, freq_mhz=freq_mhz, ms=1800)
    finally:
        worker.join(timeout=8.0)
    post_peak = _s2_spec_peak(s2_port, freq_mhz=freq_mhz, ms=800)
    delta = ap_peak - base_peak
    ret_ok = 1 if (not ap_errors and abs(post_peak - base_peak) < max(6.0, delta * 0.5)) else 0
    out_lines.append(
        f"  < S2_AP_CHECK freq={freq_mhz} base_peak={base_peak:.2f} ap_peak={ap_peak:.2f}"
        f" post_peak={post_peak:.2f} delta_peak_codes={delta:.2f} return_to_baseline={ret_ok}"
    )


def _run_live_commands(
    ser: Any,
    out_lines: list[str],
    *,
    s2_port: str | None = None,
    ble_peer_fn: Callable[[], str] | None = None,
    ble_peer_ms: int = DEFAULT_BLE_PEER_MS,
    ble_client_peer_fn: Callable[[threading.Event, threading.Event], str] | None = None,
    ble_client_ms: int = DEFAULT_BLE_CLIENT_MS,
    wifi_peer_fn: Callable[[], str] | None = None,
    include_negative_suite: bool = True,
    expected_profile: str = "public_unified",
) -> None:
    """Execute the full RC1-2 TX-A/B/C/D/F positive, fault-selftest, and negative sequence on S3."""
    if not (MIN_BLE_PEER_MS <= ble_peer_ms <= MAX_BLE_PEER_MS):
        raise ValueError(
            f"ble_peer_ms must be in [{MIN_BLE_PEER_MS}, {MAX_BLE_PEER_MS}], got {ble_peer_ms}"
        )
    if not (MIN_BLE_CLIENT_MS <= ble_client_ms <= MAX_BLE_CLIENT_MS):
        raise ValueError(
            f"ble_client_ms must be in [{MIN_BLE_CLIENT_MS}, {MAX_BLE_CLIENT_MS}], got {ble_client_ms}"
        )
    _drain_and_fetch_uinfo(ser, out_lines, attempts=3, wait_s=1.0)

    if expected_profile == "rx_only":
        rx_steps: tuple[tuple[str, float], ...] = (
            ("UTX_STATUS", 1.0),
            ("UFAULT_SELFTEST", 3.0),
            ("UTX_ARM scope=ble_gatt ms=5000 confirm=1", 1.0),
            ("UWIFI_ACTIVE", 1.5),
            ("UBLE_ADV ms=1000", 1.5),
            ("UBLE_GATT_SRV ms=1000", 1.5),
            ("UWIFI_AP ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=1000", 1.5),
            ("UESPNOW ch=11 count=1", 1.5),
            ("USDR_TX freq=2437 wf=cw gain=0 bursts=5", 1.5),
            ("UCSI channel=6 ms=1500", 4.0),
            ("USTATUS", 1.0),
            ("UTX_STATUS", 1.0),
        )
        for cmd, wait_s in rx_steps:
            _send_and_collect(ser, cmd, wait_s, out_lines)
        return

    steps: list[tuple[str, float]] = [
        ("UTX_STATUS", 1.0),
        ("USTATUS", 1.0),
        ("USDR_TX freq=2437 wf=cw gain=0 bursts=10", 1.5),
        ("UTX_POWER_SELFTEST", 2.0),
        ("UTX_POWER", 1.0),
        ("UTX_POWER_SET wifi_qdbm=80", 1.0),
    ]
    if include_negative_suite:
        steps.extend(
            [
                ("UTX_POWER_SET wifi_qdbm=4", 1.0),
                ("UTX_POWER_SET ble_dbm=9", 1.0),
                ("UTX_POWER_SET ble_dbm=-21", 1.0),
            ]
        )
    steps.extend(
        [
            ("UWIFI_TX_SELFTEST", 3.0),
            ("UBLE_GATT_SELFTEST", 3.0),
            ("UFAULT_SELFTEST", 3.0),
            # Disarmed rejects across all 5 TX commands
            ("UTX_DISARM", 1.0),
            ("UWIFI_ACTIVE", 1.5),
            ("UBLE_ADV ms=1000", 1.5),
            ("UBLE_GATT_SRV ms=1000", 1.5),
            ("UWIFI_AP ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=1000", 1.5),
            ("UESPNOW ch=11 count=1", 1.5),
            # Armed BLE GATT server (+ wrong-scope rejection while armed for ble_gatt)
            (
                f"UTX_ARM scope=ble_gatt ms={min(60000, max(DEFAULT_BLE_PEER_LEASE_MS, ble_peer_ms + 15000)) if ble_peer_fn is not None else 10000} confirm=1",
                1.0,
            ),
        ]
    )
    if include_negative_suite:
        steps.append(("UWIFI_AP ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=1000", 1.5))

    for cmd, wait_s in steps:
        _send_and_collect(ser, cmd, wait_s, out_lines)

    # BLE GATT Server with optional concurrent real BLE Central peer driver
    if ble_peer_fn is not None:
        peer_lines: list[str] = []
        srv_wait_s = (ble_peer_ms / 1000.0) + 5.0

        def _ble_srv_worker() -> None:
            _send_and_collect(ser, f"UBLE_GATT_SRV auth=enc ms={ble_peer_ms}", srv_wait_s, out_lines)

        t = threading.Thread(target=_ble_srv_worker, daemon=True)
        t.start()
        try:
            peer_lines.append(ble_peer_fn())
        finally:
            t.join(timeout=srv_wait_s + 5.0)
        for pl in peer_lines:
            out_lines.append(f"  < {_redact_line(pl)}")
    else:
        _send_and_collect(ser, "UBLE_GATT_SRV ms=3000", 5.0, out_lines)

    _send_and_collect(ser, "UTX_DISARM", 1.0, out_lines)

    # Optional BLE GATT Client (`UBLE_GATT_CLI svc=1 auth=enc`) against Host WinRT Peripheral
    if ble_client_peer_fn is not None:
        periph_ready = threading.Event()
        periph_stop = threading.Event()
        periph_lines: list[str] = []

        def _ble_periph_worker() -> None:
            try:
                periph_lines.append(ble_client_peer_fn(periph_ready, periph_stop))
            finally:
                periph_ready.set()

        tp = threading.Thread(target=_ble_periph_worker, daemon=True)
        tp.start()
        try:
            periph_ready.wait(timeout=10.0)
            cli_lease_ms = min(60000, max(20000, ble_client_ms + 10000))
            scan_ms = min(ble_client_ms, 4000)
            _send_and_collect(ser, f"UTX_ARM scope=ble_gatt ms={cli_lease_ms} confirm=1", 1.0, out_lines)
            _send_and_collect(
                ser,
                f"UBLE_GATT_CLI svc=1 auth=enc ms={ble_client_ms} scan_ms={scan_ms}",
                (ble_client_ms / 1000.0) + 5.0,
                out_lines,
            )
        finally:
            periph_stop.set()
            tp.join(timeout=10.0)
            _send_and_collect(ser, "UTX_DISARM", 1.0, out_lines)
        for pl in periph_lines:
            out_lines.append(f"  < {_redact_line(pl)}")

    # Armed SoftAP (with optional concurrent S2 SPEC or Wi-Fi socket peer driver)
    _send_and_collect(ser, "UTX_ARM scope=wifi_ap ms=15000 confirm=1", 1.0, out_lines)
    if s2_port:
        _run_concurrent_s2_ap_check(ser, s2_port, out_lines, freq_mhz=2462)
    elif wifi_peer_fn is not None:
        peer_lines_w: list[str] = []

        def _ap_worker_peer() -> None:
            _send_and_collect(ser, "UWIFI_AP ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=8000", 10.5, out_lines)

        tw = threading.Thread(target=_ap_worker_peer, daemon=True)
        tw.start()
        try:
            peer_lines_w.append(wifi_peer_fn())
        finally:
            tw.join(timeout=12.0)
        for pl in peer_lines_w:
            out_lines.append(f"  < {_redact_line(pl)}")
    else:
        _send_and_collect(ser, "UWIFI_AP ssid=FG-LAB-AP pass=LabTest1234 ch=11 ms=4000", 6.0, out_lines)

    tail_steps: tuple[tuple[str, float], ...] = (
        ("UTX_DISARM", 1.0),
        ("UTX_ARM scope=espnow ms=10000 confirm=1", 1.0),
        ("UESPNOW ch=11 count=5", 3.5),
        ("UTX_DISARM", 1.0),
        ("UCSI channel=6 ms=1500", 4.5),
        ("USTATUS", 1.0),
        ("UTX_STATUS", 1.0),
    )
    for cmd, wait_s in tail_steps:
        _send_and_collect(ser, cmd, wait_s, out_lines)


def _open_serial_with_retry(
    port: str,
    baud: int = 115200,
    timeout: float = 0.2,
    *,
    direct: bool = False,
    serial_module: Any = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Any:
    """Open a serial port with retries.

    When ``direct=True`` (e.g. ``--direct-port COM12`` ESP32-S3 Native USB
    ``303A:1001`` or UART0), delegates to ``s3_iq_capture.open_s3_serial`` so
    ``rtscts=False, dsrdtr=False, dtr=False, rts=False`` are set before
    ``open()`` with a 512 KiB Windows RX buffer, avoiding chip reset and
    ``usbser.sys`` stalls. Flipper dual-CDC bridge opens keep ``direct=False``.
    """
    last_exc: Exception | None = None
    if direct:
        import s3_iq_capture as s3_cap  # noqa: E402

        for _ in range(10):
            try:
                if serial_module is not None:
                    return s3_cap.open_s3_serial(
                        port,
                        baudrate=baud,
                        timeout_s=timeout,
                        serial_module=serial_module,
                    )
                return s3_cap.open_s3_serial(port, baudrate=baud, timeout_s=timeout)
            except Exception as exc:  # pragma: no cover - Windows USB CDC settle
                last_exc = exc
                sleep_fn(0.25)
        assert last_exc is not None
        raise last_exc

    if serial_module is None:
        import serial as serial_module  # type: ignore[import-untyped]

    for _ in range(10):
        try:
            return serial_module.Serial(port=port, baudrate=baud, timeout=timeout)
        except Exception as exc:  # pragma: no cover - Windows CDC1 settle
            last_exc = exc
            sleep_fn(0.25)
    assert last_exc is not None
    raise last_exc


def _default_ble_peer_runner() -> str:
    import ble_gatt_peer_test as ble_peer  # noqa: E402

    rep = ble_peer.run_live_ble_peer_test(rounds=3, check_stop_rescan=False)
    return rep.to_transcript_line()


def _default_ble_client_peer_runner(duration_s: float) -> Callable[[threading.Event, threading.Event], str]:
    def _run(ready_ev: threading.Event, stop_ev: threading.Event) -> str:
        import ble_gatt_peer_test as ble_peer  # noqa: E402

        rep = ble_peer.run_live_ble_peripheral(
            duration_s=duration_s,
            expect_rounds=1,
            ready_event=ready_ev,
            stop_event=stop_ev,
        )
        return rep.to_transcript_line()

    return _run


def _default_wifi_peer_runner(host: str, port: int, proto: str) -> Callable[[], str]:
    def _run() -> str:
        import wifi_softap_peer_test as wifi_peer  # noqa: E402

        rep = wifi_peer.run_wifi_client_exchange(host=host, port=port, proto=proto, packets=5)
        return rep.to_transcript_line()

    return _run


def run_live(
    *,
    flipper_port: str | None,
    direct_port: str | None,
    s2_port: str | None,
    baud: int,
    storage_opener: Any = None,
    reopen_fn: Any = None,
    cdc1_wait_fn: Any = None,
    serial_opener: Any = None,
    sleep_fn: Any = time.sleep,
    ble_peer_fn: Callable[[], str] | None = None,
    ble_peer_ms: int = DEFAULT_BLE_PEER_MS,
    ble_client_peer_fn: Callable[[threading.Event, threading.Event], str] | None = None,
    ble_client_ms: int = DEFAULT_BLE_CLIENT_MS,
    wifi_peer_fn: Callable[[], str] | None = None,
    include_negative_suite: bool = True,
    expected_profile: str = "public_unified",
) -> list[str]:
    """Run RC1 TX suite over Flipper dual-CDC bridge or direct S3 port.

    Aligns with ``flash_s3_via_flipper.py`` (``send_cli`` + ``_safe_stop_storage``
    + ``reopen_control_storage``) so Windows CDC1 re-enumeration never hangs.
    Never calls ``power 5v 0``; closes Flipper app cleanly in ``finally:``.
    """
    out_lines: list[str] = []
    if direct_port:
        if serial_opener is not None:
            ser = serial_opener(direct_port, baud=baud)
        else:
            ser = _open_serial_with_retry(direct_port, baud=baud, direct=True)
        try:
            ser.reset_input_buffer()
            _run_live_commands(
                ser,
                out_lines,
                s2_port=s2_port,
                ble_peer_fn=ble_peer_fn,
                ble_peer_ms=ble_peer_ms,
                ble_client_peer_fn=ble_client_peer_fn,
                ble_client_ms=ble_client_ms,
                wifi_peer_fn=wifi_peer_fn,
                include_negative_suite=include_negative_suite,
                expected_profile=expected_profile,
            )
        finally:
            ser.close()
        return out_lines

    assert flipper_port is not None
    import fgflipper  # noqa: E402
    import flash_s3_via_flipper as fs3  # noqa: E402

    open_st = storage_opener or fgflipper.open_storage
    reopen_st = reopen_fn or (lambda: fs3.reopen_control_storage(flipper_port))
    wait_cdc1 = cdc1_wait_fn or (lambda: fs3.wait_for_cdc1(timeout_s=12.0))

    st = open_st(flipper_port)
    try:
        fs3.send_cli(st, "loader close", 0.3)
        fs3.send_cli(st, f'loader open "{fs3.FAP_PATH}" bridge=1,baud=115200', 0.4)
    finally:
        fs3._safe_stop_storage(st)

    cdc1 = wait_cdc1()
    sleep_fn(0.5)
    if serial_opener is not None:
        ser = serial_opener(cdc1, baud=115200)
    else:
        ser = _open_serial_with_retry(cdc1, baud=115200)
    try:
        ser.reset_input_buffer()
        _run_live_commands(
            ser,
            out_lines,
            s2_port=s2_port,
            ble_peer_fn=ble_peer_fn,
            ble_peer_ms=ble_peer_ms,
            ble_client_peer_fn=ble_client_peer_fn,
            ble_client_ms=ble_client_ms,
            wifi_peer_fn=wifi_peer_fn,
            include_negative_suite=include_negative_suite,
            expected_profile=expected_profile,
        )
    finally:
        ser.close()
        st2 = None
        try:
            st2 = reopen_st()
            fs3.send_cli(st2, "loader close", 0.3)
        finally:
            if st2 is not None:
                fs3._safe_stop_storage(st2)
    return out_lines


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", default=None, help="Flipper Zero port for dual-CDC bridge (e.g. COM5)")
    ap.add_argument(
        "--direct-port",
        default=None,
        help="Direct S3 serial port (e.g. COM12 Native USB or COM6 UART0; reset-safe open)",
    )
    ap.add_argument("--s2-port", default=None, help="Optional ESP32-S2 ESP-SDR port (e.g. COM11)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--profile", choices=("public_unified", "rx_only"), default="public_unified")
    ap.add_argument("--ble-peer", action="store_true", help="Invoke host BLE GATT Central peer test during UBLE_GATT_SRV")
    ap.add_argument(
        "--ble-peer-ms",
        type=int,
        default=DEFAULT_BLE_PEER_MS,
        help=f"UBLE_GATT_SRV duration in ms when --ble-peer is enabled ({MIN_BLE_PEER_MS}..{MAX_BLE_PEER_MS}, default: {DEFAULT_BLE_PEER_MS})",
    )
    ap.add_argument(
        "--ble-client-peer",
        action="store_true",
        help="Start Windows WinRT BLE GATT Peripheral (`serve-peripheral`) and run `UBLE_GATT_CLI svc=1 auth=enc`",
    )
    ap.add_argument(
        "--ble-client-ms",
        type=int,
        default=DEFAULT_BLE_CLIENT_MS,
        help=f"UBLE_GATT_CLI duration in ms when --ble-client-peer is enabled ({MIN_BLE_CLIENT_MS}..{MAX_BLE_CLIENT_MS}, default: {DEFAULT_BLE_CLIENT_MS})",
    )
    ap.add_argument("--wifi-peer", action="store_true", help="Invoke host Wi-Fi SoftAP/STA socket peer test during UWIFI_AP")
    ap.add_argument("--wifi-peer-host", default="192.168.4.1", help="Target IP for --wifi-peer (default: 192.168.4.1)")
    ap.add_argument("--wifi-peer-port", type=int, default=3333, help="Target port for --wifi-peer (default: 3333)")
    ap.add_argument("--wifi-peer-proto", choices=("udp", "tcp"), default="udp", help="Protocol for --wifi-peer")
    ap.add_argument("--require-ble-peer", action="store_true", help="Fail suite if BLE GATT bidirectional peer proof is absent/blocked")
    ap.add_argument("--require-ble-client-peer", action="store_true", help="Fail suite if BLE GATT Client (`UBLE_GATT_CLI svc=1`) peer proof is absent/blocked")
    ap.add_argument("--require-wifi-peer", action="store_true", help="Fail suite if Wi-Fi bidirectional peer proof is absent/blocked")
    ap.add_argument("--require-espnow-peer", action="store_true", help="Fail suite if ESP-NOW authenticated peer delivery proof is absent/blocked")
    ap.add_argument("--require-calibrated-rf", action="store_true", help="Fail suite if external calibrated RF power meter proof is absent")
    ap.add_argument("--require-negative-suite", action="store_true", help="Require full RC1-2 negative suite checks in transcript")
    ap.add_argument("--require-fault-selftest", action="store_true", help="Require RC1-2 UFAULT_SELFTEST PASS and rf_uncertain=0 in transcript")
    ap.add_argument("--mock-serial", action="store_true", help="Run against in-process FakeRadioSerial simulator (no hardware)")
    ap.add_argument("--log", type=Path, action="append", default=[], help="Offline transcript log(s)")
    ap.add_argument("--transcript-out", type=Path, default=None, help="Optional path to save redacted live/input transcript")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    ap.add_argument("--dry-run", action="store_true", help="Print planned suite without opening serial ports")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not (MIN_BLE_PEER_MS <= args.ble_peer_ms <= MAX_BLE_PEER_MS):
        raise SystemExit(
            f"--ble-peer-ms must be between {MIN_BLE_PEER_MS} and {MAX_BLE_PEER_MS}, got {args.ble_peer_ms}"
        )
    if not (MIN_BLE_CLIENT_MS <= args.ble_client_ms <= MAX_BLE_CLIENT_MS):
        raise SystemExit(
            f"--ble-client-ms must be between {MIN_BLE_CLIENT_MS} and {MAX_BLE_CLIENT_MS}, got {args.ble_client_ms}"
        )
    if args.dry_run:
        target = args.direct_port or (f"flipper-bridge={args.port}" if args.port else ("mock-serial" if args.mock_serial else "none"))
        print(f"[dry-run] RC1-2 TX suite (profile={args.profile}, target={target}, s2_port={args.s2_port or 'none'})")
        print(
            f"[dry-run] Peers: ble_peer={args.ble_peer} (ms={args.ble_peer_ms}), "
            f"ble_client_peer={args.ble_client_peer} (ms={args.ble_client_ms}), "
            f"wifi_peer={args.wifi_peer} ({args.wifi_peer_proto}://{args.wifi_peer_host}:{args.wifi_peer_port})"
        )
        print("[dry-run] Negative checks: UFAULT_SELFTEST + rf_uncertain=0, disarmed x5, wrong-scope, Wi-Fi/BLE out-of-cap power,")
        print("[dry-run]   power-set fail-closed abort, unauth BLE peer reject, mid-op expiry/cancel stop, wrong/rx_only profile, post-error UCSI passive restore.")
        print("[dry-run] Honest statuses: BLOCKED_NO_INSTRUMENT (uncalibrated RF), BLOCKED_NO_PEER (connected=0 / send-only 5/5).")
        print("[dry-run] Never calls `power 5v 0`; redacts SSIDs, passwords, keys, and MACs.")
        return 0

    lines: list[str] = []
    if args.log:
        for log_path in args.log:
            lines.extend(log_path.read_text(encoding="utf-8", errors="replace").splitlines())
    elif args.mock_serial:
        mock_periph_adapter = None
        ble_cli_fn = None
        if args.ble_client_peer:
            import ble_gatt_peer_test as ble_peer  # noqa: E402

            mock_periph_adapter = ble_peer.MockBlePeripheralAdapter()

            def _mock_ble_client(ready_ev: threading.Event, stop_ev: threading.Event) -> str:
                return ble_peer.run_ble_gatt_peripheral_sync(
                    mock_periph_adapter,
                    duration_s=5.0,
                    expect_rounds=1,
                    ready_event=ready_ev,
                    stop_event=stop_ev,
                    poll_interval_s=0.01,
                ).to_transcript_line()

            ble_cli_fn = _mock_ble_client

        sim = FakeRadioSerial(
            profile=args.profile,
            ble_peer_connected=args.ble_peer,
            wifi_peer_connected=args.wifi_peer,
            ble_cli_peripheral_adapter=mock_periph_adapter,
        )
        ble_fn = None
        wifi_fn = None
        if args.ble_peer:
            import ble_gatt_peer_test as ble_peer  # noqa: E402

            def _mock_ble() -> str:
                m = ble_peer.MockBleAdapter()
                return ble_peer.run_ble_gatt_peer_test_sync(m, rounds=3, on_stop_server=m.stop_advertising).to_transcript_line()

            ble_fn = _mock_ble
        if args.wifi_peer:
            import wifi_softap_peer_test as wifi_peer  # noqa: E402

            def _mock_wifi() -> str:
                with wifi_peer.LocalEchoServer(proto=args.wifi_peer_proto) as srv:
                    return wifi_peer.run_wifi_client_exchange(
                        host=srv.host,
                        port=srv.port,
                        proto=args.wifi_peer_proto,
                        packets=5,
                        verify_stop=True,
                        on_stop_server=srv.stop,
                    ).to_transcript_line()

            wifi_fn = _mock_wifi
        _run_live_commands(
            sim,
            lines,
            ble_peer_fn=ble_fn,
            ble_peer_ms=args.ble_peer_ms,
            ble_client_peer_fn=ble_cli_fn,
            ble_client_ms=args.ble_client_ms,
            wifi_peer_fn=wifi_fn,
            include_negative_suite=True,
            expected_profile=args.profile,
        )
    elif args.port or args.direct_port:
        ble_fn = _default_ble_peer_runner if args.ble_peer else None
        ble_cli_fn = (
            _default_ble_client_peer_runner((args.ble_client_ms / 1000.0) + 10.0)
            if args.ble_client_peer
            else None
        )
        wifi_fn = (
            _default_wifi_peer_runner(args.wifi_peer_host, args.wifi_peer_port, args.wifi_peer_proto)
            if args.wifi_peer
            else None
        )
        lines = run_live(
            flipper_port=args.port,
            direct_port=args.direct_port,
            s2_port=args.s2_port,
            baud=args.baud,
            ble_peer_fn=ble_fn,
            ble_peer_ms=args.ble_peer_ms,
            ble_client_peer_fn=ble_cli_fn,
            ble_client_ms=args.ble_client_ms,
            wifi_peer_fn=wifi_fn,
            include_negative_suite=True,
            expected_profile=args.profile,
        )
    else:
        raise SystemExit("Specify --dry-run, --mock-serial, --log <path>, --port <COM>, or --direct-port <COM>.")

    if args.transcript_out is not None:
        args.transcript_out.parent.mkdir(parents=True, exist_ok=True)
        args.transcript_out.write_text(
            "\n".join(_redact_line(line) for line in lines) + ("\n" if lines else ""),
            encoding="utf-8",
        )

    records = parse_rc1_transcript(lines)
    ev = evaluate_rc1_session(
        records,
        expected_profile=args.profile,
        require_two_board=bool(args.s2_port),
        require_negative_suite=bool(args.require_negative_suite),
        require_ble_peer=bool(args.require_ble_peer),
        require_ble_client_peer=bool(args.require_ble_client_peer),
        require_wifi_peer=bool(args.require_wifi_peer),
        require_espnow_peer=bool(args.require_espnow_peer),
        require_calibrated_rf=bool(args.require_calibrated_rf),
        require_fault_selftest=bool(args.require_fault_selftest),
    )
    payload = asdict(ev)
    text = json.dumps(payload, indent=2) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if ev.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
