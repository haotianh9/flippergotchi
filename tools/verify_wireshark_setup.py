#!/usr/bin/env python3
"""Verify manual and Python Wireshark support for FlipperGotchi exports."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import inspect_wireshark


COMMON_WIRESHARK_PATHS = [
    Path(r"C:\Program Files\Wireshark\Wireshark.exe"),
    Path(r"C:\Program Files (x86)\Wireshark\Wireshark.exe"),
]


def executable_exists(path: str | Path | None) -> str | None:
    if not path:
        return None
    candidate = Path(path).expanduser()
    return str(candidate) if candidate.is_file() else None


def find_wireshark_gui() -> str | None:
    if path := shutil.which("wireshark"):
        return path

    if path := inspect_wireshark.registry_app_path("Wireshark.exe"):
        return path

    for candidate in COMMON_WIRESHARK_PATHS:
        if found := executable_exists(candidate):
            return found

    return None


def run_tshark_version(tshark_path: str) -> tuple[bool, str]:
    try:
        result = subprocess.run(
            [tshark_path, "-v"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)

    output = (result.stdout or result.stderr).strip().splitlines()
    first_line = output[0] if output else "no output"
    return result.returncode == 0, first_line


def locate_telemetry_pcap(root: Path) -> Path | None:
    if root.is_file() and root.name == "telemetry_events.pcap":
        return root
    if root.is_dir():
        preferred = root / "telemetry_events.pcap"
        if preferred.is_file():
            return preferred
        matches = sorted(root.rglob("telemetry_events.pcap"))
        if matches:
            return matches[0]
    return None


def print_status(label: str, ok: bool, detail: str) -> None:
    status = "OK" if ok else "MISSING"
    print(f"[{status}] {label}: {detail}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "wireshark_export",
        type=Path,
        help="Directory containing telemetry_events.pcap, or the pcap itself.",
    )
    parser.add_argument(
        "--tshark-path",
        help='Explicit path to tshark.exe, for example "C:\\Program Files\\Wireshark\\tshark.exe".',
    )
    args = parser.parse_args()

    failures: list[str] = []

    gui_path = find_wireshark_gui()
    print_status(
        "Wireshark GUI",
        gui_path is not None,
        gui_path or "not on PATH, registry App Paths, or common install locations",
    )
    if gui_path is None:
        failures.append("Install Wireshark GUI or pass/open PCAPs manually from its install location.")

    tshark_path = inspect_wireshark.find_tshark(args.tshark_path)
    print_status(
        "tshark executable",
        tshark_path is not None,
        tshark_path
        or "not found; install/modify Wireshark with the TShark component or pass --tshark-path",
    )
    if tshark_path is None:
        failures.append("Python Wireshark automation needs tshark.exe.")
    else:
        ok, detail = run_tshark_version(tshark_path)
        print_status("tshark -v", ok, detail)
        if not ok:
            failures.append("tshark exists but did not run successfully.")

    pyshark_ok = inspect_wireshark.pyshark is not None
    print_status(
        "pyshark import",
        pyshark_ok,
        "available" if pyshark_ok else "missing; install with `python -m pip install pyshark`",
    )
    if not pyshark_ok:
        failures.append("Install pyshark into this Python environment.")

    telemetry_pcap = locate_telemetry_pcap(args.wireshark_export)
    print_status(
        "telemetry_events.pcap",
        telemetry_pcap is not None,
        str(telemetry_pcap) if telemetry_pcap else "not found in export directory",
    )
    if telemetry_pcap is None:
        failures.append("Run tools/export_wireshark.py before verifying pyshark capture reads.")

    if pyshark_ok and tshark_path and telemetry_pcap:
        try:
            packets, backend = inspect_wireshark.load_packets(
                [telemetry_pcap],
                "udp.dstport == 57770",
                "pyshark",
                tshark_path,
            )
            ok = len(packets) > 0
            detail = f"{len(packets)} packets via {backend}"
        except Exception as error:
            ok = False
            detail = str(error)
        print_status("pyshark capture read", ok, detail)
        if not ok:
            failures.append("pyshark could not read telemetry_events.pcap through tshark.")

    print()
    if failures:
        print("Next steps:")
        for failure in failures:
            print(f"- {failure}")
        return 1

    print("Wireshark GUI and Python/tshark backend are ready for FlipperGotchi exports.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
