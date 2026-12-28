#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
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
    python -B tools/ble_gatt_peer_test.py serve-peripheral --duration-s 30 --out ble_periph.json
    python -B tools/ble_gatt_peer_test.py serve-peripheral --mock --out ble_periph.json
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import sys
import threading
import time
import uuid as uuid_mod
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
DEFAULT_PERIPHERAL_STATUS_BANNER = "host-winrt-periph sec=enc"
DEFAULT_PERIPHERAL_DURATION_S = 30.0
MAX_ECHO_PAYLOAD_BYTES = 64
DEFAULT_DISCOVERY_ATTEMPTS = 3
DEFAULT_DISCOVERY_RETRY_DELAY_S = 0.35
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
        initial_discover_misses: int = 0,
        initial_discover_errors: int = 0,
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
        self._pending_initial_misses = max(0, int(initial_discover_misses))
        self._pending_initial_errors = max(0, int(initial_discover_errors))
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
        if self._pending_initial_errors > 0:
            self._pending_initial_errors -= 1
            raise BleAdapterUnavailableError("transient_initial_discovery_error")
        if not self.advertising:
            return []
        if self._pending_initial_misses > 0:
            self._pending_initial_misses -= 1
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
    discovery_attempts: int = 0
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
    discovery_attempts: int = DEFAULT_DISCOVERY_ATTEMPTS,
    discovery_retry_delay_s: float | None = None,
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

    # 1. Discover S3 GATT Server advertisement with bounded retry loop so
    # transient bleak/WinRT scan-window misses recover automatically without
    # weakening any subsequent unauth-rejection, pairing, or CRC32 checks.
    max_disc_attempts = max(1, int(discovery_attempts))
    eff_disc_delay_s = (
        (0.0 if adapter.backend_name == "mock" else DEFAULT_DISCOVERY_RETRY_DELAY_S)
        if discovery_retry_delay_s is None
        else max(0.0, float(discovery_retry_delay_s))
    )
    advs: list[BleAdvertisement] = []
    last_disc_exc: BleAdapterUnavailableError | None = None
    for attempt in range(1, max_disc_attempts + 1):
        rep.discovery_attempts = attempt
        try:
            advs = await adapter.discover(scan_timeout_s, name=device_name, service_uuid=svc_uuid)
            last_disc_exc = None
        except BleAdapterUnavailableError as exc:
            last_disc_exc = exc
            advs = []
        if advs:
            break
        if attempt < max_disc_attempts and eff_disc_delay_s > 0.0:
            await asyncio.sleep(eff_disc_delay_s)

    if not advs:
        rep.status = STATUS_BLOCKED_NO_PEER
        if last_disc_exc is not None:
            rep.detail = str(last_disc_exc)
        else:
            rep.detail = (
                f"S3 GATT peripheral ({device_name} / {svc_uuid}) not discovered "
                f"after {max_disc_attempts} attempt(s)"
            )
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


# ---------------------------------------------------------------------------
# Reusable Windows WinRT BLE GATT Peripheral Mode (`serve-peripheral`)
# ---------------------------------------------------------------------------


def check_winrt_peripheral_available() -> tuple[bool, str]:
    """Check whether Windows WinRT GATT Peripheral bindings are importable."""
    if sys.platform != "win32":
        return False, "WinRT GattServiceProvider is only available on Windows (win32)"
    try:
        from winrt.windows.devices.bluetooth import genericattributeprofile as gatt  # type: ignore[import-not-found]
        from winrt.windows.storage import streams  # type: ignore[import-not-found]

        if not hasattr(gatt, "GattServiceProvider") or not hasattr(streams, "DataWriter"):
            return False, "winrt GATT/streams classes missing GattServiceProvider or DataWriter"
        return True, "winrt.GattServiceProvider"
    except ImportError as exc:
        return (
            False,
            f"WinRT GATT peripheral modules unavailable ({exc}); install winrt-Windows.Devices.Bluetooth.GenericAttributeProfile and winrt-Windows.Storage.Streams",
        )


class BlePeripheralHandler:
    """Thread-safe FlipperGotchi Lab GATT Peripheral state & ``FGECHO``/``FGACK`` engine.

    Shared by both ``WinRtBlePeripheralAdapter`` and ``MockBlePeripheralAdapter``.
    Never stores or logs raw private BLE MAC addresses.
    """

    def __init__(
        self,
        *,
        status_banner: str = DEFAULT_PERIPHERAL_STATUS_BANNER,
        on_exchange: Callable[[], None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self.status_banner = status_banner
        self._on_exchange = on_exchange
        self._echo_value: bytes = b"FG-INIT"
        self.writes: int = 0
        self.reads: int = 0
        self.echo_reads: int = 0
        self.status_reads: int = 0
        self.notifies: int = 0
        self.crc_err: int = 0
        self.rx_bytes: int = 0
        self.tx_bytes: int = 0
        self.valid_fgecho_count: int = 0
        self.subscribed_clients: int = 0
        self.subscribed_clients_peak: int = 0

    def handle_echo_write(self, raw: bytes) -> tuple[bytes, bool, str]:
        """Validate ``FGECHO`` IEEE CRC32, update Read value, and return ``(reply, ok, reason)``."""
        with self._lock:
            if len(raw) > MAX_ECHO_PAYLOAD_BYTES:
                self.writes += 1
                self.rx_bytes += len(raw)
                self.crc_err += 1
                reply = b"FGNACK seq=0 err=len"
                self._echo_value = reply
                return reply, False, "invalid_len"

            self.writes += 1
            self.rx_bytes += len(raw)
            req = parse_fgecho_request(raw)
            if req is None:
                self.crc_err += 1
                reply = b"FGNACK seq=0 err=fmt"
                self._echo_value = reply
                return reply, False, "invalid_format"

            seq, crc_hex, body = req
            calc = f"{zlib.crc32(body.encode('ascii')) & 0xFFFFFFFF:08x}"
            if crc_hex != calc:
                self.crc_err += 1
                reply = f"FGNACK seq={seq} err=crc".encode("ascii")
                self._echo_value = reply
                return reply, False, "crc_mismatch"

            reply = build_fgack_reply(seq, body, self.writes)
            self._echo_value = reply
            self.valid_fgecho_count += 1
            return reply, True, "ok"

    def handle_echo_read(self) -> bytes:
        """Return current ECHO characteristic value and increment read counters."""
        notify_cb = None
        with self._lock:
            val = self._echo_value
            self.reads += 1
            self.echo_reads += 1
            self.tx_bytes += len(val)
            if self.valid_fgecho_count >= 1 and self._on_exchange is not None:
                notify_cb = self._on_exchange
        if notify_cb is not None:
            notify_cb()
        return val

    def handle_status_read(self) -> bytes:
        """Return STATUS banner value and increment read counters."""
        with self._lock:
            val = self.status_banner.encode("ascii")
            self.reads += 1
            self.status_reads += 1
            self.tx_bytes += len(val)
            return val

    def record_notify_sent(self, payload: bytes, *, count: int = 1) -> None:
        if count <= 0:
            return
        notify_cb = None
        with self._lock:
            self.notifies += int(count)
            self.tx_bytes += len(payload) * int(count)
            if self.valid_fgecho_count >= 1 and self._on_exchange is not None:
                notify_cb = self._on_exchange
        if notify_cb is not None:
            notify_cb()

    def update_subscribed_clients(self, count: int) -> None:
        with self._lock:
            self.subscribed_clients = max(0, int(count))
            self.subscribed_clients_peak = max(self.subscribed_clients_peak, self.subscribed_clients)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            integrity_ok = (
                self.valid_fgecho_count >= 1
                and self.crc_err == 0
                and (self.echo_reads >= 1 or self.notifies >= 1)
            )
            return {
                "writes": self.writes,
                "reads": self.reads,
                "echo_reads": self.echo_reads,
                "status_reads": self.status_reads,
                "notifies": self.notifies,
                "crc_err": self.crc_err,
                "rx_bytes": self.rx_bytes,
                "tx_bytes": self.tx_bytes,
                "valid_fgecho_count": self.valid_fgecho_count,
                "subscribed_clients": self.subscribed_clients,
                "subscribed_clients_peak": self.subscribed_clients_peak,
                "integrity_ok": integrity_ok,
            }


@runtime_checkable
class BlePeripheralAdapter(Protocol):
    backend_name: str

    async def start(
        self,
        *,
        svc_uuid: str,
        echo_uuid: str,
        status_uuid: str,
        handler: BlePeripheralHandler,
        require_encryption: bool = True,
    ) -> dict[str, Any]: ...

    async def stop(self) -> dict[str, Any]: ...

    def is_advertising(self) -> bool: ...


class WinRtBlePeripheralAdapter:
    """Windows WinRT ``GattServiceProvider`` BLE GATT Peripheral adapter.

    Lazily imports ``winrt`` modules inside ``start()`` so importing this file
    remains 100% stdlib-only and cross-platform on Linux/macOS CI.
    Advertises connectable + discoverable with our 128-bit Service UUID so S3
    ``UBLE_GATT_CLI svc=1 auth=enc`` discovers the live WinRT RPA cleanly.
    """

    backend_name = "winrt"

    def __init__(
        self,
        *,
        adv_start_timeout_s: float = 1.5,
        adv_poll_interval_s: float = 0.02,
    ) -> None:
        self._provider: Any = None
        self._echo_char: Any = None
        self._status_char: Any = None
        self._tokens: list[tuple[Any, str, Any]] = []
        self._advertising = False
        self._adv_status_name = "CREATED"
        self._adv_start_timeout_s = max(0.0, float(adv_start_timeout_s))
        self._adv_poll_interval_s = max(0.005, float(adv_poll_interval_s))

    def is_advertising(self) -> bool:
        return self._advertising

    async def start(
        self,
        *,
        svc_uuid: str,
        echo_uuid: str,
        status_uuid: str,
        handler: BlePeripheralHandler,
        require_encryption: bool = True,
    ) -> dict[str, Any]:
        ok_avail, detail = check_winrt_peripheral_available()
        if not ok_avail:
            raise BleAdapterUnavailableError(detail)

        from winrt.windows.devices.bluetooth import BluetoothAdapter, BluetoothError  # type: ignore[import-not-found]
        from winrt.windows.devices.bluetooth import genericattributeprofile as gatt  # type: ignore[import-not-found]
        from winrt.windows.storage import streams  # type: ignore[import-not-found]

        adapter = await BluetoothAdapter.get_default_async()
        if adapter is None:
            raise BleAdapterUnavailableError("No default Windows Bluetooth adapter available")
        if not getattr(adapter, "is_low_energy_supported", False):
            raise BleAdapterUnavailableError("Windows Bluetooth adapter does not support BLE")
        if not getattr(adapter, "is_peripheral_role_supported", False):
            raise BleAdapterUnavailableError("Windows Bluetooth adapter does not support BLE Peripheral role")

        prov_res = await gatt.GattServiceProvider.create_async(uuid_mod.UUID(svc_uuid))
        if prov_res is None or prov_res.error != BluetoothError.SUCCESS or prov_res.service_provider is None:
            err_val = getattr(prov_res, "error", "unknown")
            raise BleAdapterUnavailableError(f"GattServiceProvider.create_async failed: error={err_val}")

        provider = prov_res.service_provider
        service = provider.service
        prot = (
            gatt.GattProtectionLevel.ENCRYPTION_REQUIRED
            if require_encryption
            else gatt.GattProtectionLevel.PLAIN
        )

        # ECHO characteristic: Read + Write + Notify, ENCRYPTION_REQUIRED by default.
        echo_params = gatt.GattLocalCharacteristicParameters()
        echo_params.characteristic_properties = (
            gatt.GattCharacteristicProperties.READ
            | gatt.GattCharacteristicProperties.WRITE
            | gatt.GattCharacteristicProperties.NOTIFY
        )
        echo_params.read_protection_level = prot
        echo_params.write_protection_level = prot
        echo_params.user_description = "FlipperGotchi ECHO"

        echo_res = await service.create_characteristic_async(uuid_mod.UUID(echo_uuid), echo_params)
        if echo_res is None or echo_res.error != BluetoothError.SUCCESS or echo_res.characteristic is None:
            raise BlePeerError(f"Failed to create ECHO characteristic: error={getattr(echo_res, 'error', 'unknown')}")
        echo_char = echo_res.characteristic

        # STATUS characteristic: Read, ENCRYPTION_REQUIRED by default.
        status_params = gatt.GattLocalCharacteristicParameters()
        status_params.characteristic_properties = gatt.GattCharacteristicProperties.READ
        status_params.read_protection_level = prot
        status_params.user_description = "FlipperGotchi STATUS"

        status_res = await service.create_characteristic_async(uuid_mod.UUID(status_uuid), status_params)
        if status_res is None or status_res.error != BluetoothError.SUCCESS or status_res.characteristic is None:
            raise BlePeerError(f"Failed to create STATUS characteristic: error={getattr(status_res, 'error', 'unknown')}")
        status_char = status_res.characteristic

        loop = asyncio.get_running_loop()

        def _bytes_to_ibuffer(data: bytes) -> Any:
            writer = streams.DataWriter()
            if data:
                writer.write_bytes(data)
            return writer.detach_buffer()

        def _ibuffer_to_bytes(buf: Any) -> bytes:
            reader = streams.DataReader.from_buffer(buf)
            length = int(getattr(reader, "unconsumed_buffer_length", 0) or 0)
            if length <= 0:
                return b""
            raw = bytearray(length)
            reader.read_bytes(raw)
            return bytes(raw)

        async def _handle_echo_read(args: Any, deferral: Any) -> None:
            try:
                req = await args.get_request_async()
                if req is None:
                    return
                payload = handler.handle_echo_read()
                req.respond_with_value(_bytes_to_ibuffer(payload))
            except Exception:
                pass
            finally:
                try:
                    deferral.complete()
                except Exception:
                    pass

        async def _handle_echo_write(args: Any, deferral: Any) -> None:
            try:
                req = await args.get_request_async()
                if req is None:
                    return
                raw_bytes = _ibuffer_to_bytes(req.value)
                reply, _ok_echo, why = handler.handle_echo_write(raw_bytes)
                if getattr(req, "option", None) == gatt.GattWriteOption.WRITE_WITH_RESPONSE:
                    if why == "invalid_len":
                        req.respond_with_protocol_error(0x0D)
                    else:
                        req.respond()
                subs = list(getattr(echo_char, "subscribed_clients", []) or [])
                if subs:
                    notify_results = await echo_char.notify_value_async(_bytes_to_ibuffer(reply))
                    sent_ok = 0
                    for nr in (notify_results or ()):
                        if getattr(nr, "status", None) == gatt.GattCommunicationStatus.SUCCESS:
                            sent_ok += 1
                    if sent_ok > 0:
                        handler.record_notify_sent(reply, count=sent_ok)
            except Exception:
                pass
            finally:
                try:
                    deferral.complete()
                except Exception:
                    pass

        async def _handle_status_read(args: Any, deferral: Any) -> None:
            try:
                req = await args.get_request_async()
                if req is None:
                    return
                payload = handler.handle_status_read()
                req.respond_with_value(_bytes_to_ibuffer(payload))
            except Exception:
                pass
            finally:
                try:
                    deferral.complete()
                except Exception:
                    pass

        def _on_echo_read(_sender: Any, args: Any) -> None:
            deferral = args.get_deferral()
            asyncio.run_coroutine_threadsafe(_handle_echo_read(args, deferral), loop)

        def _on_echo_write(_sender: Any, args: Any) -> None:
            deferral = args.get_deferral()
            asyncio.run_coroutine_threadsafe(_handle_echo_write(args, deferral), loop)

        def _on_status_read(_sender: Any, args: Any) -> None:
            deferral = args.get_deferral()
            asyncio.run_coroutine_threadsafe(_handle_status_read(args, deferral), loop)

        def _on_subscribed_changed(sender: Any, _args: Any) -> None:
            try:
                subs = list(getattr(sender, "subscribed_clients", []) or [])
                handler.update_subscribed_clients(len(subs))
            except Exception:
                pass

        self._tokens = [
            (echo_char, "remove_read_requested", echo_char.add_read_requested(_on_echo_read)),
            (echo_char, "remove_write_requested", echo_char.add_write_requested(_on_echo_write)),
            (echo_char, "remove_subscribed_clients_changed", echo_char.add_subscribed_clients_changed(_on_subscribed_changed)),
            (status_char, "remove_read_requested", status_char.add_read_requested(_on_status_read)),
        ]
        self._provider = provider
        self._echo_char = echo_char
        self._status_char = status_char

        started_vals = (
            gatt.GattServiceProviderAdvertisementStatus.STARTED,
            getattr(
                gatt.GattServiceProviderAdvertisementStatus,
                "STARTED_WITHOUT_ALL_ADVERTISEMENT_DATA",
                gatt.GattServiceProviderAdvertisementStatus.STARTED,
            ),
        )
        adv_started_ev = asyncio.Event()
        latest_adv_status: list[Any] = [None]
        add_status_changed = getattr(provider, "add_advertisement_status_changed", None)
        if callable(add_status_changed):
            def _on_adv_status_changed(sender: Any, args: Any) -> None:
                try:
                    st = getattr(args, "status", None)
                    if st is None:
                        st = getattr(sender, "advertisement_status", None)
                    latest_adv_status[0] = st
                    if st in started_vals:
                        loop.call_soon_threadsafe(adv_started_ev.set)
                except Exception:
                    pass

            try:
                adv_tok = add_status_changed(_on_adv_status_changed)
                self._tokens.append((provider, "remove_advertisement_status_changed", adv_tok))
            except Exception:
                pass

        adv_params = gatt.GattServiceProviderAdvertisingParameters()
        adv_params.is_connectable = True
        adv_params.is_discoverable = True
        provider.start_advertising_with_parameters(adv_params)

        # Win11 WinRT GattServiceProvider frequently reports transient ABORTED/CREATED
        # immediately (0 ms) after start_advertising_with_parameters() before firing
        # advertisement_status_changed -> STARTED (~50-150 ms later). Wait boundedly
        # for STARTED via event/poll before declaring start failure.
        adv_status = latest_adv_status[0] if latest_adv_status[0] in started_vals else getattr(provider, "advertisement_status", None)
        deadline = time.monotonic() + self._adv_start_timeout_s
        while adv_status not in started_vals:
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                break
            try:
                await asyncio.wait_for(adv_started_ev.wait(), timeout=min(self._adv_poll_interval_s, rem))
            except asyncio.TimeoutError:
                pass
            if latest_adv_status[0] in started_vals:
                adv_status = latest_adv_status[0]
                break
            adv_status = getattr(provider, "advertisement_status", None)

        self._adv_status_name = getattr(adv_status, "name", str(adv_status))
        self._advertising = adv_status in started_vals
        if not self._advertising:
            failed_status = self._adv_status_name
            await self.stop()
            raise BlePeerError(f"GattServiceProvider advertising did not start (status={failed_status})")

        return {
            "advertising_started": True,
            "advertisement_status": self._adv_status_name,
            "protection_level": "ENCRYPTION_REQUIRED" if require_encryption else "PLAIN",
        }

    async def stop(self) -> dict[str, Any]:
        for obj, rem_name, tok in self._tokens:
            try:
                rem_fn = getattr(obj, rem_name, None)
                if callable(rem_fn):
                    rem_fn(tok)
            except Exception:
                pass
        self._tokens = []

        stopped = True
        status_name = "STOPPED"
        if self._provider is not None:
            try:
                self._provider.stop_advertising()
                st = getattr(self._provider, "advertisement_status", None)
                status_name = getattr(st, "name", str(st))
                # GattServiceProviderAdvertisementStatus.STOPPED == 1 or CREATED == 0
                stopped = status_name in ("STOPPED", "CREATED", "1", "0")
            except Exception:
                stopped = False
        self._provider = None
        self._echo_char = None
        self._status_char = None
        self._advertising = False
        self._adv_status_name = status_name
        return {"advertising_stopped": stopped, "advertisement_status": status_name}


class MockBlePeripheralAdapter:
    """In-memory mock ``BlePeripheralAdapter`` for cross-platform ``unittest`` and ``--mock``."""

    backend_name = "mock"

    def __init__(
        self,
        *,
        fail_start: bool = False,
        fail_stop: bool = False,
        require_encryption_enforced: bool = True,
        auto_client_rounds: int = 0,
        corrupt_client_crc: bool = False,
    ) -> None:
        self.fail_start = fail_start
        self.fail_stop = fail_stop
        self.require_encryption_enforced = require_encryption_enforced
        self.auto_client_rounds = max(0, int(auto_client_rounds))
        self.corrupt_client_crc = corrupt_client_crc

        self.svc_uuid: str = ""
        self.echo_uuid: str = ""
        self.status_uuid: str = ""
        self.require_encryption: bool = True
        self.handler: BlePeripheralHandler | None = None
        self.advertising: bool = False
        self.start_calls: int = 0
        self.stop_calls: int = 0
        self.last_notified: list[bytes] = []

    def is_advertising(self) -> bool:
        return self.advertising

    async def start(
        self,
        *,
        svc_uuid: str,
        echo_uuid: str,
        status_uuid: str,
        handler: BlePeripheralHandler,
        require_encryption: bool = True,
    ) -> dict[str, Any]:
        self.start_calls += 1
        if self.fail_start:
            raise BlePeerError("mock_peripheral_start_failed")
        self.svc_uuid = svc_uuid
        self.echo_uuid = echo_uuid
        self.status_uuid = status_uuid
        self.require_encryption = require_encryption
        self.handler = handler
        self.advertising = True

        if self.auto_client_rounds > 0:
            self.simulate_subscribe(1)
            self.simulate_status_read(encrypted=True)
            for seq in range(1, self.auto_client_rounds + 1):
                if self.corrupt_client_crc:
                    payload = f"FGECHO seq={seq} crc=deadbeef data=cli_{seq}".encode("ascii")
                else:
                    payload = build_echo_payload(seq, nonce="cli")
                self.simulate_write(payload, encrypted=True)
                self.simulate_read(encrypted=True)

        return {
            "advertising_started": True,
            "advertisement_status": "STARTED",
            "protection_level": "ENCRYPTION_REQUIRED" if require_encryption else "PLAIN",
        }

    async def stop(self) -> dict[str, Any]:
        self.stop_calls += 1
        if self.fail_stop:
            return {"advertising_stopped": False, "advertisement_status": "STARTED"}
        self.advertising = False
        return {"advertising_stopped": True, "advertisement_status": "STOPPED"}

    def simulate_subscribe(self, count: int) -> None:
        if self.handler is not None:
            self.handler.update_subscribed_clients(count)

    def simulate_write(self, payload: bytes, *, encrypted: bool = True) -> tuple[bytes, bool, str]:
        if not self.advertising or self.handler is None:
            raise BlePeerError("peripheral_not_advertising")
        if self.require_encryption and self.require_encryption_enforced and not encrypted:
            raise BleAuthRejectedError("ATT 0x05 Insufficient Authentication on peripheral ECHO write")
        reply, ok_echo, why = self.handler.handle_echo_write(payload)
        if self.handler.subscribed_clients > 0:
            self.last_notified.append(reply)
            self.handler.record_notify_sent(reply, count=self.handler.subscribed_clients)
        return reply, ok_echo, why

    def simulate_read(self, *, encrypted: bool = True) -> bytes:
        if not self.advertising or self.handler is None:
            raise BlePeerError("peripheral_not_advertising")
        if self.require_encryption and self.require_encryption_enforced and not encrypted:
            raise BleAuthRejectedError("ATT 0x05 Insufficient Authentication on peripheral ECHO read")
        return self.handler.handle_echo_read()

    def simulate_status_read(self, *, encrypted: bool = True) -> bytes:
        if not self.advertising or self.handler is None:
            raise BlePeerError("peripheral_not_advertising")
        if self.require_encryption and self.require_encryption_enforced and not encrypted:
            raise BleAuthRejectedError("ATT 0x05 Insufficient Authentication on peripheral STATUS read")
        return self.handler.handle_status_read()


@dataclass
class BlePeripheralReport:
    status: str
    passed: bool
    backend: str
    svc_uuid: str = DEFAULT_SVC_UUID
    echo_uuid: str = DEFAULT_ECHO_UUID
    status_uuid: str = DEFAULT_STATUS_UUID
    protection_level: str = "ENCRYPTION_REQUIRED"
    status_banner: str = DEFAULT_PERIPHERAL_STATUS_BANNER
    advertising_started: bool = False
    advertising_stopped: bool = False
    advertisement_status: str = "CREATED"
    writes: int = 0
    reads: int = 0
    echo_reads: int = 0
    status_reads: int = 0
    notifies: int = 0
    rx_bytes: int = 0
    tx_bytes: int = 0
    crc_err: int = 0
    valid_fgecho_count: int = 0
    subscribed_clients_peak: int = 0
    integrity_ok: bool = False
    elapsed_s: float = 0.0
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    detail: str = ""

    def to_transcript_line(self) -> str:
        return (
            f"BLE_PERIPH_CHECK status={self.status} ok={1 if self.passed else 0}"
            f" backend={self.backend}"
            f" adv_started={1 if self.advertising_started else 0}"
            f" adv_stopped={1 if self.advertising_stopped else 0}"
            f" writes={self.writes} reads={self.reads} notifies={self.notifies}"
            f" rx_bytes={self.rx_bytes} tx_bytes={self.tx_bytes}"
            f" crc_err={self.crc_err} integrity_ok={1 if self.integrity_ok else 0}"
        )


def _record_periph(rep: BlePeripheralReport, name: str, ok: bool, detail: str = "") -> None:
    rep.checks[name] = bool(ok)
    if not ok:
        rep.failures.append(f"{name}: {detail}" if detail else name)


async def run_ble_gatt_peripheral(
    adapter: BlePeripheralAdapter,
    *,
    svc_uuid: str = DEFAULT_SVC_UUID,
    echo_uuid: str = DEFAULT_ECHO_UUID,
    status_uuid: str = DEFAULT_STATUS_UUID,
    status_banner: str = DEFAULT_PERIPHERAL_STATUS_BANNER,
    require_encryption: bool = True,
    duration_s: float = DEFAULT_PERIPHERAL_DURATION_S,
    expect_rounds: int = 1,
    stop_after_rounds: int | None = None,
    ready_event: threading.Event | None = None,
    stop_event: threading.Event | None = None,
    poll_interval_s: float = 0.05,
) -> BlePeripheralReport:
    """Serve FlipperGotchi Lab BLE GATT Peripheral until stop/rounds/duration and return JSON metrics."""
    rep = BlePeripheralReport(
        status=STATUS_FAIL,
        passed=False,
        backend=adapter.backend_name,
        svc_uuid=svc_uuid,
        echo_uuid=echo_uuid,
        status_uuid=status_uuid,
        protection_level="ENCRYPTION_REQUIRED" if require_encryption else "PLAIN",
        status_banner=status_banner,
    )
    t0 = time.monotonic()
    exchange_done = threading.Event()

    def _on_exchange() -> None:
        if stop_after_rounds is not None:
            snap = handler.snapshot()
            if snap["valid_fgecho_count"] >= stop_after_rounds and (
                snap["echo_reads"] >= stop_after_rounds or snap["notifies"] >= stop_after_rounds
            ):
                exchange_done.set()

    handler = BlePeripheralHandler(status_banner=status_banner, on_exchange=_on_exchange)

    try:
        start_info = await adapter.start(
            svc_uuid=svc_uuid,
            echo_uuid=echo_uuid,
            status_uuid=status_uuid,
            handler=handler,
            require_encryption=require_encryption,
        )
        rep.advertising_started = bool(start_info.get("advertising_started", False))
        rep.advertisement_status = str(start_info.get("advertisement_status", "STARTED"))
        _record_periph(rep, "advertising_started", rep.advertising_started, f"status={rep.advertisement_status}")
    except BleAdapterUnavailableError as exc:
        rep.status = STATUS_BLOCKED_NO_DEPENDENCY
        rep.detail = str(exc)
        rep.elapsed_s = round(time.monotonic() - t0, 3)
        _record_periph(rep, "peripheral_adapter_available", False, str(exc))
        if ready_event is not None:
            ready_event.set()
        return rep
    except Exception as exc:
        rep.status = STATUS_FAIL
        rep.detail = str(exc)
        rep.elapsed_s = round(time.monotonic() - t0, 3)
        _record_periph(rep, "advertising_started", False, str(exc))
        if ready_event is not None:
            ready_event.set()
        return rep

    if ready_event is not None:
        ready_event.set()

    try:
        deadline = time.monotonic() + max(0.0, float(duration_s))
        step = max(0.01, float(poll_interval_s))
        while time.monotonic() < deadline:
            if stop_event is not None and stop_event.is_set():
                break
            if exchange_done.is_set():
                break
            if stop_after_rounds is not None:
                snap_now = handler.snapshot()
                if snap_now["valid_fgecho_count"] >= stop_after_rounds and (
                    snap_now["echo_reads"] >= stop_after_rounds or snap_now["notifies"] >= stop_after_rounds
                ):
                    break
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                break
            await asyncio.sleep(min(step, rem))
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        stop_info = await adapter.stop()
        rep.advertising_stopped = bool(stop_info.get("advertising_stopped", False)) and not adapter.is_advertising()
        rep.advertisement_status = str(stop_info.get("advertisement_status", "STOPPED"))
        _record_periph(
            rep,
            "advertising_stopped",
            rep.advertising_stopped,
            f"status={rep.advertisement_status} is_advertising={adapter.is_advertising()}",
        )

    snap = handler.snapshot()
    rep.writes = snap["writes"]
    rep.reads = snap["reads"]
    rep.echo_reads = snap["echo_reads"]
    rep.status_reads = snap["status_reads"]
    rep.notifies = snap["notifies"]
    rep.rx_bytes = snap["rx_bytes"]
    rep.tx_bytes = snap["tx_bytes"]
    rep.crc_err = snap["crc_err"]
    rep.valid_fgecho_count = snap["valid_fgecho_count"]
    rep.subscribed_clients_peak = snap["subscribed_clients_peak"]
    rep.integrity_ok = bool(snap["integrity_ok"])
    rep.elapsed_s = round(time.monotonic() - t0, 3)

    _record_periph(rep, "zero_crc_errors", rep.crc_err == 0, f"crc_err={rep.crc_err}")
    min_rounds = max(0, int(expect_rounds))
    if min_rounds > 0:
        _record_periph(
            rep,
            "writes_received",
            rep.writes >= min_rounds,
            f"writes={rep.writes} required>={min_rounds}",
        )
        _record_periph(
            rep,
            "integrity_ok",
            rep.integrity_ok and rep.valid_fgecho_count >= min_rounds,
            f"integrity_ok={rep.integrity_ok} valid_fgecho={rep.valid_fgecho_count}/{min_rounds} "
            f"echo_reads={rep.echo_reads} notifies={rep.notifies} crc_err={rep.crc_err}",
        )

    rep.passed = bool(rep.checks) and all(rep.checks.values())
    if rep.passed:
        rep.status = STATUS_PASS
        rep.detail = "ok"
    elif min_rounds > 0 and rep.writes == 0 and rep.advertising_started and rep.advertising_stopped and rep.crc_err == 0:
        rep.status = STATUS_BLOCKED_NO_PEER
        rep.detail = "no BLE GATT central client connected/wrote during peripheral window"
    else:
        rep.status = STATUS_FAIL
        rep.detail = "; ".join(rep.failures)
    return rep


def run_ble_gatt_peripheral_sync(adapter: BlePeripheralAdapter, **kwargs: Any) -> BlePeripheralReport:
    """Synchronous convenience wrapper around ``run_ble_gatt_peripheral``."""
    return asyncio.run(run_ble_gatt_peripheral(adapter, **kwargs))


def run_live_ble_peripheral(**kwargs: Any) -> BlePeripheralReport:
    """Run Windows WinRT BLE GATT Peripheral server, reporting missing WinRT cleanly."""
    ok, detail = check_winrt_peripheral_available()
    if not ok:
        rep = BlePeripheralReport(
            status=STATUS_BLOCKED_NO_DEPENDENCY,
            passed=False,
            backend="winrt",
            detail=detail,
        )
        _record_periph(rep, "winrt_available", False, detail)
        ready_ev = kwargs.get("ready_event")
        if ready_ev is not None:
            ready_ev.set()
        return rep
    adapter = WinRtBlePeripheralAdapter()
    return run_ble_gatt_peripheral_sync(adapter, **kwargs)


def parse_peripheral_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="ble_gatt_peer_test.py serve-peripheral",
        description="Serve FlipperGotchi Lab BLE GATT Peripheral via Windows WinRT GattServiceProvider (or --mock).",
    )
    ap.add_argument("--svc-uuid", default=DEFAULT_SVC_UUID, help="GATT service UUID to advertise")
    ap.add_argument("--echo-uuid", default=DEFAULT_ECHO_UUID, help="GATT ECHO characteristic UUID")
    ap.add_argument("--status-uuid", default=DEFAULT_STATUS_UUID, help="GATT STATUS characteristic UUID")
    ap.add_argument("--status-banner", default=DEFAULT_PERIPHERAL_STATUS_BANNER, help="STATUS characteristic banner")
    ap.add_argument("--duration-s", type=float, default=DEFAULT_PERIPHERAL_DURATION_S, help="Max advertising window in seconds (default: 30)")
    ap.add_argument("--expect-rounds", type=int, default=1, help="Minimum valid FGECHO rounds required for PASS (0 for standalone serve smoke)")
    ap.add_argument("--stop-after-rounds", type=int, default=None, help="Optional early-exit once N valid FGECHO rounds complete")
    ap.add_argument("--plain", action="store_true", help="Use GattProtectionLevel.PLAIN instead of ENCRYPTION_REQUIRED (testing only)")
    ap.add_argument("--mock", action="store_true", help="Run against cross-platform MockBlePeripheralAdapter (no WinRT/BLE hardware)")
    ap.add_argument("--dry-run", action="store_true", help="Print peripheral plan and WinRT availability, then exit 0")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    return ap.parse_args(argv)


def main_serve_peripheral(argv: list[str] | None = None) -> int:
    args = parse_peripheral_args(argv)
    prot_label = "PLAIN" if args.plain else "ENCRYPTION_REQUIRED"
    if args.dry_run:
        ok, info = check_winrt_peripheral_available()
        print(
            f"[dry-run] BLE GATT Peripheral server (svc={args.svc_uuid}, prot={prot_label}, "
            f"status_banner={args.status_banner!r}, duration_s={args.duration_s:g})"
        )
        print(f"[dry-run] WinRT GattServiceProvider available: {ok} ({info})")
        print("[dry-run] Exposes ECHO (Read+Write+Notify, FGECHO IEEE CRC32 -> FGACK) & STATUS (Read); connectable+discoverable; stops cleanly on exit.")
        return 0

    if args.mock:
        mock_rounds = max(1, args.expect_rounds) if args.expect_rounds > 0 else 1
        adapter = MockBlePeripheralAdapter(auto_client_rounds=mock_rounds)
        rep = run_ble_gatt_peripheral_sync(
            adapter,
            svc_uuid=args.svc_uuid,
            echo_uuid=args.echo_uuid,
            status_uuid=args.status_uuid,
            status_banner=args.status_banner,
            require_encryption=not args.plain,
            duration_s=min(args.duration_s, 0.2),
            expect_rounds=args.expect_rounds,
            stop_after_rounds=args.stop_after_rounds or mock_rounds,
            poll_interval_s=0.01,
        )
    else:
        rep = run_live_ble_peripheral(
            svc_uuid=args.svc_uuid,
            echo_uuid=args.echo_uuid,
            status_uuid=args.status_uuid,
            status_banner=args.status_banner,
            require_encryption=not args.plain,
            duration_s=args.duration_s,
            expect_rounds=args.expect_rounds,
            stop_after_rounds=args.stop_after_rounds,
        )

    payload = json.dumps(asdict(rep), indent=2) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload, encoding="utf-8")
    print(payload, end="")
    return 0 if rep.passed else (2 if rep.status.startswith("BLOCKED_") else 1)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--name", default=DEFAULT_DEVICE_NAME, help="Target S3 BLE advertisement name")
    ap.add_argument("--svc-uuid", default=DEFAULT_SVC_UUID, help="Target GATT service UUID")
    ap.add_argument("--echo-uuid", default=DEFAULT_ECHO_UUID, help="Target GATT ECHO characteristic UUID")
    ap.add_argument("--status-uuid", default=DEFAULT_STATUS_UUID, help="Target GATT STATUS characteristic UUID")
    ap.add_argument("--rounds", type=int, default=3, help="Number of bounded Write/Notify/Read rounds")
    ap.add_argument("--scan-timeout", type=float, default=5.0, help="Discovery timeout in seconds")
    ap.add_argument(
        "--discovery-attempts",
        type=int,
        default=DEFAULT_DISCOVERY_ATTEMPTS,
        help=f"Step 1 initial BLE discovery retry count (default: {DEFAULT_DISCOVERY_ATTEMPTS})",
    )
    ap.add_argument(
        "--discovery-delay",
        type=float,
        default=None,
        help="Optional retry delay in seconds between Step 1 initial discovery scans (default: 0.35s live, 0.0s mock)",
    )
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
    raw_argv = sys.argv[1:] if argv is None else list(argv)
    if raw_argv and raw_argv[0] == "serve-peripheral":
        return main_serve_peripheral(raw_argv[1:])

    args = parse_args(raw_argv)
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
            discovery_attempts=args.discovery_attempts,
            discovery_retry_delay_s=args.discovery_delay,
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
            discovery_attempts=args.discovery_attempts,
            discovery_retry_delay_s=args.discovery_delay,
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
