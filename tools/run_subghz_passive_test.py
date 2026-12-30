#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Flipper Zero CC1101 strictly passive Sub-GHz RX-only live & mock test harness.

Drives the official Flipper Zero USB CDC serial CLI strictly through the
pure-MITNC ``tools/flipper_serial_cli.py`` transport (zero in-process GPL
``flipper.*`` imports; Gate G5 stays CLEAR) to run receive-only Sub-GHz
frequency/RSSI checks across the four passive observation bands:

- ``radiosonde_400``:  400.00-406.00 MHz
- ``ism_433``:         433.05-434.79 MHz (includes 433.92 MHz ISM)
- ``amateur_sat_435``: 435.00-438.00 MHz
- ``ism_868_eu``:      868.00-868.60 MHz (includes 868.35 MHz EU ISM)

Safety boundary (fail-closed):
- Every CLI string passes ``validate_passive_subghz_command()`` before any
  bytes are written to the serial port.
- All transmit / interactive chat / injection commands (``tx``, ``subghz tx``,
  ``tx_carrier``, ``tx_from_file``, ``chat``, ``subghz chat``, ``transmit``,
  ``send``, ``jam``, ``replay``, multi-line or shell-chained strings) are
  explicitly refused with ``SubGhzRxOnlyViolationError``.
- Every passive RX dwell sends ``Ctrl-C`` (``\\x03``) inside a ``finally``
  block and verifies clean Flipper CLI ``>: `` idle prompt recovery.
- Supports ``--mock`` (deterministic offline mode; never opens COM ports) and
  ``--port COM5`` (live Flipper Zero test) plus ``--calibration-out`` writing
  ``subghz`` timing entries compatible with
  ``HardwareResourceModel.from_calibration_json()``.

Usage:
    python -B tools/run_subghz_passive_test.py --mock
    python -B tools/run_subghz_passive_test.py --mock --repeats 3 --calibration-out subghz_cal.json
    python -B tools/run_subghz_passive_test.py --port COM5 --repeats 3 --calibration-out private/subghz_cal.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import random
import re
import statistics
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "analysis") not in sys.path:
    sys.path.insert(0, str(ROOT / "analysis"))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import flipper_serial_cli as fcli  # noqa: E402
import subghz_passive_obs as subghz  # noqa: E402

CANONICAL_BAND_CENTERS_HZ: dict[str, int] = {
    "radiosonde_400": 403_000_000,
    "ism_433": 433_920_000,
    "amateur_sat_435": 436_500_000,
    "ism_868_eu": 868_350_000,
}

DEFAULT_BANDS: tuple[str, ...] = (
    "radiosonde_400",
    "ism_433",
    "amateur_sat_435",
    "ism_868_eu",
)

ALLOWED_SUBGHZ_RX_SUBCOMMANDS: frozenset[str] = frozenset({"rx", "rx_carrier", "rx_raw"})
ALLOWED_READONLY_COMMANDS: frozenset[str] = frozenset({
    "device_info",
    "uptime",
    "free",
    "subghz",
    "subghz help",
    "subghz ?",
})
FORBIDDEN_CLI_KEYWORDS: tuple[str, ...] = (
    "tx",
    "tx_carrier",
    "tx_from_file",
    "tx_raw",
    "chat",
    "transmit",
    "send",
    "jam",
    "emulate",
    "replay",
    "brute",
    "rf_tx",
)
_SHELL_META_RE = re.compile(r"[;&|`$\r\n\x00]")
_DECIMAL_INT_RE = re.compile(r"^[0-9]+$")
_RSSI_LINE_RE = re.compile(r"\bRSSI\s*[:=]\s*([-+]?\d+(?:\.\d+)?)\s*(?:dBm)?", re.IGNORECASE)
_LQI_LINE_RE = re.compile(r"\bLQI\s*[:=]\s*(\d+)", re.IGNORECASE)
_LISTENING_RE = re.compile(
    r"listening\s+at\s+(?:frequency|\d+)|press\s+ctrl\+c|rx\s+started|receiving\s+at",
    re.IGNORECASE,
)
_ACTUAL_FREQ_RE = re.compile(
    r"(?:receiving\s+at\s+frequency|listening\s+at\s+frequency\s*:?|listening\s+at)\s+(\d{6,10})\b",
    re.IGNORECASE,
)
_KEYSTORE_LINE_RE = re.compile(r"^load_keystore\b", re.IGNORECASE)
_PACKETS_RECEIVED_RE = re.compile(r"^packets\s+received\s+(\d+)\b", re.IGNORECASE)
_USAGE_HELP_LINE_RE = re.compile(
    r"^(?:cmd\s+list:|debug\s+cmd:|chat\s+<|tx(?:_from_file|_carrier)?\s+<|"
    r"rx(?:_raw|_carrier)?\s+<|decode_raw\s+<|encrypt_(?:keeloq|raw)\s+<)",
    re.IGNORECASE,
)
_UNSUPPORTED_SUBCMD_RE = re.compile(
    r"debug\s+mode|usage:|unknown\s+command|invalid\s+subcommand|not\s+found|error:\s*unknown",
    re.IGNORECASE,
)
_PROMPT_LINE_RE = re.compile(r"^>:\s*$")


class SubGhzRxOnlyViolationError(ValueError):
    """Raised whenever a command violates the strict passive RX-only allowlist."""


def validate_passive_subghz_command(command: str) -> str:
    """Validate and canonicalize a Flipper CLI command under a strict RX-only allowlist.

    Refuses any ``tx`` / ``subghz tx`` / ``chat`` / ``transmit`` / shell-chained /
    out-of-band / unknown command fail-closed before bytes reach the serial link.
    """
    if not isinstance(command, str):
        raise SubGhzRxOnlyViolationError(f"CLI command must be str, got {type(command).__name__}")
    stripped = command.strip()
    if not stripped:
        raise SubGhzRxOnlyViolationError("empty Flipper CLI command rejected")
    if _SHELL_META_RE.search(stripped):
        raise SubGhzRxOnlyViolationError(
            f"control/chaining characters forbidden in passive Sub-GHz command: {command!r}"
        )

    tokens = stripped.split()
    low_tokens = [tok.lower() for tok in tokens]

    # Explicit TX / chat / transmit rejection across all tokens (defense-in-depth).
    for tok in low_tokens:
        if tok in FORBIDDEN_CLI_KEYWORDS:
            raise SubGhzRxOnlyViolationError(
                f"forbidden transmit/interactive token {tok!r} in command {command!r}"
            )
        if (
            tok.startswith("tx")
            or tok.endswith("_tx")
            or "_tx_" in tok
            or "tx_" in tok
            or "transmit" in tok
            or "chat" in tok
        ):
            raise SubGhzRxOnlyViolationError(
                f"forbidden transmit/chat pattern {tok!r} in command {command!r}"
            )

    canonical = " ".join(low_tokens)
    if canonical in ALLOWED_READONLY_COMMANDS:
        return canonical

    if low_tokens[0] == "subghz":
        if len(low_tokens) not in (3, 4):
            raise SubGhzRxOnlyViolationError(
                f"subghz passive RX requires '<subcmd> <freq_hz> [device]', got: {command!r}"
            )
        subcmd = low_tokens[1]
        if subcmd not in ALLOWED_SUBGHZ_RX_SUBCOMMANDS:
            raise SubGhzRxOnlyViolationError(
                f"subghz subcommand {subcmd!r} not in passive RX allowlist "
                f"{sorted(ALLOWED_SUBGHZ_RX_SUBCOMMANDS)}"
            )
        freq_tok = low_tokens[2]
        if not _DECIMAL_INT_RE.fullmatch(freq_tok):
            raise SubGhzRxOnlyViolationError(
                f"frequency must be a decimal integer in Hz, got {freq_tok!r}"
            )
        freq_hz = int(freq_tok, 10)
        if not subghz.validate_frequency_hz(freq_hz):
            raise SubGhzRxOnlyViolationError(
                f"frequency {freq_hz} Hz outside allowed passive Sub-GHz observation bands"
            )
        if len(low_tokens) == 4:
            dev_tok = low_tokens[3]
            if dev_tok not in ("0", "1"):
                raise SubGhzRxOnlyViolationError(
                    f"CC1101 device selector must be '0' (internal) or '1' (external), got {dev_tok!r}"
                )
            return f"subghz {subcmd} {freq_hz} {dev_tok}"
        return f"subghz {subcmd} {freq_hz}"

    raise SubGhzRxOnlyViolationError(
        f"command {command!r} is not in the passive Sub-GHz RX-only allowlist"
    )


def is_allowed_passive_subghz_command(command: str) -> bool:
    """Return ``True`` iff ``command`` passes :func:`validate_passive_subghz_command`."""
    try:
        validate_passive_subghz_command(command)
        return True
    except SubGhzRxOnlyViolationError:
        return False


def select_band_frequencies(
    band_name: str,
    *,
    points_per_band: int = 3,
    step_hz: int | None = None,
) -> list[int]:
    """Select validated passive probe frequencies inside ``band_name``."""
    spec = subghz.get_band(band_name)
    if step_hz is not None:
        return subghz.compute_sweep_frequencies(band_name, step_hz=step_hz)
    n_pts = int(points_per_band)
    if n_pts < 1 or n_pts > subghz.SUBGHZ_MAX_BINS_PER_SWEEP:
        raise ValueError(
            f"points_per_band must be in [1, {subghz.SUBGHZ_MAX_BINS_PER_SWEEP}], got {points_per_band}"
        )
    center = CANONICAL_BAND_CENTERS_HZ[band_name]
    if n_pts == 1:
        return [center]

    # Spread points evenly across [start + margin, stop - margin] and include canonical center.
    margin = min(100_000, spec.span_hz // 6)
    lo = spec.start_hz + margin
    hi = spec.stop_hz - margin
    if lo >= hi:
        lo, hi = spec.start_hz, spec.stop_hz
    raw_pts: list[int] = []
    for idx in range(n_pts):
        frac = idx / float(n_pts - 1)
        f = int(round((lo + frac * (hi - lo)) / 5_000.0)) * 5_000
        f = max(spec.start_hz, min(spec.stop_hz, f))
        raw_pts.append(f)

    # Snap closest point to canonical reference frequency (e.g. 433.92 MHz / 868.35 MHz).
    closest_idx = min(range(len(raw_pts)), key=lambda i: abs(raw_pts[i] - center))
    raw_pts[closest_idx] = center
    unique_sorted = sorted(set(raw_pts))
    for freq_hz in unique_sorted:
        if not subghz.validate_frequency_hz(freq_hz, band_name):
            raise ValueError(f"selected frequency {freq_hz} outside band {band_name}")
    return unique_sorted


def parse_flipper_subghz_output(
    lines: Iterable[str],
    *,
    band: str,
    freq_hz: int,
    seq: int,
    dwell_ms: int,
    tick_ms: int,
) -> dict[str, Any]:
    """Parse Flipper CLI ``subghz rx_carrier`` / ``subghz rx`` / ``FGSUBGHZ`` output lines."""
    rssi_values: list[float] = []
    lqi_values: list[int] = []
    decoded_lines: list[str] = []
    fg_samples: list[subghz.SubGhzSampleRecord] = []
    listening_detected = False
    unsupported_reason: str | None = None
    packets_received: int | None = None
    reported_actual_hz: int | None = None

    for raw in lines:
        cleaned = fcli._strip_ansi(raw).strip()
        if not cleaned or _PROMPT_LINE_RE.match(cleaned):
            continue
        if cleaned.lower().startswith("subghz "):
            continue
        m_freq = _ACTUAL_FREQ_RE.search(cleaned)
        if m_freq:
            reported_actual_hz = int(m_freq.group(1), 10)
        if _LISTENING_RE.search(cleaned):
            listening_detected = True
            continue
        if _UNSUPPORTED_SUBCMD_RE.search(cleaned):
            unsupported_reason = cleaned
            continue
        if _KEYSTORE_LINE_RE.match(cleaned) or _USAGE_HELP_LINE_RE.match(cleaned):
            continue
        m_pkts = _PACKETS_RECEIVED_RE.match(cleaned)
        if m_pkts:
            packets_received = int(m_pkts.group(1), 10)
            continue

        # 1. Structured FGSUBGHZ sample line (if emitted by custom/future firmware).
        try:
            fg_rec = subghz.parse_fgsubghz_line(cleaned)
        except ValueError:
            fg_rec = None
        if isinstance(fg_rec, subghz.SubGhzSampleRecord):
            fg_samples.append(fg_rec)
            if fg_rec.valid:
                rssi_values.append(fg_rec.rssi_dbm)
                lqi_values.append(fg_rec.lqi)
            continue

        # 2. Flipper CLI `subghz rx_carrier` RSSI lines (e.g. `RSSI: -98.50 dBm` or `RSSI: -97.0dbm`).
        m_rssi = _RSSI_LINE_RE.search(cleaned)
        if m_rssi:
            val = float(m_rssi.group(1))
            if subghz.SUBGHZ_RSSI_MIN_DBM <= val <= subghz.SUBGHZ_RSSI_MAX_DBM:
                rssi_values.append(val)
            m_lqi = _LQI_LINE_RE.search(cleaned)
            if m_lqi:
                lqi_values.append(max(0, min(127, int(m_lqi.group(1), 10))))
            continue

        # 3. Passive protocol decode output (e.g. `subghz rx` lines).
        decoded_lines.append(cleaned)

    actual_hz = reported_actual_hz if reported_actual_hz is not None else subghz._cc1101_pll_actual_hz(freq_hz)
    if fg_samples and fg_samples[-1].actual_hz > 0:
        actual_hz = fg_samples[-1].actual_hz

    if rssi_values:
        mean_dbm = round(statistics.fmean(rssi_values), 2)
        min_dbm = round(min(rssi_values), 2)
        max_dbm = round(max(rssi_values), 2)
        lqi_mean = int(round(statistics.fmean(lqi_values))) if lqi_values else 0
        sample = subghz.SubGhzSampleRecord(
            seq=seq,
            band=band,
            freq_hz=freq_hz,
            actual_hz=actual_hz,
            rssi_dbm=mean_dbm,
            rssi_min_dbm=min_dbm,
            rssi_max_dbm=max_dbm,
            lqi=lqi_mean,
            dwell_ms=dwell_ms,
            samples=len(rssi_values),
            valid=True,
            tick_ms=tick_ms,
            rx_only=True,
        )
    else:
        sample = subghz.SubGhzSampleRecord(
            seq=seq,
            band=band,
            freq_hz=freq_hz,
            actual_hz=actual_hz,
            rssi_dbm=subghz.SUBGHZ_RSSI_MIN_DBM,
            rssi_min_dbm=subghz.SUBGHZ_RSSI_MIN_DBM,
            rssi_max_dbm=subghz.SUBGHZ_RSSI_MIN_DBM,
            lqi=0,
            dwell_ms=dwell_ms,
            samples=0,
            valid=False,
            tick_ms=tick_ms,
            rx_only=True,
        )

    return {
        "sample": sample,
        "rssi_samples_dbm": rssi_values,
        "lqi_samples": lqi_values,
        "decoded_lines": decoded_lines,
        "packets_received": packets_received,
        "reported_actual_hz": reported_actual_hz,
        "listening_detected": listening_detected,
        "unsupported_reason": unsupported_reason,
    }


class MockFlipperSubGhzSerial:
    """In-memory mock Flipper Zero USB CDC serial CLI for offline Sub-GHz tests.

    Implements Flipper's ``>: `` prompt, ``device_info``, ``uptime``,
    ``subghz rx_carrier``, ``subghz rx``, ``subghz rx_raw``, and ``Ctrl-C``
    (``\\x03``) teardown without touching any host COM port. Also rejects any
    transmit/chat string as defense-in-depth behind the host allowlist.
    """

    def __init__(
        self,
        *,
        seed: int = 20261230,
        rx_carrier_supported: bool = True,
        reference_tones: Iterable[subghz.ReferenceTone] | None = None,
        noise_floor_dbm: float = -104.0,
        noise_std_db: float = 0.9,
        samples_per_dwell: int = 6,
        simulated_tune_s: float = 0.008,
        simulated_teardown_s: float = 0.006,
        clock_advance_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.seed = int(seed)
        self.rx_carrier_supported = bool(rx_carrier_supported)
        self.reference_tones = list(
            reference_tones
            if reference_tones is not None
            else (
                subghz.ReferenceTone(freq_hz=433_920_000, power_dbm=-62.0, label="mock_ism433"),
                subghz.ReferenceTone(freq_hz=868_350_000, power_dbm=-68.0, label="mock_ism868"),
            )
        )
        self.noise_floor_dbm = float(noise_floor_dbm)
        self.noise_std_db = float(noise_std_db)
        self.samples_per_dwell = max(1, int(samples_per_dwell))
        self.simulated_tune_s = max(0.0, float(simulated_tune_s))
        self.simulated_teardown_s = max(0.0, float(simulated_teardown_s))
        self._clock_advance = clock_advance_fn

        self._rng = random.Random(self.seed)
        self._rx_buf = bytearray(b"Welcome to Flipper Zero Mock CLI!\r\n>: ")
        self._tx_buf = bytearray()
        self.commands_received: list[str] = []
        self.ctrl_c_count = 0
        self.streaming = False
        self.closed = False
        self.tx_violation_seen = False

    @property
    def in_waiting(self) -> int:
        return len(self._rx_buf)

    def reset_input_buffer(self) -> None:
        self._rx_buf.clear()

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True
        self.streaming = False

    def read(self, size: int = 1) -> bytes:
        if self.closed:
            raise OSError("mock serial port is closed")
        if not self._rx_buf:
            return b""
        n = min(max(1, int(size)), len(self._rx_buf))
        out = bytes(self._rx_buf[:n])
        del self._rx_buf[:n]
        return out

    def write(self, data: bytes) -> int:
        if self.closed:
            raise OSError("mock serial port is closed")
        for byte in data:
            if byte == 0x03:  # Ctrl-C stops streaming and restores CLI prompt
                self.ctrl_c_count += 1
                self._tx_buf.clear()
                if self._clock_advance is not None and self.simulated_teardown_s > 0.0:
                    self._clock_advance(self.simulated_teardown_s)
                if self.streaming:
                    self.streaming = False
                    self._rx_buf.extend(b"\r\n>: ")
                else:
                    self._rx_buf.extend(b"\r\n>: ")
                continue
            if byte in (0x0D, 0x0A):
                if self._tx_buf:
                    cmd = bytes(self._tx_buf).decode("utf-8", errors="replace").strip()
                    self._tx_buf.clear()
                    if cmd:
                        self._handle_command(cmd)
                elif not self.streaming:
                    self._rx_buf.extend(b"\r\n>: ")
            else:
                self._tx_buf.append(byte)
        return len(data)

    def _compute_mock_rssi(self, freq_hz: int) -> float:
        total_mw = subghz._dbm_to_mw(self.noise_floor_dbm)
        sigma_hz = 60_000.0 / 2.35482
        for tone in self.reference_tones:
            df = float(freq_hz - tone.freq_hz)
            selectivity = max(math.exp(-0.5 * (df / sigma_hz) ** 2), 10.0 ** (-5.5))
            total_mw += subghz._dbm_to_mw(tone.power_dbm) * selectivity
        true_dbm = subghz._mw_to_dbm(total_mw)
        noisy = true_dbm + self._rng.gauss(0.0, self.noise_std_db)
        clamped = max(subghz.SUBGHZ_RSSI_MIN_DBM, min(subghz.SUBGHZ_RSSI_MAX_DBM, noisy))
        return round(clamped * 2.0) / 2.0  # 0.5 dB CC1101 RSSI quantization

    def _handle_command(self, cmd: str) -> None:
        self.commands_received.append(cmd)
        self._rx_buf.extend((cmd + "\r\n").encode("utf-8"))
        low = cmd.lower().strip()
        tokens = low.split()

        # Defense-in-depth inside mock device: refuse TX/chat commands.
        if any(t in ("tx", "tx_carrier", "tx_from_file", "chat") or t.startswith("tx") for t in tokens):
            self.tx_violation_seen = True
            self._rx_buf.extend(b"Error: TX forbidden in passive test mode\r\n>: ")
            return

        if low == "device_info":
            self._rx_buf.extend(
                b"hardware_model                  : Flipper Zero\r\n"
                b"firmware_version                : 1.4.3-mock\r\n"
                b"radio_alive                     : true\r\n"
                b">: "
            )
            return

        if low == "uptime":
            self._rx_buf.extend(b"Uptime: 0h 12m 34s\r\n>: ")
            return

        if low in ("subghz", "subghz help", "subghz ?"):
            self._rx_buf.extend(
                b"Usage:\r\n"
                b"subghz rx <frequency:in Hz> <device:0-internal, 1-external>\r\n"
                b"subghz rx_carrier <frequency:in Hz> <device:0-internal, 1-external>\r\n"
                b">: "
            )
            return

        if len(tokens) >= 3 and tokens[0] == "subghz" and tokens[1] in ("rx_carrier", "rx", "rx_raw"):
            subcmd = tokens[1]
            freq_hz = int(tokens[2], 10)
            if subcmd == "rx_carrier" and not self.rx_carrier_supported:
                self._rx_buf.extend(b"Debug mode required for rx_carrier\r\n>: ")
                return

            if self._clock_advance is not None and self.simulated_tune_s > 0.0:
                self._clock_advance(self.simulated_tune_s)
            self.streaming = True
            self._rx_buf.extend(
                f"Listening at frequency {freq_hz}. Press CTRL+C to stop\r\n".encode("utf-8")
            )
            if subcmd == "rx_carrier":
                for _ in range(self.samples_per_dwell):
                    rssi = self._compute_mock_rssi(freq_hz)
                    snr_est = max(0.0, rssi - self.noise_floor_dbm)
                    lqi = max(0, min(127, int(round(max(0.0, 96.0 - 2.0 * snr_est)))))
                    self._rx_buf.extend(
                        f"RSSI: {rssi:.2f} dBm LQI: {lqi}\r\n".encode("utf-8")
                    )
            elif subcmd == "rx":
                # Standard Flipper `subghz rx` decodes protocols without streaming noise RSSI.
                for tone in self.reference_tones:
                    if abs(freq_hz - tone.freq_hz) <= 50_000:
                        self._rx_buf.extend(
                            f"MockSensor 24bit Freq:{freq_hz} Key:0x000000\r\n".encode("utf-8")
                        )
            return

        self._rx_buf.extend(b"Unknown command\r\n>: ")


class RxOnlyFlipperSubGhzTransport:
    """Strict passive RX-only Sub-GHz controller over pure-MITNC ``FlipperSerialClient``."""

    def __init__(
        self,
        client: fcli.FlipperSerialClient,
        *,
        clock_fn: Callable[[], float] = time.perf_counter,
        sleep_fn: Callable[[float], None] = time.sleep,
        poll_interval_s: float = 0.01,
    ) -> None:
        self.client = client
        self._clock = clock_fn
        self._sleep = sleep_fn
        self._poll_interval_s = max(0.0, float(poll_interval_s))
        self.commands_sent: list[str] = []

    def send_readonly(self, command: str, timeout_s: float = 5.0) -> str:
        """Send an allowlisted read-only Flipper CLI command and wait for ``>: ``."""
        canonical = validate_passive_subghz_command(command)
        if canonical.startswith("subghz rx"):
            raise SubGhzRxOnlyViolationError(
                "streaming RX commands must run through run_passive_rx() for guaranteed Ctrl-C teardown"
            )
        self.commands_sent.append(canonical)
        return self.client.send_command(canonical, timeout_s=timeout_s)

    def verify_idle_prompt(self, timeout_s: float = 3.0) -> bool:
        """Confirm Flipper CLI responds cleanly at the ``>: `` idle prompt."""
        try:
            out = self.send_readonly("uptime", timeout_s=timeout_s)
            return bool(out.strip()) or self.client.is_open
        except Exception:
            return False

    def run_passive_rx(
        self,
        subcommand: str,
        freq_hz: int,
        *,
        dwell_s: float,
        device: int = 0,
        stop_timeout_s: float = 4.0,
    ) -> dict[str, Any]:
        """Run one bounded strictly passive RX dwell and guarantee ``Ctrl-C`` idle recovery."""
        if dwell_s <= 0.0 or dwell_s > 30.0:
            raise ValueError(f"dwell_s must be in (0, 30], got {dwell_s}")
        cmd = f"subghz {subcommand} {int(freq_hz)} {int(device)}"
        canonical = validate_passive_subghz_command(cmd)
        ser = self.client._ser
        if ser is None:
            raise fcli.FlipperCLIError("Flipper serial CLI is not open")

        self.commands_sent.append(canonical)
        self.client._drain_input()

        t_start = self._clock()
        t_listening: float | None = None
        prompt_returned_early = False
        buf = bytearray()

        ser.write((canonical + "\r").encode("utf-8"))
        flush_fn = getattr(ser, "flush", None)
        if callable(flush_fn):
            flush_fn()

        t_stop_sent = t_start
        t_idle = t_start
        idle_recovered = False
        teardown_error: str | None = None

        try:
            dwell_deadline = t_start + dwell_s
            hard_deadline = t_start + dwell_s + 2.0
            has_in_waiting = hasattr(ser, "in_waiting")
            while True:
                waiting = int(getattr(ser, "in_waiting", 0) or 0) if has_in_waiting else 1
                if waiting > 0:
                    chunk = ser.read(min(waiting, 4096))
                else:
                    chunk = b""
                if chunk:
                    buf.extend(chunk)
                    if t_listening is None:
                        decoded_now = buf.decode("utf-8", errors="replace")
                        if _LISTENING_RE.search(decoded_now) or _RSSI_LINE_RE.search(decoded_now):
                            t_listening = self._clock()
                            dwell_deadline = min(hard_deadline, t_listening + dwell_s)
                    if fcli._has_prompt(buf):
                        prompt_returned_early = True
                        t_stop_sent = self._clock()
                        t_idle = t_stop_sent
                        idle_recovered = True
                        break
                now = self._clock()
                if now >= dwell_deadline or now >= hard_deadline:
                    break
                if not chunk:
                    remaining = max(0.0, dwell_deadline - now)
                    step = min(self._poll_interval_s, remaining) if self._poll_interval_s > 0.0 else remaining
                    if step > 0.0:
                        self._sleep(step)
        finally:
            if not prompt_returned_early:
                t_stop_sent = self._clock()
                try:
                    ser.write(b"\x03")
                    if callable(flush_fn):
                        flush_fn()
                    tail = self.client._read_until_prompt(stop_timeout_s)
                    buf.extend(tail)
                    t_idle = self._clock()
                    idle_recovered = True
                except Exception as exc:
                    t_idle = self._clock()
                    teardown_error = str(exc)
                    idle_recovered = False

        raw_text = bytes(buf).decode("utf-8", errors="replace")
        lines = raw_text.splitlines()
        total_elapsed_s = max(0.0, t_idle - t_start)
        tune_and_dwell_s = max(0.0, t_stop_sent - t_start)
        teardown_s = max(0.0, t_idle - t_stop_sent)
        tune_setup_s = (
            max(0.0, t_listening - t_start) if t_listening is not None else None
        )
        actual_dwell_s = (
            max(0.0, t_stop_sent - t_listening)
            if t_listening is not None
            else (0.0 if prompt_returned_early else min(dwell_s, tune_and_dwell_s))
        )
        measured_overhead_s = max(0.0, total_elapsed_s - actual_dwell_s)

        return {
            "command": canonical,
            "subcommand": subcommand,
            "freq_hz": int(freq_hz),
            "device": int(device),
            "requested_dwell_s": round(dwell_s, 6),
            "total_elapsed_s": round(total_elapsed_s, 6),
            "tune_and_dwell_s": round(tune_and_dwell_s, 6),
            "teardown_s": round(teardown_s, 6),
            "tune_setup_s": round(tune_setup_s, 6) if tune_setup_s is not None else None,
            "actual_dwell_s": round(actual_dwell_s, 6),
            "overhead_s": round(measured_overhead_s, 6),
            "prompt_returned_early": prompt_returned_early,
            "idle_recovered": idle_recovered,
            "teardown_error": teardown_error,
            "lines": lines,
            "raw_bytes": len(buf),
        }


class _SimulatedClock:
    """Deterministic virtual clock for instantaneous offline ``--mock`` runs."""

    def __init__(self, start_s: float = 0.0) -> None:
        self.now_s = float(start_s)

    def now(self) -> float:
        return self.now_s

    def advance(self, delta_s: float) -> None:
        if delta_s > 0.0:
            self.now_s += float(delta_s)


def build_subghz_calibration_dict(
    report: dict[str, Any],
    *,
    source_label: str | None = None,
) -> dict[str, Any]:
    """Build a ``HardwareResourceModel.from_calibration_json()``-compatible calibration payload."""
    timing = report["timing_summary"]
    is_simulated = bool(report.get("simulated", True))
    obs_s = float(timing["median_actual_dwell_s"])
    measured_overhead_s = max(0.0, round(float(timing["median_overhead_s"]), 6))
    measured_total_s = round(obs_s + measured_overhead_s, 6)
    tune_s = timing.get("median_tune_setup_s")
    teardown_s = timing.get("median_teardown_s")

    direct_split_ok = (
        (not is_simulated)
        and tune_s is not None
        and teardown_s is not None
        and abs((float(tune_s) + float(teardown_s)) - measured_overhead_s) <= 0.005
    )

    if is_simulated:
        total_prov = "modeled"
        split_prov = "modeled"
        cal_status = "simulated_mock_subghz_harness"
        setup_s = round(min(measured_overhead_s, float(tune_s)) if tune_s is not None else 0.5 * measured_overhead_s, 6)
        restore_s = round(max(0.0, measured_overhead_s - setup_s), 6)
        split_note = (
            "Simulated --mock Flipper Sub-GHz harness timings; NOT live CC1101 hardware evidence."
        )
    elif direct_split_ok:
        total_prov = "measured"
        split_prov = "measured"
        cal_status = "measured_flipper_cc1101_cli"
        setup_s = round(min(measured_overhead_s, float(tune_s)), 6)
        restore_s = round(max(0.0, measured_overhead_s - setup_s), 6)
        split_note = (
            f"Directly timed via Flipper CLI send->Listening ({setup_s * 1000.0:.2f} ms) "
            f"and Ctrl-C->prompt ({float(teardown_s) * 1000.0:.2f} ms) across "
            f"{timing['total_probes']} passive probes."
        )
    else:
        total_prov = "measured"
        split_prov = "estimated_from_total"
        cal_status = "measured_flipper_cc1101_cli"
        teardown_meas = float(teardown_s) if teardown_s is not None else 0.5 * measured_overhead_s
        if teardown_s is not None and 0.0 <= teardown_meas <= measured_overhead_s:
            restore_s = round(teardown_meas, 6)
            setup_s = round(max(0.0, measured_overhead_s - restore_s), 6)
            split_note = (
                f"Total overhead {measured_overhead_s * 1000.0:.2f} ms measured from wall time "
                f"minus dwell ({obs_s * 1000.0:.1f} ms); teardown ({restore_s * 1000.0:.2f} ms) "
                "timed around Ctrl-C->prompt and setup inferred from total residual."
            )
        else:
            setup_s = round(0.5 * measured_overhead_s, 6)
            restore_s = round(max(0.0, measured_overhead_s - setup_s), 6)
            split_note = (
                f"Total overhead {measured_overhead_s * 1000.0:.2f} ms measured from wall time "
                f"minus dwell ({obs_s * 1000.0:.1f} ms); 50/50 setup/restore split estimated_from_total."
            )

    src_text = source_label or (
        f"tools/run_subghz_passive_test.py ({'mock' if is_simulated else report.get('port', 'live')}, "
        f"cli_mode={report.get('effective_cli_mode', 'auto')})"
    )

    return {
        "schema": "fg-hw-calibration-v2",
        "simulated": is_simulated,
        "source": src_text,
        "generated_at_utc": report.get("generated_at_utc"),
        "modalities": {
            "subghz": {
                "rf_chain": "flipper_cc1101",
                "provenance": total_prov,
                "total_overhead_provenance": total_prov,
                "total_provenance": total_prov,
                "split_provenance": split_prov,
                "calibration_status": cal_status,
                "measured_total_s": round(measured_total_s, 6),
                "measured_overhead_s": round(measured_overhead_s, 6),
                "obs_s": round(obs_s, 6),
                "setup_s": setup_s,
                "restore_s": restore_s,
                "setup_base_s": setup_s,
                "restore_base_s": restore_s,
                "same_slot_setup_s": round(min(setup_s, max(0.001, setup_s * 0.5)), 6),
                "same_slot_restore_s": round(min(restore_s, max(0.001, restore_s * 0.5)), 6),
                "power_active_w": 0.09,
                "power_overhead_w": 0.07,
                "split_note": split_note,
                "source": src_text,
            }
        },
    }


def run_subghz_passive_test(
    *,
    port: str | None = None,
    mock: bool = False,
    bands: Iterable[str] = DEFAULT_BANDS,
    repeats: int = 3,
    points_per_band: int = 3,
    step_hz: int | None = None,
    dwell_ms: int = 120,
    cli_mode: str = "auto",
    device: int = 0,
    seed: int = 20261230,
    mock_rx_carrier_supported: bool = True,
    serial_factory: Callable[..., Any] | None = None,
    clock_fn: Callable[[], float] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Execute strictly passive RX-only CC1101 Sub-GHz sweeps across the selected bands."""
    band_list = [b.strip() for b in bands if b.strip()]
    if not band_list:
        raise ValueError("at least one Sub-GHz band must be selected")
    for b in band_list:
        subghz.get_band(b)
    if repeats < 1 or repeats > 100:
        raise ValueError(f"repeats must be in [1, 100], got {repeats}")
    if dwell_ms < 20 or dwell_ms > 10_000:
        raise ValueError(f"dwell_ms must be in [20, 10000], got {dwell_ms}")
    if cli_mode not in ("auto", "rx_carrier", "rx"):
        raise ValueError(f"cli_mode must be 'auto', 'rx_carrier', or 'rx', got {cli_mode!r}")
    if device not in (0, 1):
        raise ValueError(f"device must be 0 or 1, got {device}")
    if not mock and not port and serial_factory is None:
        raise ValueError("specify --port <COMx> or --mock")

    dwell_s = dwell_ms / 1000.0
    sim_clock: _SimulatedClock | None = None
    mock_serial_obj: MockFlipperSubGhzSerial | None = None

    if mock:
        sim_clock = _SimulatedClock()
        eff_clock = clock_fn or sim_clock.now
        eff_sleep = sleep_fn or sim_clock.advance
        mock_serial_obj = MockFlipperSubGhzSerial(
            seed=seed,
            rx_carrier_supported=mock_rx_carrier_supported,
            clock_advance_fn=sim_clock.advance if clock_fn is None else None,
        )
        eff_serial_factory: Callable[..., Any] | None = lambda *_a, **_kw: mock_serial_obj
        eff_port = "mock"
        poll_interval_s = 0.0
    else:
        eff_clock = clock_fn or time.perf_counter
        eff_sleep = sleep_fn or time.sleep
        eff_serial_factory = serial_factory
        eff_port = port or "injected_serial"
        poll_interval_s = 0.01

    client = fcli.FlipperSerialClient(
        eff_port,
        serial_factory=eff_serial_factory,
        sleep_fn=eff_sleep,
        startup_timeout_s=4.0,
    )
    client.start()

    effective_mode = "rx_carrier" if cli_mode in ("auto", "rx_carrier") else "rx"
    rx_carrier_fallback_triggered = False
    band_reports: dict[str, Any] = {}
    all_total_elapsed: list[float] = []
    all_tune_and_dwell: list[float] = []
    all_teardown: list[float] = []
    all_tune_setup: list[float] = []
    all_actual_dwell: list[float] = []
    all_overhead: list[float] = []
    all_idle_ok = True
    seq_counter = 0
    device_info_text = ""

    try:
        transport = RxOnlyFlipperSubGhzTransport(
            client,
            clock_fn=eff_clock,
            sleep_fn=eff_sleep,
            poll_interval_s=poll_interval_s,
        )
        try:
            device_info_text = transport.send_readonly("device_info", timeout_s=4.0)
        except Exception:
            device_info_text = ""

        for band_name in band_list:
            freqs = select_band_frequencies(
                band_name, points_per_band=points_per_band, step_hz=step_hz
            )
            eff_step = (
                int(step_hz)
                if step_hz is not None
                else (
                    min(freqs[i + 1] - freqs[i] for i in range(len(freqs) - 1))
                    if len(freqs) >= 2
                    else subghz.get_band(band_name).default_step_hz
                )
            )
            sweep_results_for_repeatability: list[dict[str, Any]] = []
            sweep_timings: list[dict[str, Any]] = []
            band_decoded_count = 0

            for rep_idx in range(repeats):
                sweep_t0 = eff_clock()
                samples: list[subghz.SubGhzSampleRecord] = []
                probe_logs: list[dict[str, Any]] = []
                valid_rssis: list[float] = []
                peak_hz = 0
                peak_rssi = subghz.SUBGHZ_RSSI_MIN_DBM

                for freq_hz in freqs:
                    seq_counter += 1
                    probe = transport.run_passive_rx(
                        effective_mode,
                        freq_hz,
                        dwell_s=dwell_s,
                        device=device,
                    )
                    parsed = parse_flipper_subghz_output(
                        probe["lines"],
                        band=band_name,
                        freq_hz=freq_hz,
                        seq=seq_counter,
                        dwell_ms=dwell_ms,
                        tick_ms=int(round(eff_clock() * 1000.0)),
                    )

                    # Automatic passive fallback: if official firmware has Debug mode OFF
                    # and rejects `rx_carrier`, fall back strictly to `subghz rx`.
                    if (
                        cli_mode == "auto"
                        and effective_mode == "rx_carrier"
                        and probe["prompt_returned_early"]
                        and parsed["unsupported_reason"] is not None
                    ):
                        effective_mode = "rx"
                        rx_carrier_fallback_triggered = True
                        probe = transport.run_passive_rx(
                            effective_mode,
                            freq_hz,
                            dwell_s=dwell_s,
                            device=device,
                        )
                        parsed = parse_flipper_subghz_output(
                            probe["lines"],
                            band=band_name,
                            freq_hz=freq_hz,
                            seq=seq_counter,
                            dwell_ms=dwell_ms,
                            tick_ms=int(round(eff_clock() * 1000.0)),
                        )

                    rec: subghz.SubGhzSampleRecord = parsed["sample"]
                    samples.append(rec)
                    band_decoded_count += len(parsed["decoded_lines"])
                    if rec.valid:
                        valid_rssis.append(rec.rssi_dbm)
                        if len(valid_rssis) == 1 or rec.rssi_dbm > peak_rssi:
                            peak_rssi = rec.rssi_dbm
                            peak_hz = rec.actual_hz or rec.freq_hz

                    all_total_elapsed.append(probe["total_elapsed_s"])
                    all_tune_and_dwell.append(probe["tune_and_dwell_s"])
                    all_teardown.append(probe["teardown_s"])
                    all_actual_dwell.append(probe["actual_dwell_s"])
                    all_overhead.append(probe["overhead_s"])
                    if probe["tune_setup_s"] is not None:
                        all_tune_setup.append(probe["tune_setup_s"])
                    if not probe["idle_recovered"]:
                        all_idle_ok = False

                    probe_logs.append({
                        "seq": seq_counter,
                        "freq_hz": freq_hz,
                        "command": probe["command"],
                        "total_elapsed_s": probe["total_elapsed_s"],
                        "tune_and_dwell_s": probe["tune_and_dwell_s"],
                        "teardown_s": probe["teardown_s"],
                        "tune_setup_s": probe["tune_setup_s"],
                        "actual_dwell_s": probe["actual_dwell_s"],
                        "overhead_s": probe["overhead_s"],
                        "idle_recovered": probe["idle_recovered"],
                        "rssi_samples_count": len(parsed["rssi_samples_dbm"]),
                        "rssi_mean_dbm": rec.rssi_dbm if rec.valid else None,
                        "decoded_lines_count": len(parsed["decoded_lines"]),
                    })

                sweep_elapsed_s = max(0.0, eff_clock() - sweep_t0)
                seq_counter += 1
                floor_dbm = (
                    round(statistics.median(valid_rssis), 2)
                    if valid_rssis
                    else subghz.SUBGHZ_RSSI_MIN_DBM
                )
                summary = subghz.SubGhzSweepSummaryRecord(
                    seq=seq_counter,
                    band=band_name,
                    start_hz=freqs[0],
                    stop_hz=freqs[-1],
                    step_hz=eff_step,
                    bins=len(freqs),
                    valid_bins=len(valid_rssis),
                    invalid_bins=len(freqs) - len(valid_rssis),
                    peak_freq_hz=peak_hz,
                    peak_rssi_dbm=round(peak_rssi, 2) if valid_rssis else subghz.SUBGHZ_RSSI_MIN_DBM,
                    noise_floor_dbm=floor_dbm,
                    elapsed_ms=int(round(sweep_elapsed_s * 1000.0)),
                    canceled=False,
                    rx_only=True,
                )
                sweep_results_for_repeatability.append({
                    "simulated": mock,
                    "calibrated": False,
                    "samples": samples,
                    "summary": summary,
                })
                sweep_timings.append({
                    "repeat": rep_idx,
                    "sweep_total_elapsed_s": round(sweep_elapsed_s, 6),
                    "probes": probe_logs,
                })

            repeatability = subghz.evaluate_repeatability(
                sweep_results_for_repeatability,
                expected_tones=[],
            )
            band_spec = subghz.get_band(band_name)
            band_reports[band_name] = {
                "band": asdict(band_spec),
                "probe_frequencies_hz": freqs,
                "repeats": repeats,
                "effective_cli_mode": effective_mode,
                "decoded_protocol_lines": band_decoded_count,
                "repeatability": repeatability,
                "sweeps": sweep_timings,
                "sweep_summaries": [
                    asdict(sw["summary"]) for sw in sweep_results_for_repeatability
                ],
            }

        final_idle_ok = transport.verify_idle_prompt()
        all_idle_ok = all_idle_ok and final_idle_ok
        commands_sent = list(transport.commands_sent)
    finally:
        client.stop()

    all_commands_rx_only = all(is_allowed_passive_subghz_command(c) for c in commands_sent)
    if not all_commands_rx_only:
        raise AssertionError("non-allowlisted CLI command observed in audit log")

    timing_summary = {
        "total_probes": len(all_total_elapsed),
        "requested_dwell_s": round(dwell_s, 6),
        "median_total_elapsed_s": round(statistics.median(all_total_elapsed), 6) if all_total_elapsed else 0.0,
        "mean_total_elapsed_s": round(statistics.fmean(all_total_elapsed), 6) if all_total_elapsed else 0.0,
        "max_total_elapsed_s": round(max(all_total_elapsed), 6) if all_total_elapsed else 0.0,
        "median_tune_and_dwell_s": round(statistics.median(all_tune_and_dwell), 6) if all_tune_and_dwell else 0.0,
        "median_teardown_s": round(statistics.median(all_teardown), 6) if all_teardown else 0.0,
        "median_tune_setup_s": round(statistics.median(all_tune_setup), 6) if all_tune_setup else None,
        "median_actual_dwell_s": round(statistics.median(all_actual_dwell), 6) if all_actual_dwell else 0.0,
        "median_overhead_s": round(statistics.median(all_overhead), 6) if all_overhead else 0.0,
    }

    report: dict[str, Any] = {
        "schema": "fg-subghz-passive-test-v1",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "simulated": mock,
        "calibrated": False,
        "rx_only": True,
        "rx_only_guard_verified": all_commands_rx_only,
        "port": eff_port,
        "requested_cli_mode": cli_mode,
        "effective_cli_mode": effective_mode,
        "rx_carrier_fallback_triggered": rx_carrier_fallback_triggered,
        "device_selector": device,
        "idle_recovered": all_idle_ok,
        "commands_sent_count": len(commands_sent),
        "device_info_lines": [
            line.strip()
            for line in fcli._strip_ansi(device_info_text).splitlines()
            if line.strip() and not line.lower().startswith("device_info")
        ][:12],
        "timing_summary": timing_summary,
        "bands": band_reports,
    }
    if mock_serial_obj is not None:
        report["mock_ctrl_c_count"] = mock_serial_obj.ctrl_c_count
        report["mock_tx_violation_seen"] = mock_serial_obj.tx_violation_seen
    return report


def render_markdown_summary(report: dict[str, Any]) -> str:
    """Render a concise Markdown summary of the Sub-GHz passive test."""
    ts = report["timing_summary"]
    mode_tag = "SIMULATED (--mock)" if report["simulated"] else f"LIVE ({report['port']})"
    lines = [
        f"# Flipper CC1101 Strictly Passive Sub-GHz Test Report ({mode_tag})",
        "",
        (
            f"Completed `{ts['total_probes']}` strictly passive RX-only CC1101 probes "
            f"(`cli_mode={report['effective_cli_mode']}`, `rx_only_guard_verified={report['rx_only_guard_verified']}`, "
            f"`idle_recovered={report['idle_recovered']}`): median `total_elapsed_s={ts['median_total_elapsed_s']:.4f} s`, "
            f"`tune_and_dwell_s={ts['median_tune_and_dwell_s']:.4f} s`, `teardown_s={ts['median_teardown_s']:.4f} s`, "
            f"`overhead_s={ts['median_overhead_s']:.4f} s`."
        ),
        "",
        "| Band | Range (MHz) | Probes/Sweep | Repeats | Valid Bin Frac | Pooled RSSI Std (dB) | Peak RSSI Mean (dBm) | Peak Jitter (Hz) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for bname, bdata in report["bands"].items():
        bs = bdata["band"]
        rep = bdata["repeatability"]
        pk_mean = (
            f"`{rep['peak_rssi_mean_dbm']:.2f}`"
            if rep["peak_rssi_mean_dbm"] is not None
            else "`n/a`"
        )
        lines.append(
            f"| `{bname}` | `{bs['start_hz']/1e6:.2f}-{bs['stop_hz']/1e6:.2f}` "
            f"| `{len(bdata['probe_frequencies_hz'])}` | `{bdata['repeats']}` "
            f"| `{rep['mean_valid_bin_fraction']:.3f}` | `{rep['pooled_bin_rssi_std_db']:.3f}` "
            f"| {pk_mean} | `{rep['peak_freq_jitter_hz']}` |"
        )
    lines.append("")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--mock", action="store_true", help="Run deterministic offline test (no COM port)")
    src.add_argument("--port", default=None, help="Live Flipper Zero USB CDC control COM port (e.g. COM5)")
    src.add_argument(
        "--auto-port",
        action="store_true",
        help="Auto-detect attached Flipper Zero USB CDC control port (0483:5740)",
    )
    ap.add_argument(
        "--bands",
        default=",".join(DEFAULT_BANDS),
        help="Comma-separated passive Sub-GHz bands (default: all 4 bands)",
    )
    ap.add_argument("--repeats", type=int, default=3, help="Sweeps per band for repeatability (default: 3)")
    ap.add_argument(
        "--points-per-band",
        type=int,
        default=3,
        help="Probe frequencies per band when --step-hz is omitted (default: 3)",
    )
    ap.add_argument("--step-hz", type=int, default=None, help="Optional full-band step size in Hz")
    ap.add_argument("--dwell-ms", type=int, default=120, help="Passive RX dwell per point in ms (default: 120)")
    ap.add_argument(
        "--cli-mode",
        choices=("auto", "rx_carrier", "rx"),
        default="auto",
        help="Flipper CLI RX mode: auto (rx_carrier with rx fallback), rx_carrier, or rx",
    )
    ap.add_argument("--device", type=int, choices=(0, 1), default=0, help="CC1101 device: 0=internal, 1=external")
    ap.add_argument("--seed", type=int, default=20261230, help="Deterministic seed for --mock mode")
    ap.add_argument("--out-dir", type=Path, default=None, help="Optional output directory for JSON and Markdown reports")
    ap.add_argument("--json-out", type=Path, default=None, help="Optional JSON report output path")
    ap.add_argument("--md-out", type=Path, default=None, help="Optional Markdown report output path")
    ap.add_argument(
        "--calibration-out",
        type=Path,
        default=None,
        help="Optional calibration JSON output compatible with HardwareResourceModel.from_calibration_json()",
    )
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    use_mock = bool(args.mock)
    port = args.port
    if args.auto_port:
        port = fcli.detect_flipper_control_port()
        if not port:
            print("error: Flipper Zero USB CDC control port (0483:5740) not detected", file=sys.stderr)
            return 2
    if not use_mock and not port:
        print("error: specify --mock, --port <COMx>, or --auto-port", file=sys.stderr)
        return 2

    bands = tuple(b.strip() for b in args.bands.split(",") if b.strip())
    report = run_subghz_passive_test(
        port=port,
        mock=use_mock,
        bands=bands,
        repeats=args.repeats,
        points_per_band=args.points_per_band,
        step_hz=args.step_hz,
        dwell_ms=args.dwell_ms,
        cli_mode=args.cli_mode,
        device=args.device,
        seed=args.seed,
    )

    json_out = args.json_out
    md_out = args.md_out
    if args.out_dir is not None:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        if json_out is None:
            json_out = args.out_dir / "subghz_passive_report.json"
        if md_out is None:
            md_out = args.out_dir / "subghz_passive_report.md"

    if args.calibration_out is not None:
        cal = build_subghz_calibration_dict(report)
        args.calibration_out.parent.mkdir(parents=True, exist_ok=True)
        args.calibration_out.write_text(json.dumps(cal, indent=2) + "\n", encoding="utf-8")

    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if md_out is not None:
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text(render_markdown_summary(report), encoding="utf-8")

    if json_out is None and md_out is None:
        print(json.dumps(report, indent=2))
    return 0 if (report["rx_only_guard_verified"] and report["idle_recovered"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
