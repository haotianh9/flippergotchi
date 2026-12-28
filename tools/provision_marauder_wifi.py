#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Provision saved Wi-Fi credentials on ESP32 Marauder over serial."""

from __future__ import annotations

import argparse
import time

try:
    import serial
except ImportError as exc:  # pragma: no cover - environment dependent
    raise SystemExit(
        "pyserial is required for this helper. Install it with `python -m pip install pyserial`."
    ) from exc


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Send `join -n <ssid> -p <password>` to the Marauder serial console."
    )
    parser.add_argument("--port", required=True, help="Serial port such as COM7")
    parser.add_argument("--ssid", required=True, help="Wi-Fi SSID to save on the ESP32")
    parser.add_argument("--password", required=True, help="Wi-Fi password to save on the ESP32")
    parser.add_argument("--baud", type=int, default=115200, help="Serial baud rate")
    parser.add_argument(
        "--startup-wait",
        type=float,
        default=2.0,
        help="Seconds to wait after opening the serial port before sending the command",
    )
    parser.add_argument(
        "--read-timeout",
        type=float,
        default=20.0,
        help="Seconds to watch serial output after sending the command",
    )
    return parser.parse_args()


def iter_complete_lines(buffer: str) -> tuple[list[str], str]:
    lines = buffer.splitlines(keepends=True)
    complete: list[str] = []
    pending = ""
    for line in lines:
        if line.endswith("\n") or line.endswith("\r"):
            complete.append(line.rstrip("\r\n"))
        else:
            pending = line
    return complete, pending


def main() -> int:
    args = parse_args()

    with serial.Serial(args.port, args.baud, timeout=0.2, write_timeout=2) as port:
        port.reset_input_buffer()
        port.reset_output_buffer()
        time.sleep(args.startup_wait)

        command = f"join -n {args.ssid} -p {args.password}\r\n"
        port.write(command.encode("utf-8"))
        port.flush()

        print(f"Provisioning Wi-Fi credentials for SSID '{args.ssid}' on {args.port}.")

        deadline = time.time() + args.read_timeout
        pending = ""
        success = False
        failure = False

        while time.time() < deadline:
            chunk = port.read(port.in_waiting or 1)
            if not chunk:
                continue

            pending += chunk.decode("utf-8", errors="replace")
            lines, pending = iter_complete_lines(pending)
            for line in lines:
                safe_line = line.replace(args.password, "<redacted>")
                print(safe_line)
                if "IP address:" in line:
                    success = True
                if "Could not connect to WiFi network" in line:
                    failure = True

        if pending:
            print(pending.replace(args.password, "<redacted>"))

    if success:
        print("Provisioning completed and the board reported a station IP.")
        return 0

    if failure:
        print("Provisioning command was sent, but the board reported a connection failure.")
        return 1

    print("Provisioning command was sent, but no success/failure marker was observed before timeout.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
