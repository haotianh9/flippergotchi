#!/usr/bin/env python3
"""Generate and validate the SPDX 2.3 SBOM for FlipperGotchi RC1-1.

SPDX-License-Identifier: LicenseRef-MITNC-1.0

Generates ``docs/sbom_rc1.spdx.json`` from pinned ESP-IDF v6.1.1, uFBT/Flipper
Zero Firmware SDK, host Python runtime/test inputs, and repository firmware
component provenance. Runs offline and deterministically without requiring
initialized ``vendor/`` submodules or local SDK checkouts, and can optionally
cross-verify local ESP-IDF / uFBT installations when ``--idf-dir`` or
``--ufbt-dir`` are supplied.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "docs" / "sbom_rc1.spdx.json"
DEFAULT_CREATED = "2026-12-27T00:00:00Z"

# Pinned RC1-1 release candidate build/SDK/toolchain inventory.
PINNED_RC1_INPUTS: dict[str, Any] = {
    "release_version": "1.0.0-alpha.1",
    "checkpoint": "unified-rc1-1",
    "esp_idf": {
        "version": "6.1.1",
        "commit": "051e4c4eb20346e043cdd47bc388fde75ff8af63",
        "license": "Apache-2.0",
        "download": "https://github.com/espressif/esp-idf/tree/v6.1.1",
    },
    "xtensa_toolchain": {
        "version": "esp-15.2.0_20251204",
        "license": "GPL-3.0-or-later WITH GCC-exception-3.1",
        "download": "https://github.com/espressif/crosstool-NG/releases/tag/esp-15.2.0_20251204",
    },
    "flipper_sdk": {
        "version": "1.4.3",
        "api": "87.1",
        "hw_target": "f7",
        "channel": "release",
        "ref_commit": "e459e2d939db7f292d7dcfe6935b8fb2641409e3",
        "license": "GPL-3.0-or-later",
        "download": "https://github.com/flipperdevices/flipperzero-firmware/releases/tag/1.4.3",
    },
    "ufbt": {
        "version": "0.2.6",
        "license": "GPL-3.0-or-later",
        "download": "https://pypi.org/project/ufbt/0.2.6/",
    },
    "python": {
        "version": "3.13",
        "license": "PSF-2.0",
        "download": "https://www.python.org/downloads/",
    },
}

# Verified ESP-IDF v6.1.1 subcomponents linked into S3 unified_r2.elf.
ESP_IDF_COMPONENTS: list[dict[str, Any]] = [
    {
        "spdx_id": "SPDXRef-ESP-IDF",
        "name": "esp-idf",
        "version": "6.1.1",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/espressif/esp-idf/tree/051e4c4eb20346e043cdd47bc388fde75ff8af63",
        "license_declared": "Apache-2.0",
        "license_concluded": "Apache-2.0",
        "copyright": "Copyright (c) Espressif Systems (Shanghai) CO LTD",
        "purl": "pkg:github/espressif/esp-idf@v6.1.1",
        "comment": "Pinned ESP-IDF v6.1.1 (commit 051e4c4eb20346e043cdd47bc388fde75ff8af63) core drivers, HAL, SOC, NVS, bootloader_support, esp_event, esp_timer, esp_netif, esp_wifi/esp_phy wrappers.",
    },
    {
        "spdx_id": "SPDXRef-Apache-Mynewt-NimBLE",
        "name": "apache-mynewt-nimble",
        "version": "1.6.0",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/espressif/esp-nimble/tree/544bb668add673bc8ab66877773cfa86067df1ea",
        "license_declared": "Apache-2.0",
        "license_concluded": "Apache-2.0",
        "copyright": "Copyright (c) The Apache Software Foundation; Espressif Systems",
        "cpe": "cpe:2.3:a:apache:nimble:1.6.0:*:*:*:*:*:*:*",
        "comment": "BLE 5.0 host stack (Observer-only in rx_only; Observer+Broadcaster+Peripheral+Central+GATT+Security in public_unified).",
    },
    {
        "spdx_id": "SPDXRef-lwIP",
        "name": "lwip",
        "version": "2.2.0",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/espressif/esp-lwip/tree/c6f2f878e7b0f86033214b85547d579be43351e3",
        "license_declared": "BSD-3-Clause",
        "license_concluded": "BSD-3-Clause",
        "copyright": "Copyright (c) 2001-2004 Swedish Institute of Computer Science; lwIP Project",
        "cpe": "cpe:2.3:a:lwip_project:lwip:2.2.0:*:*:*:*:*:*:*",
        "comment": "Lightweight TCP/IP stack in ESP-IDF build_components (used for local SoftAP/STA lab socket exchange).",
    },
    {
        "spdx_id": "SPDXRef-MbedTLS",
        "name": "mbedtls",
        "version": "4.1.1",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/Mbed-TLS/mbedtls/tree/ce3f3485a121c100f58f36d700cb35b060f6e866",
        "license_declared": "Apache-2.0 OR GPL-2.0-or-later",
        "license_concluded": "Apache-2.0",
        "copyright": "Copyright (c) The Mbed TLS Contributors",
        "cpe": "cpe:2.3:a:trustedfirmware:mbed_tls:4.1.1:*:*:*:*:*:*:*",
        "comment": "Dual-licensed Apache-2.0 OR GPL-2.0-or-later; Apache-2.0 option elected for FlipperGotchi S3 distribution.",
    },
    {
        "spdx_id": "SPDXRef-TF-PSA-Crypto",
        "name": "tf-psa-crypto",
        "version": "1.1.1",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/Mbed-TLS/TF-PSA-Crypto",
        "license_declared": "Apache-2.0 OR GPL-2.0-or-later",
        "license_concluded": "Apache-2.0",
        "copyright": "Copyright (c) The Mbed TLS Contributors",
        "cpe": "cpe:2.3:a:trustedfirmware:tf-psa-crypto:1.1.1:*:*:*:*:*:*:*",
        "comment": "PSA Cryptography library (libtfpsacrypto.a) bundled inside Mbed TLS 4.1.1; Apache-2.0 option elected.",
    },
    {
        "spdx_id": "SPDXRef-FreeRTOS-Kernel",
        "name": "freertos-kernel",
        "version": "10.5.1",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/FreeRTOS/FreeRTOS-Kernel",
        "license_declared": "MIT",
        "license_concluded": "MIT",
        "copyright": "Copyright (c) Amazon.com, Inc. or its affiliates",
        "cpe": "cpe:2.3:o:amazon:freertos:10.5.1:*:*:*:*:*:*:*",
        "comment": "FreeRTOS SMP kernel with Espressif dual-core ESP32-S3 port.",
    },
    {
        "spdx_id": "SPDXRef-wpa-supplicant",
        "name": "wpa_supplicant",
        "version": "2.10",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://w1.fi/wpa_supplicant/",
        "license_declared": "BSD-3-Clause",
        "license_concluded": "BSD-3-Clause",
        "copyright": "Copyright (c) 2002-2022 Jouni Malinen and contributors",
        "cpe": "cpe:2.3:a:w1.fi:wpa_supplicant:2.10:*:*:*:*:*:*:*",
        "comment": "Espressif fork of wpa_supplicant 2.10 (BSD-only since Feb 2012; linked as libwpa_supplicant.a).",
    },
    {
        "spdx_id": "SPDXRef-picolibc",
        "name": "picolibc",
        "version": "1.8.10",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://keithp.com/git/picolibc",
        "license_declared": "BSD-3-Clause",
        "license_concluded": "BSD-3-Clause",
        "copyright": "Copyright (c) 2019 Keith Packard; The Newlib Project",
        "comment": "Active C standard library in ESP-IDF v6.1.1 RC1 builds (CONFIG_LIBC_PICOLIBC=y).",
    },
    {
        "spdx_id": "SPDXRef-newlib",
        "name": "newlib",
        "version": "4.5.0",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://sourceware.org/newlib/",
        "license_declared": "BSD-3-Clause",
        "license_concluded": "BSD-3-Clause",
        "copyright": "Copyright (c) Red Hat Incorporated and contributors",
        "cpe": "cpe:2.3:a:newlib_project:newlib:4.5.0:*:*:*:*:*:*:*",
        "comment": "Alternative C library shipped in ESP-IDF esp_libc (inactive when CONFIG_LIBC_PICOLIBC=y; listed for completeness).",
        "optional_only": True,
    },
    {
        "spdx_id": "SPDXRef-TLSF",
        "name": "tlsf",
        "version": "2867f688",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/espressif/tlsf/tree/2867f6883a12920b1969ff9624c0ab0e4185c2ce",
        "license_declared": "BSD-3-Clause",
        "license_concluded": "BSD-3-Clause",
        "copyright": "Copyright (c) 2006-2016 Matthew Conte",
        "comment": "Two-Level Segregated Fit heap allocator linked via libheap.a.",
    },
    {
        "spdx_id": "SPDXRef-ESP-WiFi-Lib",
        "name": "esp32-wifi-lib",
        "version": "ec08f0ce",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/espressif/esp32-wifi-lib/tree/ec08f0cee472c46e9e9c2c5f8180f74653e8c2dd",
        "license_declared": "Apache-2.0",
        "license_concluded": "Apache-2.0",
        "copyright": "Copyright (c) Espressif Systems (Shanghai) CO LTD",
        "comment": "Precompiled ESP32-S3 Wi-Fi archives (libcore.a, libespnow.a, libmesh.a, libnet80211.a, libpp.a, libsmartconfig.a, libwapi.a).",
    },
    {
        "spdx_id": "SPDXRef-ESP-PHY-Lib",
        "name": "esp-phy-lib",
        "version": "20f1db05",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/espressif/esp-phy-lib/tree/20f1db053a0e6cb9f1c09d255c43bf42483041d0",
        "license_declared": "Apache-2.0",
        "license_concluded": "Apache-2.0",
        "copyright": "Copyright (c) Espressif Systems (Shanghai) CO LTD",
        "comment": "Precompiled ESP32-S3 PHY/RF calibration archives (libphy.a, libbtbb.a, libbttestmode.a, librftest.a).",
    },
    {
        "spdx_id": "SPDXRef-ESP-Coex-Lib",
        "name": "esp-coex-lib",
        "version": "c758e7b5",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/espressif/esp-coex-lib/tree/c758e7b56e0fa22177a0539796e1df59978dc322",
        "license_declared": "Apache-2.0",
        "license_concluded": "Apache-2.0",
        "copyright": "Copyright (c) Espressif Systems (Shanghai) CO LTD",
        "comment": "Precompiled ESP32-S3 Wi-Fi/BLE coexistence archive (libcoexist.a).",
    },
    {
        "spdx_id": "SPDXRef-ESP-BT-Controller-Lib",
        "name": "esp32c3-bt-lib",
        "version": "0a08c4b3",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/espressif/esp32c3-bt-lib/tree/0a08c4b32f3666003080b662a1a61794da24ff0f",
        "license_declared": "Apache-2.0",
        "license_concluded": "Apache-2.0",
        "copyright": "Copyright (c) 2021 Espressif Systems (Shanghai) CO LTD",
        "comment": "Precompiled ESP32-S3 BLE link-layer controller archive (libbtdm_app.a).",
    },
    {
        "spdx_id": "SPDXRef-ESP-ROM-Headers",
        "name": "esp-rom-headers",
        "version": "6.1.1",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/espressif/esp-idf/tree/051e4c4eb20346e043cdd47bc388fde75ff8af63/components/esp_rom",
        "license_declared": "Apache-2.0",
        "license_concluded": "Apache-2.0",
        "copyright": "Copyright (c) 2010-2025 Espressif Systems (Shanghai) CO LTD",
        "comment": "ESP32-S3 ROM header declarations and linker scripts referencing on-chip mask ROM symbols.",
    },
    {
        "spdx_id": "SPDXRef-Xtensa-HAL",
        "name": "xtensa-hal",
        "version": "6.1.1",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/espressif/esp-idf/tree/051e4c4eb20346e043cdd47bc388fde75ff8af63/components/xtensa",
        "license_declared": "MIT AND Apache-2.0",
        "license_concluded": "MIT AND Apache-2.0",
        "copyright": "Copyright (c) 2015-2019 Cadence Design Systems, Inc.; Espressif Systems",
        "comment": "Xtensa LX7 architecture HAL headers and libxt_hal.a.",
    },
    {
        "spdx_id": "SPDXRef-libgcc-Xtensa",
        "name": "xtensa-esp-elf-libgcc",
        "version": "esp-15.2.0_20251204",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://github.com/espressif/crosstool-NG/releases/tag/esp-15.2.0_20251204",
        "license_declared": "GPL-3.0-or-later WITH GCC-exception-3.1",
        "license_concluded": "GPL-3.0-or-later WITH GCC-exception-3.1",
        "copyright": "Copyright (c) Free Software Foundation, Inc.",
        "comment": "GCC runtime support library (libgcc.a); GCC Runtime Library Exception 3.1 permits linking into non-GPL firmware.",
    },
    {
        "spdx_id": "SPDXRef-micro-ecc",
        "name": "micro-ecc",
        "version": "1.1",
        "supplier": "Person: Kenneth MacKay",
        "download": "https://github.com/kmackay/micro-ecc/tree/24c60e243580c7868f4334a1ba3123481fe1aa48",
        "license_declared": "BSD-2-Clause",
        "license_concluded": "BSD-2-Clause",
        "copyright": "Copyright (c) 2014 Kenneth MacKay",
        "comment": "ESP-IDF bootloader subproject component (ECDSA support if enabled in bootloader).",
        "optional_only": True,
    },
]

# Host Python runtime / optional peer-test / analysis dependencies.
PYTHON_PACKAGES: list[dict[str, Any]] = [
    {
        "spdx_id": "SPDXRef-Python-Runtime",
        "name": "python",
        "version": "3.13",
        "supplier": "Organization: Python Software Foundation",
        "download": "https://www.python.org/downloads/",
        "license_declared": "PSF-2.0",
        "license_concluded": "PSF-2.0",
        "copyright": "Copyright (c) Python Software Foundation",
        "relationship": "DEPENDS_ON",
        "comment": "Host Python interpreter required to run tools/, analysis/, and tests/.",
    },
    {
        "spdx_id": "SPDXRef-PyPI-pyserial",
        "name": "pyserial",
        "version": "3.5",
        "supplier": "Person: Chris Liechti",
        "download": "https://pypi.org/project/pyserial/3.5/",
        "license_declared": "BSD-3-Clause",
        "license_concluded": "BSD-3-Clause",
        "copyright": "Copyright (c) 2001-2020 Chris Liechti",
        "purl": "pkg:pypi/pyserial@3.5",
        "relationship": "DEPENDS_ON",
        "comment": "Host serial/USB-CDC communication library used by live runner, stream capture, and bridge tools.",
    },
    {
        "spdx_id": "SPDXRef-PyPI-esptool",
        "name": "esptool",
        "version": "5.2.0",
        "supplier": "Organization: Espressif Systems (Shanghai) CO LTD",
        "download": "https://pypi.org/project/esptool/5.2.0/",
        "license_declared": "GPL-2.0-or-later",
        "license_concluded": "GPL-2.0-or-later",
        "copyright": "Copyright (c) Espressif Systems (Shanghai) CO LTD and contributors",
        "purl": "pkg:pypi/esptool@5.2.0",
        "relationship": "OPTIONAL_DEPENDENCY_OF",
        "comment": "External standalone flashing CLI invoked as a separate process; NOT bundled inside FlipperGotchi source archives.",
    },
    {
        "spdx_id": "SPDXRef-PyPI-PyYAML",
        "name": "PyYAML",
        "version": "6.0.3",
        "supplier": "Organization: YAML Project",
        "download": "https://pypi.org/project/PyYAML/6.0.3/",
        "license_declared": "MIT",
        "license_concluded": "MIT",
        "copyright": "Copyright (c) 2017-2021 Ingy dot Net; 2006-2016 Kirill Simonov",
        "purl": "pkg:pypi/pyyaml@6.0.3",
        "relationship": "OPTIONAL_DEPENDENCY_OF",
        "comment": "Optional YAML parser available in host/IDF environment.",
    },
    {
        "spdx_id": "SPDXRef-PyPI-bleak",
        "name": "bleak",
        "version": "0.22+",
        "supplier": "Person: Henrik Blidh",
        "download": "https://pypi.org/project/bleak/",
        "license_declared": "MIT",
        "license_concluded": "MIT",
        "copyright": "Copyright (c) Henrik Blidh",
        "purl": "pkg:pypi/bleak",
        "relationship": "OPTIONAL_DEPENDENCY_OF",
        "comment": "Optional cross-platform BLE GATT Central driver used by tools/ble_gatt_peer_test.py.",
    },
    {
        "spdx_id": "SPDXRef-PyPI-cryptography",
        "name": "cryptography",
        "version": "48.0.0",
        "supplier": "Organization: Python Cryptographic Authority",
        "download": "https://pypi.org/project/cryptography/48.0.0/",
        "license_declared": "Apache-2.0 OR BSD-3-Clause",
        "license_concluded": "Apache-2.0",
        "copyright": "Copyright (c) Individual contributors / PyCA",
        "purl": "pkg:pypi/cryptography@48.0.0",
        "relationship": "OPTIONAL_DEPENDENCY_OF",
        "comment": "Optional benchmark dependency in analysis/bench_pmk.py.",
    },
    {
        "spdx_id": "SPDXRef-PyPI-pyshark",
        "name": "pyshark",
        "version": "0.6+",
        "supplier": "Person: KimiNewt",
        "download": "https://pypi.org/project/pyshark/",
        "license_declared": "MIT",
        "license_concluded": "MIT",
        "copyright": "Copyright (c) 2013 KimiNewt",
        "purl": "pkg:pypi/pyshark",
        "relationship": "OPTIONAL_DEPENDENCY_OF",
        "comment": "Optional offline PCAP inspector in analysis/inspect_wireshark.py (invokes external tshark / GPL-2.0-or-later).",
    },
    {
        "spdx_id": "SPDXRef-PyPI-passlib",
        "name": "passlib",
        "version": "1.7.4",
        "supplier": "Organization: Assurance Technologies, LLC",
        "download": "https://pypi.org/project/passlib/",
        "license_declared": "BSD-3-Clause",
        "license_concluded": "BSD-3-Clause",
        "copyright": "Copyright (c) 2008-2020 Assurance Technologies, LLC",
        "purl": "pkg:pypi/passlib",
        "relationship": "OPTIONAL_DEPENDENCY_OF",
        "comment": "Optional PBKDF2 benchmark dependency in analysis/bench_pmk.py.",
    },
]

# Pinned optional vendor study references (NOT linked/bundled in RC1-1 artifacts;
# tracked in SBOM strictly for provenance transparency & license-gate traceability).
VENDOR_REFERENCES: list[dict[str, Any]] = [
    {
        "spdx_id": "SPDXRef-Ref-ESP-SDR",
        "name": "esp-sdr",
        "version": "3ab3b65bb62f2d9427ee33c2c3b627427e729294",
        "supplier": "Organization: ESPARGOS",
        "download": "https://github.com/ESPARGOS/esp-sdr/tree/3ab3b65bb62f2d9427ee33c2c3b627427e729294",
        "license_declared": "GPL-3.0-or-later",
        "license_concluded": "GPL-3.0-or-later",
        "copyright": "Copyright (c) ESPARGOS contributors",
        "comment": "REFERENCE ONLY (uninitialized submodule). Hardware register/ROM findings acknowledged in sdr_rx.c; RED-GATE provenance review required before public S3 distribution.",
    },
    {
        "spdx_id": "SPDXRef-Ref-NoModem",
        "name": "NoModem",
        "version": "c47d28d62d4e1b0a96826e987c8fd857d81acecb",
        "supplier": "Person: Jonathan Muller",
        "download": "https://github.com/jonathanmuller/NoModem/tree/c47d28d62d4e1b0a96826e987c8fd857d81acecb",
        "license_declared": "AGPL-3.0-or-later",
        "license_concluded": "AGPL-3.0-or-later",
        "copyright": "Copyright (c) Jonathan Muller",
        "comment": "REFERENCE ONLY (uninitialized submodule). Hardware register/ROM findings acknowledged in sdr_rx.c; NOT linked. RED-GATE provenance review required.",
    },
    {
        "spdx_id": "SPDXRef-Ref-FlipperWiFiMarauder",
        "name": "flipperzero-wifi-marauder",
        "version": "13e93181f0d515fcb858cdec555cedc5364c45ea",
        "supplier": "Person: 0xchocolate",
        "download": "https://github.com/0xchocolate/flipperzero-wifi-marauder/tree/13e93181f0d515fcb858cdec555cedc5364c45ea",
        "license_declared": "GPL-3.0-or-later",
        "license_concluded": "GPL-3.0-or-later",
        "copyright": "Copyright (c) 0xchocolate and contributors",
        "comment": "REFERENCE ONLY (uninitialized submodule). Historical UI/workflow inspiration; verify no copied code snippets remain in firmware/flipper_app/.",
    },
    {
        "spdx_id": "SPDXRef-Ref-ESP32Marauder",
        "name": "ESP32Marauder",
        "version": "d9197cf063cede379104ca8673c2d952d66575a3",
        "supplier": "Person: justcallmekoko",
        "download": "https://github.com/justcallmekoko/ESP32Marauder/tree/d9197cf063cede379104ca8673c2d952d66575a3",
        "license_declared": "MIT",
        "license_concluded": "MIT",
        "copyright": "Copyright (c) justcallmekoko",
        "comment": "REFERENCE ONLY (uninitialized submodule). Legacy S2 command/behavior baseline; NOT linked into RC1-1 S3 unified firmware.",
    },
    {
        "spdx_id": "SPDXRef-Ref-newmodem",
        "name": "newmodem",
        "version": "68d3b533c653906fca58b8353e505f27dad5e092",
        "supplier": "Person: HeroesLament",
        "download": "https://github.com/HeroesLament/newmodem/tree/68d3b533c653906fca58b8353e505f27dad5e092",
        "license_declared": "MIT OR Apache-2.0",
        "license_concluded": "MIT OR Apache-2.0",
        "copyright": "Copyright (c) HeroesLament",
        "comment": "REFERENCE ONLY (uninitialized submodule). 5G NR research reference; no Rust nrwave code linked in RC1-1.",
    },
]

SPDX_ID_RE = re.compile(r"^SPDXRef-[A-Za-z0-9.-]+$")
LICENSE_REF_RE = re.compile(r"\bLicenseRef-[A-Za-z0-9.-]+\b")
PRIVATE_PATH_LEAK_RE = re.compile(r"(?i)(?:[a-z]:[\\/]+Users[\\/]+|/(?:home|Users)/|Dropbox[\\/])")


def _git_head(repo_root: Path) -> str:
    try:
        return subprocess.check_output(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def verify_local_pins(
    *,
    idf_dir: Path | None = None,
    ufbt_dir: Path | None = None,
) -> dict[str, Any]:
    """Read-only verification of optional local ESP-IDF / uFBT installations against pinned versions."""
    checks: dict[str, Any] = {}
    if idf_dir is not None and idf_dir.exists():
        try:
            rev = subprocess.check_output(
                ["git", "-C", str(idf_dir), "rev-parse", "HEAD"],
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
            checks["esp_idf_commit_match"] = rev == PINNED_RC1_INPUTS["esp_idf"]["commit"]
            checks["esp_idf_actual_commit"] = rev
        except (OSError, subprocess.CalledProcessError):
            checks["esp_idf_commit_match"] = False
    if ufbt_dir is not None and ufbt_dir.exists():
        state_path = ufbt_dir / "ufbt_state.json"
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            checks["ufbt_sdk_version_match"] = state.get("version") == PINNED_RC1_INPUTS["flipper_sdk"]["version"]
            checks["ufbt_sdk_actual_version"] = state.get("version")
            checks["ufbt_sdk_channel"] = state.get("channel")
    return checks


def _make_package(
    *,
    spdx_id: str,
    name: str,
    version: str,
    supplier: str,
    download: str,
    license_declared: str,
    license_concluded: str,
    copyright_text: str,
    comment: str,
    license_comments: str | None = None,
    purl: str | None = None,
    cpe: str | None = None,
    checksum_sha256: str | None = None,
) -> dict[str, Any]:
    pkg: dict[str, Any] = {
        "SPDXID": spdx_id,
        "name": name,
        "versionInfo": version,
        "downloadLocation": download,
        "filesAnalyzed": False,
        "supplier": supplier,
        "licenseConcluded": license_concluded,
        "licenseDeclared": license_declared,
        "copyrightText": copyright_text,
        "comment": comment,
    }
    if license_comments:
        pkg["licenseComments"] = license_comments
    ext_refs: list[dict[str, str]] = []
    if purl:
        ext_refs.append({
            "referenceCategory": "PACKAGE-MANAGER",
            "referenceType": "purl",
            "referenceLocator": purl,
        })
    if cpe:
        ext_refs.append({
            "referenceCategory": "SECURITY",
            "referenceType": "cpe23Type",
            "referenceLocator": cpe,
        })
    if ext_refs:
        pkg["externalRefs"] = ext_refs
    if checksum_sha256:
        pkg["checksums"] = [{"algorithm": "SHA256", "checksumValue": checksum_sha256}]
    return pkg


def generate_sbom(
    repo_root: Path = ROOT,
    *,
    created: str = DEFAULT_CREATED,
    source_commit: str | None = None,
) -> dict[str, Any]:
    """Generate the complete SPDX 2.3 JSON document for FlipperGotchi RC1-1."""
    commit = source_commit or _git_head(repo_root)
    rel_ver = PINNED_RC1_INPUTS["release_version"]
    checkpoint = PINNED_RC1_INPUTS["checkpoint"]

    license_path = repo_root / "LICENSE"
    license_sha = (
        hashlib.sha256(license_path.read_bytes()).hexdigest()
        if license_path.exists()
        else "unknown"
    )

    packages: list[dict[str, Any]] = []
    relationships: list[dict[str, str]] = []

    # 1. Top-level RC1-1 release candidate deliverables
    top_deliverables = [
        _make_package(
            spdx_id="SPDXRef-FlipperGotchi-S3-PublicUnified",
            name="flippergotchi-s3-public-unified",
            version=f"{rel_ver}+{checkpoint}",
            supplier="Person: Haotian Hang",
            download="https://github.com/haotianh9/flippergotchi",
            license_declared="LicenseRef-MITNC-1.0",
            license_concluded="NOASSERTION",
            copyright_text="Copyright (c) 2026 Haotian Hang",
            comment=(
                f"Primary ESP32-S3 unified firmware (public_unified profile, boots DISARMED, "
                f"FG_LAB_TX_ENABLE=y, FG_LAB_SDR_TX_ENABLE=n, source commit {commit}). "
                f"All linked ESP-IDF v6.1.1 libraries are permissive (Apache-2.0/MIT/BSD/GCC-exception-3.1); "
                f"distribution clearance gated on sdr_rx provenance review."
            ),
            license_comments=(
                "NOASSERTION pending Maintainer Licensing Decision Gate (THIRD_PARTY_NOTICES.md): "
                "sdr_rx.c acknowledges hardware register/ROM findings from esp-sdr (GPL-3.0-or-later) "
                "and NoModem (AGPL-3.0-or-later). If sdr_rx is determined to be a copyleft derivative, "
                "LicenseRef-MITNC-1.0 Section 2 is incompatible and requires relicensing or omission."
            ),
        ),
        _make_package(
            spdx_id="SPDXRef-FlipperGotchi-S3-RxOnly",
            name="flippergotchi-s3-rx-only",
            version=f"{rel_ver}+{checkpoint}",
            supplier="Person: Haotian Hang",
            download="https://github.com/haotianh9/flippergotchi",
            license_declared="LicenseRef-MITNC-1.0",
            license_concluded="NOASSERTION",
            copyright_text="Copyright (c) 2026 Haotian Hang",
            comment=(
                f"Optional compile-time receive-only ESP32-S3 unified firmware (rx_only profile, "
                f"0 TX symbols enforced by no_tx.cmake, source commit {commit})."
            ),
            license_comments=(
                "NOASSERTION pending the same sdr_rx provenance review as public_unified "
                "(sdr_rx.c is compiled in rx_only for passive spectrum/IQ capture)."
            ),
        ),
        _make_package(
            spdx_id="SPDXRef-FlipperGotchi-FlipperFAP-Release",
            name="flippergotchi-fap-release",
            version=f"{rel_ver}+{checkpoint}",
            supplier="Person: Haotian Hang",
            download="https://github.com/haotianh9/flippergotchi",
            license_declared="LicenseRef-MITNC-1.0",
            license_concluded="NOASSERTION",
            copyright_text="Copyright (c) 2026 Haotian Hang",
            comment=(
                f"Flipper Zero external application (flippergotchi.fap, release profile, "
                f"Target f7, API 87.1, source commit {commit}). Relocatable ARM ELF dynamically "
                f"resolving 148 Furi/HAL/GUI/Storage symbols against GPL-3.0 Flipper firmware."
            ),
            license_comments=(
                "CRITICAL COMPATIBILITY GATE (THIRD_PARTY_NOTICES.md): Flipper Zero Firmware SDK "
                "is GPL-3.0-or-later with no linking exception. Dynamic in-address-space linkage "
                "against GPL-3.0 Furi APIs is widely interpreted as creating a combined/derivative "
                "work incompatible with LicenseRef-MITNC-1.0 Section 2 (GPL-3.0 sections 7 & 10). "
                "Owner must elect GPL-3.0-or-later for firmware/flipper_app/ or omit prebuilt FAP "
                "until legal clearance."
            ),
        ),
        _make_package(
            spdx_id="SPDXRef-FlipperGotchi-HostTools",
            name="flippergotchi-host-tools",
            version=f"{rel_ver}+{checkpoint}",
            supplier="Person: Haotian Hang",
            download="https://github.com/haotianh9/flippergotchi",
            license_declared="LicenseRef-MITNC-1.0",
            license_concluded="LicenseRef-MITNC-1.0",
            copyright_text="Copyright (c) 2026 Haotian Hang",
            comment=(
                f"Original host Python CLI tools, analysis suite, and regression tests "
                f"(tools/, analysis/, tests/, source commit {commit}). Uses permissive runtime "
                f"dependencies (Python stdlib + pyserial BSD-3-Clause); external GPL tools "
                f"(esptool, ufbt, tshark) are separate optional CLI executables."
            ),
        ),
    ]
    packages.extend(top_deliverables)

    # First-party S3 component groups (clean-room vs provenance-gated)
    packages.append(
        _make_package(
            spdx_id="SPDXRef-FG-S3-CleanRoom-Core",
            name="flippergotchi-s3-core-components",
            version=checkpoint,
            supplier="Person: Haotian Hang",
            download="https://github.com/haotianh9/flippergotchi",
            license_declared="LicenseRef-MITNC-1.0",
            license_concluded="LicenseRef-MITNC-1.0",
            copyright_text="Copyright (c) 2026 Haotian Hang",
            comment=(
                "Original FlipperGotchi S3 components: main/app_main.c, radio_hal, radio_kernel, "
                "observation, dsp, safety (fg_tx_gate/fg_tx_power), wifi_rx, ble_rx, flipper_compat, "
                "cell_abi, cell_pss (3GPP TS 36.211/36.212), nr_sync (3GPP TS 38.211/38.212)."
            ),
        )
    )
    packages.append(
        _make_package(
            spdx_id="SPDXRef-FG-S3-SDR-Adapter",
            name="flippergotchi-s3-sdr-rx-adapter",
            version=checkpoint,
            supplier="Person: Haotian Hang",
            download="https://github.com/haotianh9/flippergotchi",
            license_declared="LicenseRef-MITNC-1.0",
            license_concluded="NOASSERTION",
            copyright_text="Copyright (c) 2026 Haotian Hang",
            comment=(
                "components/sdr_rx/{sdr_rx.c,include/sdr_rx.h,radio_guard.ld}. Uses ESP32-S3 MAC dump "
                "registers and ROM/librftest symbols documented by ESPARGOS/esp-sdr (GPL-3.0-or-later) "
                "and NoModem (AGPL-3.0-or-later). sdr_tx.c is compile-time disabled in public_unified and rx_only."
            ),
            license_comments="RED-GATE provenance review open; see THIRD_PARTY_NOTICES.md.",
        )
    )

    for s3_pkg in ("SPDXRef-FlipperGotchi-S3-PublicUnified", "SPDXRef-FlipperGotchi-S3-RxOnly"):
        relationships.append({
            "spdxElementId": s3_pkg,
            "relationshipType": "CONTAINS",
            "relatedSpdxElement": "SPDXRef-FG-S3-CleanRoom-Core",
        })
        relationships.append({
            "spdxElementId": s3_pkg,
            "relationshipType": "CONTAINS",
            "relatedSpdxElement": "SPDXRef-FG-S3-SDR-Adapter",
        })

    # 2. ESP-IDF v6.1.1 & linked C/runtime components
    for comp in ESP_IDF_COMPONENTS:
        packages.append(
            _make_package(
                spdx_id=comp["spdx_id"],
                name=comp["name"],
                version=comp["version"],
                supplier=comp["supplier"],
                download=comp["download"],
                license_declared=comp["license_declared"],
                license_concluded=comp["license_concluded"],
                copyright_text=comp["copyright"],
                comment=comp["comment"],
                purl=comp.get("purl"),
                cpe=comp.get("cpe"),
            )
        )
        rel_type = "OPTIONAL_DEPENDENCY_OF" if comp.get("optional_only") else "STATIC_LINK"
        for s3_pkg in ("SPDXRef-FlipperGotchi-S3-PublicUnified", "SPDXRef-FlipperGotchi-S3-RxOnly"):
            if rel_type == "STATIC_LINK":
                relationships.append({
                    "spdxElementId": s3_pkg,
                    "relationshipType": "STATIC_LINK",
                    "relatedSpdxElement": comp["spdx_id"],
                })
            else:
                relationships.append({
                    "spdxElementId": comp["spdx_id"],
                    "relationshipType": "OPTIONAL_DEPENDENCY_OF",
                    "relatedSpdxElement": s3_pkg,
                })

    # 3. Flipper Zero Firmware SDK & uFBT build tool
    f_sdk = PINNED_RC1_INPUTS["flipper_sdk"]
    packages.append(
        _make_package(
            spdx_id="SPDXRef-FlipperZero-SDK",
            name="flipperzero-firmware-sdk",
            version=f"{f_sdk['version']}-api-{f_sdk['api']}",
            supplier="Organization: Flipper Devices Inc.",
            download=f_sdk["download"],
            license_declared=f_sdk["license"],
            license_concluded=f_sdk["license"],
            copyright_text="Copyright (c) Flipper Devices Inc. and contributors",
            purl=f"pkg:github/flipperdevices/flipperzero-firmware@{f_sdk['version']}",
            comment=(
                f"Flipper Zero target {f_sdk['hw_target']} ({f_sdk['channel']} channel) SDK headers "
                f"and api_symbols.csv (API {f_sdk['api']}); vendor reference pin {f_sdk['ref_commit']}. "
                f"GPL-3.0-or-later with no linking exception."
            ),
        )
    )
    ufbt = PINNED_RC1_INPUTS["ufbt"]
    packages.append(
        _make_package(
            spdx_id="SPDXRef-uFBT",
            name="ufbt",
            version=ufbt["version"],
            supplier="Organization: Flipper Devices Inc.",
            download=ufbt["download"],
            license_declared=ufbt["license"],
            license_concluded=ufbt["license"],
            copyright_text="Copyright (c) Flipper Devices Inc.",
            purl=f"pkg:pypi/ufbt@{ufbt['version']}",
            comment="Micro Flipper Build Tool used to compile flippergotchi.fap (build tool only; not linked into output).",
        )
    )
    relationships.append({
        "spdxElementId": "SPDXRef-FlipperGotchi-FlipperFAP-Release",
        "relationshipType": "DYNAMIC_LINK",
        "relatedSpdxElement": "SPDXRef-FlipperZero-SDK",
    })
    relationships.append({
        "spdxElementId": "SPDXRef-uFBT",
        "relationshipType": "BUILD_TOOL_OF",
        "relatedSpdxElement": "SPDXRef-FlipperGotchi-FlipperFAP-Release",
    })

    # 4. Host Python dependencies
    for py_pkg in PYTHON_PACKAGES:
        packages.append(
            _make_package(
                spdx_id=py_pkg["spdx_id"],
                name=py_pkg["name"],
                version=py_pkg["version"],
                supplier=py_pkg["supplier"],
                download=py_pkg["download"],
                license_declared=py_pkg["license_declared"],
                license_concluded=py_pkg["license_concluded"],
                copyright_text=py_pkg["copyright"],
                comment=py_pkg["comment"],
                purl=py_pkg.get("purl"),
            )
        )
        if py_pkg["relationship"] == "DEPENDS_ON":
            relationships.append({
                "spdxElementId": "SPDXRef-FlipperGotchi-HostTools",
                "relationshipType": "DEPENDS_ON",
                "relatedSpdxElement": py_pkg["spdx_id"],
            })
        else:
            relationships.append({
                "spdxElementId": py_pkg["spdx_id"],
                "relationshipType": "OPTIONAL_DEPENDENCY_OF",
                "relatedSpdxElement": "SPDXRef-FlipperGotchi-HostTools",
            })

    # 5. Reference-only upstreams (uninitialized in CI; tracked for provenance transparency)
    for ref in VENDOR_REFERENCES:
        packages.append(
            _make_package(
                spdx_id=ref["spdx_id"],
                name=ref["name"],
                version=ref["version"],
                supplier=ref["supplier"],
                download=ref["download"],
                license_declared=ref["license_declared"],
                license_concluded=ref["license_concluded"],
                copyright_text=ref["copyright"],
                comment=ref["comment"],
            )
        )
    relationships.append({
        "spdxElementId": "SPDXRef-FG-S3-SDR-Adapter",
        "relationshipType": "OTHER",
        "relatedSpdxElement": "SPDXRef-Ref-ESP-SDR",
        "comment": "Acknowledged hardware register/ROM findings reference (not linked); provenance review open.",
    })
    relationships.append({
        "spdxElementId": "SPDXRef-FG-S3-SDR-Adapter",
        "relationshipType": "OTHER",
        "relatedSpdxElement": "SPDXRef-Ref-NoModem",
        "comment": "Acknowledged hardware register/ROM findings reference (not linked); provenance review open.",
    })
    relationships.append({
        "spdxElementId": "SPDXRef-FlipperGotchi-FlipperFAP-Release",
        "relationshipType": "OTHER",
        "relatedSpdxElement": "SPDXRef-Ref-FlipperWiFiMarauder",
        "comment": "Historical UI/workflow inspiration reference (not linked); verify zero copied code.",
    })
    relationships.append({
        "spdxElementId": "SPDXRef-FlipperGotchi-S3-PublicUnified",
        "relationshipType": "OTHER",
        "relatedSpdxElement": "SPDXRef-Ref-ESP32Marauder",
        "comment": "Historical S2 command/behavior baseline reference (not linked).",
    })
    relationships.append({
        "spdxElementId": "SPDXRef-FG-S3-CleanRoom-Core",
        "relationshipType": "OTHER",
        "relatedSpdxElement": "SPDXRef-Ref-newmodem",
        "comment": "5G NR study reference (not linked).",
    })

    describes = [
        "SPDXRef-FlipperGotchi-S3-PublicUnified",
        "SPDXRef-FlipperGotchi-S3-RxOnly",
        "SPDXRef-FlipperGotchi-FlipperFAP-Release",
        "SPDXRef-FlipperGotchi-HostTools",
    ]
    for target_id in describes:
        relationships.insert(
            0,
            {
                "spdxElementId": "SPDXRef-DOCUMENT",
                "relationshipType": "DESCRIBES",
                "relatedSpdxElement": target_id,
            },
        )

    doc: dict[str, Any] = {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": f"FlipperGotchi-{checkpoint}-SBOM",
        "documentNamespace": f"https://github.com/haotianh9/flippergotchi/spdx/{checkpoint}",
        "creationInfo": {
            "created": created,
            "creators": [
                "Tool: FlipperGotchi-generate_release_sbom.py-1.0",
                "Person: Haotian Hang",
            ],
            "licenseListVersion": "3.25",
            "comment": (
                f"Machine-readable SPDX 2.3 SBOM for FlipperGotchi {rel_ver} ({checkpoint}). "
                f"Records pinned SDK/toolchain/library inputs and open licensing gates "
                f"(see THIRD_PARTY_NOTICES.md). Not a legal clearance certificate."
            ),
        },
        "documentDescribes": describes,
        "packages": packages,
        "relationships": relationships,
        "hasExtractedLicensingInfos": [
            {
                "licenseId": "LicenseRef-MITNC-1.0",
                "name": "FlipperGotchi Source-Available License (MITNC-1.0; custom)",
                "extractedText": (
                    f"Custom non-OSI source-available license with Section 2 Excluded Party "
                    f"(Anthropic, PBC and affiliates) clause; scoped strictly to rights-cleared "
                    f"original FlipperGotchi material per Section 0. Canonical full text in "
                    f"repository root LICENSE (SHA-256: {license_sha})."
                ),
                "seeAlsos": ["https://github.com/haotianh9/flippergotchi/blob/master/LICENSE"],
                "comment": "Non-OSI source-available license; incompatible with GPL-3.0/AGPL-3.0 combined works.",
            }
        ],
    }
    return doc


def validate_spdx_document(doc: dict[str, Any]) -> list[str]:
    """Validate structural, referential, licensing, and privacy invariants of an SPDX 2.3 JSON dict."""
    errors: list[str] = []
    if doc.get("spdxVersion") != "SPDX-2.3":
        errors.append(f"spdxVersion must be 'SPDX-2.3', got {doc.get('spdxVersion')!r}")
    if doc.get("dataLicense") != "CC0-1.0":
        errors.append(f"dataLicense must be 'CC0-1.0', got {doc.get('dataLicense')!r}")
    if doc.get("SPDXID") != "SPDXRef-DOCUMENT":
        errors.append(f"SPDXID must be 'SPDXRef-DOCUMENT', got {doc.get('SPDXID')!r}")
    for req in ("name", "documentNamespace", "creationInfo", "packages", "relationships", "documentDescribes"):
        if req not in doc:
            errors.append(f"missing required top-level field: {req}")

    ci = doc.get("creationInfo", {})
    if not isinstance(ci, dict) or not ci.get("created") or not ci.get("creators"):
        errors.append("creationInfo must define non-empty 'created' and 'creators'")

    extracted_ids = {
        item.get("licenseId")
        for item in doc.get("hasExtractedLicensingInfos", [])
        if isinstance(item, dict) and item.get("licenseId")
    }

    pkg_ids: set[str] = set()
    for idx, pkg in enumerate(doc.get("packages", [])):
        if not isinstance(pkg, dict):
            errors.append(f"packages[{idx}] is not an object")
            continue
        pid = pkg.get("SPDXID", "")
        if not isinstance(pid, str) or not SPDX_ID_RE.match(pid):
            errors.append(f"packages[{idx}] has invalid SPDXID: {pid!r}")
        elif pid in pkg_ids:
            errors.append(f"duplicate package SPDXID: {pid}")
        else:
            pkg_ids.add(pid)
        for field in ("name", "versionInfo", "downloadLocation", "licenseConcluded", "licenseDeclared", "copyrightText"):
            if not pkg.get(field):
                errors.append(f"package {pid or idx} missing non-empty field: {field}")
        for lfield in ("licenseDeclared", "licenseConcluded"):
            val = str(pkg.get(lfield, ""))
            for ref in LICENSE_REF_RE.findall(val):
                if ref not in extracted_ids:
                    errors.append(f"package {pid} references undefined {ref} in {lfield}")

    valid_ids = pkg_ids | {"SPDXRef-DOCUMENT", "NONE", "NOASSERTION"}
    for target in doc.get("documentDescribes", []):
        if target not in pkg_ids:
            errors.append(f"documentDescribes references unknown package: {target}")

    for idx, rel in enumerate(doc.get("relationships", [])):
        if not isinstance(rel, dict):
            errors.append(f"relationships[{idx}] is not an object")
            continue
        src = rel.get("spdxElementId")
        dst = rel.get("relatedSpdxElement")
        rtype = rel.get("relationshipType")
        if src not in valid_ids:
            errors.append(f"relationships[{idx}] unknown spdxElementId: {src}")
        if dst not in valid_ids:
            errors.append(f"relationships[{idx}] unknown relatedSpdxElement: {dst}")
        if not rtype:
            errors.append(f"relationships[{idx}] missing relationshipType")

    # Privacy check: ensure no private workstation paths leaked into SBOM text
    serialized = json.dumps(doc, ensure_ascii=True)
    if PRIVATE_PATH_LEAK_RE.search(serialized):
        errors.append("private workstation path detected inside SBOM document")

    return errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo-root", type=Path, default=ROOT, help="Repository root directory")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output SPDX JSON file path")
    ap.add_argument("--created", default=DEFAULT_CREATED, help="ISO-8601 UTC timestamp for creationInfo.created")
    ap.add_argument("--source-commit", default=None, help="Override recorded source commit SHA")
    ap.add_argument("--idf-dir", type=Path, default=None, help="Optional local ESP-IDF checkout to verify pinned commit")
    ap.add_argument("--ufbt-dir", type=Path, default=None, help="Optional local ~/.ufbt/current dir to verify SDK pin")
    ap.add_argument("--validate", action="store_true", help="Validate existing --out SBOM without overwriting")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.validate:
        if not args.out.exists():
            print(f"SBOM validation FAILED: {args.out} does not exist", file=sys.stderr)
            return 1
        doc = json.loads(args.out.read_text(encoding="utf-8"))
        errors = validate_spdx_document(doc)
        if errors:
            print(f"SBOM validation FAILED ({len(errors)} error(s)):", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
            return 1
        print(
            f"SBOM validation OK: {args.out.name} "
            f"({len(doc['packages'])} packages, {len(doc['relationships'])} relationships)"
        )
        return 0

    pin_checks = verify_local_pins(idf_dir=args.idf_dir, ufbt_dir=args.ufbt_dir)
    doc = generate_sbom(args.repo_root, created=args.created, source_commit=args.source_commit)
    errors = validate_spdx_document(doc)
    if errors:
        print(f"Generated SBOM failed validation ({len(errors)} error(s)):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    print(
        f"Generated valid SPDX 2.3 SBOM -> {args.out} "
        f"({len(doc['packages'])} packages, {len(doc['relationships'])} relationships)"
    )
    if pin_checks:
        print("Local SDK pin cross-checks:", json.dumps(pin_checks, sort_keys=True))
        if not all(v for k, v in pin_checks.items() if k.endswith("_match")):
            print("WARNING: local SDK installation differs from RC1-1 pinned versions", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
