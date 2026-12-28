#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Listen to the FlipperGotchi host USB NDJSON stream."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

try:
    import serial  # type: ignore
except ImportError as exc:  # pragma: no cover - dependency guard
    raise SystemExit("pyserial is required: pip install pyserial") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port",
        required=True,
        help="Flipper host-stream USB CDC port, for example COM6 (COM5 is the control port)",
    )
    parser.add_argument("--baud", type=int, default=115200, help="Serial baud rate")
    parser.add_argument("--out", type=Path, help="Append NDJSON lines to a file")
    parser.add_argument(
        "--tee",
        action="store_true",
        help="Print NDJSON lines to stdout while recording",
    )
    args = parser.parse_args()

    output = None
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        output = args.out.open("a", encoding="utf-8")

    try:
        with serial.Serial(args.port, args.baud, timeout=0.5) as ser:
            while True:
                raw = ser.readline()
                if not raw:
                    continue
                line = raw.decode("utf-8", errors="replace").strip()
                if not line or not line.startswith("{"):
                    continue
                if output:
                    output.write(line + "\n")
                    output.flush()
                if args.tee:
                    print(line)
    except KeyboardInterrupt:
        return 0
    finally:
        if output:
            output.close()
        time.sleep(0.05)


if __name__ == "__main__":
    raise SystemExit(main())
