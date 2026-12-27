#!/usr/bin/env python3
"""Independent host BLE Central/GATT peer verification driver for FlipperGotchi RC1-1.

LicenseRef-MITNC-1.0. Stdlib-only for offline/mock operation; imports ``bleak``
lazily only when running against a real host BLE adapter. Never records or
prints raw BLE peer MAC addresses in reports.

Verifies the TX-D real bidirectional BLE GATT contract against an ESP32-S3
Peripheral/GATT Server (``UBLE_GATT_SRV``):
  1. Discover S3 GATT Server advertisement by service UUID and/or device name.
  2. Negative auth check: connect WITHOUT pairing/authentication and verify
     unauthenticated Read and Write on the protected ECHO characteristic are
     rejected by ATT security errors (0x05/0x08/0x0f).
  3. Authenticated session: connect + pair/authenticate, read STATUS banner,
     subscribe to ECHO notifications, execute bounded Write -> Notify -> Read
     round-trips with per-message sequence & CRC32 integrity verification.
  4. Clean disconnect confirmation.
  5. Post-stop RF silence confirmation: re-scan after S3 stops advertising to
     confirm the peripheral advertisement is gone.

Usage:
    python -B tools/ble_gatt_peer_test.py --dry-run
    python -B tools/ble_gatt_peer_test.py --mock
    python -B tools/ble_gatt_peer_test.py --name FG-GATT-LAB --rounds 3 --out ble_peer.json
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import sys
import time
import zlib
from collections.abc import Awaitable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol, runtime_checkable

# Default FlipperGotchi Lab GATT Service UUIDs (matches firmware ble_gatt.c).
DEFAULT_DEVICE_NAME = "FG-GATT-LAB"
DEFAULT_SVC_UUID = "f9a00001-4647-4c41-4200-000000000001"
DEFAULT_ECHO_UUID = "f9a00001-4647-4c41-4200-000000000002"
DEFAULT_STATUS_UUID = "f9a00001-4647-4c41-4200-000000000003"
MAX_ECHO_PAYLOAD_BYTES = 64
DEFAULT_RECONNECT_ATTEMPTS = 5
DEFAULT_RECONNECT_SCAN_TIMEOUT_S = 2.0
DEFAULT_RECONNECT_DELAY_S = 0.35

STATUS_PASS = "PASS"
STATUS_FAIL = "FAIL"
STATUS_BLOCKED_NO_PEER = "BLOCKED_NO_PEER"
STATUS_BLOCKED_NO_DEPENDENCY = "BLOCKED_NO_DEPENDENCY"

_AUTH_ERROR_MARKERS = (
    "0x05",
    "0x08",
    "0x0f",
    "insufficient auth",
    "insufficient encrypt",
    "insufficient authorization",
    "access is denied",
    "unauthenticated",
    "authentication",
    "encryption",
    "pairing required",
    "not paired",
    "att error: 5",
    "att error: 8",
    "att error: 15",
)


class BlePeerError(RuntimeError):
    """Base error for BLE peer operations."""


class BleAuthRejectedError(BlePeerError):
    """Raised when the GATT server rejects unauthenticated/unencrypted access."""

    def __init__(self, message: str = "ATT 0x05 Insufficient Authentication", *, att_code: int = 0x05) -> None:
        super().__init__(message)
        self.att_code = att_code


class BleAdapterUnavailableError(BlePeerError):
    """Raised when the host BLE adapter is unavailable, powered off, or missing."""


def is_auth_rejection_error(exc: Exception) -> bool:
    """Return True iff ``exc`` indicates ATT authentication/encryption/authorization rejection."""
    if isinstance(exc, BleAuthRejectedError):
        return True
    msg = str(exc).lower()
    return any(marker in msg for marker in _AUTH_ERROR_MARKERS)


def hash_peer_identifier(address: str, *, salt: str = "fg-ble-session") -> str:
    """Return an irreversible truncated session token; never expose raw MAC addresses."""
    if not address:
        return "none"
    digest = hashlib.sha256(f"{salt}:{address.strip().lower()}".encode("utf-8")).hexdigest()
    return f"peer_{digest[:12]}"


def build_echo_payload(seq: int, nonce: str = "rc1") -> bytes:
    """Build a bounded <=64 B RC1-1 ``FGECHO`` payload with IEEE CRC32 of ``data``."""
    clean_nonce = "".join(ch for ch in nonce if ch.isalnum() or ch in ("-", "_"))[:12] or "rc1"
    data_str = f"{clean_nonce}_{int(seq)}"
    crc = zlib.crc32(data_str.encode("ascii")) & 0xFFFFFFFF
    framed = f"FGECHO seq={int(seq)} crc={crc:08x} data={data_str}".encode("ascii")
    if len(framed) > MAX_ECHO_PAYLOAD_BYTES:
        raise ValueError(f"BLE payload length {len(framed)} exceeds {MAX_ECHO_PAYLOAD_BYTES} B limit")
    return framed


def parse_fgecho_request(raw: bytes) -> tuple[int, str, str] | None:
    """Parse ``FGECHO seq=<u32> crc=<8hex> data=<payload>`` -> ``(seq, crc_hex, data)``."""
    try:
        text = raw.decode("ascii").strip()
    except UnicodeDecodeError:
        return None
    if not text.startswith("FGECHO "):
        return None
    fields: dict[str, str] = {}
    for tok in text.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            fields[k] = v
    if "seq" not in fields or "crc" not in fields or "data" not in fields:
        return None
    try:
        return int(fields["seq"], 10), fields["crc"].lower(), fields["data"]
    except ValueError:
        return None


def build_fgack_reply(seq: int, data: str, rx_count: int) -> bytes:
    """Build RC1-1 ``FGACK seq=<u32> crc=<8hex> rx=<u32> data=<payload>`` reply."""
    crc = zlib.crc32(data.encode("ascii")) & 0xFFFFFFFF
    return f"FGACK seq={int(seq)} crc={crc:08x} rx={int(rx_count)} data={data}".encode("ascii")


def verify_echo_payload(sent: bytes, received: bytes) -> tuple[bool, str]:
    """Verify RC1-1 ``FGECHO`` -> ``FGACK`` reply (seq, data, IEEE CRC32) or exact raw echo."""
    if not received:
        return False, "empty_payload"
    req = parse_fgecho_request(sent)
    if req is not None:
        exp_seq, exp_crc, exp_data = req
        try:
            text = received.decode("ascii").strip()
        except UnicodeDecodeError:
            return False, "non_ascii_reply"
        if text.startswith("FGNACK "):
            return False, f"server_nack({text})"
        if not text.startswith("FGACK "):
            return False, f"expected_FGACK_got({text[:32]})"
        fields: dict[str, str] = {}
        for tok in text.split()[1:]:
            if "=" in tok:
                k, v = tok.split("=", 1)
                fields[k] = v
        if str(fields.get("seq", "")) != str(exp_seq):
            return False, f"seq_mismatch(got={fields.get('seq')},exp={exp_seq})"
        got_data = fields.get("data", "")
        if got_data != exp_data:
            return False, f"data_mismatch(got={got_data!r},exp={exp_data!r})"
        got_crc = fields.get("crc", "").lower()
        calc_crc = f"{zlib.crc32(got_data.encode('ascii')) & 0xFFFFFFFF:08x}"
        if got_crc != exp_crc or got_crc != calc_crc:
            return False, f"crc_mismatch(got={got_crc},exp={exp_crc})"
        return True, "ok"
    if received != sent:
        return False, f"payload_mismatch(sent_len={len(sent)},recv_len={len(received)})"
    return True, "ok"


def check_bleak_available() -> tuple[bool, str]:
    """Check whether ``bleak`` is installed without failing at import time."""
    try:
        import bleak  # type: ignore[import-not-found]

        version = getattr(bleak, "__version__", None)
        if not version:
            try:
                version = importlib.metadata.version("bleak")
            except Exception:
                version = "unknown"
        return True, str(version)
    except ImportError:
        return False, "bleak is not installed; install with `pip install bleak` for live BLE peer tests"


async def _try_unpair_windows_ble(address: str, *, timeout_s: float = 5.0) -> bool:
    """Best-effort Windows WinRT stale-bond cleanup for a BLE peer address.

    S3 disables NimBLE NVS bond persistence (``CONFIG_BT_NIMBLE_NVS_PERSIST=n``),
    so Windows may retain a stale LTK from an earlier run. Unpairing via WinRT
    (or bleak's WinRT backend) before Step 2 and after Step 4 keeps repeat runs
    clean. Gracefully no-ops on non-Windows platforms, invalid addresses,
    already-unpaired devices, or missing backends; never raises.
    """
    if sys.platform != "win32" or not address or not address.strip():
        return False
    clean = address.strip().replace(":", "").replace("-", "")
    try:
        addr_int = int(clean, 16)
    except ValueError:
        return False

    # Fast WinRT path: inspect pairing state first so unpaired devices incur ~0 delay.
    try:
        from winrt.windows.devices.bluetooth import BluetoothLEDevice  # type: ignore[import-not-found]
        from winrt.windows.devices.enumeration import DeviceUnpairingResultStatus  # type: ignore[import-not-found]

        dev = await asyncio.wait_for(
            BluetoothLEDevice.from_bluetooth_address_async(addr_int),
            timeout=timeout_s,
        )
        if dev is None:
            return False
        try:
            info = getattr(dev, "device_information", None)
            pairing = getattr(info, "pairing", None) if info is not None else None
            if pairing is None or not getattr(pairing, "is_paired", False):
                return False
            res = await asyncio.wait_for(pairing.unpair_async(), timeout=timeout_s)
            status = getattr(res, "status", None)
            return status in (
                DeviceUnpairingResultStatus.UNPAIRED,
                DeviceUnpairingResultStatus.ALREADY_UNPAIRED,
            )
        finally:
            close_fn = getattr(dev, "close", None)
            if callable(close_fn):
                close_fn()
    except ImportError:
        pass
    except Exception:
        return False

    # Fallback: BleakClient.unpair() for Windows bleak builds without direct winrt package import.
    try:
        from bleak import BleakClient  # type: ignore[import-not-found]

        client = BleakClient(address, timeout=timeout_s)
        await asyncio.wait_for(client.unpair(), timeout=timeout_s)
        return True
    except Exception:
        return False


@dataclass(frozen=True)
class BleAdvertisement:
    name: str | None
    address: str
    service_uuids: tuple[str, ...] = ()
    rssi: int | None = None


@runtime_checkable
class BlePeerConnection(Protocol):
    async def connect(self, *, pair: bool = False) -> None: ...
    async def pair(self) -> bool: ...
    def is_connected(self) -> bool: ...
    def is_authenticated(self) -> bool: ...
    async def read_gatt_char(self, uuid: str) -> bytes: ...
    async def write_gatt_char(self, uuid: str, data: bytes, *, response: bool = True) -> None: ...
    async def start_notify(self, uuid: str, callback: Callable[[bytes], None]) -> None: ...
    async def stop_notify(self, uuid: str) -> None: ...
    async def disconnect(self) -> None: ...


@runtime_checkable
class BlePeerAdapter(Protocol):
    backend_name: str

    async def discover(
        self,
        timeout_s: float,
        *,
        name: str | None = None,
        service_uuid: str | None = None,
    ) -> list[BleAdvertisement]: ...

    async def open_connection(
        self,
        adv: BleAdvertisement,
        *,
        timeout_s: float = 10.0,
    ) -> BlePeerConnection: ...


def _matches_adv(adv: BleAdvertisement, *, name: str | None, service_uuid: str | None) -> bool:
    name_ok = bool(name and adv.name and adv.name.strip() == name.strip())
    uuid_ok = bool(
        service_uuid
        and any(u.strip().lower() == service_uuid.strip().lower() for u in adv.service_uuids)
    )
    if name and service_uuid:
        return name_ok or uuid_ok
    if name:
        return name_ok
    if service_uuid:
        return uuid_ok
    return True


class _BleakConnectionWrapper:
    """Wraps ``bleak.BleakClient`` into the ``BlePeerConnection`` protocol."""

    def __init__(self, address: str, *, timeout_s: float = 10.0) -> None:
        from bleak import BleakClient  # type: ignore[import-not-found]

        self._client = BleakClient(address, timeout=timeout_s)
        self._authenticated = False

    async def connect(self, *, pair: bool = False) -> None:
        await self._client.connect()
        self._authenticated = False
        if pair:
            self._authenticated = await self.pair()

    async def pair(self) -> bool:
        try:
            res = await self._client.pair()
            self._authenticated = True if res is None else bool(res)
            return self._authenticated
        except NotImplementedError:
            self._authenticated = False
            return False

    def is_connected(self) -> bool:
        return bool(getattr(self._client, "is_connected", False))

    def is_authenticated(self) -> bool:
        return self._authenticated

    async def read_gatt_char(self, uuid: str) -> bytes:
        return bytes(await self._client.read_gatt_char(uuid))

    async def write_gatt_char(self, uuid: str, data: bytes, *, response: bool = True) -> None:
        await self._client.write_gatt_char(uuid, data, response=response)

    async def start_notify(self, uuid: str, callback: Callable[[bytes], None]) -> None:
        def _cb(_sender: Any, payload: bytearray) -> None:
            callback(bytes(payload))

        await self._client.start_notify(uuid, _cb)

    async def stop_notify(self, uuid: str) -> None:
        await self._client.stop_notify(uuid)

    async def disconnect(self) -> None:
        if self.is_connected():
            await self._client.disconnect()
        self._authenticated = False


class BleakBleAdapter:
    """Live BLE Central adapter backed by ``bleak`` (WinRT/CoreBluetooth/BlueZ)."""

    backend_name = "bleak"

    def __init__(self) -> None:
        ok, detail = check_bleak_available()
        if not ok:
            raise BleAdapterUnavailableError(detail)

    async def discover(
        self,
        timeout_s: float,
        *,
        name: str | None = None,
        service_uuid: str | None = None,
    ) -> list[BleAdvertisement]:
        from bleak import BleakScanner  # type: ignore[import-not-found]

        def _to_adv(dev: Any, adv_data: Any) -> BleAdvertisement:
            dev_name = getattr(dev, "name", None)
            if adv_data is not None and not dev_name:
                dev_name = getattr(adv_data, "local_name", None)
            uuids_raw = getattr(adv_data, "service_uuids", None) if adv_data is not None else None
            uuids = tuple(str(u).lower() for u in (uuids_raw or ()))
            rssi = getattr(adv_data, "rssi", None) if adv_data is not None else getattr(dev, "rssi", None)
            return BleAdvertisement(
                name=dev_name,
                address=str(getattr(dev, "address", "")),
                service_uuids=uuids,
                rssi=int(rssi) if rssi is not None else None,
            )

        # Event-driven early-exit scan when targeting a specific peripheral name/UUID:
        # returns immediately upon first match (~0.3-1.5 s instead of burning timeout_s).
        if name or service_uuid:
            matched: list[BleAdvertisement] = []
            found_event = asyncio.Event()
            loop = asyncio.get_running_loop()

            def _on_detect(dev: Any, adv_data: Any) -> None:
                if matched or found_event.is_set():
                    return
                adv = _to_adv(dev, adv_data)
                if _matches_adv(adv, name=name, service_uuid=service_uuid):
                    matched.append(adv)
                    loop.call_soon_threadsafe(found_event.set)

            try:
                async with BleakScanner(detection_callback=_on_detect):
                    try:
                        await asyncio.wait_for(found_event.wait(), timeout=timeout_s)
                    except asyncio.TimeoutError:
                        pass
            except Exception as exc:
                raise BleAdapterUnavailableError(f"BLE discovery failed: {exc}") from exc
            return matched

        try:
            found = await BleakScanner.discover(timeout=timeout_s, return_adv=True)
        except Exception as exc:
            raise BleAdapterUnavailableError(f"BLE discovery failed: {exc}") from exc

        results: list[BleAdvertisement] = []
        if isinstance(found, dict):
            entries = list(found.values())
        else:
            entries = [(dev, None) for dev in found]

        for dev, adv_data in entries:
            adv = _to_adv(dev, adv_data)
            if _matches_adv(adv, name=name, service_uuid=service_uuid):
                results.append(adv)
        return results

    async def unpair(self, address: str) -> bool:
        return await _try_unpair_windows_ble(address)

    async def open_connection(
        self,
        adv: BleAdvertisement,
        *,
        timeout_s: float = 10.0,
    ) -> BlePeerConnection:
        return _BleakConnectionWrapper(adv.address, timeout_s=timeout_s)


class _MockBleConnection:
    """In-memory mock BLE GATT connection for deterministic offline verification."""

    def __init__(self, adapter: MockBleAdapter) -> None:
        self._adapter = adapter
        self._connected = False
        self._authenticated = False
        self._notify_cb: Callable[[bytes], None] | None = None

    async def connect(self, *, pair: bool = False) -> None:
        if not self._adapter.advertising:
            raise BlePeerError("peer_not_advertising")
        if pair and self._adapter._pending_connect_fail:
            self._adapter._pending_connect_fail = False
            raise BlePeerError("transient_reconnect_settle")
        self._connected = True
        self._authenticated = False
        self._adapter.connect_count += 1
        if pair:
            await self.pair()

    async def pair(self) -> bool:
        if not self._connected:
            raise BlePeerError("not_connected")
        if self._adapter.fail_pair:
            self._authenticated = False
            return False
        self._authenticated = True
        self._adapter.auth_connect_count += 1
        return True

    def is_connected(self) -> bool:
        return self._connected

    def is_authenticated(self) -> bool:
        return self._authenticated

    def _require_connected(self) -> None:
        if not self._connected:
            raise BlePeerError("not_connected")

    async def read_gatt_char(self, uuid: str) -> bytes:
        self._require_connected()
        norm = uuid.strip().lower()
        if norm == self._adapter.status_uuid.lower():
            if self._adapter.require_auth_status and not self._authenticated:
                self._adapter.unauth_rejects += 1
                raise BleAuthRejectedError("ATT 0x05 Insufficient Authentication on STATUS read")
            self._adapter.reads += 1
            return self._adapter.status_banner.encode("ascii")
        if norm == self._adapter.echo_uuid.lower():
            if self._adapter.require_auth and not self._authenticated:
                self._adapter.unauth_rejects += 1
                raise BleAuthRejectedError("ATT 0x05 Insufficient Authentication on ECHO read")
            self._adapter.reads += 1
            data = self._adapter.echo_buf
            if self._adapter.corrupt_echo and data:
                mutated = bytearray(data)
                mutated[0] ^= 0x01
                return bytes(mutated)
            return data
        raise BlePeerError(f"unknown_characteristic:{uuid}")

    async def write_gatt_char(self, uuid: str, data: bytes, *, response: bool = True) -> None:
        del response
        self._require_connected()
        norm = uuid.strip().lower()
        if norm != self._adapter.echo_uuid.lower():
            raise BlePeerError(f"characteristic_not_writable:{uuid}")
        if self._adapter.require_auth and not self._authenticated:
            self._adapter.unauth_rejects += 1
            raise BleAuthRejectedError("ATT 0x05 Insufficient Authentication on ECHO write")
        if len(data) > MAX_ECHO_PAYLOAD_BYTES:
            raise BlePeerError("ATT 0x0d Invalid Attribute Value Length")
        self._adapter.writes += 1
        req = parse_fgecho_request(data)
        if req is not None:
            seq, crc_hex, body = req
            calc = f"{zlib.crc32(body.encode('ascii')) & 0xFFFFFFFF:08x}"
            if crc_hex != calc:
                self._adapter.echo_buf = f"FGNACK seq={seq} err=crc".encode("ascii")
            else:
                self._adapter.echo_buf = build_fgack_reply(seq, body, self._adapter.writes)
        else:
            self._adapter.echo_buf = bytes(data)
        if self._notify_cb is not None and not self._adapter.drop_notify:
            payload = self._adapter.echo_buf
            if self._adapter.corrupt_echo and payload:
                mutated = bytearray(payload)
                mutated[-1] ^= 0x01
                payload = bytes(mutated)
            self._adapter.notifies += 1
            self._notify_cb(payload)

    async def start_notify(self, uuid: str, callback: Callable[[bytes], None]) -> None:
        self._require_connected()
        if uuid.strip().lower() != self._adapter.echo_uuid.lower():
            raise BlePeerError(f"notify_unsupported:{uuid}")
        if self._adapter.require_auth and not self._authenticated:
            self._adapter.unauth_rejects += 1
            raise BleAuthRejectedError("ATT 0x05 Insufficient Authentication on CCCD notify")
        self._notify_cb = callback

    async def stop_notify(self, uuid: str) -> None:
        del uuid
        self._notify_cb = None

    async def disconnect(self) -> None:
        self._notify_cb = None
        if not self._adapter.fail_disconnect:
            was_connected = self._connected
            was_authenticated = self._authenticated
            self._connected = False
            self._authenticated = False
            if was_connected:
                self._adapter.disconnect_count += 1
                if not was_authenticated:
                    if not self._adapter.readvertise_after_unauth_disconnect:
                        self._adapter.advertising = False
                    else:
                        self._adapter._pending_readv_misses = self._adapter.readvertise_settle_scans
                        self._adapter._pending_connect_fail = self._adapter.connect_fail_once_after_unauth


class MockBleAdapter:
    """Configurable fake BLE peripheral adapter for unit tests and ``--mock`` mode."""

    backend_name = "mock"

    def __init__(
        self,
        *,
        device_name: str = DEFAULT_DEVICE_NAME,
        address: str = "02:00:00:00:00:01",
        svc_uuid: str = DEFAULT_SVC_UUID,
        echo_uuid: str = DEFAULT_ECHO_UUID,
        status_uuid: str = DEFAULT_STATUS_UUID,
        rssi: int = -48,
        advertising: bool = True,
        require_auth: bool = True,
        require_auth_status: bool = False,
        corrupt_echo: bool = False,
        drop_notify: bool = False,
        fail_pair: bool = False,
        fail_disconnect: bool = False,
        sticky_advertising: bool = False,
        readvertise_after_unauth_disconnect: bool = True,
        readvertise_settle_scans: int = 0,
        connect_fail_once_after_unauth: bool = False,
        status_banner: str = "unified-rc1-1 pwr=-9 sec=enc",
    ) -> None:
        self.device_name = device_name
        self.address = address
        self.svc_uuid = svc_uuid
        self.echo_uuid = echo_uuid
        self.status_uuid = status_uuid
        self.rssi = rssi
        self.advertising = advertising
        self.require_auth = require_auth
        self.require_auth_status = require_auth_status
        self.corrupt_echo = corrupt_echo
        self.drop_notify = drop_notify
        self.fail_pair = fail_pair
        self.fail_disconnect = fail_disconnect
        self.sticky_advertising = sticky_advertising
        self.readvertise_after_unauth_disconnect = readvertise_after_unauth_disconnect
        self.readvertise_settle_scans = max(0, int(readvertise_settle_scans))
        self.connect_fail_once_after_unauth = connect_fail_once_after_unauth
        self.status_banner = status_banner

        self.echo_buf: bytes = b"FG-INIT"
        self.discover_count = 0
        self.unpair_calls = 0
        self._pending_readv_misses = 0
        self._pending_connect_fail = False
        self.connect_count = 0
        self.auth_connect_count = 0
        self.disconnect_count = 0
        self.unauth_rejects = 0
        self.writes = 0
        self.reads = 0
        self.notifies = 0

    def stop_advertising(self) -> None:
        if not self.sticky_advertising:
            self.advertising = False

    async def unpair(self, address: str) -> bool:
        del address
        self.unpair_calls += 1
        return False

    async def discover(
        self,
        timeout_s: float,
        *,
        name: str | None = None,
        service_uuid: str | None = None,
    ) -> list[BleAdvertisement]:
        del timeout_s
        self.discover_count += 1
        if not self.advertising:
            return []
        if self._pending_readv_misses > 0:
            self._pending_readv_misses -= 1
            return []
        adv = BleAdvertisement(
            name=self.device_name,
            address=self.address,
            service_uuids=(self.svc_uuid.lower(),),
            rssi=self.rssi,
        )
        return [adv] if _matches_adv(adv, name=name, service_uuid=service_uuid) else []

    async def open_connection(
        self,
        adv: BleAdvertisement,
        *,
        timeout_s: float = 10.0,
    ) -> BlePeerConnection:
        del adv, timeout_s
        return _MockBleConnection(self)


@dataclass
class BlePeerReport:
    status: str
    passed: bool
    bidirectional_verified: bool
    backend: str
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    detail: str = ""
    discovered: bool = False
    peer_id_hash: str = "none"
    rssi: int | None = None
    connected_count: int = 0
    authenticated: bool = False
    unauth_read_rejected: bool = False
    unauth_write_rejected: bool = False
    status_read_ok: bool = False
    status_banner: str = ""
    rounds_requested: int = 0
    writes_ok: int = 0
    reads_ok: int = 0
    notifies_ok: int = 0
    bytes_tx: int = 0
    bytes_rx: int = 0
    integrity_ok_count: int = 0
    integrity_errors: int = 0
    rtt_ms_min: float | None = None
    rtt_ms_mean: float | None = None
    rtt_ms_max: float | None = None
    reconnect_attempts: int = 0
    clean_disconnect: bool = False
    stop_rescan_checked: bool = False
    rf_stopped_confirmed: bool | None = None

    def to_transcript_line(self) -> str:
        """Emit a single sanitized key=value transcript line for suite grading."""
        stop_val = -1 if self.rf_stopped_confirmed is None else (1 if self.rf_stopped_confirmed else 0)
        return (
            f"BLE_PEER_CHECK status={self.status} ok={1 if self.passed else 0}"
            f" bidi={1 if self.bidirectional_verified else 0} backend={self.backend}"
            f" connected={self.connected_count} auth={1 if self.authenticated else 0}"
            f" unauth_read_rej={1 if self.unauth_read_rejected else 0}"
            f" unauth_write_rej={1 if self.unauth_write_rejected else 0}"
            f" writes={self.writes_ok} reads={self.reads_ok} notifies={self.notifies_ok}"
            f" bytes_tx={self.bytes_tx} bytes_rx={self.bytes_rx}"
            f" integrity_ok={1 if (self.integrity_errors == 0 and self.integrity_ok_count > 0) else 0}"
            f" integrity_errors={self.integrity_errors}"
            f" clean_disconnect={1 if self.clean_disconnect else 0}"
            f" rf_stopped={stop_val}"
        )


def _record(rep: BlePeerReport, name: str, ok: bool, detail: str = "") -> None:
    rep.checks[name] = bool(ok)
    if not ok:
        rep.failures.append(f"{name}: {detail}" if detail else name)


async def run_ble_gatt_peer_test(
    adapter: BlePeerAdapter,
    *,
    device_name: str = DEFAULT_DEVICE_NAME,
    svc_uuid: str = DEFAULT_SVC_UUID,
    echo_uuid: str = DEFAULT_ECHO_UUID,
    status_uuid: str = DEFAULT_STATUS_UUID,
    rounds: int = 3,
    scan_timeout_s: float = 5.0,
    notify_timeout_s: float = 2.0,
    connect_timeout_s: float = 10.0,
    reconnect_attempts: int = DEFAULT_RECONNECT_ATTEMPTS,
    reconnect_scan_timeout_s: float = DEFAULT_RECONNECT_SCAN_TIMEOUT_S,
    reconnect_delay_s: float | None = None,
    check_stop_rescan: bool = True,
    post_stop_delay_s: float = 0.0,
    on_stop_server: Callable[[], None] | None = None,
    unpair_fn: Callable[[str], Awaitable[bool]] | None = None,
) -> BlePeerReport:
    """Execute the full BLE GATT peripheral peer verification workflow."""
    rep = BlePeerReport(
        status=STATUS_FAIL,
        passed=False,
        bidirectional_verified=False,
        backend=adapter.backend_name,
        rounds_requested=rounds,
    )

    async def _best_effort_unpair(addr: str) -> bool:
        try:
            if unpair_fn is not None:
                return bool(await unpair_fn(addr))
            adapter_unpair = getattr(adapter, "unpair", None)
            if callable(adapter_unpair):
                return bool(await adapter_unpair(addr))
            if adapter.backend_name != "mock":
                return await _try_unpair_windows_ble(addr)
        except Exception:
            return False
        return False

    if rounds < 1:
        _record(rep, "valid_rounds", False, f"rounds must be >=1, got {rounds}")
        rep.detail = "invalid_rounds"
        return rep

    # 1. Discover S3 GATT Server advertisement
    try:
        advs = await adapter.discover(scan_timeout_s, name=device_name, service_uuid=svc_uuid)
    except BleAdapterUnavailableError as exc:
        rep.status = STATUS_BLOCKED_NO_PEER
        rep.detail = str(exc)
        _record(rep, "peer_discovered", False, str(exc))
        return rep

    if not advs:
        rep.status = STATUS_BLOCKED_NO_PEER
        rep.detail = f"S3 GATT peripheral ({device_name} / {svc_uuid}) not discovered"
        _record(rep, "peer_discovered", False, rep.detail)
        return rep

    target = advs[0]
    rep.discovered = True
    rep.peer_id_hash = hash_peer_identifier(target.address)
    rep.rssi = target.rssi
    _record(rep, "peer_discovered", True)

    # Best-effort stale Windows WinRT bond cleanup before Step 2 so repeat runs
    # against CONFIG_BT_NIMBLE_NVS_PERSIST=n never trip on a stale cached LTK.
    pre_unpaired = await _best_effort_unpair(target.address)
    if pre_unpaired and adapter.backend_name != "mock":
        await asyncio.sleep(0.25)

    # 2. Unauthenticated rejection test (TX-D negative security check)
    unauth_conn = await adapter.open_connection(target, timeout_s=connect_timeout_s)
    unauth_read_rej = False
    unauth_write_rej = False
    try:
        await unauth_conn.connect(pair=False)
        try:
            await unauth_conn.read_gatt_char(echo_uuid)
            unauth_read_rej = False
        except Exception as exc:
            unauth_read_rej = is_auth_rejection_error(exc)
            if not unauth_read_rej:
                _record(rep, "unauth_read_error_kind", False, f"unexpected error: {exc}")

        probe = build_echo_payload(0, nonce="unauth")
        try:
            await unauth_conn.write_gatt_char(echo_uuid, probe, response=True)
            unauth_write_rej = False
        except Exception as exc:
            unauth_write_rej = is_auth_rejection_error(exc)
            if not unauth_write_rej:
                _record(rep, "unauth_write_error_kind", False, f"unexpected error: {exc}")
    except Exception as exc:
        _record(rep, "unauth_probe_connect", False, f"unauth probe failed: {exc}")
    finally:
        try:
            await unauth_conn.disconnect()
        except Exception:
            pass

    rep.unauth_read_rejected = unauth_read_rej
    rep.unauth_write_rejected = unauth_write_rej
    _record(
        rep,
        "unauth_read_rejected",
        unauth_read_rej,
        "unauthenticated GATT read was NOT rejected with ATT security error",
    )
    _record(
        rep,
        "unauth_write_rejected",
        unauth_write_rej,
        "unauthenticated GATT write was NOT rejected with ATT security error",
    )

    # 3. Authenticated/paired bidirectional Read + Write + Notify exchange.
    # Allow brief Windows WinRT / S3 NimBLE re-advertisement settle delay and
    # retry discovery + connect cleanly after the unauthenticated disconnect.
    eff_reconnect_delay_s = (
        (0.0 if adapter.backend_name == "mock" else DEFAULT_RECONNECT_DELAY_S)
        if reconnect_delay_s is None
        else max(0.0, float(reconnect_delay_s))
    )
    if eff_reconnect_delay_s > 0.0:
        await asyncio.sleep(eff_reconnect_delay_s)

    max_reconnect_attempts = max(1, int(reconnect_attempts))
    per_reconnect_scan_s = min(scan_timeout_s, max(0.5, float(reconnect_scan_timeout_s)))
    auth_conn: BlePeerConnection | None = None
    last_reconnect_err = ""

    for attempt in range(1, max_reconnect_attempts + 1):
        rep.reconnect_attempts = attempt
        re_advs: list[BleAdvertisement] = []
        try:
            re_advs = await adapter.discover(
                per_reconnect_scan_s,
                name=device_name,
                service_uuid=svc_uuid,
            )
        except BleAdapterUnavailableError as exc:
            last_reconnect_err = f"reconnect scan attempt {attempt}/{max_reconnect_attempts} error: {exc}"
        else:
            if not re_advs:
                last_reconnect_err = (
                    f"peripheral ({device_name} / {svc_uuid}) not re-advertised after "
                    f"unauth disconnect (attempt {attempt}/{max_reconnect_attempts})"
                )

        if not re_advs:
            if attempt < max_reconnect_attempts and eff_reconnect_delay_s > 0.0:
                await asyncio.sleep(eff_reconnect_delay_s)
            continue

        auth_target = next(
            (a for a in re_advs if a.address.strip().lower() == target.address.strip().lower()),
            re_advs[0],
        )
        cand_conn = await adapter.open_connection(auth_target, timeout_s=connect_timeout_s)
        try:
            await cand_conn.connect(pair=True)
            auth_conn = cand_conn
            last_reconnect_err = ""
            break
        except Exception as exc:
            last_reconnect_err = f"reconnect attempt {attempt}/{max_reconnect_attempts} failed: {exc}"
            try:
                await cand_conn.disconnect()
            except Exception:
                pass
            if attempt < max_reconnect_attempts and eff_reconnect_delay_s > 0.0:
                await asyncio.sleep(eff_reconnect_delay_s)

    rtts_ms: list[float] = []
    notify_queue: asyncio.Queue[bytes] = asyncio.Queue()
    notify_started = False

    if auth_conn is None:
        _record(
            rep,
            "auth_rediscovered",
            False,
            last_reconnect_err or "failed to rediscover/reconnect after unauth disconnect",
        )
        _record(rep, "auth_connected", False, last_reconnect_err or "failed to connect")
        _record(rep, "auth_paired", False, "pairing/authentication did not succeed")
    else:
        _record(rep, "auth_rediscovered", True)
        try:
            if auth_conn.is_connected():
                rep.connected_count += 1
            rep.authenticated = auth_conn.is_authenticated()
            _record(rep, "auth_connected", rep.connected_count >= 1, "failed to connect")
            _record(rep, "auth_paired", rep.authenticated, "pairing/authentication did not succeed")

            if rep.connected_count >= 1 and rep.authenticated:
                # Read STATUS banner
                try:
                    status_raw = await auth_conn.read_gatt_char(status_uuid)
                    rep.status_banner = status_raw.decode("utf-8", errors="replace").strip()
                    rep.status_read_ok = bool(rep.status_banner)
                except Exception as exc:
                    rep.status_read_ok = False
                    _record(rep, "status_char_read", False, str(exc))
                else:
                    _record(rep, "status_char_read", rep.status_read_ok, "empty STATUS characteristic")

                # Subscribe to ECHO notifications
                def _on_notify(data: bytes) -> None:
                    notify_queue.put_nowait(bytes(data))

                try:
                    await auth_conn.start_notify(echo_uuid, _on_notify)
                    notify_started = True
                    _record(rep, "notify_subscribed", True)
                except Exception as exc:
                    _record(rep, "notify_subscribed", False, str(exc))

                # Bounded Write -> Notify -> Read round trips
                for seq in range(1, rounds + 1):
                    payload = build_echo_payload(seq, nonce=f"r{seq}")
                    t0 = time.monotonic()
                    try:
                        await auth_conn.write_gatt_char(echo_uuid, payload, response=True)
                        rep.writes_ok += 1
                        rep.bytes_tx += len(payload)
                    except Exception as exc:
                        rep.integrity_errors += 1
                        _record(rep, f"round_{seq}_write", False, str(exc))
                        continue

                    if notify_started:
                        try:
                            notified = await asyncio.wait_for(notify_queue.get(), timeout=notify_timeout_s)
                            ok_n, why_n = verify_echo_payload(payload, notified)
                            if ok_n:
                                rep.notifies_ok += 1
                                rep.bytes_rx += len(notified)
                            else:
                                rep.integrity_errors += 1
                                _record(rep, f"round_{seq}_notify_integrity", False, why_n)
                        except asyncio.TimeoutError:
                            rep.integrity_errors += 1
                            _record(rep, f"round_{seq}_notify_timeout", False, "no notification received")

                    try:
                        read_back = await auth_conn.read_gatt_char(echo_uuid)
                        dt_ms = (time.monotonic() - t0) * 1000.0
                        ok_r, why_r = verify_echo_payload(payload, read_back)
                        if ok_r:
                            rep.reads_ok += 1
                            rep.bytes_rx += len(read_back)
                            rep.integrity_ok_count += 1
                            rtts_ms.append(dt_ms)
                        else:
                            rep.integrity_errors += 1
                            _record(rep, f"round_{seq}_read_integrity", False, why_r)
                    except Exception as exc:
                        rep.integrity_errors += 1
                        _record(rep, f"round_{seq}_read", False, str(exc))

                if notify_started:
                    try:
                        await auth_conn.stop_notify(echo_uuid)
                    except Exception:
                        pass
        except Exception as exc:
            _record(rep, "auth_session", False, f"authenticated session error: {exc}")
        finally:
            # 4. Clean disconnect confirmation
            try:
                await auth_conn.disconnect()
            except Exception as exc:
                _record(rep, "disconnect_call", False, str(exc))
            rep.clean_disconnect = not auth_conn.is_connected()

    # Best-effort post-Step-4 Windows WinRT bond cleanup so subsequent runs start fresh.
    await _best_effort_unpair(target.address)

    if rtts_ms:
        rep.rtt_ms_min = round(min(rtts_ms), 3)
        rep.rtt_ms_mean = round(sum(rtts_ms) / len(rtts_ms), 3)
        rep.rtt_ms_max = round(max(rtts_ms), 3)

    _record(
        rep,
        "write_read_notify_rounds_ok",
        rep.writes_ok >= rounds and rep.reads_ok >= rounds and rep.notifies_ok >= rounds,
        f"writes={rep.writes_ok}/{rounds} reads={rep.reads_ok}/{rounds} notifies={rep.notifies_ok}/{rounds}",
    )
    _record(
        rep,
        "payload_integrity_zero_errors",
        rep.integrity_errors == 0 and rep.integrity_ok_count >= rounds,
        f"integrity_ok={rep.integrity_ok_count}/{rounds} errors={rep.integrity_errors}",
    )
    _record(rep, "clean_disconnect", rep.clean_disconnect, "connection remained open after disconnect")

    # 5. Post-stop RF silence confirmation
    if check_stop_rescan:
        rep.stop_rescan_checked = True
        if on_stop_server is not None:
            on_stop_server()
        if post_stop_delay_s > 0.0:
            await asyncio.sleep(post_stop_delay_s)
        try:
            after = await adapter.discover(min(scan_timeout_s, 3.0), name=device_name, service_uuid=svc_uuid)
            rep.rf_stopped_confirmed = len(after) == 0
        except BleAdapterUnavailableError as exc:
            rep.rf_stopped_confirmed = False
            _record(rep, "post_stop_rescan", False, str(exc))
        else:
            _record(
                rep,
                "post_stop_rf_stopped",
                bool(rep.rf_stopped_confirmed),
                f"peripheral still advertising after stop (matches={len(after)})",
            )

    rep.passed = bool(rep.checks) and all(rep.checks.values())
    rep.bidirectional_verified = (
        rep.passed
        and rep.connected_count >= 1
        and rep.authenticated
        and rep.unauth_read_rejected
        and rep.unauth_write_rejected
        and rep.writes_ok >= rounds
        and rep.reads_ok >= rounds
        and rep.notifies_ok >= rounds
        and rep.integrity_errors == 0
        and rep.clean_disconnect
        and (not check_stop_rescan or bool(rep.rf_stopped_confirmed))
    )
    rep.status = STATUS_PASS if rep.passed else STATUS_FAIL
    rep.detail = "ok" if rep.passed else "; ".join(rep.failures)
    return rep


def run_ble_gatt_peer_test_sync(adapter: BlePeerAdapter, **kwargs: Any) -> BlePeerReport:
    """Synchronous convenience wrapper around ``run_ble_gatt_peer_test``."""
    return asyncio.run(run_ble_gatt_peer_test(adapter, **kwargs))


def run_live_ble_peer_test(**kwargs: Any) -> BlePeerReport:
    """Run against the real host BLE adapter via ``bleak``, reporting missing dependency cleanly."""
    ok, detail = check_bleak_available()
    if not ok:
        rep = BlePeerReport(
            status=STATUS_BLOCKED_NO_DEPENDENCY,
            passed=False,
            bidirectional_verified=False,
            backend="bleak",
            detail=detail,
            rounds_requested=int(kwargs.get("rounds", 3)),
        )
        _record(rep, "bleak_installed", False, detail)
        return rep
    adapter = BleakBleAdapter()
    return run_ble_gatt_peer_test_sync(adapter, **kwargs)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--name", default=DEFAULT_DEVICE_NAME, help="Target S3 BLE advertisement name")
    ap.add_argument("--svc-uuid", default=DEFAULT_SVC_UUID, help="Target GATT service UUID")
    ap.add_argument("--echo-uuid", default=DEFAULT_ECHO_UUID, help="Target GATT ECHO characteristic UUID")
    ap.add_argument("--status-uuid", default=DEFAULT_STATUS_UUID, help="Target GATT STATUS characteristic UUID")
    ap.add_argument("--rounds", type=int, default=3, help="Number of bounded Write/Notify/Read rounds")
    ap.add_argument("--scan-timeout", type=float, default=5.0, help="Discovery timeout in seconds")
    ap.add_argument("--notify-timeout", type=float, default=2.0, help="Per-round Notify timeout in seconds")
    ap.add_argument(
        "--reconnect-attempts",
        type=int,
        default=DEFAULT_RECONNECT_ATTEMPTS,
        help=f"Step 3 reconnect scan/connect retry count after unauth disconnect (default: {DEFAULT_RECONNECT_ATTEMPTS})",
    )
    ap.add_argument(
        "--reconnect-scan-timeout",
        type=float,
        default=DEFAULT_RECONNECT_SCAN_TIMEOUT_S,
        help=f"Per-attempt Step 3 reconnect scan timeout in seconds (default: {DEFAULT_RECONNECT_SCAN_TIMEOUT_S})",
    )
    ap.add_argument(
        "--reconnect-delay",
        type=float,
        default=None,
        help="Optional settle/retry delay in seconds before/between Step 3 reconnect scans (default: 0.35s live, 0.0s mock)",
    )
    ap.add_argument("--post-stop-wait", type=float, default=0.0, help="Seconds to wait before post-stop re-scan")
    ap.add_argument("--skip-stop-rescan", action="store_true", help="Skip post-stop advertising silence re-scan")
    ap.add_argument("--mock", action="store_true", help="Run against in-memory MockBleAdapter (no hardware)")
    ap.add_argument("--dry-run", action="store_true", help="Print plan and bleak availability, then exit 0")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.dry_run:
        ok, info = check_bleak_available()
        print(f"[dry-run] BLE GATT peer driver (name={args.name}, svc={args.svc_uuid}, rounds={args.rounds})")
        print(f"[dry-run] bleak available: {ok} ({info})")
        print("[dry-run] Steps: discover -> unauth read/write reject -> paired read/write/notify + CRC -> disconnect -> post-stop rescan")
        return 0

    if args.mock:
        mock = MockBleAdapter(
            device_name=args.name,
            svc_uuid=args.svc_uuid,
            echo_uuid=args.echo_uuid,
            status_uuid=args.status_uuid,
        )
        rep = run_ble_gatt_peer_test_sync(
            mock,
            device_name=args.name,
            svc_uuid=args.svc_uuid,
            echo_uuid=args.echo_uuid,
            status_uuid=args.status_uuid,
            rounds=args.rounds,
            scan_timeout_s=args.scan_timeout,
            notify_timeout_s=args.notify_timeout,
            reconnect_attempts=args.reconnect_attempts,
            reconnect_scan_timeout_s=args.reconnect_scan_timeout,
            reconnect_delay_s=args.reconnect_delay,
            check_stop_rescan=not args.skip_stop_rescan,
            post_stop_delay_s=args.post_stop_wait,
            on_stop_server=mock.stop_advertising,
        )
    else:
        rep = run_live_ble_peer_test(
            device_name=args.name,
            svc_uuid=args.svc_uuid,
            echo_uuid=args.echo_uuid,
            status_uuid=args.status_uuid,
            rounds=args.rounds,
            scan_timeout_s=args.scan_timeout,
            notify_timeout_s=args.notify_timeout,
            reconnect_attempts=args.reconnect_attempts,
            reconnect_scan_timeout_s=args.reconnect_scan_timeout,
            reconnect_delay_s=args.reconnect_delay,
            check_stop_rescan=not args.skip_stop_rescan,
            post_stop_delay_s=args.post_stop_wait,
        )

    payload = json.dumps(asdict(rep), indent=2) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload, encoding="utf-8")
    print(payload, end="")
    return 0 if rep.passed else (2 if rep.status.startswith("BLOCKED_") else 1)


if __name__ == "__main__":
    raise SystemExit(main())
