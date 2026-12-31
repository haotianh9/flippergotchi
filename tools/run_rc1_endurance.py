#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Distinct passive vs mixed 60-minute RC3 / TX-E endurance runner and grader.

LicenseRef-MITNC-1.0, stdlib-only (``pyserial`` imported lazily only for live
serial runs). Never calls ``power 5v 0`` and never records SSIDs, passphrases,
or MAC addresses.

Strictly separates:
  - ``--mode passive``: TX disarmed throughout; verifies ``tx_always_disarmed=true``
    and zero admitted TX operations. NEVER relabels a passive run as mixed-TX.
  - ``--mode mixed``: representative core workload including bounded, explicitly
    authorized low-power Wi-Fi and BLE standard lab TX tasks (with optional real
    peer hooks) interleaved with passive Wi-Fi/CSI/SDR/BLE observation and
    post-TX disarm/restore verification.

Enforces RC3 / TX-E acceptance gates WITHOUT relaxing thresholds:
  - ``duration_s >= target_duration_s`` (default 3600 s for 60-min qualification)
  - ``actual_cross_service_transitions >= 100`` (valid acquire/stop/release
    cross-service transitions ONLY, counted separately from rejections, retries,
    same-service repeats, and cycle count)
  - ``heap_int_min_floor >= 60000`` bytes (hard floor — NEVER relaxed!)
  - Steady heap delta, largest free block, stack HWM, fixed-bank guards,
    observation ring drops, UART drops/CRC/seq/parser errors, missed deadlines,
    RF owner & post-op shutdown, single ``boot_id`` (zero unintended resets),
    zero CSI ramps (including 4527/2611 signature), and complete/incomplete
    session markers.

Outputs:
  - ``endurance_raw.jsonl`` (private raw event log, redacted of secrets/MACs)
  - ``endurance_summary.json`` (sanitized quantitative summary + SHA-256 hashes)
  - ``endurance_report.md`` (sanitized Markdown report with exact commit/artifact identity)

Usage:
    python -B tools/run_rc1_endurance.py --mode passive --dry-run
    python -B tools/run_rc1_endurance.py --mode mixed --dry-run --duration-s 3600
    python -B tools/run_rc1_endurance.py --mode passive --log path/to/endurance_raw.jsonl --out-dir out/
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from test_unified_r2 import _coerce_value  # noqa: E402

# Hard RC3 / TX-E thresholds — NEVER relax heap floor below 60,000 B or uptime below target_duration_s.
HARD_HEAP_INT_MIN_FLOOR = 60000
FULL_QUALIFICATION_DURATION_S = 3600.0
DEFAULT_UPTIME_OVERRUN_CAP_S = 120.0
DEFAULT_MAX_OBSERVATION_GAP_S = 300.0
DEFAULT_MAX_CLOCK_SKEW_S = 60.0
FINAL_REQUIRED_PROBES = ("UINFO", "UMEM", "USTATUS")
OBSERVATION_CMDS = frozenset({"UWIFI", "USDR", "UBLE", "UCSI", "USCHED", "UEVT3", "UCYCLE3"})
REQUIRED_PASSIVE_OBS_CMDS = frozenset({"UWIFI", "USDR", "UBLE", "UCSI"})
REQUIRED_CYCLE_TELEMETRY_CMDS = frozenset({"UINFO", "UMEM", "USTATUS", "UTX_STATUS"})
WATCHDOG_BOOT_REASONS = frozenset({"task_wdt", "int_wdt", "wdt", "panic", "brownout"})
DEFAULT_MIN_TRANSITIONS = 100
DEFAULT_HEAP_DELTA_LIMIT = 4096
DEFAULT_MIN_STACK_HWM_BYTES = 512
WIFI_PWR_CAP_QDBM = 34
BLE_PWR_CAP_DBM = 0
RAMP_AMP_MEAN_X100 = 4527
RAMP_AMP_STD_X100 = 2611
FRESH_BOOT_UPTIME_THRESHOLD_MS = 60000
DEFAULT_BRIDGE_DRAIN_WAIT_S = 0.15

VALID_MODES = ("passive", "mixed")

PASSIVE_SERVICES = frozenset({"wifi_rx", "wifi_csi", "sdr_rx", "ble_rx"})
WIFI_TX_SERVICES = frozenset({"wifi_tx_active", "wifi_tx_ap", "wifi_tx_sta"})
BLE_TX_SERVICES = frozenset({"ble_tx_adv", "ble_tx_gatt"})
OPTIONAL_TX_SERVICES = frozenset({"espnow_tx"})
ALL_TX_SERVICES = WIFI_TX_SERVICES | BLE_TX_SERVICES | OPTIONAL_TX_SERVICES

CMD_TO_SERVICE: dict[str, str] = {
    "UWIFI": "wifi_rx",
    "UCSI": "wifi_csi",
    "USDR": "sdr_rx",
    "ULTE_SCAN": "sdr_rx",
    "UNR_SCAN": "sdr_rx",
    "UBLE": "ble_rx",
    "UWIFI_ACTIVE": "wifi_tx_active",
    "UWIFI_AP": "wifi_tx_ap",
    "UWIFI_JOIN": "wifi_tx_sta",
    "UBLE_ADV": "ble_tx_adv",
    "UBLE_GATT_SRV": "ble_tx_gatt",
    "UBLE_GATT_CLI": "ble_tx_gatt",
    "UESPNOW": "espnow_tx",
}

ENDURANCE_PREFIXES = (
    "UINFO",
    "UMEM",
    "USTATUS",
    "USTOP",
    "UTX_STATUS",
    "UTX_ARM",
    "UTX_DISARM",
    "UTX_POWER",
    "UFAULT_SELFTEST",
    "UWIFI",
    "UCSI",
    "USDR",
    "UBLE",
    "UWIFI_ACTIVE",
    "UWIFI_AP",
    "UWIFI_JOIN",
    "UBLE_ADV",
    "UBLE_GATT_SRV",
    "UBLE_GATT_CLI",
    "UBLE_GATT_PASSKEY",
    "UESPNOW",
    "USDR_TX",
    "USCHED",
    "UCYCLE3",
    "UEVT3",
    "UTASK",
    "UOBS",
    "ULTE_SCAN",
    "UNR_SCAN",
    "UART_HEALTH",
    "BLE_PEER_CHECK",
    "BLE_PERIPH_CHECK",
    "WIFI_PEER_CHECK",
    "ENDURANCE_START",
    "ENDURANCE_CHECKPOINT",
    "ENDURANCE_END",
    "UERR",
)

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
_REDACT_RE = re.compile(r"\b(" + "|".join(sorted(REDACTED_KEYS)) + r")=([^\s]+)", re.IGNORECASE)
_MAC_RE = re.compile(r"\b[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}\b")

IDLE_RF_OWNERS = frozenset({"IDLE", "none", "NONE"})

# Atomic per-cycle passive workload: 4 explicit cross-service transitions per cycle
# (wifi_rx -> sdr_rx -> ble_rx -> wifi_csi, plus csi -> wifi_rx across cycles).
PASSIVE_CYCLE_COMMANDS: tuple[tuple[str, float, str], ...] = (
    ("UWIFI channel=6 ms=600", 3.0, "passive"),
    ("USDR freq=2437 samples=4096 rate=80 gain=auto", 3.0, "passive"),
    ("UBLE ms=600", 3.0, "passive"),
    ("UCSI channel=6 ms=1200", 4.0, "passive"),
    ("USCHED policy=rr budget_ms=6000 profile=4service", 10.0, "passive"),
)

# Mixed workload: explicit passive segment (disarmed) followed by bounded low-power
# Wi-Fi and BLE lab TX segment, explicit disarm, and passive CSI restore check.
MIXED_PASSIVE_COMMANDS: tuple[tuple[str, float, str], ...] = (
    ("UTX_STATUS", 1.5, "passive"),
    ("UWIFI channel=6 ms=600", 3.0, "passive"),
    ("USDR freq=2437 samples=4096 rate=80 gain=auto", 3.0, "passive"),
    ("UBLE ms=600", 3.0, "passive"),
    ("UCSI channel=6 ms=1000", 4.0, "passive"),
)

CHECKPOINT_COMMANDS: tuple[tuple[str, float], ...] = (
    ("UINFO", 1.5),
    ("UMEM", 1.5),
    ("USTATUS", 1.5),
    ("UTX_STATUS", 1.5),
    ("UTASK stats", 1.5),
)


def redact_text(line: str) -> str:
    """Scrub credentials, SSIDs, and raw MAC addresses from any logged line."""
    clean = _REDACT_RE.sub(lambda m: f"{m.group(1)}=<redacted>", line)
    return _MAC_RE.sub("<redacted_mac>", clean)


def sha256_file(path: Path | None) -> str | None:
    """Compute SHA-256 hex digest of a file, or return None if absent."""
    if path is None or not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def get_git_commit(repo_root: Path = ROOT) -> str:
    """Return short/full git HEAD commit SHA if available, else 'unknown'."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        ).stdout.strip()
        return out or "unknown"
    except Exception:
        return "unknown"


def parse_endurance_line(line: str) -> tuple[str, dict[str, Any]] | None:
    """Parse one recognized telemetry line, stripping secrets/MACs."""
    text = line.strip()
    if text.startswith("< "):
        text = text[2:].lstrip()
    if not text:
        return None
    if text.startswith("FGSCAN ERR "):
        code = text[len("FGSCAN ERR ") :].strip().split()[0]
        return "FGSCAN_ERR", {"code": code}
    parts = text.split()
    cmd = parts[0]
    if cmd not in ENDURANCE_PREFIXES:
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
            "profile",
            "git_commit",
            "iq_tx",
            "owner",
            "rf_owner",
            "step",
            "reason",
            "stop_reason",
            "stage",
            "prev_fault_svc",
            "prev_fault_stage",
        ):
            fields[k] = v
        else:
            fields[k] = _coerce_value(v)
    return cmd, fields


def _is_ramp_signature(mean_x100: Any, std_x100: Any) -> bool:
    try:
        return int(mean_x100) == RAMP_AMP_MEAN_X100 and int(std_x100) == RAMP_AMP_STD_X100
    except (TypeError, ValueError):
        return False


def _counter_in_soak_delta(samples: list[int]) -> int:
    """Compute cumulative in-soak counter increments; fail-closed if only 1 sample exists."""
    if not samples:
        return 0
    if len(samples) == 1:
        return max(0, samples[0])
    delta = 0
    prev = samples[0]
    for cur in samples[1:]:
        if cur >= prev:
            delta += cur - prev
        else:
            # Counter reset (e.g., mid-soak reboot): count any post-reset non-zero increments.
            delta += max(0, cur)
        prev = cur
    return delta


def _required_s3_uptime_s(target_duration_s: float) -> float:
    """Strict minimum S3 device uptime delta required across a single boot.

    No tolerant lower bound or slack is permitted: a required 3,600 s
    qualification must achieve measured S3 device uptime delta >= 3600.0 s
    AND host wall-clock elapsed_s >= 3600.0 s.
    """
    return float(target_duration_s)


def _expected_reply_prefixes(sent_cmd: str) -> tuple[set[str], set[str]] | None:
    """Return ``(primary_expected, allowed_prefixes)`` for ``sent_cmd``, or None if untagged."""
    cmd_str = sent_cmd.strip()
    if not cmd_str:
        return None
    token = cmd_str.split()[0]
    if token in ("STOP", "stopscan"):
        return {"USTOP"}, {"USTOP"}
    if token == "UCYCLE3":
        return {"UCYCLE3"}, {"UCYCLE3", "UEVT3"}
    if token == "UBLE_GATT_SRV":
        return {"UBLE_GATT_SRV"}, {"UBLE_GATT_SRV", "UBLE_GATT_PASSKEY"}
    if token in ENDURANCE_PREFIXES:
        return {token}, {token}
    return None


def _cmd_response_matched(sent_cmd: str, parsed_recs: list[tuple[str, dict[str, Any]]]) -> bool:
    """Return True iff the command elicited at least one matching recognized S3 response line."""
    if not parsed_recs:
        return False
    spec = _expected_reply_prefixes(sent_cmd)
    if spec is None:
        return True
    primary, _allowed = spec
    return any(rec_cmd in primary for rec_cmd, _ in parsed_recs)


def _count_late_misaligned_records(sent_cmd: str, parsed_recs: list[tuple[str, dict[str, Any]]]) -> int:
    """Count recognized telemetry/service replies whose prefix does not match ``sent_cmd``."""
    spec = _expected_reply_prefixes(sent_cmd)
    if spec is None:
        return 0
    _primary, allowed = spec
    return sum(1 for rec_cmd, _ in parsed_recs if rec_cmd not in allowed and rec_cmd not in ("UERR", "FGSCAN_ERR"))


@dataclass
class EnduranceEvaluation:
    mode: str
    passed: bool
    verdict: str
    qualification_kind: str
    session_complete: bool
    full_60min_qualified: bool
    mixed_tx_qualified: bool
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    identity: dict[str, Any] = field(default_factory=dict)
    artifacts: dict[str, Any] = field(default_factory=dict)


def _check(ev: EnduranceEvaluation, name: str, ok: bool, detail: str = "") -> None:
    ev.checks[name] = bool(ok)
    if not ok:
        ev.failures.append(f"{name}: {detail}" if detail else name)


def _events_from_lines(lines: list[str]) -> list[dict[str, Any]]:
    """Convert a plain UART transcript into structured event dicts for grading."""
    events: list[dict[str, Any]] = []
    phase = "unknown"
    for line in lines:
        rec = parse_endurance_line(line)
        if rec is None:
            continue
        cmd, fields = rec
        if cmd == "ENDURANCE_START":
            events.append({"kind": "session_start", **fields})
            continue
        if cmd == "ENDURANCE_CHECKPOINT":
            if "phase" in fields:
                phase = str(fields["phase"])
            events.append({"kind": "checkpoint", **fields})
            continue
        if cmd == "ENDURANCE_END":
            events.append({"kind": "session_end", **fields})
            continue
        if cmd == "UTX_ARM" and fields.get("ok") == 1:
            phase = "mixed_tx"
        elif cmd == "UTX_DISARM" and fields.get("ok") == 1:
            phase = "passive"
        events.append({"kind": "record", "phase": phase, "cmd": cmd, "fields": fields})
    return events


def load_endurance_jsonl(path: Path) -> list[dict[str, Any]]:
    """Load structured JSONL endurance records (or fall back to plain transcript lines)."""
    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    events: list[dict[str, Any]] = []
    json_ok = False
    for idx, raw in enumerate(raw_lines, start=1):
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("{"):
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError:
                events.append({"kind": "parse_error", "line_no": idx})
                continue
            json_ok = True
            events.append(obj)
        else:
            if json_ok:
                events.append({"kind": "parse_error", "line_no": idx})
    if not json_ok:
        return _events_from_lines(raw_lines)
    return events


def evaluate_endurance_events(
    events: list[dict[str, Any]],
    *,
    mode: str,
    target_duration_s: float = FULL_QUALIFICATION_DURATION_S,
    min_transitions: int = DEFAULT_MIN_TRANSITIONS,
    heap_delta_limit: int = DEFAULT_HEAP_DELTA_LIMIT,
    heap_min_floor: int = HARD_HEAP_INT_MIN_FLOOR,
    min_stack_hwm_bytes: int = DEFAULT_MIN_STACK_HWM_BYTES,
    max_deadline_misses: int | None = None,
    max_observation_gap_s: float = DEFAULT_MAX_OBSERVATION_GAP_S,
    max_clock_skew_s: float = DEFAULT_MAX_CLOCK_SKEW_S,
    require_complete_marker: bool = True,
    identity: dict[str, Any] | None = None,
    artifacts: dict[str, Any] | None = None,
) -> EnduranceEvaluation:
    """Grade passive or mixed RC3/TX-E endurance events without relaxing hard gates."""
    if mode not in VALID_MODES:
        raise ValueError(f"mode must be one of {VALID_MODES}, got {mode!r}")
    if heap_min_floor < HARD_HEAP_INT_MIN_FLOOR:
        raise ValueError(
            f"Refusing to relax heap_min_floor below {HARD_HEAP_INT_MIN_FLOOR} B (got {heap_min_floor})"
        )
    if target_duration_s <= 0.0:
        raise ValueError(f"target_duration_s must be > 0, got {target_duration_s}")
    if min_transitions < 1:
        raise ValueError(f"min_transitions must be >= 1, got {min_transitions}")

    ev = EnduranceEvaluation(
        mode=mode,
        passed=False,
        verdict="FAIL",
        qualification_kind="FAIL",
        session_complete=False,
        full_60min_qualified=False,
        mixed_tx_qualified=False,
        identity=dict(identity or {}),
        artifacts=dict(artifacts or {}),
    )

    # Flatten structured JSONL events into parsed telemetry records with phase metadata.
    flat_records: list[tuple[str, dict[str, Any], str]] = []
    start_meta: dict[str, Any] | None = None
    end_meta: dict[str, Any] | None = None
    recorded_mode: str | None = None
    mono_times: list[float] = []
    completed_cycles_reported = 0
    retries = 0
    host_uart_drops = 0
    uart_crc_errors = 0
    uart_seq_errors = 0
    parser_errors = 0
    total_cmd_count = 0
    answered_cmd_count = 0
    unanswered_cmd_count = 0
    consecutive_unanswered = 0
    max_consecutive_unanswered = 0
    first_unanswered_seq: int | None = None
    first_unanswered_mono_s: float | None = None
    last_cmd_answered: bool | None = None
    teardown_cmd_count = 0
    teardown_unanswered_count = 0
    teardown_answered_probes: set[str] = set()
    last_probe_answered: dict[str, bool | None] = {p: None for p in FINAL_REQUIRED_PROBES}
    probe_answered_count: dict[str, int] = {p: 0 for p in FINAL_REQUIRED_PROBES}
    prev_seq: int | None = None
    seq_continuity_errors = 0
    prev_mono_s: float | None = None
    non_monotonic_mono_s = 0
    late_misaligned_records = 0
    obs_record_count = 0
    obs_mono_times: list[float] = []
    uptime_mono_pairs: list[tuple[float, int]] = []
    uses_individual_passive_cmds = False
    cur_cycle_obs: set[str] = set()
    cur_cycle_tel: set[str] = set()
    cur_cycle_has_valid_obs = False
    checkpoint_cycles_seen: list[int] = []
    cycles_missing_observations: list[int] = []
    cycles_missing_telemetry: list[int] = []

    for item in events:
        kind = str(item.get("kind", ""))
        if kind == "parse_error":
            parser_errors += 1
            continue
        cur_mono_val: float | None = None
        if "mono_s" in item and isinstance(item["mono_s"], (int, float)):
            cur_mono_val = float(item["mono_s"])
            if prev_mono_s is not None and cur_mono_val < prev_mono_s - 0.001:
                non_monotonic_mono_s += 1
            prev_mono_s = cur_mono_val
            mono_times.append(cur_mono_val)
        if kind in ("cmd", "peer") and item.get("seq") is not None:
            cur_seq_val = int(item["seq"])
            if prev_seq is None:
                if start_meta is not None and cur_seq_val != 1:
                    seq_continuity_errors += 1
            elif cur_seq_val != prev_seq + 1:
                seq_continuity_errors += 1
            prev_seq = cur_seq_val
        if kind == "session_start":
            start_meta = item
            if item.get("mode") in VALID_MODES:
                recorded_mode = str(item["mode"])
            continue
        if kind == "session_end":
            end_meta = item
            if "completed_cycles" in item:
                completed_cycles_reported = max(completed_cycles_reported, int(item["completed_cycles"]))
            continue
        if kind == "checkpoint":
            cyc_num = int(item.get("cycle", len(checkpoint_cycles_seen) + 1))
            completed_cycles_reported = max(completed_cycles_reported, cyc_num)
            checkpoint_cycles_seen.append(cyc_num)
            if not cur_cycle_has_valid_obs or (
                uses_individual_passive_cmds
                and not REQUIRED_PASSIVE_OBS_CMDS.issubset(cur_cycle_obs)
                and "UCYCLE3" not in cur_cycle_obs
                and "UEVT3" not in cur_cycle_obs
            ):
                cycles_missing_observations.append(cyc_num)
            if not REQUIRED_CYCLE_TELEMETRY_CMDS.issubset(cur_cycle_tel):
                cycles_missing_telemetry.append(cyc_num)
            cur_cycle_obs = set()
            cur_cycle_tel = set()
            cur_cycle_has_valid_obs = False
            continue
        if kind == "cmd":
            phase = str(item.get("phase", "unknown"))
            sent_cmd = str(item.get("cmd", "") or "")
            if item.get("retry"):
                retries += 1
            host_uart_drops += int(item.get("uart_drops", 0) or 0)
            uart_crc_errors += int(item.get("uart_crc_err", 0) or 0)
            uart_seq_errors += int(item.get("uart_seq_err", 0) or 0)
            parser_errors += int(item.get("parse_err", 0) or 0)
            parsed_in_cmd: list[tuple[str, dict[str, Any]]] = []
            for raw_line in item.get("lines") or []:
                rec = parse_endurance_line(str(raw_line))
                if rec is not None:
                    parsed_in_cmd.append(rec)
                    flat_records.append((rec[0], rec[1], phase))

            late_misaligned_records += _count_late_misaligned_records(sent_cmd, parsed_in_cmd)
            sent_tok = sent_cmd.strip().split()[0] if sent_cmd.strip() else ""
            if sent_tok in REQUIRED_PASSIVE_OBS_CMDS and phase not in ("baseline", "teardown"):
                uses_individual_passive_cmds = True
            for r_cmd, r_fields in parsed_in_cmd:
                if r_cmd in OBSERVATION_CMDS and r_fields.get("ok", 1) == 1:
                    obs_record_count += 1
                    if cur_mono_val is not None:
                        obs_mono_times.append(cur_mono_val)
                    if phase not in ("baseline", "teardown"):
                        cur_cycle_obs.add(r_cmd)
                        cur_cycle_has_valid_obs = True
                        if r_cmd in REQUIRED_PASSIVE_OBS_CMDS:
                            uses_individual_passive_cmds = True
                if r_cmd in REQUIRED_CYCLE_TELEMETRY_CMDS and phase not in ("baseline", "teardown"):
                    cur_cycle_tel.add(r_cmd)
                if r_cmd in ("UINFO", "USTATUS") and r_fields.get("uptime_ms") is not None and cur_mono_val is not None:
                    uptime_mono_pairs.append((cur_mono_val, int(r_fields["uptime_ms"])))

            total_cmd_count += 1
            cmd_answered = _cmd_response_matched(sent_cmd, parsed_in_cmd)
            last_cmd_answered = cmd_answered
            if phase == "teardown":
                teardown_cmd_count += 1
                if not cmd_answered:
                    teardown_unanswered_count += 1
            if cmd_answered:
                answered_cmd_count += 1
                consecutive_unanswered = 0
            else:
                unanswered_cmd_count += 1
                consecutive_unanswered += 1
                max_consecutive_unanswered = max(max_consecutive_unanswered, consecutive_unanswered)
                if first_unanswered_seq is None and item.get("seq") is not None:
                    first_unanswered_seq = int(item["seq"])
                if first_unanswered_mono_s is None and isinstance(item.get("mono_s"), (int, float)):
                    first_unanswered_mono_s = float(item["mono_s"])

            cmd_tok = sent_cmd.strip().split()[0] if sent_cmd.strip() else ""
            if cmd_tok in FINAL_REQUIRED_PROBES:
                probe_ok = any(r_cmd == cmd_tok for r_cmd, _ in parsed_in_cmd)
                last_probe_answered[cmd_tok] = probe_ok
                if probe_ok:
                    probe_answered_count[cmd_tok] += 1
                    if phase == "teardown":
                        teardown_answered_probes.add(cmd_tok)
            elif not cmd_tok:
                for r_cmd, _ in parsed_in_cmd:
                    if r_cmd in FINAL_REQUIRED_PROBES:
                        last_probe_answered[r_cmd] = True
                        probe_answered_count[r_cmd] += 1
                        if phase == "teardown":
                            teardown_answered_probes.add(r_cmd)
            continue
        if kind == "peer":
            line = str(item.get("line", ""))
            rec = parse_endurance_line(line)
            if rec is not None:
                flat_records.append((rec[0], rec[1], "mixed_tx"))
            continue
        if kind == "record":
            cmd = str(item.get("cmd", ""))
            fields = dict(item.get("fields", {}))
            phase = str(item.get("phase", "unknown"))
            flat_records.append((cmd, fields, phase))
            if cmd in OBSERVATION_CMDS and fields.get("ok", 1) == 1:
                obs_record_count += 1

    # Session completeness & duration
    if end_meta is not None:
        complete_flag = end_meta.get("complete")
        ev.session_complete = complete_flag in (True, 1, "1", "true", "True")
        elapsed_s = float(end_meta.get("elapsed_s", 0.0) or 0.0)
        if elapsed_s <= 0.0 and len(mono_times) >= 2:
            elapsed_s = max(0.0, max(mono_times) - min(mono_times))
    else:
        ev.session_complete = not require_complete_marker
        elapsed_s = max(0.0, max(mono_times) - min(mono_times)) if len(mono_times) >= 2 else 0.0

    # Metrics accumulators
    boot_ids: set[str] = set()
    fw_versions: set[str] = set()
    profiles: set[str] = set()
    consoles: set[str] = set()

    heap_frees: list[int] = []
    heap_frees_non_teardown: list[int] = []
    heap_mins: list[int] = []
    heap_largests: list[int] = []
    stack_hwms: list[int] = []
    bss_margins: list[int] = []
    iram_margins: list[int] = []

    guard_failures = 0
    ramp_hits_total = 0
    obs_drops_total = 0
    deadline_misses_total = 0
    utask_stats_seen = False
    max_utask_deadline_misses = 0
    rf_owners_seen: list[str] = []
    fault_count_samples: list[int] = []
    uart_overflow_samples: list[int] = []
    uptime_ms_samples: list[int] = []
    rf_uncertain_hits = 0
    teardown_faults_samples: list[int] = []
    rx_desc_drops_samples: list[int] = []
    last_stage: str | None = None
    boot_reason_samples: list[str] = []
    prev_fault_stage_samples: list[str] = []
    prev_fault_svc_samples: list[str] = []
    prev_fault_lease_samples: list[int] = []
    prev_fault_uptime_samples: list[int] = []
    prev_fault_stage_changed = False
    status_or_info_seen = 0
    last_boot_id_seen: str | None = None

    utx_statuses: list[tuple[dict[str, Any], str]] = []
    utx_arm_ok_count = 0
    utx_disarm_count = 0
    sdr_tx_admitted = 0
    tx_power_cap_violations = 0
    wifi_tx_pwr_max: int | None = None
    ble_tx_pwr_max: int | None = None

    # Transition state machine (valid acquire/stop/release cross-service ONLY)
    prev_valid_service: str | None = None
    actual_cross_service_transitions = 0
    valid_operations = 0
    same_service_repeats = 0
    rejected_operations = 0
    per_service_valid: dict[str, int] = {}
    transition_histogram: dict[str, int] = {}

    saw_uevt3 = any(c == "UEVT3" for c, _, _ in flat_records)
    tx_ops_admitted = 0
    tx_ops_in_passive_phase = 0
    pending_post_tx_disarm = False
    pending_post_tx_csi = False
    post_tx_disarm_violations = 0
    post_tx_csi_verified_count = 0
    usched_steps_total = 0
    usched_failures = 0
    ucycle3_failures = 0
    ble_peer_bidi_passes = 0
    wifi_peer_bidi_passes = 0

    def _record_valid_service(svc: str) -> None:
        nonlocal prev_valid_service, actual_cross_service_transitions, valid_operations, same_service_repeats
        valid_operations += 1
        per_service_valid[svc] = per_service_valid.get(svc, 0) + 1
        if prev_valid_service is not None:
            if svc != prev_valid_service:
                actual_cross_service_transitions += 1
                pair = f"{prev_valid_service}->{svc}"
                transition_histogram[pair] = transition_histogram.get(pair, 0) + 1
            else:
                same_service_repeats += 1
        prev_valid_service = svc

    def _observe_rc12_diag_fields(f: dict[str, Any]) -> None:
        nonlocal rf_uncertain_hits, last_stage, prev_fault_stage_changed, prev_valid_service, status_or_info_seen
        status_or_info_seen += 1
        if f.get("rf_uncertain") is not None and int(f["rf_uncertain"]) != 0:
            rf_uncertain_hits += 1
        if f.get("teardown_faults") is not None:
            teardown_faults_samples.append(int(f["teardown_faults"]))
        if f.get("stage"):
            last_stage = str(f["stage"])
        if "prev_fault_stage" in f:
            pfs = str(f["prev_fault_stage"] or "none")
            if prev_fault_stage_samples:
                if pfs != prev_fault_stage_samples[-1]:
                    prev_fault_stage_changed = True
                    prev_valid_service = None
            elif status_or_info_seen > 1 and pfs.lower() not in ("none", "", "0"):
                prev_fault_stage_changed = True
                prev_valid_service = None
            prev_fault_stage_samples.append(pfs)
        if "prev_fault_svc" in f:
            pfsvc = str(f["prev_fault_svc"] or "none")
            if prev_fault_svc_samples:
                if pfsvc != prev_fault_svc_samples[-1]:
                    prev_fault_stage_changed = True
                    prev_valid_service = None
            elif status_or_info_seen > 1 and pfsvc.lower() not in ("none", "", "0"):
                prev_fault_stage_changed = True
                prev_valid_service = None
            prev_fault_svc_samples.append(pfsvc)
        if f.get("prev_fault_lease") is not None:
            pfl = int(f["prev_fault_lease"])
            if prev_fault_lease_samples and pfl != prev_fault_lease_samples[-1]:
                prev_fault_stage_changed = True
                prev_valid_service = None
            prev_fault_lease_samples.append(pfl)
        if f.get("prev_fault_uptime_ms") is not None:
            pfu = int(f["prev_fault_uptime_ms"])
            if prev_fault_uptime_samples and pfu != prev_fault_uptime_samples[-1]:
                prev_fault_stage_changed = True
                prev_valid_service = None
            prev_fault_uptime_samples.append(pfu)

    for cmd, fields, phase in flat_records:
        if "guard_ok" in fields and fields.get("guard_ok") != 1:
            guard_failures += 1
        for bk in ("guard_b0", "guard_b1", "guard_b2"):
            if bk in fields and fields.get(bk) != 1:
                guard_failures += 1
        if str(fields.get("step", "")) == "rf_uncertain" or str(fields.get("stop_reason", "")) == "rf_uncertain":
            rf_uncertain_hits += 1

        if cmd == "UINFO":
            if fields.get("boot_id"):
                cur_bid = str(fields["boot_id"])
                if last_boot_id_seen is not None and cur_bid != last_boot_id_seen:
                    # Watchdog/panic/unexpected reset is NEVER a valid cross-service transition.
                    prev_valid_service = None
                last_boot_id_seen = cur_bid
                boot_ids.add(cur_bid)
            if fields.get("boot_reason"):
                boot_reason_samples.append(str(fields["boot_reason"]))
            if fields.get("fw"):
                fw_versions.add(str(fields["fw"]))
            if fields.get("profile"):
                profiles.add(str(fields["profile"]))
            if fields.get("console"):
                consoles.add(str(fields["console"]))
            if fields.get("uptime_ms") is not None:
                cur_u = int(fields["uptime_ms"])
                if uptime_ms_samples and cur_u < uptime_ms_samples[-1]:
                    prev_valid_service = None
                uptime_ms_samples.append(cur_u)
            if fields.get("rx_desc_drops") is not None:
                rx_desc_drops_samples.append(int(fields["rx_desc_drops"]))
            _observe_rc12_diag_fields(fields)

        elif cmd == "UMEM":
            if fields.get("heap_int_free") is not None:
                hf_val = int(fields["heap_int_free"])
                heap_frees.append(hf_val)
                if phase != "teardown":
                    heap_frees_non_teardown.append(hf_val)
            if fields.get("heap_int_min") is not None:
                heap_mins.append(int(fields["heap_int_min"]))
            if fields.get("heap_int_largest") is not None:
                heap_largests.append(int(fields["heap_int_largest"]))
            if fields.get("stack_hwm") is not None:
                stack_hwms.append(int(fields["stack_hwm"]))
            if fields.get("bss_margin") is not None:
                bss_margins.append(int(fields["bss_margin"]))
            if fields.get("iram_margin") is not None:
                iram_margins.append(int(fields["iram_margin"]))

        elif cmd == "USTATUS":
            owner = str(fields.get("owner", fields.get("rf_owner", "")))
            if owner:
                rf_owners_seen.append(owner)
            if fields.get("console"):
                consoles.add(str(fields["console"]))
            if fields.get("uptime_ms") is not None:
                cur_u = int(fields["uptime_ms"])
                if uptime_ms_samples and cur_u < uptime_ms_samples[-1]:
                    prev_valid_service = None
                uptime_ms_samples.append(cur_u)
            if fields.get("fault_count") is not None:
                fault_count_samples.append(int(fields["fault_count"]))
            if fields.get("obs_drops") is not None:
                obs_drops_total = max(obs_drops_total, int(fields["obs_drops"]))
            if fields.get("uart_overflows") is not None:
                uart_overflow_samples.append(int(fields["uart_overflows"]))
            elif fields.get("uart_drops") is not None:
                uart_overflow_samples.append(int(fields["uart_drops"]))
            if fields.get("uart_crc_err") is not None:
                uart_crc_errors = max(uart_crc_errors, int(fields["uart_crc_err"]))
            if fields.get("uart_seq_err") is not None:
                uart_seq_errors = max(uart_seq_errors, int(fields["uart_seq_err"]))
            _observe_rc12_diag_fields(fields)

        elif cmd == "UART_HEALTH":
            host_uart_drops += int(fields.get("uart_drops", fields.get("drops", 0)) or 0)
            uart_crc_errors += int(fields.get("crc_err", fields.get("uart_crc_err", 0)) or 0)
            uart_seq_errors += int(fields.get("seq_err", fields.get("uart_seq_err", 0)) or 0)
            parser_errors += int(fields.get("parser_errors", 0) or 0)

        elif cmd == "UTX_STATUS":
            utx_statuses.append((fields, phase))
            if fields.get("rf_owner"):
                rf_owners_seen.append(str(fields["rf_owner"]))
            if fields.get("rf_uncertain") is not None and int(fields["rf_uncertain"]) != 0:
                rf_uncertain_hits += 1
            if fields.get("armed") == 0:
                pending_post_tx_disarm = False
            elif fields.get("armed") == 1 and phase == "passive" and pending_post_tx_disarm:
                post_tx_disarm_violations += 1

        elif cmd == "UTX_ARM":
            if fields.get("ok") == 1:
                utx_arm_ok_count += 1
            else:
                rejected_operations += 1

        elif cmd == "UTX_DISARM":
            if fields.get("ok") == 1:
                utx_disarm_count += 1
                pending_post_tx_disarm = False

        elif cmd == "UTASK" and fields.get("subcmd") == "stats":
            utask_stats_seen = True
            max_utask_deadline_misses = max(max_utask_deadline_misses, int(fields.get("deadline_misses", 0) or 0))

        elif cmd == "UOBS":
            if fields.get("drops") is not None:
                obs_drops_total = max(obs_drops_total, int(fields["drops"]))
            elif fields.get("obs_drops") is not None:
                obs_drops_total = max(obs_drops_total, int(fields["obs_drops"]))

        elif cmd == "USDR_TX":
            if fields.get("ok") == 1:
                sdr_tx_admitted += 1
            else:
                rejected_operations += 1

        elif cmd == "UERR" or cmd == "FGSCAN_ERR":
            rejected_operations += 1

        elif cmd == "USCHED":
            usched_steps_total += int(fields.get("steps", 0) or 0)
            ramp_hits_total += int(fields.get("ramp_hits", 0) or 0)
            if not utask_stats_seen:
                deadline_misses_total += int(fields.get("misses", 0) or 0)
            if fields.get("ok") != 1 or fields.get("guard_ok", 1) != 1:
                usched_failures += 1
                rejected_operations += 1
            elif fields.get("cross_transitions") is not None:
                # Only count explicit firmware-reported cross-service transitions from USCHED.
                actual_cross_service_transitions += int(fields["cross_transitions"])

        elif cmd == "UEVT3":
            if int(fields.get("ramp", 0) or 0) != 0:
                ramp_hits_total += 1
            legs = [
                ("wifi_rx", fields.get("wifi")),
                ("sdr_rx", fields.get("sdr")),
                ("ble_rx", fields.get("ble")),
                ("wifi_csi", fields.get("csi")),
            ]
            for svc_name, val in legs:
                if val is None or val == -1:
                    continue
                if val == 1:
                    if svc_name == "wifi_csi" and int(fields.get("ramp", 0) or 0) != 0:
                        rejected_operations += 1
                    else:
                        _record_valid_service(svc_name)
                else:
                    rejected_operations += 1

        elif cmd == "UCYCLE3":
            ramp_hits_total += int(fields.get("ramp_hits", 0) or 0)
            if fields.get("ok") != 1 or fields.get("guard_ok", 1) != 1 or int(fields.get("ramp_hits", 0) or 0) != 0:
                ucycle3_failures += 1
                rejected_operations += 1
            elif not saw_uevt3:
                cnt = int(fields.get("count", 0) or 0)
                ble_en = int(fields.get("ble_enabled", 0) or 0) == 1
                for _ in range(cnt):
                    _record_valid_service("wifi_rx")
                    _record_valid_service("sdr_rx")
                    if ble_en:
                        _record_valid_service("ble_rx")
                    _record_valid_service("wifi_csi")

        elif cmd == "BLE_PEER_CHECK":
            if fields.get("bidi") == 1 and fields.get("ok") == 1:
                ble_peer_bidi_passes += 1

        elif cmd == "WIFI_PEER_CHECK":
            if fields.get("bidi") == 1 and fields.get("ok") == 1:
                wifi_peer_bidi_passes += 1

        elif cmd in CMD_TO_SERVICE:
            svc = CMD_TO_SERVICE[cmd]
            is_tx = svc in ALL_TX_SERVICES
            is_csi = svc == "wifi_csi"
            ramp_hit = False
            if is_csi:
                ramp_hit = (
                    fields.get("ramp_detected", 0) != 0
                    or _is_ramp_signature(fields.get("amp_mean_x100"), fields.get("amp_std_x100"))
                )
                if ramp_hit:
                    ramp_hits_total += 1

            ok_val = fields.get("ok") == 1
            guard_val = fields.get("guard_ok", 1) == 1
            crc_err_val = int(fields.get("crc_err", 0) or 0)
            if crc_err_val > 0:
                uart_crc_errors += crc_err_val
            if fields.get("rf_owner"):
                rf_owners_seen.append(str(fields["rf_owner"]))
            if ok_val and guard_val and not ramp_hit and crc_err_val == 0:
                _record_valid_service(svc)
                if is_tx:
                    tx_ops_admitted += 1
                    pending_post_tx_disarm = True
                    pending_post_tx_csi = True
                    if phase == "passive":
                        tx_ops_in_passive_phase += 1
                    if "tx_pwr_qdbm" in fields and fields["tx_pwr_qdbm"] is not None:
                        pwr_w = int(fields["tx_pwr_qdbm"])
                        wifi_tx_pwr_max = pwr_w if wifi_tx_pwr_max is None else max(wifi_tx_pwr_max, pwr_w)
                        if pwr_w > WIFI_PWR_CAP_QDBM or pwr_w < 8:
                            tx_power_cap_violations += 1
                    if "ble_pwr_dbm" in fields and fields["ble_pwr_dbm"] is not None:
                        pwr_b = int(fields["ble_pwr_dbm"])
                        ble_tx_pwr_max = pwr_b if ble_tx_pwr_max is None else max(ble_tx_pwr_max, pwr_b)
                        if pwr_b > BLE_PWR_CAP_DBM or pwr_b < -12:
                            tx_power_cap_violations += 1
                elif is_csi and pending_post_tx_csi:
                    post_tx_csi_verified_count += 1
                    pending_post_tx_csi = False
            else:
                rejected_operations += 1

    if utask_stats_seen:
        deadline_misses_total = max_utask_deadline_misses

    # Heap statistics: skip cold-boot warmup sample heap_frees[0] only when >=2
    # non-teardown post-baseline samples exist so a 1-cycle soak cannot hide a leak
    # behind an immediate teardown UMEM probe.
    if len(heap_frees_non_teardown) >= 3 and len(heap_frees) >= 3:
        heap_baseline = heap_frees[1]
        heap_net_delta = heap_frees[-1] - heap_baseline
        heap_steady_mean = round(sum(heap_frees[1:]) / len(heap_frees[1:]), 1)
    elif len(heap_frees) >= 2:
        heap_baseline = heap_frees[0]
        heap_net_delta = heap_frees[-1] - heap_baseline
        heap_steady_mean = round(sum(heap_frees) / len(heap_frees), 1)
    elif len(heap_frees) == 1:
        heap_baseline = heap_frees[0]
        heap_net_delta = 0
        heap_steady_mean = float(heap_frees[0])
    else:
        heap_baseline = None
        heap_net_delta = None
        heap_steady_mean = None

    heap_int_min_floor = min(heap_mins) if heap_mins else None
    heap_int_largest_min = min(heap_largests) if heap_largests else None
    stack_hwm_min = min(stack_hwms) if stack_hwms else None
    bss_margin_min = min(bss_margins) if bss_margins else None
    iram_margin_min = min(iram_margins) if iram_margins else None

    rf_owner_always_idle = bool(rf_owners_seen) and all(o in IDLE_RF_OWNERS for o in rf_owners_seen)
    final_rf_owner = rf_owners_seen[-1] if rf_owners_seen else "unknown"
    final_tx_armed = utx_statuses[-1][0].get("armed") if utx_statuses else None

    # Pre-soak baseline & in-soak counter deltas (raw start/end preserved honestly).
    fault_count_start = fault_count_samples[0] if fault_count_samples else None
    fault_count_end = fault_count_samples[-1] if fault_count_samples else None
    fault_count_delta = _counter_in_soak_delta(fault_count_samples)

    uart_overflows_start = uart_overflow_samples[0] if uart_overflow_samples else None
    uart_overflows_end = uart_overflow_samples[-1] if uart_overflow_samples else None
    uart_overflows_delta = _counter_in_soak_delta(uart_overflow_samples)
    uart_drops = host_uart_drops + uart_overflows_delta

    teardown_faults_start = teardown_faults_samples[0] if teardown_faults_samples else None
    teardown_faults_end = teardown_faults_samples[-1] if teardown_faults_samples else None
    teardown_faults_delta = _counter_in_soak_delta(teardown_faults_samples)
    rf_uncertain_never_set = rf_uncertain_hits == 0 and teardown_faults_delta == 0

    rx_desc_drops_reported = bool(rx_desc_drops_samples)
    rx_desc_drops_start = rx_desc_drops_samples[0] if rx_desc_drops_samples else None
    rx_desc_drops_end = rx_desc_drops_samples[-1] if rx_desc_drops_samples else None
    rx_desc_drops_max = max(rx_desc_drops_samples) if rx_desc_drops_samples else 0
    rx_desc_drops_delta = _counter_in_soak_delta(rx_desc_drops_samples)

    uptime_ms_start = uptime_ms_samples[0] if uptime_ms_samples else None
    uptime_ms_end = uptime_ms_samples[-1] if uptime_ms_samples else None
    s3_uptime_start_ms = uptime_ms_start
    s3_uptime_end_ms = uptime_ms_end
    uptime_regressed = any(b < a for a, b in zip(uptime_ms_samples, uptime_ms_samples[1:]))
    s3_uptime_monotonic = len(uptime_ms_samples) >= 2 and not uptime_regressed
    if s3_uptime_start_ms is not None and s3_uptime_end_ms is not None:
        s3_uptime_delta_s: float | None = round((s3_uptime_end_ms - s3_uptime_start_ms) / 1000.0, 3)
    else:
        s3_uptime_delta_s = None
    s3_uptime_required_s = round(_required_s3_uptime_s(target_duration_s), 3)
    s3_uptime_covered = (
        len(boot_ids) == 1
        and s3_uptime_monotonic
        and s3_uptime_delta_s is not None
        and s3_uptime_delta_s >= s3_uptime_required_s
    )

    boot_reason_changed = len(set(boot_reason_samples)) > 1
    post_baseline_wdt_reason = any(r.lower() in WATCHDOG_BOOT_REASONS for r in boot_reason_samples[1:])
    no_watchdog_resets = (
        len(boot_ids) == 1
        and not prev_fault_stage_changed
        and not boot_reason_changed
        and not post_baseline_wdt_reason
        and not uptime_regressed
    )

    missing_checkpoints: list[int] = []
    if checkpoint_cycles_seen:
        max_expected_cyc = max(completed_cycles_reported, max(checkpoint_cycles_seen))
        seen_cyc_set = set(checkpoint_cycles_seen)
        missing_checkpoints = [c for c in range(1, max_expected_cyc + 1) if c not in seen_cyc_set]

    max_inter_obs_gap_s = round(
        max((b - a for a, b in zip(obs_mono_times, obs_mono_times[1:])), default=0.0),
        3,
    )
    obs_tail_gap_s: float | None = (
        round(max(0.0, elapsed_s - obs_mono_times[-1]), 3)
        if (obs_mono_times and elapsed_s > 0.0)
        else None
    )
    obs_head_gap_s: float | None = (
        round(max(0.0, obs_mono_times[0] - min(mono_times)), 3)
        if (obs_mono_times and mono_times)
        else None
    )
    if len(uptime_mono_pairs) >= 2:
        m0, u0 = uptime_mono_pairs[0]
        max_uptime_mono_skew_s = round(
            max(abs(((u - u0) / 1000.0) - (m - m0)) for m, u in uptime_mono_pairs),
            3,
        )
    else:
        max_uptime_mono_skew_s = 0.0

    observations_present = (
        obs_record_count >= 1
        and not cycles_missing_observations
        and not cycles_missing_telemetry
        and not missing_checkpoints
        and seq_continuity_errors == 0
        and non_monotonic_mono_s == 0
        and late_misaligned_records == 0
        and max_inter_obs_gap_s <= max_observation_gap_s
        and (obs_tail_gap_s is None or obs_tail_gap_s <= max_observation_gap_s)
        and (obs_head_gap_s is None or obs_head_gap_s <= max_observation_gap_s)
        and max_uptime_mono_skew_s <= max_clock_skew_s
    )

    if total_cmd_count > 0:
        final_probes_detail = {
            p: bool(last_probe_answered[p] is True and (probe_answered_count[p] >= 2 or p in teardown_answered_probes))
            for p in FINAL_REQUIRED_PROBES
        }
        final_probe_answered = (
            all(final_probes_detail.values())
            and teardown_unanswered_count == 0
            and last_cmd_answered is True
        )
        no_unanswered_commands = unanswered_cmd_count == 0 and answered_cmd_count > 0
    else:
        final_probes_detail = {
            p: sum(1 for c, _, _ in flat_records if c == p) >= 2
            for p in FINAL_REQUIRED_PROBES
        }
        final_probe_answered = bool(flat_records) and all(final_probes_detail.values())
        no_unanswered_commands = unanswered_cmd_count == 0 and bool(flat_records)

    if uptime_ms_start is None:
        heap_int_min_session_kind = "unknown"
        heap_int_min_fresh_boot: bool | None = None
    elif uptime_ms_start <= FRESH_BOOT_UPTIME_THRESHOLD_MS:
        heap_int_min_session_kind = "fresh_boot"
        heap_int_min_fresh_boot = True
    else:
        heap_int_min_session_kind = "inherited_boot_session"
        heap_int_min_fresh_boot = False

    # Common RC3 / TX-E checks
    _check(
        ev,
        "session_complete",
        ev.session_complete,
        "missing or incomplete ENDURANCE_END marker (session interrupted/truncated)",
    )
    if recorded_mode is not None:
        _check(
            ev,
            "mode_matches_recording",
            recorded_mode == mode,
            f"refusing to grade {recorded_mode!r} run as {mode!r}",
        )
    _check(
        ev,
        "no_unanswered_commands",
        no_unanswered_commands,
        f"unanswered_cmd_count={unanswered_cmd_count} "
        f"max_consecutive_unanswered={max_consecutive_unanswered} "
        f"answered={answered_cmd_count}/{total_cmd_count}"
        + (f" first_unanswered_seq={first_unanswered_seq}" if first_unanswered_seq is not None else "")
        + (f" first_unanswered_mono_s={first_unanswered_mono_s:.3f}" if first_unanswered_mono_s is not None else ""),
    )
    _check(
        ev,
        "s3_uptime_covered",
        s3_uptime_covered,
        f"s3_uptime_delta_s={s3_uptime_delta_s} required>={s3_uptime_required_s:.2f} "
        f"(start_ms={s3_uptime_start_ms}, end_ms={s3_uptime_end_ms}, "
        f"monotonic={s3_uptime_monotonic}, boot_ids={len(boot_ids)})",
    )
    _check(
        ev,
        "final_probe_answered",
        final_probe_answered,
        f"probes={final_probes_detail} teardown_unanswered={teardown_unanswered_count} "
        f"last_cmd_answered={last_cmd_answered}",
    )
    _check(
        ev,
        "duration_target_met",
        elapsed_s >= target_duration_s and s3_uptime_covered and final_probe_answered,
        f"elapsed_s={elapsed_s:.2f} required>={target_duration_s:.2f} "
        f"s3_uptime_delta_s={s3_uptime_delta_s} (required>={s3_uptime_required_s:.2f}) "
        f"final_probe_answered={final_probe_answered}",
    )
    _check(
        ev,
        "cross_service_transitions_met",
        actual_cross_service_transitions >= min_transitions,
        f"actual_cross_service_transitions={actual_cross_service_transitions} required>={min_transitions} "
        f"(rejected={rejected_operations}, retries={retries}, repeats={same_service_repeats})",
    )
    _check(
        ev,
        "single_boot_id",
        len(boot_ids) == 1,
        f"expected exactly 1 boot_id (zero unintended resets), saw {sorted(boot_ids)}",
    )
    _check(
        ev,
        "no_watchdog_resets",
        no_watchdog_resets,
        f"boot_ids={sorted(boot_ids)} prev_fault_stage_changed={prev_fault_stage_changed} "
        f"prev_fault_stages={sorted(set(prev_fault_stage_samples))} "
        f"boot_reasons={boot_reason_samples[:4]} uptime_regressed={uptime_regressed}",
    )
    _check(
        ev,
        "rf_uncertain_never_set",
        rf_uncertain_never_set,
        f"rf_uncertain_hits={rf_uncertain_hits} teardown_faults_delta={teardown_faults_delta} "
        f"(start={teardown_faults_start}, end={teardown_faults_end})",
    )
    _check(
        ev,
        "observations_present",
        observations_present,
        f"obs_count={obs_record_count} missing_cycle_obs={cycles_missing_observations[:10]} "
        f"missing_cycle_tel={cycles_missing_telemetry[:10]} missing_checkpoints={missing_checkpoints[:10]} "
        f"seq_err={seq_continuity_errors} non_mono={non_monotonic_mono_s} "
        f"late_misaligned={late_misaligned_records} max_gap_s={max_inter_obs_gap_s} "
        f"tail_gap_s={obs_tail_gap_s} head_gap_s={obs_head_gap_s} "
        f"max_skew_s={max_uptime_mono_skew_s} (limits: gap<={max_observation_gap_s}s, skew<={max_clock_skew_s}s)",
    )
    _check(
        ev,
        "heap_int_min_floor_60k",
        heap_int_min_floor is not None and heap_int_min_floor >= heap_min_floor,
        f"heap_int_min_floor={heap_int_min_floor} required>={heap_min_floor}",
    )
    _check(
        ev,
        "heap_net_delta_bounded",
        heap_net_delta is not None and abs(heap_net_delta) <= heap_delta_limit,
        f"heap_net_delta={heap_net_delta} limit=+-{heap_delta_limit}",
    )
    if heap_int_largest_min is not None:
        _check(
            ev,
            "heap_int_largest_positive",
            heap_int_largest_min > 0,
            f"heap_int_largest_min={heap_int_largest_min}",
        )
    if stack_hwm_min is not None:
        _check(
            ev,
            "stack_hwm_ok",
            stack_hwm_min >= min_stack_hwm_bytes,
            f"stack_hwm_min={stack_hwm_min} required>={min_stack_hwm_bytes}",
        )
    _check(
        ev,
        "fixed_bank_guards_ok",
        guard_failures == 0 and bool(heap_frees) and (bss_margin_min is None or bss_margin_min > 0) and (iram_margin_min is None or iram_margin_min > 0),
        f"guard_failures={guard_failures} bss_min={bss_margin_min} iram_min={iram_margin_min}",
    )
    _check(
        ev,
        "zero_csi_ramps",
        ramp_hits_total == 0,
        f"ramp_hits_total={ramp_hits_total}",
    )
    _check(
        ev,
        "zero_obs_drops",
        obs_drops_total == 0,
        f"obs_drops_total={obs_drops_total}",
    )
    _check(
        ev,
        "zero_transport_errors",
        uart_drops == 0
        and uart_overflows_delta == 0
        and uart_crc_errors == 0
        and uart_seq_errors == 0
        and parser_errors == 0,
        f"uart_drops={uart_drops} (overflows_start={uart_overflows_start}, "
        f"overflows_end={uart_overflows_end}, overflows_delta={uart_overflows_delta}, "
        f"host_drops={host_uart_drops}) crc_err={uart_crc_errors} "
        f"seq_err={uart_seq_errors} parser_err={parser_errors}",
    )
    if max_deadline_misses is not None:
        _check(
            ev,
            "deadline_misses_bounded",
            deadline_misses_total <= max_deadline_misses,
            f"deadline_misses={deadline_misses_total} limit<={max_deadline_misses}",
        )
    _check(
        ev,
        "rf_owner_idle_and_zero_faults",
        rf_owner_always_idle and fault_count_delta == 0,
        f"final_owner={final_rf_owner} all_idle={rf_owner_always_idle} "
        f"fault_count_delta={fault_count_delta} (start={fault_count_start}, end={fault_count_end})",
    )
    _check(
        ev,
        "scheduler_and_cycle_clean",
        usched_failures == 0 and ucycle3_failures == 0,
        f"usched_failures={usched_failures} ucycle3_failures={ucycle3_failures}",
    )
    _check(
        ev,
        "no_sdr_tx_admitted",
        sdr_tx_admitted == 0,
        f"sdr_tx_admitted={sdr_tx_admitted}",
    )

    # Strict mode-specific gates
    tx_always_disarmed = bool(utx_statuses) and all(st.get("armed") == 0 for st, _ in utx_statuses) and tx_ops_admitted == 0
    passive_services_exercised = sorted(s for s in PASSIVE_SERVICES if per_service_valid.get(s, 0) > 0)
    wifi_tx_exercised = sum(per_service_valid.get(s, 0) for s in WIFI_TX_SERVICES)
    ble_tx_exercised = sum(per_service_valid.get(s, 0) for s in BLE_TX_SERVICES)

    if mode == "passive":
        _check(
            ev,
            "tx_always_disarmed",
            tx_always_disarmed and utx_arm_ok_count == 0,
            f"tx_always_disarmed={tx_always_disarmed} tx_ops_admitted={tx_ops_admitted} arm_ok={utx_arm_ok_count}",
        )
        _check(
            ev,
            "passive_multi_service_coverage",
            len(passive_services_exercised) >= 3,
            f"passive_services={passive_services_exercised}",
        )
    else:  # mode == "mixed"
        passive_phase_statuses = [st for st, ph in utx_statuses if ph == "passive"]
        passive_phase_disarmed = (
            bool(passive_phase_statuses)
            and all(st.get("armed") == 0 for st in passive_phase_statuses)
            and tx_ops_in_passive_phase == 0
        )
        _check(
            ev,
            "mixed_has_passive_services",
            len(passive_services_exercised) >= 3,
            f"passive_services={passive_services_exercised}",
        )
        _check(
            ev,
            "mixed_has_admitted_wifi_tx",
            wifi_tx_exercised >= 1,
            f"wifi_tx_ops={wifi_tx_exercised} (cannot relabel passive run as mixed-TX)",
        )
        _check(
            ev,
            "mixed_has_admitted_ble_tx",
            ble_tx_exercised >= 1,
            f"ble_tx_ops={ble_tx_exercised} (cannot relabel passive run as mixed-TX)",
        )
        _check(
            ev,
            "mixed_tx_power_within_caps",
            tx_power_cap_violations == 0,
            f"violations={tx_power_cap_violations} wifi_max_qdbm={wifi_tx_pwr_max} ble_max_dbm={ble_tx_pwr_max}",
        )
        _check(
            ev,
            "mixed_no_tx_during_passive_phase",
            passive_phase_disarmed,
            f"passive_statuses={len(passive_phase_statuses)} tx_in_passive={tx_ops_in_passive_phase}",
        )
        _check(
            ev,
            "mixed_post_tx_shutdown_and_csi_restore",
            final_tx_armed == 0
            and post_tx_disarm_violations == 0
            and not pending_post_tx_disarm
            and post_tx_csi_verified_count >= 1
            and not pending_post_tx_csi,
            f"final_armed={final_tx_armed} disarm_viol={post_tx_disarm_violations} "
            f"pending_disarm={pending_post_tx_disarm} post_tx_csi={post_tx_csi_verified_count} "
            f"pending_csi={pending_post_tx_csi}",
        )

    ev.passed = all(ev.checks.values())
    full_60min_uptime_required_s = _required_s3_uptime_s(FULL_QUALIFICATION_DURATION_S)
    ev.full_60min_qualified = (
        ev.passed
        and ev.session_complete
        and elapsed_s >= FULL_QUALIFICATION_DURATION_S
        and unanswered_cmd_count == 0
        and final_probe_answered
        and s3_uptime_covered
        and s3_uptime_delta_s is not None
        and s3_uptime_delta_s >= full_60min_uptime_required_s
        and no_watchdog_resets
        and rf_uncertain_never_set
        and observations_present
        and actual_cross_service_transitions >= DEFAULT_MIN_TRANSITIONS
        and heap_int_min_floor is not None
        and heap_int_min_floor >= HARD_HEAP_INT_MIN_FLOOR
    )
    ev.mixed_tx_qualified = ev.full_60min_qualified and mode == "mixed"

    if not ev.session_complete:
        ev.verdict = "INCOMPLETE"
        ev.qualification_kind = "INCOMPLETE"
    elif not ev.passed:
        ev.verdict = "FAIL"
        ev.qualification_kind = "FAIL"
    elif ev.full_60min_qualified:
        ev.verdict = "PASS"
        ev.qualification_kind = "MIXED_60MIN_QUALIFIED" if mode == "mixed" else "PASSIVE_60MIN_QUALIFIED"
    else:
        ev.verdict = "PASS_SMOKE_ONLY"
        ev.qualification_kind = "MIXED_SMOKE_NOT_60MIN" if mode == "mixed" else "PASSIVE_SMOKE_NOT_60MIN"

    if not ev.identity.get("fw_version") and fw_versions:
        ev.identity["fw_version"] = sorted(fw_versions)[0]
    if not ev.identity.get("profile") and profiles:
        ev.identity["profile"] = sorted(profiles)[0]
    if not ev.identity.get("console") and consoles:
        ev.identity["console"] = sorted(consoles)[0]
    ev.identity["boot_ids"] = sorted(boot_ids)
    ev.identity.setdefault("git_commit", str((start_meta or {}).get("git_commit") or get_git_commit()))

    ev.metrics = {
        "mode": mode,
        "recorded_mode": recorded_mode or mode,
        "elapsed_s": round(elapsed_s, 3),
        "target_duration_s": round(target_duration_s, 3),
        "completed_cycles": completed_cycles_reported,
        "valid_operations": valid_operations,
        "actual_cross_service_transitions": actual_cross_service_transitions,
        "same_service_repeats": same_service_repeats,
        "rejected_operations": rejected_operations,
        "retries": retries,
        "per_service_valid": per_service_valid,
        "transition_histogram": transition_histogram,
        "passive_services_exercised": passive_services_exercised,
        "tx_ops_admitted": tx_ops_admitted,
        "wifi_tx_ops_admitted": wifi_tx_exercised,
        "ble_tx_ops_admitted": ble_tx_exercised,
        "sdr_tx_admitted": sdr_tx_admitted,
        "tx_always_disarmed": tx_always_disarmed,
        "wifi_tx_pwr_max_qdbm": wifi_tx_pwr_max,
        "ble_tx_pwr_max_dbm": ble_tx_pwr_max,
        "tx_power_cap_violations": tx_power_cap_violations,
        "ble_peer_bidi_passes": ble_peer_bidi_passes,
        "wifi_peer_bidi_passes": wifi_peer_bidi_passes,
        "usched_steps_total": usched_steps_total,
        "boot_ids": sorted(boot_ids),
        "total_cmd_count": total_cmd_count,
        "answered_cmd_count": answered_cmd_count,
        "unanswered_cmd_count": unanswered_cmd_count,
        "max_consecutive_unanswered": max_consecutive_unanswered,
        "first_unanswered_seq": first_unanswered_seq,
        "first_unanswered_mono_s": round(first_unanswered_mono_s, 3) if first_unanswered_mono_s is not None else None,
        "uptime_ms_start": uptime_ms_start,
        "uptime_ms_end": uptime_ms_end,
        "s3_uptime_start_ms": s3_uptime_start_ms,
        "s3_uptime_end_ms": s3_uptime_end_ms,
        "s3_uptime_delta_s": s3_uptime_delta_s,
        "s3_uptime_required_s": s3_uptime_required_s,
        "s3_uptime_monotonic": s3_uptime_monotonic,
        "final_probe_answered": final_probe_answered,
        "final_probes_detail": final_probes_detail,
        "teardown_cmd_count": teardown_cmd_count,
        "teardown_unanswered_count": teardown_unanswered_count,
        "heap_int_min_session_kind": heap_int_min_session_kind,
        "heap_int_min_fresh_boot": heap_int_min_fresh_boot,
        "heap_baseline": heap_baseline,
        "heap_end": heap_frees[-1] if heap_frees else None,
        "heap_steady_mean": heap_steady_mean,
        "heap_net_delta": heap_net_delta,
        "heap_int_min_floor": heap_int_min_floor,
        "heap_int_largest_min": heap_int_largest_min,
        "stack_hwm_min": stack_hwm_min,
        "bss_margin_min": bss_margin_min,
        "iram_margin_min": iram_margin_min,
        "guard_failures": guard_failures,
        "ramp_hits_total": ramp_hits_total,
        "obs_drops_total": obs_drops_total,
        "deadline_misses_total": deadline_misses_total,
        "uart_drops": uart_drops,
        "host_uart_drops": host_uart_drops,
        "uart_overflows_start": uart_overflows_start,
        "uart_overflows_end": uart_overflows_end,
        "uart_overflows_delta": uart_overflows_delta,
        "uart_crc_errors": uart_crc_errors,
        "uart_seq_errors": uart_seq_errors,
        "parser_errors": parser_errors,
        "rf_owner_final": final_rf_owner,
        "rf_owner_always_idle": rf_owner_always_idle,
        "ustatus_faults": fault_count_delta,
        "fault_count_start": fault_count_start,
        "fault_count_end": fault_count_end,
        "fault_count_delta": fault_count_delta,
        "rf_uncertain_hits": rf_uncertain_hits,
        "teardown_faults_start": teardown_faults_start,
        "teardown_faults_end": teardown_faults_end,
        "teardown_faults_delta": teardown_faults_delta,
        "rx_desc_drops_reported": rx_desc_drops_reported,
        "rx_desc_drops_start": rx_desc_drops_start,
        "rx_desc_drops_end": rx_desc_drops_end,
        "rx_desc_drops_max": rx_desc_drops_max,
        "rx_desc_drops_delta": rx_desc_drops_delta,
        "last_stage": last_stage,
        "boot_reasons": sorted(set(boot_reason_samples)),
        "prev_fault_stages": sorted(set(prev_fault_stage_samples)),
        "prev_fault_stage_changed": prev_fault_stage_changed,
        "no_watchdog_resets": no_watchdog_resets,
        "rf_uncertain_never_set": rf_uncertain_never_set,
        "obs_record_count": obs_record_count,
        "cycles_missing_observations": cycles_missing_observations,
        "cycles_missing_telemetry": cycles_missing_telemetry,
        "missing_checkpoints": missing_checkpoints,
        "seq_continuity_errors": seq_continuity_errors,
        "non_monotonic_mono_s": non_monotonic_mono_s,
        "late_misaligned_records": late_misaligned_records,
        "max_inter_obs_gap_s": max_inter_obs_gap_s,
        "obs_tail_gap_s": obs_tail_gap_s,
        "obs_head_gap_s": obs_head_gap_s,
        "max_uptime_mono_skew_s": max_uptime_mono_skew_s,
        "observations_present": observations_present,
        "final_tx_armed": final_tx_armed,
        "post_tx_csi_verified_count": post_tx_csi_verified_count,
    }
    return ev


def evaluate_endurance_lines(lines: list[str], **kwargs: Any) -> EnduranceEvaluation:
    """Grade a plain UART transcript with the endurance acceptance gates."""
    return evaluate_endurance_events(_events_from_lines(lines), **kwargs)


def render_markdown_report(ev: EnduranceEvaluation) -> str:
    """Render a sanitized Markdown summary report with exact artifact & commit identity."""
    m = ev.metrics
    lines = [
        f"# FlipperGotchi RC1 Endurance Report ({ev.mode.upper()})",
        "",
        f"- **Mode:** `{ev.mode}` (`mixed_tx_qualified={str(ev.mixed_tx_qualified).lower()}`)",
        f"- **Verdict:** `{ev.verdict}` (`qualification_kind={ev.qualification_kind}`)",
        f"- **Session Complete:** `{ev.session_complete}`",
        f"- **Full 60-Min Qualified (`>=3600s`, `>=100` transitions, `>=60000 B` floor):** `{ev.full_60min_qualified}`",
        "",
        "## Candidate Identity & Artifact Hashes",
        "",
        "| Field | Value |",
        "| --- | --- |",
        f"| Git Commit | `{ev.identity.get('git_commit', 'unknown')}` |",
        f"| Firmware Version | `{ev.identity.get('fw_version', 'unknown')}` |",
        f"| Profile | `{ev.identity.get('profile', 'unknown')}` |",
        f"| Boot ID(s) | `{', '.join(ev.identity.get('boot_ids', [])) or 'none'}` |",
    ]
    if ev.identity.get("console"):
        lines.append(f"| Console | `{ev.identity['console']}` |")
    for label, key in (
        ("S3 Firmware SHA-256", "s3_firmware_sha256"),
        ("Flipper FAP SHA-256", "fap_sha256"),
        ("Private Raw JSONL SHA-256", "raw_jsonl_sha256"),
    ):
        val = ev.artifacts.get(key) or "not_provided"
        lines.append(f"| {label} | `{val}` |")

    lines.extend(
        [
            "",
            "## Quantitative Metrics",
            "",
            "| Metric | Value | Gate |",
            "| --- | --- | --- |",
            f"| Duration | `{m.get('elapsed_s')} s` | `>= {m.get('target_duration_s')} s` (60-min qual: `3600 s`) |",
            f"| S3 Device Uptime (start -> end, delta) | `{m.get('s3_uptime_start_ms')} -> {m.get('s3_uptime_end_ms')} ms` (`{m.get('s3_uptime_delta_s')} s`, monotonic=`{m.get('s3_uptime_monotonic')}`) | `>= {m.get('s3_uptime_required_s')} s` on single `boot_id` |",
            f"| Commands Answered / Unanswered (Max Consecutive) | `{m.get('answered_cmd_count')}/{m.get('total_cmd_count')}` / `{m.get('unanswered_cmd_count')}` (`max_consec={m.get('max_consecutive_unanswered')}`) | `unanswered == 0` |",
            f"| Final End-of-Soak Probes (`UINFO`/`UMEM`/`USTATUS`) | `{m.get('final_probe_answered')}` (`{m.get('final_probes_detail')}`) | `True` (all answered) |",
            f"| Actual Cross-Service Transitions | `{m.get('actual_cross_service_transitions')}` | `>= 100` (valid acquire/stop/release only) |",
            f"| Valid Operations / Repeats / Rejections / Retries | `{m.get('valid_operations')} / {m.get('same_service_repeats')} / {m.get('rejected_operations')} / {m.get('retries')}` | counted separately |",
            f"| Completed Cycles | `{m.get('completed_cycles')}` | tracked separately from transitions |",
            f"| Min Internal Free Heap Floor | `{m.get('heap_int_min_floor')} B` (`{m.get('heap_int_min_session_kind')}`, `uptime_ms_start={m.get('uptime_ms_start')}`) | `>= 60000 B` (hard gate) |",
            f"| Steady Heap (baseline -> end, delta) | `{m.get('heap_baseline')} -> {m.get('heap_end')} ({m.get('heap_net_delta')} B)` | bounded |",
            f"| Largest Internal Free Block Min | `{m.get('heap_int_largest_min')} B` | `> 0` |",
            f"| Stack HWM Min | `{m.get('stack_hwm_min')} B` | `>= 512 B` |",
            f"| BSS / IRAM Margin Min | `{m.get('bss_margin_min')} / {m.get('iram_margin_min')} B` | `> 0` |",
            f"| Guard Failures / CSI Ramps | `{m.get('guard_failures')} / {m.get('ramp_hits_total')}` | `0 / 0` |",
            f"| CSI RX-Descriptor Guard Drops (start -> end, max, delta) | `{m.get('rx_desc_drops_start')} -> {m.get('rx_desc_drops_end')} (max={m.get('rx_desc_drops_max')}, delta={m.get('rx_desc_drops_delta')})` | informational (guard active) |",
            f"| Obs Ring Drops / Deadline Misses | `{m.get('obs_drops_total')} / {m.get('deadline_misses_total')}` | `0` obs drops |",
            f"| Fault Count (start -> end, in-soak delta) | `{m.get('fault_count_start')} -> {m.get('fault_count_end')} (delta={m.get('fault_count_delta')})` | `delta == 0` |",
            f"| RF Uncertain / Teardown Faults (start -> end, delta) | `hits={m.get('rf_uncertain_hits')}` / `{m.get('teardown_faults_start')} -> {m.get('teardown_faults_end')} (delta={m.get('teardown_faults_delta')})` | `0 / delta == 0` |",
            f"| Watchdog / Reset Diagnostics | `no_watchdog_resets={m.get('no_watchdog_resets')}`, `prev_fault_stages={m.get('prev_fault_stages')}` | `True` (single boot, zero resets) |",
            f"| Observations Continuity (count / max_gap / tail_gap / skew / late) | `{m.get('obs_record_count')} / {m.get('max_inter_obs_gap_s')} s / {m.get('obs_tail_gap_s')} s / {m.get('max_uptime_mono_skew_s')} s / late={m.get('late_misaligned_records')}` | `observations_present == True` |",
            f"| UART Overflows (start -> end, in-soak delta) | `{m.get('uart_overflows_start')} -> {m.get('uart_overflows_end')} (delta={m.get('uart_overflows_delta')})` | `delta == 0` |",
            f"| UART Drops (in-soak) / CRC / Seq / Parse Errors | `{m.get('uart_drops')} / {m.get('uart_crc_errors')} / {m.get('uart_seq_errors')} / {m.get('parser_errors')}` | all `0` |",
            f"| TX Always Disarmed / Admitted TX Ops (Wi-Fi / BLE / SDR) | `{m.get('tx_always_disarmed')}` / `{m.get('wifi_tx_ops_admitted')} / {m.get('ble_tx_ops_admitted')} / {m.get('sdr_tx_admitted')}` | mode-enforced |",
            f"| Final RF Owner / Final TX Armed | `{m.get('rf_owner_final')}` / `{m.get('final_tx_armed')}` | `IDLE` / `0` |",
            "",
            "## Gate Checklist",
            "",
        ]
    )
    for name, ok in ev.checks.items():
        lines.append(f"- `[{'PASS' if ok else 'FAIL'}]` `{name}`")
    if ev.failures:
        lines.extend(["", "## Failures", ""])
        for f in ev.failures:
            lines.append(f"- {f}")
    lines.append("")
    return "\n".join(lines)


def _send_cmd(
    ser: Any,
    cmd: str,
    timeout_s: float,
    expect_prefixes: tuple[str, ...],
    *,
    io_clock_fn: Callable[[], float] = time.monotonic,
    settle_s: float = 0.02,
) -> list[str]:
    ser.write((cmd + "\r\n").encode("ascii"))
    ser.flush()
    deadline = io_clock_fn() + timeout_s
    lines: list[str] = []
    matched = False
    quiet_until = 0.0
    while True:
        raw = ser.readline()
        if not raw:
            if matched and (settle_s <= 0.0 or io_clock_fn() >= quiet_until):
                break
            if io_clock_fn() >= deadline:
                break
            continue
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            continue
        lines.append(redact_text(text))
        if expect_prefixes and any(text.startswith(p) for p in expect_prefixes):
            matched = True
            quiet_until = io_clock_fn() + settle_s
            deadline = min(deadline, quiet_until + 0.05)
        elif io_clock_fn() >= deadline:
            break
    return lines


def _drain_and_probe_serial(
    ser: Any,
    *,
    drain_wait_s: float = DEFAULT_BRIDGE_DRAIN_WAIT_S,
    probe_timeout_s: float = 1.5,
    uinfo_retries: int = 1,
    sleep_fn: Callable[[float], None] = time.sleep,
    io_clock_fn: Callable[[], float] = time.monotonic,
    settle_s: float = 0.02,
) -> dict[str, Any]:
    """Flush input, send benign \\r\\n, wait 150 ms, drain bridge junk, and probe UINFO."""
    try:
        ser.reset_input_buffer()
    except Exception:
        pass
    try:
        ser.write(b"\r\n")
        ser.flush()
    except Exception:
        pass
    if drain_wait_s > 0.0:
        sleep_fn(drain_wait_s)

    drained_lines: list[str] = []
    drain_deadline = io_clock_fn() + max(0.05, drain_wait_s)
    for _ in range(64):
        try:
            raw = ser.readline()
        except Exception:
            break
        if not raw:
            break
        text = raw.decode("utf-8", errors="replace").strip()
        if text:
            drained_lines.append(redact_text(text))
        if io_clock_fn() >= drain_deadline:
            break

    max_attempts = max(1, 1 + int(uinfo_retries))
    uinfo_ok = False
    uinfo_console: str | None = None
    attempts_used = 0
    for attempt in range(1, max_attempts + 1):
        attempts_used = attempt
        got = _send_cmd(
            ser,
            "UINFO",
            probe_timeout_s,
            ("UINFO",),
            io_clock_fn=io_clock_fn,
            settle_s=settle_s,
        )
        for line in got:
            if line.startswith("UINFO ") or line == "UINFO":
                uinfo_ok = True
                parsed_u = parse_endurance_line(line)
                if parsed_u is not None and parsed_u[1].get("console"):
                    uinfo_console = str(parsed_u[1]["console"])
                break
        if uinfo_ok:
            break
        if attempt < max_attempts and drain_wait_s > 0.0:
            sleep_fn(min(0.05, drain_wait_s))

    return {
        "uinfo_ok": uinfo_ok,
        "uinfo_attempts": attempts_used,
        "drained_lines_count": len(drained_lines),
        "uinfo_console": uinfo_console,
    }


def run_endurance_on_serial(
    ser: Any,
    *,
    mode: str,
    duration_s: float,
    min_transitions: int,
    out_dir: Path,
    s3_bin: Path | None = None,
    fap_bin: Path | None = None,
    ble_peer_hook: Callable[[], str] | None = None,
    wifi_peer_hook: Callable[[], str] | None = None,
    wifi_ap_ssid: str = "FG-LAB-ENDUR",
    wifi_ap_pass: str = "LabTest1234",
    wifi_ap_ch: int = 11,
    clock_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] | None = None,
    bridge_drain_wait_s: float = DEFAULT_BRIDGE_DRAIN_WAIT_S,
    uptime_overrun_cap_s: float = DEFAULT_UPTIME_OVERRUN_CAP_S,
    max_cycles: int | None = None,
) -> EnduranceEvaluation:
    """Execute a passive or mixed endurance run against an open serial/mock-serial object."""
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported mode {mode!r}")

    out_dir.mkdir(parents=True, exist_ok=True)
    raw_path = out_dir / "endurance_raw.jsonl"
    summary_path = out_dir / "endurance_summary.json"
    report_path = out_dir / "endurance_report.md"

    eff_sleep = sleep_fn if sleep_fn is not None else (time.sleep if clock_fn is time.monotonic else (lambda _s: None))
    eff_settle = 0.02 if clock_fn is time.monotonic else 0.0
    eff_probe_timeout = 1.5 if clock_fn is time.monotonic else 0.05
    bridge_init = _drain_and_probe_serial(
        ser,
        drain_wait_s=bridge_drain_wait_s,
        probe_timeout_s=eff_probe_timeout,
        uinfo_retries=1,
        sleep_fn=eff_sleep,
        settle_s=eff_settle,
    )

    t_start = clock_fn()
    seq = 0
    git_commit = get_git_commit()
    events: list[dict[str, Any]] = []
    s3_uptime_first_ms: int | None = None
    s3_uptime_last_ms: int | None = None
    s3_boot_ids_live: set[str] = set()

    def _emit(fh: Any, obj: dict[str, Any]) -> None:
        events.append(obj)
        fh.write(json.dumps(obj) + "\n")
        fh.flush()

    def _exec(fh: Any, cmd: str, tout: float, phase: str, expect: tuple[str, ...]) -> list[str]:
        nonlocal seq, s3_uptime_first_ms, s3_uptime_last_ms
        seq += 1
        eff_tout = tout if clock_fn is time.monotonic else min(tout, 0.002)
        got = _send_cmd(ser, cmd, eff_tout, expect, settle_s=eff_settle)
        for raw_l in got:
            rec = parse_endurance_line(raw_l)
            if rec is None:
                continue
            r_cmd, r_fields = rec
            if r_cmd == "UINFO" and r_fields.get("boot_id"):
                s3_boot_ids_live.add(str(r_fields["boot_id"]))
            if r_cmd in ("UINFO", "USTATUS") and r_fields.get("uptime_ms") is not None:
                cur_up_ms = int(r_fields["uptime_ms"])
                if s3_uptime_first_ms is None:
                    s3_uptime_first_ms = cur_up_ms
                s3_uptime_last_ms = cur_up_ms
        _emit(
            fh,
            {
                "kind": "cmd",
                "seq": seq,
                "mono_s": round(clock_fn() - t_start, 3),
                "phase": phase,
                "cmd": redact_text(cmd),
                "retry": False,
                "lines": got,
                "uart_drops": 0,
                "uart_crc_err": 0,
                "uart_seq_err": 0,
                "parse_err": 0,
            },
        )
        return got

    completed_cycles = 0
    stop_reason = "target_duration_reached"
    complete = False

    with raw_path.open("w", encoding="utf-8") as fh:
        session_start_evt: dict[str, Any] = {
            "kind": "session_start",
            "ts_utc": datetime.now(timezone.utc).isoformat(),
            "mono_s": 0.0,
            "mode": mode,
            "target_duration_s": duration_s,
            "min_transitions": min_transitions,
            "git_commit": git_commit,
            "bridge_uinfo_ok": bridge_init["uinfo_ok"],
            "bridge_uinfo_attempts": bridge_init["uinfo_attempts"],
            "bridge_drained_lines": bridge_init["drained_lines_count"],
        }
        if bridge_init.get("uinfo_console"):
            session_start_evt["console"] = bridge_init["uinfo_console"]
        _emit(fh, session_start_evt)

        try:
            # Always start cleanly disarmed in both modes.
            _exec(fh, "UTX_DISARM", 1.5, "baseline", ("UTX_DISARM",))
            for cmd, tout in CHECKPOINT_COMMANDS:
                _exec(fh, cmd, tout, "baseline", (cmd.split()[0],))

            while True:
                elapsed = clock_fn() - t_start
                s3_delta_s = (
                    (s3_uptime_last_ms - s3_uptime_first_ms) / 1000.0
                    if (s3_uptime_first_ms is not None and s3_uptime_last_ms is not None)
                    else None
                )
                if completed_cycles >= 1 and elapsed >= duration_s:
                    if (
                        s3_delta_s is not None
                        and s3_delta_s >= duration_s
                        and len(s3_boot_ids_live) <= 1
                    ):
                        break
                    if elapsed >= duration_s + uptime_overrun_cap_s:
                        stop_reason = "s3_uptime_overrun_cap_reached"
                        break
                if max_cycles is not None and completed_cycles >= max_cycles:
                    break

                completed_cycles += 1
                if mode == "passive":
                    for cmd, tout, phase in PASSIVE_CYCLE_COMMANDS:
                        _exec(fh, cmd, tout, phase, (cmd.split()[0],))
                else:
                    # 1. Passive disarmed segment
                    for cmd, tout, phase in MIXED_PASSIVE_COMMANDS:
                        _exec(fh, cmd, tout, phase, (cmd.split()[0],))
                    # 2. Bounded low-power BLE lab TX task
                    ble_arm_ms = 45000 if ble_peer_hook is not None else 10000
                    _exec(fh, f"UTX_ARM confirm=1 scope=ble_gatt ms={ble_arm_ms}", 1.5, "mixed_tx", ("UTX_ARM",))
                    if ble_peer_hook is not None:
                        peer_out_b: list[str] = []

                        def _ble_worker() -> None:
                            peer_out_b.append(redact_text(ble_peer_hook()))

                        tb = threading.Thread(target=_ble_worker, daemon=True)
                        tb.start()
                        try:
                            _exec(fh, "UBLE_GATT_SRV auth=enc ms=30000", 35.0, "mixed_tx", ("UBLE_GATT_SRV",))
                        finally:
                            tb.join(timeout=40.0)
                        for pl in peer_out_b:
                            seq += 1
                            _emit(
                                fh,
                                {
                                    "kind": "peer",
                                    "seq": seq,
                                    "mono_s": round(clock_fn() - t_start, 3),
                                    "peer_kind": "ble",
                                    "line": pl,
                                },
                            )
                    else:
                        _exec(fh, "UBLE_GATT_SRV ms=1500 auth=enc", 3.5, "mixed_tx", ("UBLE_GATT_SRV",))
                    _exec(fh, "UTX_DISARM", 1.5, "mixed_tx", ("UTX_DISARM",))

                    # 3. Bounded low-power Wi-Fi lab TX task
                    _exec(fh, "UTX_ARM confirm=1 scope=wifi_ap ms=10000", 1.5, "mixed_tx", ("UTX_ARM",))
                    if wifi_peer_hook is not None:
                        peer_out_w: list[str] = []

                        def _wifi_worker() -> None:
                            peer_out_w.append(redact_text(wifi_peer_hook()))

                        tw = threading.Thread(target=_wifi_worker, daemon=True)
                        tw.start()
                        try:
                            _exec(
                                fh,
                                f"UWIFI_AP ssid={wifi_ap_ssid} pass={wifi_ap_pass} ch={wifi_ap_ch} ms=4000",
                                6.5,
                                "mixed_tx",
                                ("UWIFI_AP",),
                            )
                        finally:
                            tw.join(timeout=8.0)
                        for pl in peer_out_w:
                            seq += 1
                            _emit(
                                fh,
                                {
                                    "kind": "peer",
                                    "seq": seq,
                                    "mono_s": round(clock_fn() - t_start, 3),
                                    "peer_kind": "wifi",
                                    "line": pl,
                                },
                            )
                    else:
                        _exec(
                            fh,
                            f"UWIFI_AP ssid={wifi_ap_ssid} pass={wifi_ap_pass} ch={wifi_ap_ch} ms=2000",
                            4.5,
                            "mixed_tx",
                            ("UWIFI_AP",),
                        )
                    _exec(fh, "UTX_DISARM", 1.5, "mixed_tx", ("UTX_DISARM",))

                    # 4. Post-TX passive CSI restore verification
                    _exec(fh, "UTX_STATUS", 1.5, "passive", ("UTX_STATUS",))
                    _exec(fh, "UCSI channel=6 ms=1000", 4.0, "passive", ("UCSI",))

                for cmd, tout in CHECKPOINT_COMMANDS:
                    _exec(fh, cmd, tout, "passive", (cmd.split()[0],))
                _emit(
                    fh,
                    {
                        "kind": "checkpoint",
                        "cycle": completed_cycles,
                        "mono_s": round(clock_fn() - t_start, 3),
                    },
                )

            complete = True
        except KeyboardInterrupt:
            stop_reason = "interrupted"
            complete = False
        except Exception as exc:
            stop_reason = f"error:{type(exc).__name__}"
            complete = False
        finally:
            try:
                _exec(fh, "UTX_DISARM", 1.5, "teardown", ("UTX_DISARM",))
                _exec(fh, "UINFO", 1.5, "teardown", ("UINFO",))
                _exec(fh, "UMEM", 1.5, "teardown", ("UMEM",))
                _exec(fh, "USTATUS", 1.5, "teardown", ("USTATUS",))
                _exec(fh, "UTX_STATUS", 1.5, "teardown", ("UTX_STATUS",))
            except Exception:
                pass
            end_elapsed_s = round(clock_fn() - t_start, 3)
            _emit(
                fh,
                {
                    "kind": "session_end",
                    "ts_utc": datetime.now(timezone.utc).isoformat(),
                    "mono_s": end_elapsed_s,
                    "elapsed_s": end_elapsed_s,
                    "completed_cycles": completed_cycles,
                    "complete": complete,
                    "stop_reason": stop_reason,
                },
            )

    artifacts = {
        "raw_jsonl_path": raw_path.name,
        "raw_jsonl_sha256": sha256_file(raw_path),
        "s3_firmware_sha256": sha256_file(s3_bin),
        "fap_sha256": sha256_file(fap_bin),
    }
    ev = evaluate_endurance_events(
        events,
        mode=mode,
        target_duration_s=duration_s,
        min_transitions=min_transitions,
        identity={"git_commit": git_commit},
        artifacts=artifacts,
    )
    summary_path.write_text(json.dumps(asdict(ev), indent=2) + "\n", encoding="utf-8")
    report_path.write_text(render_markdown_report(ev), encoding="utf-8")
    return ev


def _default_ble_peer_hook() -> str:
    import ble_gatt_peer_test as ble_peer  # noqa: E402

    return ble_peer.run_live_ble_peer_test(rounds=2, check_stop_rescan=False).to_transcript_line()


def _default_wifi_peer_hook(host: str, port: int, proto: str) -> Callable[[], str]:
    def _run() -> str:
        import wifi_softap_peer_test as wifi_peer  # noqa: E402

        return wifi_peer.run_wifi_client_exchange(host=host, port=port, proto=proto, packets=3).to_transcript_line()

    return _run


def _open_serial_with_retry(
    port: str,
    baud: int,
    timeout: float = 0.25,
    *,
    direct: bool = False,
    serial_module: Any = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Any:
    """Open a serial port with retries.

    When ``direct=True`` (e.g. ``--direct-port COM12`` ESP32-S3 Native USB
    ``303A:1001`` or UART0), delegates to ``s3_iq_capture.open_s3_serial`` so
    ``rtscts=False, dsrdtr=False, dtr=False, rts=False`` are configured before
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
            return serial_module.Serial(port, baud, timeout=timeout)
        except Exception as exc:  # pragma: no cover - Windows CDC1 settle
            last_exc = exc
            sleep_fn(0.25)
    assert last_exc is not None
    raise last_exc


def run_live_endurance(
    *,
    port: str | None,
    direct_port: str | None,
    baud: int,
    mode: str,
    duration_s: float,
    min_transitions: int,
    out_dir: Path,
    s3_bin: Path | None = None,
    fap_bin: Path | None = None,
    ble_peer_hook: Callable[[], str] | None = None,
    wifi_peer_hook: Callable[[], str] | None = None,
) -> EnduranceEvaluation:
    """Open direct S3 serial or Flipper dual-CDC bridge and run endurance."""
    if direct_port:
        ser = _open_serial_with_retry(direct_port, baud, timeout=0.25, direct=True)
        try:
            return run_endurance_on_serial(
                ser,
                mode=mode,
                duration_s=duration_s,
                min_transitions=min_transitions,
                out_dir=out_dir,
                s3_bin=s3_bin,
                fap_bin=fap_bin,
                ble_peer_hook=ble_peer_hook,
                wifi_peer_hook=wifi_peer_hook,
            )
        finally:
            ser.close()

    import flash_s3_via_flipper as fs3  # noqa: E402

    st = fs3.reopen_control_storage(port=port)
    opened = False
    try:
        fs3.send_cli(st, f'loader open "{fs3.FAP_PATH}" bridge=1,baud={baud}')
        opened = True
        fs3._safe_stop_storage(st)
        st = None
        cdc1 = fs3.wait_for_cdc1(timeout_s=12.0)
        time.sleep(0.5)
        ser = _open_serial_with_retry(cdc1, baud, timeout=0.25)
        try:
            return run_endurance_on_serial(
                ser,
                mode=mode,
                duration_s=duration_s,
                min_transitions=min_transitions,
                out_dir=out_dir,
                s3_bin=s3_bin,
                fap_bin=fap_bin,
                ble_peer_hook=ble_peer_hook,
                wifi_peer_hook=wifi_peer_hook,
            )
        finally:
            ser.close()
    finally:
        if opened:
            try:
                if st is None:
                    st = fs3.reopen_control_storage(port=port)
                fs3.send_cli(st, "loader close")
            except Exception:
                pass
        if st is not None:
            fs3._safe_stop_storage(st)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--mode",
        required=True,
        choices=VALID_MODES,
        help="Strict endurance mode: 'passive' (TX disarmed) or 'mixed' (includes authorized Wi-Fi/BLE lab TX)",
    )
    ap.add_argument("--duration-s", type=float, default=FULL_QUALIFICATION_DURATION_S, help="Target duration in seconds (default: 3600)")
    ap.add_argument("--min-transitions", type=int, default=DEFAULT_MIN_TRANSITIONS, help="Minimum valid cross-service transitions (default: 100)")
    ap.add_argument("--port", default=None, help="Flipper Zero control port (e.g. COM5)")
    ap.add_argument(
        "--direct-port",
        default=None,
        help="Direct S3 serial port (e.g. COM12 Native USB or COM6 UART0; reset-safe open)",
    )
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--ble-peer", action="store_true", help="Run host BLE GATT peer hook during mixed BLE GATT cycles")
    ap.add_argument("--wifi-peer", action="store_true", help="Run host Wi-Fi SoftAP peer hook during mixed SoftAP cycles")
    ap.add_argument("--wifi-peer-host", default="192.168.4.1", help="Target IP for --wifi-peer (default: 192.168.4.1)")
    ap.add_argument("--wifi-peer-port", type=int, default=3333, help="Target port for --wifi-peer (default: 3333)")
    ap.add_argument("--wifi-peer-proto", choices=("udp", "tcp"), default="udp", help="Protocol for --wifi-peer")
    ap.add_argument("--mock-serial", action="store_true", help="Run against in-process FakeRadioSerial simulator with fast virtual clock")
    ap.add_argument("--log", type=Path, default=None, help="Grade offline JSONL or transcript log instead of live run")
    ap.add_argument("--out-dir", type=Path, default=Path("tmp/runs/rc1_endurance"), help="Output directory")
    ap.add_argument("--s3-bin", type=Path, default=None, help="Optional S3 Firmware.bin path to record SHA-256")
    ap.add_argument("--fap-bin", type=Path, default=None, help="Optional flippergotchi.fap path to record SHA-256")
    ap.add_argument("--max-deadline-misses", type=int, default=None, help="Optional strict cap on deadline misses")
    ap.add_argument("--dry-run", action="store_true", help="Print planned endurance workload and gates, then exit 0")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.dry_run:
        target = args.direct_port or (f"flipper-bridge={args.port}" if args.port else ("mock-serial" if args.mock_serial else "offline"))
        qual = "FULL 60-MIN QUALIFICATION" if args.duration_s >= FULL_QUALIFICATION_DURATION_S else "SMOKE ONLY (NOT 60-MIN QUAL)"
        print(f"[dry-run] RC1 Endurance Runner (mode={args.mode}, target={target}, duration_s={args.duration_s:g}, {qual})")
        print(f"[dry-run] Hard gates: heap_int_min_floor>={HARD_HEAP_INT_MIN_FLOOR} B, transitions>={args.min_transitions}, single boot_id, no_watchdog_resets, rf_uncertain_never_set, observations_present, 0 unanswered cmds, strict S3 uptime >= {args.duration_s:g} s, final probes answered, 0 ramps, 0 guard/obs/UART errors")
        if args.mode == "passive":
            print("[dry-run] Passive contract: TX strictly disarmed throughout (tx_always_disarmed=true); never relabeled mixed.")
        else:
            print(f"[dry-run] Mixed contract: passive segments disarmed + bounded Wi-Fi/BLE lab TX (ble_peer={args.ble_peer}, wifi_peer={args.wifi_peer}) + post-TX disarm & CSI restore.")
        print(f"[dry-run] Outputs: {args.out_dir}/endurance_raw.jsonl, endurance_summary.json, endurance_report.md")
        return 0

    if args.log is not None:
        events = load_endurance_jsonl(args.log)
        artifacts = {
            "raw_jsonl_path": args.log.name,
            "raw_jsonl_sha256": sha256_file(args.log),
            "s3_firmware_sha256": sha256_file(args.s3_bin),
            "fap_sha256": sha256_file(args.fap_bin),
        }
        ev = evaluate_endurance_events(
            events,
            mode=args.mode,
            target_duration_s=args.duration_s,
            min_transitions=args.min_transitions,
            max_deadline_misses=args.max_deadline_misses,
            artifacts=artifacts,
        )
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "endurance_summary.json").write_text(json.dumps(asdict(ev), indent=2) + "\n", encoding="utf-8")
        (args.out_dir / "endurance_report.md").write_text(render_markdown_report(ev), encoding="utf-8")
        print(json.dumps(asdict(ev), indent=2))
        return 0 if ev.passed else 1

    if args.mock_serial:
        import test_rc1_tx_suite as rc1  # noqa: E402

        v_now = [0.0]
        v_step = min(8.0, max(1.0, args.duration_s / 450.0))

        def _vclock() -> float:
            cur = v_now[0]
            v_now[0] += v_step
            return cur

        sim = rc1.FakeRadioSerial(
            profile="public_unified",
            ble_peer_connected=args.ble_peer,
            wifi_peer_connected=args.wifi_peer,
            clock_fn=lambda: v_now[0],
        )

        ble_hook = None
        wifi_hook = None
        if args.mode == "mixed" and args.ble_peer:
            import ble_gatt_peer_test as ble_peer  # noqa: E402

            def _mb() -> str:
                m = ble_peer.MockBleAdapter()
                return ble_peer.run_ble_gatt_peer_test_sync(m, rounds=1, check_stop_rescan=False).to_transcript_line()

            ble_hook = _mb
        if args.mode == "mixed" and args.wifi_peer:
            import wifi_softap_peer_test as wifi_peer  # noqa: E402

            def _mw() -> str:
                with wifi_peer.LocalEchoServer(proto=args.wifi_peer_proto) as srv:
                    return wifi_peer.run_wifi_client_exchange(
                        host=srv.host, port=srv.port, proto=args.wifi_peer_proto, packets=2
                    ).to_transcript_line()

            wifi_hook = _mw

        ev = run_endurance_on_serial(
            sim,
            mode=args.mode,
            duration_s=args.duration_s,
            min_transitions=args.min_transitions,
            out_dir=args.out_dir,
            s3_bin=args.s3_bin,
            fap_bin=args.fap_bin,
            ble_peer_hook=ble_hook,
            wifi_peer_hook=wifi_hook,
            clock_fn=_vclock,
        )
        print(json.dumps(asdict(ev), indent=2))
        return 0 if ev.passed else 1

    if not args.port and not args.direct_port:
        raise SystemExit("Specify --dry-run, --mock-serial, --log <path>, --port <COM>, or --direct-port <COM>.")

    ble_hook = _default_ble_peer_hook if (args.mode == "mixed" and args.ble_peer) else None
    wifi_hook = (
        _default_wifi_peer_hook(args.wifi_peer_host, args.wifi_peer_port, args.wifi_peer_proto)
        if (args.mode == "mixed" and args.wifi_peer)
        else None
    )
    ev = run_live_endurance(
        port=args.port,
        direct_port=args.direct_port,
        baud=args.baud,
        mode=args.mode,
        duration_s=args.duration_s,
        min_transitions=args.min_transitions,
        out_dir=args.out_dir,
        s3_bin=args.s3_bin,
        fap_bin=args.fap_bin,
        ble_peer_hook=ble_hook,
        wifi_peer_hook=wifi_hook,
    )
    print(json.dumps(asdict(ev), indent=2))
    return 0 if ev.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
