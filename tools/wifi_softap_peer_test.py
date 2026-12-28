#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Independent host Wi-Fi SoftAP/STA bidirectional socket peer driver (TX-C).

LicenseRef-MITNC-1.0, 100% stdlib. Never logs SSIDs, passphrases, or peer MACs.

Supports real bounded bidirectional TCP and UDP echo exchanges against:
  - S3 SoftAP echo endpoint (``--role softap-client``, default ``192.168.4.1``)
  - S3 STA endpoint on an owned local AP (``--role sta-client``)
  - Host-side bounded echo server for S3 STA client (``--role sta-peer-server``)
  - Local ``127.0.0.1`` loopback verification (``--mock-loopback``)

Measures packets TX/RX, bytes TX/RX, per-packet CRC32 & byte-exact payload
integrity, RTT min/mean/max latency, clean socket disconnect, and optional
post-stop reachability verification confirming S3 tore down the service.

Usage:
    python -B tools/wifi_softap_peer_test.py --dry-run
    python -B tools/wifi_softap_peer_test.py --mock-loopback --proto udp --packets 5
    python -B tools/wifi_softap_peer_test.py --host 192.168.4.1 --port 3333 --proto udp --packets 5
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import socket
import threading
import time
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

DEFAULT_SOFTAP_HOST = "192.168.4.1"
DEFAULT_ECHO_PORT = 3333
MAX_WIFI_PAYLOAD_BYTES = 1024

STATUS_PASS = "PASS"
STATUS_FAIL = "FAIL"
STATUS_BLOCKED_NO_PEER = "BLOCKED_NO_PEER"


def sanitize_host_for_report(host: str) -> str:
    """Retain loopback/RFC1918 lab addresses; redact public/hostname strings."""
    try:
        ip = ipaddress.ip_address(host.strip())
    except ValueError:
        return "<redacted_host>"
    if ip.is_loopback or ip.is_private or ip.is_link_local:
        return str(ip)
    return "<redacted_ip>"


def build_wifi_payload(seq: int, *, nonce: str = "rc1", pad_bytes: int = 0) -> bytes:
    """Build a bounded RC1-1 ``FGECHO seq=<u32> crc=<8hex> data=<payload>\\n`` frame."""
    clean_nonce = "".join(ch for ch in nonce if ch.isalnum() or ch in ("-", "_"))[:16] or "rc1"
    pad = ("_" + "A" * pad_bytes) if pad_bytes > 0 else ""
    data_str = f"{clean_nonce}_{int(seq)}{pad}"
    crc = zlib.crc32(data_str.encode("ascii")) & 0xFFFFFFFF
    framed = f"FGECHO seq={int(seq)} crc={crc:08x} data={data_str}\n".encode("ascii")
    if len(framed) > MAX_WIFI_PAYLOAD_BYTES:
        raise ValueError(f"Wi-Fi payload length {len(framed)} exceeds {MAX_WIFI_PAYLOAD_BYTES} B limit")
    return framed


def parse_fgecho_frame(data: bytes) -> tuple[int, str, str] | None:
    """Parse ``FGECHO seq=<u32> crc=<8hex> data=<payload>`` -> ``(seq, crc_hex, data)``."""
    try:
        text = data.decode("ascii").strip()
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


def format_fgecho_reply(data: bytes, rx_count: int) -> tuple[bool, bytes, str]:
    """Process one incoming packet per RC1-1 S3 echo envelope (``FGACK`` / ``FGNACK`` / raw)."""
    if not data:
        return False, b"", "empty_packet"
    if len(data) > MAX_WIFI_PAYLOAD_BYTES:
        return False, b"", "oversized_packet"
    req = parse_fgecho_frame(data)
    if req is not None:
        seq, crc_hex, body = req
        calc = f"{zlib.crc32(body.encode('ascii')) & 0xFFFFFFFF:08x}"
        if crc_hex != calc:
            return False, f"FGNACK seq={seq} err=crc\n".encode("ascii"), f"crc_mismatch(got={crc_hex},exp={calc})"
        return True, f"FGACK seq={seq} crc={calc} rx={int(rx_count)} data={body}\n".encode("ascii"), "ok"
    return True, data, "ok_raw"


def verify_wifi_echo(sent: bytes, received: bytes) -> tuple[bool, str]:
    """Verify RC1-1 ``FGECHO`` -> ``FGACK`` integrity (seq, data, IEEE CRC32) or raw echo."""
    if not received:
        return False, "empty_response"
    req = parse_fgecho_frame(sent)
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
    norm_sent = sent.rstrip(b"\r\n")
    norm_recv = received.rstrip(b"\r\n")
    if norm_recv != norm_sent:
        return False, f"payload_mismatch(sent_len={len(norm_sent)},recv_len={len(norm_recv)})"
    return True, "ok"


def verify_incoming_frame(data: bytes) -> tuple[bool, str]:
    """Validate an incoming packet (CRC32 if ``FGECHO`` framed, else bounded non-empty)."""
    ok, _reply, why = format_fgecho_reply(data, 1)
    return ok, why


@dataclass
class WifiPeerReport:
    status: str
    passed: bool
    bidirectional_verified: bool
    role: str
    proto: str
    target_host: str
    target_port: int
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    detail: str = ""
    connected: bool = False
    packets_requested: int = 0
    packets_tx: int = 0
    packets_rx: int = 0
    bytes_tx: int = 0
    bytes_rx: int = 0
    integrity_ok_count: int = 0
    integrity_errors: int = 0
    timeouts: int = 0
    loss_pct: float = 100.0
    rtt_ms_min: float | None = None
    rtt_ms_mean: float | None = None
    rtt_ms_max: float | None = None
    clean_disconnect: bool = False
    stop_check_performed: bool = False
    endpoint_stopped_confirmed: bool | None = None

    def to_transcript_line(self) -> str:
        """Emit a sanitized single-line summary for RC1 suite transcript grading."""
        stop_val = -1 if self.endpoint_stopped_confirmed is None else (1 if self.endpoint_stopped_confirmed else 0)
        return (
            f"WIFI_PEER_CHECK status={self.status} ok={1 if self.passed else 0}"
            f" bidi={1 if self.bidirectional_verified else 0} role={self.role} proto={self.proto}"
            f" connected={1 if self.connected else 0}"
            f" tx_pkts={self.packets_tx} rx_pkts={self.packets_rx}"
            f" tx_bytes={self.bytes_tx} rx_bytes={self.bytes_rx}"
            f" integrity_ok={1 if (self.integrity_errors == 0 and self.integrity_ok_count > 0) else 0}"
            f" integrity_errors={self.integrity_errors}"
            f" clean_disconnect={1 if self.clean_disconnect else 0}"
            f" stopped={stop_val}"
        )


def _record(rep: WifiPeerReport, name: str, ok: bool, detail: str = "") -> None:
    rep.checks[name] = bool(ok)
    if not ok:
        rep.failures.append(f"{name}: {detail}" if detail else name)


def _default_socket_factory(family: int, socktype: int) -> socket.socket:
    return socket.socket(family, socktype)


def _recv_tcp_exact_or_line(sock: Any, expected_len: int) -> bytes:
    """Receive up to ``expected_len`` bytes (or newline) handling partial TCP chunks."""
    chunks: list[bytes] = []
    total = 0
    while total < expected_len:
        part = sock.recv(expected_len - total)
        if not part:
            break
        chunks.append(part)
        total += len(part)
        if b"\n" in part:
            break
    return b"".join(chunks)


def _is_peer_unreachable(exc: BaseException) -> bool:
    if isinstance(exc, (ConnectionRefusedError, TimeoutError, socket.timeout)):
        return True
    if isinstance(exc, OSError):
        # EHOSTUNREACH / ENETUNREACH / ECONNREFUSED / WSAEHOSTUNREACH / WSAETIMEDOUT
        return exc.errno in (101, 110, 111, 113, 10051, 10060, 10061, 10065)
    return False


def _probe_endpoint_stopped(
    host: str,
    port: int,
    proto: str,
    *,
    timeout_s: float,
    socket_factory: Callable[[int, int], Any],
) -> bool:
    """Return True if the remote endpoint no longer accepts/answers probes after stop."""
    sock_type = socket.SOCK_STREAM if proto == "tcp" else socket.SOCK_DGRAM
    sock = socket_factory(socket.AF_INET, sock_type)
    try:
        sock.settimeout(timeout_s)
        if proto == "tcp":
            try:
                sock.connect((host, port))
            except OSError:
                return True
            try:
                sock.sendall(build_wifi_payload(999, nonce="stop"))
                data = _recv_tcp_exact_or_line(sock, 64)
                return len(data) == 0
            except OSError:
                return True
        else:
            try:
                sock.sendto(build_wifi_payload(999, nonce="stop"), (host, port))
                data, _ = sock.recvfrom(MAX_WIFI_PAYLOAD_BYTES)
                return len(data) == 0
            except OSError:
                return True
    finally:
        try:
            sock.close()
        except Exception:
            pass


def run_wifi_client_exchange(
    *,
    host: str = DEFAULT_SOFTAP_HOST,
    port: int = DEFAULT_ECHO_PORT,
    proto: str = "udp",
    role: str = "softap-client",
    packets: int = 5,
    pad_bytes: int = 0,
    timeout_s: float = 2.0,
    min_rx_packets: int | None = None,
    verify_stop: bool = False,
    on_stop_server: Callable[[], None] | None = None,
    post_stop_delay_s: float = 0.0,
    socket_factory: Callable[[int, int], Any] | None = None,
) -> WifiPeerReport:
    """Run bounded bidirectional TCP or UDP echo exchange as client against S3."""
    proto_norm = proto.strip().lower()
    req_rx = packets if min_rx_packets is None else min_rx_packets
    rep = WifiPeerReport(
        status=STATUS_FAIL,
        passed=False,
        bidirectional_verified=False,
        role=role,
        proto=proto_norm,
        target_host=sanitize_host_for_report(host),
        target_port=int(port),
        packets_requested=int(packets),
    )

    if proto_norm not in ("tcp", "udp"):
        _record(rep, "valid_proto", False, f"unsupported proto={proto!r}")
        rep.detail = "invalid_proto"
        return rep
    if packets < 1 or packets > 1000:
        _record(rep, "valid_packets", False, f"packets={packets} out of range 1..1000")
        rep.detail = "invalid_packets"
        return rep

    factory = socket_factory or _default_socket_factory
    sock_type = socket.SOCK_STREAM if proto_norm == "tcp" else socket.SOCK_DGRAM
    sock = factory(socket.AF_INET, sock_type)
    rtts_ms: list[float] = []
    disconnected_clean = False

    try:
        sock.settimeout(timeout_s)
        if proto_norm == "tcp":
            try:
                sock.connect((host, int(port)))
                rep.connected = True
            except Exception as exc:
                if _is_peer_unreachable(exc):
                    rep.status = STATUS_BLOCKED_NO_PEER
                    rep.detail = f"TCP peer unreachable ({sanitize_host_for_report(host)}:{port}): {exc}"
                    _record(rep, "peer_connected", False, rep.detail)
                    return rep
                _record(rep, "peer_connected", False, str(exc))
                rep.detail = str(exc)
                return rep

        for seq in range(1, packets + 1):
            payload = build_wifi_payload(seq, nonce=f"w{seq}", pad_bytes=pad_bytes)
            t0 = time.monotonic()
            try:
                if proto_norm == "tcp":
                    sock.sendall(payload)
                    rep.packets_tx += 1
                    rep.bytes_tx += len(payload)
                    reply = _recv_tcp_exact_or_line(sock, MAX_WIFI_PAYLOAD_BYTES)
                else:
                    sock.sendto(payload, (host, int(port)))
                    rep.packets_tx += 1
                    rep.bytes_tx += len(payload)
                    reply, _addr = sock.recvfrom(MAX_WIFI_PAYLOAD_BYTES + 64)
            except (TimeoutError, socket.timeout):
                rep.timeouts += 1
                continue
            except OSError as exc:
                if rep.packets_rx == 0 and _is_peer_unreachable(exc):
                    rep.status = STATUS_BLOCKED_NO_PEER
                    rep.detail = f"UDP peer unreachable ({sanitize_host_for_report(host)}:{port}): {exc}"
                    _record(rep, "peer_connected", False, rep.detail)
                    return rep
                rep.integrity_errors += 1
                _record(rep, f"pkt_{seq}_io", False, str(exc))
                continue

            dt_ms = (time.monotonic() - t0) * 1000.0
            if not reply:
                rep.timeouts += 1
                continue
            rep.connected = True
            rep.packets_rx += 1
            rep.bytes_rx += len(reply)
            ok_v, why_v = verify_wifi_echo(payload, reply)
            if ok_v:
                rep.integrity_ok_count += 1
                rtts_ms.append(dt_ms)
            else:
                rep.integrity_errors += 1
                _record(rep, f"pkt_{seq}_integrity", False, why_v)
    finally:
        try:
            if proto_norm == "tcp" and rep.connected:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            sock.close()
            disconnected_clean = True
        except Exception as exc:
            disconnected_clean = False
            _record(rep, "socket_close", False, str(exc))

    # If UDP received zero responses and only timed out, report honest BLOCKED_NO_PEER.
    if proto_norm == "udp" and rep.packets_rx == 0 and rep.timeouts == packets and rep.integrity_errors == 0:
        rep.status = STATUS_BLOCKED_NO_PEER
        rep.clean_disconnect = disconnected_clean
        rep.detail = f"no UDP echo response from {sanitize_host_for_report(host)}:{port} ({packets} timeouts)"
        _record(rep, "peer_connected", False, rep.detail)
        return rep

    rep.clean_disconnect = disconnected_clean
    rep.loss_pct = round(100.0 * max(0, rep.packets_tx - rep.packets_rx) / max(1, rep.packets_tx), 2)
    if rtts_ms:
        rep.rtt_ms_min = round(min(rtts_ms), 3)
        rep.rtt_ms_mean = round(sum(rtts_ms) / len(rtts_ms), 3)
        rep.rtt_ms_max = round(max(rtts_ms), 3)

    _record(rep, "peer_connected", rep.connected, "no peer connection/response established")
    _record(
        rep,
        "bidirectional_packets_ok",
        rep.packets_tx >= packets and rep.packets_rx >= req_rx and rep.bytes_rx > 0,
        f"tx={rep.packets_tx}/{packets} rx={rep.packets_rx}/{req_rx} rx_bytes={rep.bytes_rx}",
    )
    _record(
        rep,
        "payload_integrity_zero_errors",
        rep.integrity_errors == 0 and rep.integrity_ok_count >= req_rx,
        f"integrity_ok={rep.integrity_ok_count}/{req_rx} errors={rep.integrity_errors}",
    )
    _record(rep, "clean_disconnect", rep.clean_disconnect, "socket did not close cleanly")

    if verify_stop:
        rep.stop_check_performed = True
        if on_stop_server is not None:
            on_stop_server()
        if post_stop_delay_s > 0.0:
            time.sleep(post_stop_delay_s)
        rep.endpoint_stopped_confirmed = _probe_endpoint_stopped(
            host, int(port), proto_norm, timeout_s=min(timeout_s, 0.5), socket_factory=factory
        )
        _record(
            rep,
            "post_stop_endpoint_stopped",
            bool(rep.endpoint_stopped_confirmed),
            "endpoint still responded after stop",
        )

    rep.passed = bool(rep.checks) and all(rep.checks.values())
    rep.bidirectional_verified = (
        rep.passed
        and rep.connected
        and rep.packets_tx >= packets
        and rep.packets_rx >= req_rx
        and rep.bytes_rx > 0
        and rep.integrity_errors == 0
        and rep.clean_disconnect
    )
    rep.status = STATUS_PASS if rep.passed else STATUS_FAIL
    rep.detail = "ok" if rep.passed else "; ".join(rep.failures)
    return rep


def run_sta_peer_echo_server(
    *,
    bind_host: str = "127.0.0.1",
    port: int = DEFAULT_ECHO_PORT,
    proto: str = "udp",
    expected_packets: int = 1,
    serve_timeout_s: float = 10.0,
    on_ready: Callable[[int], None] | None = None,
) -> WifiPeerReport:
    """Host-side bounded echo server for verifying S3 STA outbound exchange."""
    proto_norm = proto.strip().lower()
    rep = WifiPeerReport(
        status=STATUS_FAIL,
        passed=False,
        bidirectional_verified=False,
        role="sta-peer-server",
        proto=proto_norm,
        target_host=sanitize_host_for_report(bind_host),
        target_port=int(port),
        packets_requested=int(expected_packets),
    )
    if proto_norm not in ("tcp", "udp"):
        _record(rep, "valid_proto", False, f"unsupported proto={proto!r}")
        rep.detail = "invalid_proto"
        return rep

    sock_type = socket.SOCK_STREAM if proto_norm == "tcp" else socket.SOCK_DGRAM
    srv = socket.socket(socket.AF_INET, sock_type)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    deadline = time.monotonic() + serve_timeout_s
    try:
        srv.bind((bind_host, int(port)))
        actual_port = int(srv.getsockname()[1])
        rep.target_port = actual_port
        if proto_norm == "tcp":
            srv.listen(2)
        if on_ready is not None:
            on_ready(actual_port)

        if proto_norm == "udp":
            while time.monotonic() < deadline and rep.packets_rx < expected_packets:
                rem = max(0.05, deadline - time.monotonic())
                srv.settimeout(min(0.5, rem))
                try:
                    data, peer = srv.recvfrom(MAX_WIFI_PAYLOAD_BYTES + 64)
                except (TimeoutError, socket.timeout):
                    continue
                rep.connected = True
                rep.packets_rx += 1
                rep.bytes_rx += len(data)
                ok_v, reply_pkt, why_v = format_fgecho_reply(data, rep.packets_rx)
                if ok_v:
                    rep.integrity_ok_count += 1
                    srv.sendto(reply_pkt, peer)
                    rep.packets_tx += 1
                    rep.bytes_tx += len(reply_pkt)
                else:
                    rep.integrity_errors += 1
                    if reply_pkt:
                        srv.sendto(reply_pkt, peer)
                    _record(rep, f"rx_{rep.packets_rx}_integrity", False, why_v)
        else:
            srv.settimeout(max(0.1, serve_timeout_s))
            try:
                conn, _peer = srv.accept()
            except (TimeoutError, socket.timeout):
                rep.status = STATUS_BLOCKED_NO_PEER
                rep.detail = "no S3 STA client connected within serve_timeout"
                _record(rep, "peer_connected", False, rep.detail)
                return rep
            rep.connected = True
            try:
                conn.settimeout(max(0.2, min(2.0, serve_timeout_s)))
                while time.monotonic() < deadline and rep.packets_rx < expected_packets:
                    try:
                        data = _recv_tcp_exact_or_line(conn, MAX_WIFI_PAYLOAD_BYTES)
                    except (TimeoutError, socket.timeout):
                        break
                    if not data:
                        break
                    rep.packets_rx += 1
                    rep.bytes_rx += len(data)
                    ok_v, reply_pkt, why_v = format_fgecho_reply(data, rep.packets_rx)
                    if ok_v:
                        rep.integrity_ok_count += 1
                        conn.sendall(reply_pkt)
                        rep.packets_tx += 1
                        rep.bytes_tx += len(reply_pkt)
                    else:
                        rep.integrity_errors += 1
                        if reply_pkt:
                            conn.sendall(reply_pkt)
                        _record(rep, f"rx_{rep.packets_rx}_integrity", False, why_v)
            finally:
                try:
                    conn.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                conn.close()
        rep.clean_disconnect = True
    finally:
        srv.close()

    if not rep.connected:
        rep.status = STATUS_BLOCKED_NO_PEER
        rep.detail = "no S3 STA packets received within serve_timeout"
        _record(rep, "peer_connected", False, rep.detail)
        return rep

    rep.loss_pct = round(100.0 * max(0, expected_packets - rep.packets_rx) / max(1, expected_packets), 2)
    _record(rep, "peer_connected", rep.connected, "no peer connected")
    _record(
        rep,
        "bidirectional_packets_ok",
        rep.packets_rx >= expected_packets and rep.packets_tx >= expected_packets,
        f"rx={rep.packets_rx}/{expected_packets} tx={rep.packets_tx}/{expected_packets}",
    )
    _record(
        rep,
        "payload_integrity_zero_errors",
        rep.integrity_errors == 0 and rep.integrity_ok_count >= expected_packets,
        f"integrity_ok={rep.integrity_ok_count}/{expected_packets} errors={rep.integrity_errors}",
    )
    _record(rep, "clean_disconnect", rep.clean_disconnect)
    rep.passed = bool(rep.checks) and all(rep.checks.values())
    rep.bidirectional_verified = rep.passed and rep.connected and rep.packets_tx >= expected_packets
    rep.status = STATUS_PASS if rep.passed else STATUS_FAIL
    rep.detail = "ok" if rep.passed else "; ".join(rep.failures)
    return rep


class LocalEchoServer:
    """Bounded ``127.0.0.1`` TCP/UDP echo server context manager for offline/loopback tests."""

    def __init__(self, *, proto: str = "udp", corrupt: bool = False) -> None:
        self.proto = proto.strip().lower()
        self.corrupt = corrupt
        self.host = "127.0.0.1"
        self.port = 0
        self._rx_count = 0
        self._stop = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> int:
        sock_type = socket.SOCK_STREAM if self.proto == "tcp" else socket.SOCK_DGRAM
        self._sock = socket.socket(socket.AF_INET, sock_type)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((self.host, 0))
        self.port = int(self._sock.getsockname()[1])
        self._sock.settimeout(0.1)
        if self.proto == "tcp":
            self._sock.listen(4)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return self.port

    def _transform(self, data: bytes) -> bytes:
        self._rx_count += 1
        _ok, reply, _why = format_fgecho_reply(data, self._rx_count)
        if self.corrupt and reply:
            buf = bytearray(reply)
            buf[0] ^= 0x01
            return bytes(buf)
        return reply

    def _serve(self) -> None:
        assert self._sock is not None
        if self.proto == "udp":
            while not self._stop.is_set():
                try:
                    data, addr = self._sock.recvfrom(MAX_WIFI_PAYLOAD_BYTES + 64)
                except (TimeoutError, socket.timeout):
                    continue
                except OSError:
                    break
                try:
                    self._sock.sendto(self._transform(data), addr)
                except OSError:
                    break
        else:
            while not self._stop.is_set():
                try:
                    conn, _addr = self._sock.accept()
                except (TimeoutError, socket.timeout):
                    continue
                except OSError:
                    break
                with conn:
                    conn.settimeout(0.2)
                    while not self._stop.is_set():
                        try:
                            data = conn.recv(MAX_WIFI_PAYLOAD_BYTES + 64)
                        except (TimeoutError, socket.timeout):
                            continue
                        except OSError:
                            break
                        if not data:
                            break
                        try:
                            conn.sendall(self._transform(data))
                        except OSError:
                            break

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> LocalEchoServer:
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.stop()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--role",
        choices=("softap-client", "sta-client", "sta-peer-server"),
        default="softap-client",
        help="Peer role (default: softap-client)",
    )
    ap.add_argument("--host", default=DEFAULT_SOFTAP_HOST, help="Target S3 IP (or bind host for sta-peer-server)")
    ap.add_argument("--port", type=int, default=DEFAULT_ECHO_PORT, help="Echo socket port (default: 3333)")
    ap.add_argument("--proto", choices=("udp", "tcp"), default="udp", help="Transport protocol (default: udp)")
    ap.add_argument("--packets", type=int, default=5, help="Bounded packet count (default: 5)")
    ap.add_argument("--pad-bytes", type=int, default=0, help="Optional ASCII padding bytes per packet")
    ap.add_argument("--timeout", type=float, default=2.0, help="Per-packet socket timeout in seconds")
    ap.add_argument("--verify-stop", action="store_true", help="Probe endpoint after stop to confirm shutdown")
    ap.add_argument("--mock-loopback", action="store_true", help="Run against local 127.0.0.1 loopback echo server")
    ap.add_argument("--dry-run", action="store_true", help="Print plan without opening sockets")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.dry_run:
        print(
            f"[dry-run] Wi-Fi peer driver (role={args.role}, proto={args.proto}, "
            f"host={sanitize_host_for_report(args.host)}:{args.port}, packets={args.packets})"
        )
        print("[dry-run] Note: host Wi-Fi SSID switching is operator-gated; driver performs bounded socket exchange only.")
        return 0

    if args.mock_loopback:
        with LocalEchoServer(proto=args.proto) as srv:
            rep = run_wifi_client_exchange(
                host=srv.host,
                port=srv.port,
                proto=args.proto,
                role=args.role,
                packets=args.packets,
                pad_bytes=args.pad_bytes,
                timeout_s=args.timeout,
                verify_stop=args.verify_stop,
                on_stop_server=srv.stop,
            )
    elif args.role == "sta-peer-server":
        rep = run_sta_peer_echo_server(
            bind_host=args.host,
            port=args.port,
            proto=args.proto,
            expected_packets=args.packets,
            serve_timeout_s=max(args.timeout, 5.0),
        )
    else:
        rep = run_wifi_client_exchange(
            host=args.host,
            port=args.port,
            proto=args.proto,
            role=args.role,
            packets=args.packets,
            pad_bytes=args.pad_bytes,
            timeout_s=args.timeout,
            verify_stop=args.verify_stop,
        )

    payload = json.dumps(asdict(rep), indent=2) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload, encoding="utf-8")
    print(payload, end="")
    return 0 if rep.passed else (2 if rep.status.startswith("BLOCKED_") else 1)


if __name__ == "__main__":
    raise SystemExit(main())
