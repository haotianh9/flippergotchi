#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Simple LAN receiver for FlipperGotchi Router Speed Test.

Runs a UDP sink and an optional TCP sink on the local host so the ESP32
throughput action has a real LAN target during Lesson 20B.
"""

from __future__ import annotations

import argparse
import json
import socket
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Counter:
    protocol: str
    port: int
    bytes_received: int = 0
    packets_received: int = 0
    connections: int = 0
    started_unix: float = 0.0


def udp_worker(counter: Counter, bind_ip: str, stop_event: threading.Event) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((bind_ip, counter.port))
    sock.settimeout(0.5)
    counter.started_unix = time.time()
    try:
        while not stop_event.is_set():
            try:
                payload, _addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            counter.packets_received += 1
            counter.bytes_received += len(payload)
    finally:
        sock.close()


def tcp_client_worker(conn: socket.socket, counter: Counter) -> None:
    counter.connections += 1
    try:
        while True:
            payload = conn.recv(4096)
            if not payload:
                break
            counter.packets_received += 1
            counter.bytes_received += len(payload)
    finally:
        conn.close()


def tcp_worker(counter: Counter, bind_ip: str, stop_event: threading.Event) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((bind_ip, counter.port))
    sock.listen(4)
    sock.settimeout(0.5)
    counter.started_unix = time.time()
    client_threads: list[threading.Thread] = []
    try:
        while not stop_event.is_set():
            try:
                conn, _addr = sock.accept()
            except socket.timeout:
                continue
            thread = threading.Thread(target=tcp_client_worker, args=(conn, counter), daemon=True)
            thread.start()
            client_threads.append(thread)
    finally:
        sock.close()
        for thread in client_threads:
            thread.join(timeout=1.0)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind-ip", default="0.0.0.0", help="IP to bind locally")
    parser.add_argument("--udp-port", type=int, default=5001, help="UDP sink port")
    parser.add_argument("--tcp-port", type=int, default=5001, help="TCP sink port")
    parser.add_argument(
        "--duration-seconds",
        type=float,
        default=20.0,
        help="How long to keep receivers running",
    )
    parser.add_argument(
        "--summary-json",
        type=Path,
        help="Optional path to write receiver summary JSON",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    udp_counter = Counter(protocol="udp", port=args.udp_port)
    tcp_counter = Counter(protocol="tcp", port=args.tcp_port)
    stop_event = threading.Event()

    udp_thread = threading.Thread(
        target=udp_worker,
        args=(udp_counter, args.bind_ip, stop_event),
        daemon=True,
    )
    tcp_thread = threading.Thread(
        target=tcp_worker,
        args=(tcp_counter, args.bind_ip, stop_event),
        daemon=True,
    )

    udp_thread.start()
    tcp_thread.start()
    time.sleep(max(args.duration_seconds, 0.0))
    stop_event.set()
    udp_thread.join(timeout=2.0)
    tcp_thread.join(timeout=2.0)

    summary = {
        "bind_ip": args.bind_ip,
        "duration_seconds": args.duration_seconds,
        "udp": asdict(udp_counter),
        "tcp": asdict(tcp_counter),
        "finished_unix": time.time(),
    }
    if args.summary_json:
        args.summary_json.parent.mkdir(parents=True, exist_ok=True)
        args.summary_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
