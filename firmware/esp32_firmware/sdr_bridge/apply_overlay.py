#!/usr/bin/env python3
"""Apply the FlipperGotchi SDR bridge overlay to a COPY of vendor/esp-sdr.

vendor/esp-sdr is a read-only submodule, so the bridge is never edited in place:
tools/build_espsdr_flipper.ps1 copies the submodule to a throwaway work dir and
runs this script there. It adds flipper_bridge.h, the Flipper sdkconfig defaults
(UART0 115200), and two small hooks in the S2 receiver:
  1. #include "flipper_bridge.h" after burst_commands.h
  2. flipper_bridge_command(line) dispatch at the top of handle_command
Idempotent: re-running on an already-patched tree is a no-op.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: apply_overlay.py <esp-sdr-work-dir>")
        return 2
    work = Path(sys.argv[1]).resolve()
    receiver = work / "main" / "targets" / "esp32s2" / "receiver.c"
    if not receiver.exists():
        print(f"not an esp-sdr tree: {receiver}")
        return 1

    shutil.copy2(HERE / "flipper_bridge.h", work / "main" / "common" / "flipper_bridge.h")
    shutil.copy2(HERE / "sdkconfig.defaults.flipper", work / "sdkconfig.defaults.flipper")

    text = receiver.read_text(encoding="utf-8")
    if '#include "flipper_bridge.h"' not in text:
        text = text.replace(
            '#include "burst_commands.h"\n',
            '#include "burst_commands.h"\n#include "flipper_bridge.h"\n',
            1,
        )
    if "flipper_bridge_command(line)" not in text:
        marker = "static void handle_command(char *line) {\n"
        if marker not in text:
            print("handle_command marker not found; upstream layout changed")
            return 1
        text = text.replace(
            marker, marker + "    if (flipper_bridge_command(line)) return;\n", 1
        )
    receiver.write_text(text, encoding="utf-8")

    if (
        '#include "flipper_bridge.h"' not in text
        or "flipper_bridge_command(line)" not in text
    ):
        print("overlay patch failed")
        return 1
    print(f"overlay applied to {work}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
