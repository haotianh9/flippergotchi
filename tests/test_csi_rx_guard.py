# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline regression suite for ESP32-S3 CSI RX-descriptor bounds guard & CI compatibility gate.

Covers:
  1. Static C & CMake contract checks on ``components/wifi_rx/wifi_rx.c``,
     ``components/wifi_rx/CMakeLists.txt``, and ``components/safety/CMakeLists.txt``.
  2. Exact Python mirror model of ``fg_guarded_process_rx_suc_data()`` and
     ``__wrap_wdev_funcs_init()`` across every boundary condition:
     ``buf == NULL``, real truncated HT A-MPDU killer frames (``first_len=152`` and
     ``first_len=192`` with ``csi_len=256``), exact lower/upper bounds on
     ``first_len``, ``first_size``, ``44 + csi_len``, ``48 + csi_len``,
     multi-descriptor ``end_len > end_size``, ``wDev_DiscardFrame`` recycle path,
     and zero false drops across exhaustive valid CSI and non-CSI descriptors.
  3. Host-C compilation & execution of the actual ``fg_guarded_process_rx_suc_data``
     and ``__wrap_wdev_funcs_init`` functions extracted directly from ``wifi_rx.c``
     when ``gcc`` is available on ``PATH`` (runs on Linux CI GCC 15; skips cleanly
     on Windows hosts without ``gcc``).
  4. Unit and local-ELF integration tests for ``tools/check_esp_idf_csi_guard_compat.py``.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
UNIFIED = ROOT / "firmware" / "esp32_firmware" / "unified"
WIFI_RX_C = UNIFIED / "components" / "wifi_rx" / "wifi_rx.c"
WIFI_RX_H = UNIFIED / "components" / "wifi_rx" / "include" / "wifi_rx.h"
WIFI_RX_CMAKE = UNIFIED / "components" / "wifi_rx" / "CMakeLists.txt"
SAFETY_CMAKE = UNIFIED / "components" / "safety" / "CMakeLists.txt"

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import check_esp_idf_csi_guard_compat as compat  # noqa: E402

FG_WDEV_FUNCS_TABLE_BYTES = 0x310
FG_WDEV_PROCESS_RX_SUC_OFFSET = 0x1F4
FG_WDEV_RX_CTRL_PRE_CSI_BYTES = 44
FG_WDEV_RX_CTRL_TOTAL_BYTES = 48


def make_desc_word0(size: int, length: int, *, eof: int = 1, owner: int = 0) -> int:
    """Encode ESP32-S3 Wi-Fi RX DMA descriptor word0."""
    return (size & 0xFFF) | ((length & 0xFFF) << 12) | ((eof & 1) << 30) | ((owner & 1) << 31)


def make_rx_w7(csi_raw_len: int) -> int:
    """Encode rx_ctrl word7 bits 8..17 carrying raw unaligned CSI byte length."""
    return (csi_raw_len & 0x3FF) << 8


def rom_wdev_csi_len_align(rx_w7: int) -> int:
    """Exact mirror of ESP32-S3 ROM wdev_csi_len_align() (0x40040f14)."""
    if (rx_w7 & 0x0003FF00) == 0:
        return 0
    return (((rx_w7 >> 8) & 0x3FF) + 3) & ~3


@dataclass
class MockRxDesc:
    word0: int
    has_buf: bool = True
    rx_w0: int = 0
    rx_w1: int = 0
    rx_w7: int = 0


@dataclass
class GuardStats:
    hook_installs: int = 0
    rx_total: int = 0
    rx_csi_ok: int = 0
    rx_desc_drops: int = 0
    last_first_w0: int = 0
    last_end_w0: int = 0
    last_rx_w0: int = 0
    last_rx_w1: int = 0
    last_rx_w7: int = 0
    last_cnt: int = 0
    last_csi_len: int = 0
    last_promisc: int = 0


@dataclass
class PythonRxGuardModel:
    """Bit-accurate Python mirror of wifi_rx.c RX-descriptor guard & wdev_funcs hook."""

    stats: GuardStats = field(default_factory=GuardStats)
    promisc_flag: int = 1
    discarded_calls: list[tuple[MockRxDesc | None, int]] = field(default_factory=list)
    forwarded_calls: list[tuple[MockRxDesc | None, int]] = field(default_factory=list)
    hook_installed: bool = False

    def wrap_wdev_funcs_init(
        self,
        table: list[str | None] | None,
        *,
        real_rc: int = 0,
        ptr_size: int = 4,
    ) -> int:
        if real_rc != 0 or table is None:
            return real_rc
        n_slots = FG_WDEV_FUNCS_TABLE_BYTES // ptr_size
        slot = FG_WDEV_PROCESS_RX_SUC_OFFSET // ptr_size
        target = "wDev_ProcessRxSucData"
        if slot >= len(table) or table[slot] != target:
            slot = n_slots
            for idx in range(min(n_slots, len(table))):
                if table[idx] == target:
                    slot = idx
                    break
        if slot < min(n_slots, len(table)):
            table[slot] = "fg_guarded_process_rx_suc_data"
            self.hook_installed = True
            self.stats.hook_installs += 1
        return real_rc

    def guarded_process_rx_suc_data(
        self,
        first: MockRxDesc | None,
        rx_desc_end: MockRxDesc | None,
        cnt: int,
    ) -> str:
        """Return 'discarded' or 'forwarded' matching wifi_rx.c:fg_guarded_process_rx_suc_data."""
        self.stats.rx_total += 1
        if first is not None and rx_desc_end is not None and cnt > 0:
            first_w0 = first.word0
            first_size = first_w0 & 0xFFF
            first_len = (first_w0 >> 12) & 0xFFF

            csi_len = 0
            rx_w0 = 0
            rx_w1 = 0
            rx_w7 = 0
            if first.has_buf:
                rx_w0 = first.rx_w0
                rx_w1 = first.rx_w1
                rx_w7 = first.rx_w7
                csi_len = rom_wdev_csi_len_align(rx_w7)

            min_needed = (
                (FG_WDEV_RX_CTRL_TOTAL_BYTES + csi_len)
                if csi_len > 0
                else FG_WDEV_RX_CTRL_PRE_CSI_BYTES
            )
            bad = (
                (not first.has_buf)
                or (first_len < min_needed)
                or (first_size > 0 and first_len > first_size)
                or (first_size > 0 and (FG_WDEV_RX_CTRL_PRE_CSI_BYTES + csi_len) > first_size)
            )
            end_w0 = rx_desc_end.word0
            if (not bad) and (rx_desc_end is not first):
                end_size = end_w0 & 0xFFF
                end_len = (end_w0 >> 12) & 0xFFF
                if end_size > 0 and end_len > end_size:
                    bad = True

            if bad:
                self.stats.rx_desc_drops += 1
                self.stats.last_first_w0 = first_w0
                self.stats.last_end_w0 = end_w0
                self.stats.last_rx_w0 = rx_w0
                self.stats.last_rx_w1 = rx_w1
                self.stats.last_rx_w7 = rx_w7
                self.stats.last_cnt = cnt
                self.stats.last_csi_len = csi_len
                self.stats.last_promisc = self.promisc_flag
                self.discarded_calls.append((rx_desc_end, cnt))
                return "discarded"

            if csi_len > 0:
                self.stats.rx_csi_ok += 1

        self.forwarded_calls.append((rx_desc_end, cnt))
        return "forwarded"


def _extract_wifi_rx_guard_c_snippet() -> str:
    """Extract the exact guard types & functions from wifi_rx.c for native host-C testing."""
    src = WIFI_RX_C.read_text(encoding="utf-8")
    m = re.search(
        r"(#define FG_WDEV_FUNCS_TABLE_BYTES.*?void wifi_rx_get_desc_guard_stats\(wifi_rx_desc_guard_stats_t \*out\)\s*\{.*?\n\})",
        src,
        re.S,
    )
    if m is None:
        raise AssertionError("Failed to locate RX descriptor guard block in wifi_rx.c")
    return m.group(1)


def _extract_guard_stats_struct_c() -> str:
    hdr = WIFI_RX_H.read_text(encoding="utf-8")
    m = re.search(r"(typedef struct \{[^}]*rx_desc_drops;[^}]*\} wifi_rx_desc_guard_stats_t;)", hdr, re.S)
    if m is None:
        raise AssertionError("Failed to locate wifi_rx_desc_guard_stats_t in wifi_rx.h")
    return m.group(1)


class TestCsiRxGuardStaticContracts(unittest.TestCase):
    """Static C and CMake link-wrap contract checks on wifi_rx & safety components."""

    def test_wifi_rx_c_and_cmake_contracts(self) -> None:
        wifi_c = WIFI_RX_C.read_text(encoding="utf-8")
        wifi_cmake = WIFI_RX_CMAKE.read_text(encoding="utf-8")
        safety_cmake = SAFETY_CMAKE.read_text(encoding="utf-8")

        self.assertIn("-Wl,--wrap=wdev_funcs_init", wifi_cmake)
        self.assertIn("-Wl,--wrap=esp_panic_handler", safety_cmake)

        for needle in (
            "#define FG_WDEV_FUNCS_TABLE_BYTES       0x310U",
            "#define FG_WDEV_PROCESS_RX_SUC_OFFSET   0x1f4U",
            "#define FG_WDEV_RX_CTRL_PRE_CSI_BYTES   44U",
            "#define FG_WDEV_RX_CTRL_TOTAL_BYTES     48U",
            "csi_len = ((((rx_w7 >> 8) & 0x3FFU) + 3U) & ~3U);",
            "(FG_WDEV_RX_CTRL_TOTAL_BYTES + csi_len)",
            "bool bad = (buf == NULL) ||",
            "(first_len < min_needed) ||",
            "(first_size > 0U && first_len > first_size) ||",
            "(first_size > 0U && (FG_WDEV_RX_CTRL_PRE_CSI_BYTES + csi_len) > first_size);",
            "if (end_size > 0U && end_len > end_size)",
            "s_rx_guard_stats.rx_desc_drops++;",
            "wDev_DiscardFrame(rx_desc_end, cnt);",
            "int __wrap_wdev_funcs_init(uint32_t a, uint32_t b)",
            "__real_wdev_funcs_init(a, b)",
            "pp_wdev_funcs[slot] = (void *)&fg_guarded_process_rx_suc_data;",
            "s_rx_guard_stats.hook_installs++;",
        ):
            self.assertIn(needle, wifi_c, f"Missing guard contract snippet in wifi_rx.c: {needle!r}")

        # Verify wDev_DiscardFrame path returns BEFORE calling s_real_process_rx_suc_data.
        snippet = _extract_wifi_rx_guard_c_snippet()
        m_discard = re.search(r"wDev_DiscardFrame\(rx_desc_end,\s*cnt\);\s*return;", snippet)
        self.assertIsNotNone(m_discard, "wDev_DiscardFrame must be followed immediately by return;")


class TestCsiRxGuardBoundaryLogic(unittest.TestCase):
    """Comprehensive boundary-case regression suite on the Python mirror model."""

    def test_rom_csi_len_alignment(self) -> None:
        cases = [
            (0, 0),
            (1, 4),
            (2, 4),
            (3, 4),
            (4, 4),
            (5, 8),
            (253, 256),
            (256, 256),
            (381, 384),
            (384, 384),
            (1023, 1024),
        ]
        for raw, expected in cases:
            self.assertEqual(rom_wdev_csi_len_align(make_rx_w7(raw)), expected, f"raw={raw}")
        # Bits outside 8..17 must not affect csi_len.
        self.assertEqual(rom_wdev_csi_len_align(0xFFFC00FF), 0)

    def test_null_buf_drops_and_recycles(self) -> None:
        m = PythonRxGuardModel()
        d = MockRxDesc(word0=make_desc_word0(size=1600, length=512), has_buf=False)
        res = m.guarded_process_rx_suc_data(d, d, cnt=1)
        self.assertEqual(res, "discarded")
        self.assertEqual(m.stats.rx_total, 1)
        self.assertEqual(m.stats.rx_desc_drops, 1)
        self.assertEqual(m.stats.rx_csi_ok, 0)
        self.assertEqual(m.stats.last_csi_len, 0)
        self.assertEqual(m.stats.last_first_w0, d.word0)
        self.assertEqual(len(m.discarded_calls), 1)
        self.assertEqual(len(m.forwarded_calls), 0)

    def test_truncated_ht_ampdu_killer_frames_152_and_192(self) -> None:
        """Real silicon killer frames: first_len=152 and first_len=192 with csi_len=256 (< 44+256)."""
        m = PythonRxGuardModel()
        for bad_len in (152, 192):
            d = MockRxDesc(
                word0=make_desc_word0(size=1600, length=bad_len),
                has_buf=True,
                rx_w0=0xCAFE0001,
                rx_w1=0xBEEF0002,
                rx_w7=make_rx_w7(256),
            )
            res = m.guarded_process_rx_suc_data(d, d, cnt=2)
            self.assertEqual(res, "discarded", f"killer frame first_len={bad_len} MUST drop")
            self.assertEqual(m.stats.last_csi_len, 256)
            self.assertEqual(m.stats.last_cnt, 2)
            self.assertEqual(m.stats.last_rx_w7, d.rx_w7)

        self.assertEqual(m.stats.rx_total, 2)
        self.assertEqual(m.stats.rx_desc_drops, 2)
        self.assertEqual(m.stats.rx_csi_ok, 0)
        self.assertEqual(len(m.discarded_calls), 2)
        self.assertEqual(len(m.forwarded_calls), 0)

    def test_exact_csi_and_non_csi_lower_bounds(self) -> None:
        m = PythonRxGuardModel()
        # CSI present: raw=253 -> aligned csi_len=256 -> min_needed=304 (48 + 256).
        for length in (0, 44, 299, 300, 303):
            d = MockRxDesc(word0=make_desc_word0(size=1600, length=length), rx_w7=make_rx_w7(253))
            self.assertEqual(m.guarded_process_rx_suc_data(d, d, 1), "discarded", f"csi len={length}")
        # Exactly min_needed = 304 -> valid CSI frame!
        d_ok = MockRxDesc(word0=make_desc_word0(size=1600, length=304), rx_w7=make_rx_w7(253))
        self.assertEqual(m.guarded_process_rx_suc_data(d_ok, d_ok, 1), "forwarded")
        self.assertEqual(m.stats.rx_csi_ok, 1)
        self.assertEqual(m.stats.rx_desc_drops, 5)

        # Non-CSI: csi_len=0 -> min_needed=44.
        for length in (0, 1, 43):
            d = MockRxDesc(word0=make_desc_word0(size=1600, length=length), rx_w7=0)
            self.assertEqual(m.guarded_process_rx_suc_data(d, d, 1), "discarded", f"non-csi len={length}")
        for length in (44, 48, 128, 1600):
            d = MockRxDesc(word0=make_desc_word0(size=1600, length=length), rx_w7=0)
            self.assertEqual(m.guarded_process_rx_suc_data(d, d, 1), "forwarded", f"valid non-csi len={length}")
        self.assertEqual(m.stats.rx_csi_ok, 1)
        self.assertEqual(m.stats.rx_desc_drops, 8)

    def test_upper_bounds_first_size_and_end_descriptor_chain(self) -> None:
        m = PythonRxGuardModel()

        # 1. first_len > first_size (non-CSI) -> drop
        d1 = MockRxDesc(word0=make_desc_word0(size=512, length=513), rx_w7=0)
        self.assertEqual(m.guarded_process_rx_suc_data(d1, d1, 1), "discarded")

        # 2. 44 + csi_len > first_size -> drop (csi_len=256 => 300 > 299)
        d2 = MockRxDesc(word0=make_desc_word0(size=299, length=304), rx_w7=make_rx_w7(256))
        self.assertEqual(m.guarded_process_rx_suc_data(d2, d2, 1), "discarded")

        # 3. first_size == 0 skips upper-bound checks while preserving lower-bound check
        d3 = MockRxDesc(word0=make_desc_word0(size=0, length=304), rx_w7=make_rx_w7(256))
        self.assertEqual(m.guarded_process_rx_suc_data(d3, d3, 1), "forwarded")

        # 4. Multi-descriptor chain: valid first, corrupted end_len > end_size -> drop & discard(end, cnt)
        first = MockRxDesc(word0=make_desc_word0(size=1600, length=1600, eof=0), rx_w7=make_rx_w7(256))
        bad_end = MockRxDesc(word0=make_desc_word0(size=512, length=513, eof=1), rx_w7=0)
        self.assertEqual(m.guarded_process_rx_suc_data(first, bad_end, 3), "discarded")
        self.assertIs(m.discarded_calls[-1][0], bad_end)
        self.assertEqual(m.discarded_calls[-1][1], 3)
        self.assertEqual(m.stats.last_end_w0, bad_end.word0)

        # 5. Multi-descriptor chain: valid first + valid end (end_len == end_size) -> forward
        good_end = MockRxDesc(word0=make_desc_word0(size=512, length=512, eof=1), rx_w7=0)
        self.assertEqual(m.guarded_process_rx_suc_data(first, good_end, 3), "forwarded")

        # 6. Multi-descriptor chain: end_size == 0 -> forward
        zero_end = MockRxDesc(word0=make_desc_word0(size=0, length=200, eof=1), rx_w7=0)
        self.assertEqual(m.guarded_process_rx_suc_data(first, zero_end, 2), "forwarded")

        # 7. first == NULL, rx_desc_end == NULL, or cnt == 0 -> pass-through without dropping
        self.assertEqual(m.guarded_process_rx_suc_data(None, good_end, 1), "forwarded")
        self.assertEqual(m.guarded_process_rx_suc_data(first, None, 1), "forwarded")
        self.assertEqual(m.guarded_process_rx_suc_data(first, good_end, 0), "forwarded")
        self.assertEqual(m.stats.rx_desc_drops, 3)

    def test_zero_false_drops_across_valid_descriptors_and_hook_install(self) -> None:
        m = PythonRxGuardModel()
        # Hook fast-path at slot 0x1f4 / 4 = 125
        tbl_fast: list[str | None] = [None] * (FG_WDEV_FUNCS_TABLE_BYTES // 4)
        tbl_fast[FG_WDEV_PROCESS_RX_SUC_OFFSET // 4] = "wDev_ProcessRxSucData"
        self.assertEqual(m.wrap_wdev_funcs_init(tbl_fast, real_rc=0, ptr_size=4), 0)
        self.assertEqual(tbl_fast[125], "fg_guarded_process_rx_suc_data")
        self.assertEqual(m.stats.hook_installs, 1)

        # Hook fallback linear scan when moved to slot 42
        tbl_moved: list[str | None] = [None] * (FG_WDEV_FUNCS_TABLE_BYTES // 4)
        tbl_moved[42] = "wDev_ProcessRxSucData"
        self.assertEqual(m.wrap_wdev_funcs_init(tbl_moved, real_rc=0, ptr_size=4), 0)
        self.assertEqual(tbl_moved[42], "fg_guarded_process_rx_suc_data")
        self.assertEqual(m.stats.hook_installs, 2)

        # Non-zero __real_wdev_funcs_init return does not install hook
        tbl_err: list[str | None] = [None] * (FG_WDEV_FUNCS_TABLE_BYTES // 4)
        tbl_err[125] = "wDev_ProcessRxSucData"
        self.assertEqual(m.wrap_wdev_funcs_init(tbl_err, real_rc=-1, ptr_size=4), -1)
        self.assertEqual(tbl_err[125], "wDev_ProcessRxSucData")
        self.assertEqual(m.stats.hook_installs, 2)

        # Sweep valid CSI & non-CSI descriptors: ZERO false drops
        expected_csi = 0
        expected_total = 0
        for csi_raw in (0, 64, 128, 256, 384, 512):
            csi_aligned = rom_wdev_csi_len_align(make_rx_w7(csi_raw))
            min_ok = (48 + csi_aligned) if csi_aligned > 0 else 44
            for length in (min_ok, min_ok + 1, min_ok + 64, 1600):
                d = MockRxDesc(word0=make_desc_word0(size=1600, length=length), rx_w7=make_rx_w7(csi_raw))
                self.assertEqual(m.guarded_process_rx_suc_data(d, d, 1), "forwarded")
                expected_total += 1
                if csi_aligned > 0:
                    expected_csi += 1

        self.assertEqual(m.stats.rx_desc_drops, 0)
        self.assertEqual(m.stats.rx_total, expected_total)
        self.assertEqual(m.stats.rx_csi_ok, expected_csi)
        self.assertEqual(len(m.discarded_calls), 0)
        self.assertEqual(len(m.forwarded_calls), expected_total)


class TestCsiRxGuardHostCExecution(unittest.TestCase):
    """Compile and execute the actual wifi_rx.c guard implementation natively when gcc is present."""

    def test_compiled_c_guard_matches_all_boundary_cases(self) -> None:
        gcc = shutil.which("gcc")
        if not gcc:
            self.skipTest("host gcc not available on PATH (runs on Linux CI GCC)")

        guard_struct_c = _extract_guard_stats_struct_c()
        guard_impl_c = _extract_wifi_rx_guard_c_snippet()

        # On 64-bit Linux hosts, wDevCtrl[0] holds a 32-bit pointer in Xtensa firmware.
        # Map wDevCtrl to uintptr_t[] in the host harness so pointer round-trips stay lossless
        # without touching firmware/wifi_rx.c!
        adapted_impl = guard_impl_c.replace("extern uint32_t wDevCtrl[];", "extern uintptr_t wDevCtrl[];")

        harness_c = f"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef int portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED 0
#define portENTER_CRITICAL(mux) do {{ (void)(mux); }} while (0)
#define portEXIT_CRITICAL(mux) do {{ (void)(mux); }} while (0)

{guard_struct_c}

static void *g_wdev_table[0x310U / sizeof(void *)];
void **pp_wdev_funcs = g_wdev_table;
uintptr_t wDevCtrl[32];

static int g_real_init_rc = 0;
static int g_real_rx_calls = 0;
static int g_discard_calls = 0;
static void *g_last_discard_end = NULL;
static uint16_t g_last_discard_cnt = 0;

int __real_wdev_funcs_init(uint32_t a, uint32_t b) {{
    (void)a;
    (void)b;
    return g_real_init_rc;
}}

void wDev_ProcessRxSucData(void *rx_desc_end, uint16_t cnt) {{
    (void)rx_desc_end;
    (void)cnt;
    g_real_rx_calls++;
}}

void wDev_DiscardFrame(void *rx_desc_end, uint16_t cnt) {{
    g_discard_calls++;
    g_last_discard_end = rx_desc_end;
    g_last_discard_cnt = cnt;
}}

{adapted_impl}

static uint32_t mk_w0(uint32_t size, uint32_t len) {{
    return (size & 0xFFFU) | ((len & 0xFFFU) << 12) | (1U << 30);
}}

int main(void) {{
    wifi_rx_desc_guard_stats_t st;
    size_t fast_slot = FG_WDEV_PROCESS_RX_SUC_OFFSET / sizeof(void *);

    /* 1. Fast-path hook install */
    memset(g_wdev_table, 0, sizeof(g_wdev_table));
    g_wdev_table[fast_slot] = (void *)&wDev_ProcessRxSucData;
    assert(__wrap_wdev_funcs_init(0, 0) == 0);
    assert(g_wdev_table[fast_slot] == (void *)&fg_guarded_process_rx_suc_data);
    wifi_rx_get_desc_guard_stats(&st);
    assert(st.hook_installs == 1U);

    /* 2. Fallback linear-scan hook install */
    memset(g_wdev_table, 0, sizeof(g_wdev_table));
    g_wdev_table[17] = (void *)&wDev_ProcessRxSucData;
    assert(__wrap_wdev_funcs_init(0, 0) == 0);
    assert(g_wdev_table[17] == (void *)&fg_guarded_process_rx_suc_data);
    wifi_rx_get_desc_guard_stats(&st);
    assert(st.hook_installs == 2U);

    uint8_t rx_buf[64];
    memset(rx_buf, 0, sizeof(rx_buf));
    fg_wdev_rx_desc_t d_first;
    fg_wdev_rx_desc_t d_end;
    memset(&d_first, 0, sizeof(d_first));
    memset(&d_end, 0, sizeof(d_end));
    wDevCtrl[0] = (uintptr_t)&d_first;
    ((uint8_t *)wDevCtrl)[48] = 1U;

    /* 3. buf == NULL -> drop + recycle */
    d_first.word0 = mk_w0(1600U, 512U);
    d_first.buf = NULL;
    fg_guarded_process_rx_suc_data(&d_first, 1U);
    assert(g_discard_calls == 1 && g_real_rx_calls == 0);

    /* 4. Real silicon HT A-MPDU killer frames: len=152 and len=192 with csi_len=256 */
    uint32_t w7_256 = (256U << 8);
    memcpy(rx_buf + 28, &w7_256, sizeof(w7_256));
    d_first.buf = rx_buf;

    d_first.word0 = mk_w0(1600U, 152U);
    fg_guarded_process_rx_suc_data(&d_first, 1U);
    assert(g_discard_calls == 2 && g_real_rx_calls == 0);

    d_first.word0 = mk_w0(1600U, 192U);
    fg_guarded_process_rx_suc_data(&d_first, 1U);
    assert(g_discard_calls == 3 && g_real_rx_calls == 0);

    /* 5. Boundary: first_len=303 (< 48+256) drops; first_len=304 passes */
    d_first.word0 = mk_w0(1600U, 303U);
    fg_guarded_process_rx_suc_data(&d_first, 1U);
    assert(g_discard_calls == 4 && g_real_rx_calls == 0);

    d_first.word0 = mk_w0(1600U, 304U);
    fg_guarded_process_rx_suc_data(&d_first, 1U);
    assert(g_discard_calls == 4 && g_real_rx_calls == 1);

    /* 6. first_len > first_size and 44+csi_len > first_size -> drop */
    d_first.word0 = mk_w0(299U, 304U);
    fg_guarded_process_rx_suc_data(&d_first, 1U);
    assert(g_discard_calls == 5 && g_real_rx_calls == 1);

    uint32_t w7_0 = 0U;
    memcpy(rx_buf + 28, &w7_0, sizeof(w7_0));
    d_first.word0 = mk_w0(512U, 513U);
    fg_guarded_process_rx_suc_data(&d_first, 1U);
    assert(g_discard_calls == 6 && g_real_rx_calls == 1);

    /* 7. Valid non-CSI frame len=44 passes; len=43 drops */
    d_first.word0 = mk_w0(1600U, 43U);
    fg_guarded_process_rx_suc_data(&d_first, 1U);
    assert(g_discard_calls == 7 && g_real_rx_calls == 1);

    d_first.word0 = mk_w0(1600U, 44U);
    fg_guarded_process_rx_suc_data(&d_first, 1U);
    assert(g_discard_calls == 7 && g_real_rx_calls == 2);

    /* 8. Multi-descriptor chain: end_len > end_size drops; end_len == end_size passes */
    d_first.word0 = mk_w0(1600U, 1600U);
    d_end.word0 = mk_w0(512U, 513U);
    fg_guarded_process_rx_suc_data(&d_end, 3U);
    assert(g_discard_calls == 8 && g_last_discard_end == &d_end && g_last_discard_cnt == 3U);
    assert(g_real_rx_calls == 2);

    d_end.word0 = mk_w0(512U, 512U);
    fg_guarded_process_rx_suc_data(&d_end, 3U);
    assert(g_discard_calls == 8 && g_real_rx_calls == 3);

    wifi_rx_get_desc_guard_stats(&st);
    assert(st.rx_total == 11U);
    assert(st.rx_desc_drops == 8U);
    assert(st.rx_csi_ok == 1U);
    printf("HOST_C_GUARD_OK total=%u drops=%u csi_ok=%u\\n",
           (unsigned)st.rx_total, (unsigned)st.rx_desc_drops, (unsigned)st.rx_csi_ok);
    return 0;
}}
"""
        with tempfile.TemporaryDirectory() as tmp:
            src_path = Path(tmp) / "test_guard_harness.c"
            exe_path = Path(tmp) / "test_guard_harness"
            src_path.write_text(harness_c, encoding="utf-8")
            comp = subprocess.run(
                [gcc, "-std=c11", "-Wall", "-Wextra", "-Werror", str(src_path), "-o", str(exe_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(comp.returncode, 0, f"gcc failed:\n{comp.stderr}")
            run = subprocess.run([str(exe_path)], capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0, f"harness failed:\n{run.stdout}\n{run.stderr}")
            self.assertIn("HOST_C_GUARD_OK total=11 drops=8 csi_ok=1", run.stdout)


class TestEspIdfCsiGuardCompatVerifier(unittest.TestCase):
    """Unit tests & local-build integration checks for tools/check_esp_idf_csi_guard_compat.py."""

    def _valid_fixture(self) -> dict[str, Any]:
        sdkconfig = "\n".join(
            [
                "#",
                "# Espressif IoT Development Framework (ESP-IDF) 6.1.1 Project Configuration",
                "#",
                "CONFIG_IDF_TARGET_ESP32S3=y",
                'CONFIG_IDF_TARGET="esp32s3"',
                "CONFIG_ESP_INT_WDT=y",
                "CONFIG_ESP_TASK_WDT=y",
                "CONFIG_ESP_WIFI_CSI_ENABLED=y",
                "CONFIG_FG_LAB_TX_ENABLE=y",
            ]
        )
        nm_text = "\n".join(
            [
                "40005874 A wDev_DiscardFrame",
                "40376c50 T __wrap_esp_panic_handler",
                "40376d9c t ucsi_diag_cb",
                "40376fac t fc_csi_pkt_cb",
                "403770b4 t session_csi_cb",
                "4037f2e8 t ucsi_isqrt_u32",
                "4201d39c t fg_guarded_process_rx_suc_data",
                "4201de48 T __wrap_wdev_funcs_init",
                "4209e8dc T wdev_funcs_init",
                "420b7760 T wDev_ProcessRxSucData",
                "420baa70 T esp_panic_handler",
            ]
        )
        readelf_text = "\n".join(
            [
                "Section Headers:",
                "  [Nr] Name              Type            Addr     Off    Size   ES Flg Lk Inf Al",
                "  [ 7] .iram0.text       PROGBITS        40374404 03b404 013f93 00  AX  0   0  4",
                "  [12] .flash.text       PROGBITS        42000020 060020 0d0000 00  AX  0   0  4",
            ]
        )
        disasm = {
            "__wrap_wdev_funcs_init": (
                "Disassembly of section .flash.text:\n\n"
                "4201de48 <__wrap_wdev_funcs_init>:\n"
                "4201de48:\t004136\tentry\ta1, 32\n"
                "4201de4f:\t8f9881\tl32r\ta8, 42001cb0 (4209e8dc <wdev_funcs_init>)\n"
                "4201de59:\t8f9281\tl32r\ta8, 42001ca4 (3fcef944 <pp_wdev_funcs>)\n"
                "4201de60:\t8f92c1\tl32r\ta12, 42001ca8 (420b7760 <wDev_ProcessRxSucData>)\n"
                "4201de93:\t8f8691\tl32r\ta9, 42001cac (4201d39c <fg_guarded_process_rx_suc_data>)\n"
                "4201de7e:\tf01d\tretw.n\n"
            ),
            "fg_guarded_process_rx_suc_data": (
                "Disassembly of section .flash.text:\n\n"
                "4201d39c <fg_guarded_process_rx_suc_data>:\n"
                "4201d39c:\t006136\tentry\ta1, 48\n"
                "4201d3a5:\t921691\tl32r\ta9, 42001c00 (3fc9a658 <wDevCtrl>)\n"
                "4201d46e:\t91e781\tl32r\ta8, 42001c0c (40005874 <wDev_DiscardFrame>)\n"
                "4201d474:\tf01d\tretw.n\n"
            ),
            "__wrap_esp_panic_handler": (
                "Disassembly of section .iram0.text:\n\n"
                "40376c50 <__wrap_esp_panic_handler>:\n"
                "40376c50:\t004136\tentry\ta1, 32\n"
                "40376c70:\t0008e0\tl32r\ta8, 40374700 (420baa70 <esp_panic_handler>)\n"
                "40376c80:\tf01d\tretw.n\n"
            ),
            "session_csi_cb": (
                "Disassembly of section .iram0.text:\n\n"
                "403770b4 <session_csi_cb>:\n"
                "403770b4:\t006136\tentry\ta1, 48\n"
                "403770c6:\t0c0225\tcall8\t403830e8 <xPortEnterCriticalTimeout>\n"
                "4037712a:\tf01d\tretw.n\n"
            ),
            "ucsi_diag_cb": (
                "Disassembly of section .iram0.text:\n\n"
                "40376d9c <ucsi_diag_cb>:\n"
                "40376d9c:\t00a136\tentry\ta1, 80\n"
                "40376e9d:\td1ddd0\tmul16s\ta13, a13, a13\n"
                "40376eb3:\t084365\tcall8\t4037f2e8 <ucsi_isqrt_u32>\n"
                "40376f9a:\tf01d\tretw.n\n"
            ),
            "fc_csi_pkt_cb": (
                "Disassembly of section .iram0.text:\n\n"
                "40376fac <fc_csi_pkt_cb>:\n"
                "40376fac:\t004136\tentry\ta1, 32\n"
                "4037702d:\td18880\tmul16s\ta8, a8, a8\n"
                "40377096:\tf01d\tretw.n\n"
            ),
            "ucsi_isqrt_u32": (
                "Disassembly of section .iram0.text:\n\n"
                "4037f2e8 <ucsi_isqrt_u32>:\n"
                "4037f2e8:\t004136\tentry\ta1, 32\n"
                "4037f310:\tf01d\tretw.n\n"
            ),
        }
        map_text = (
            "Cross Reference Table\n\n"
            "Symbol                                            File\n"
            "__wrap_esp_panic_handler                          esp-idf/safety/libsafety.a(fg_fault_diag.c.obj)\n"
            "                                                  esp-idf/esp_system/libesp_system.a(panic_handler.c.obj)\n"
            "__wrap_wdev_funcs_init                            esp-idf/wifi_rx/libwifi_rx.a(wifi_rx.c.obj)\n"
            "                                                  esp-idf/esp_wifi/libnet80211.a(ieee80211_api.o)\n"
        )
        return {
            "sdkconfig_text": sdkconfig,
            "nm_text": nm_text,
            "readelf_sections_text": readelf_text,
            "disasm_by_symbol": disasm,
            "project_description": {"git_revision": "v6.1.1", "target": "esp32s3"},
            "map_text": map_text,
        }

    def test_valid_synthetic_build_passes_all_checks(self) -> None:
        rep = compat.evaluate_compat(**self._valid_fixture())
        self.assertTrue(rep.passed, rep.failures)
        self.assertEqual(rep.failures, [])
        for key in (
            "idf_version_pinned",
            "target_esp32s3",
            "int_wdt_enabled",
            "task_wdt_enabled",
            "csi_config_enabled",
            "guard_symbols_linked",
            "wdev_wrap_active",
            "panic_wrap_active",
            "csi_callbacks_in_iram",
            "csi_callbacks_zero_fpu",
        ):
            self.assertTrue(rep.checks[key], key)

    def test_rejects_wrong_idf_target_wdt_missing_symbol_flash_cb_and_fpu(self) -> None:
        # 1. Wrong ESP-IDF version
        fx = self._valid_fixture()
        fx["project_description"]["git_revision"] = "v6.2.0"
        rep = compat.evaluate_compat(**fx)
        self.assertFalse(rep.passed)
        self.assertFalse(rep.checks["idf_version_pinned"])

        # 2. Wrong target
        fx = self._valid_fixture()
        fx["sdkconfig_text"] = fx["sdkconfig_text"].replace("CONFIG_IDF_TARGET_ESP32S3=y", "# CONFIG_IDF_TARGET_ESP32S3 is not set")
        rep = compat.evaluate_compat(**fx)
        self.assertFalse(rep.passed)
        self.assertFalse(rep.checks["target_esp32s3"])

        # 3. Disabled INT_WDT or TASK_WDT
        for wdt_key, check_name in (("CONFIG_ESP_INT_WDT", "int_wdt_enabled"), ("CONFIG_ESP_TASK_WDT", "task_wdt_enabled")):
            fx = self._valid_fixture()
            fx["sdkconfig_text"] = fx["sdkconfig_text"].replace(f"{wdt_key}=y", f"# {wdt_key} is not set")
            rep = compat.evaluate_compat(**fx)
            self.assertFalse(rep.passed)
            self.assertFalse(rep.checks[check_name])

        # 4. Missing guard symbol
        fx = self._valid_fixture()
        fx["nm_text"] = "\n".join(line for line in fx["nm_text"].splitlines() if "wDev_DiscardFrame" not in line)
        rep = compat.evaluate_compat(**fx)
        self.assertFalse(rep.passed)
        self.assertFalse(rep.checks["guard_symbols_linked"])

        # 5. Unwired wrapper (no caller in linker map)
        fx = self._valid_fixture()
        fx["map_text"] = "\n".join(
            line for line in fx["map_text"].splitlines() if "libnet80211.a" not in line
        )
        rep = compat.evaluate_compat(**fx)
        self.assertFalse(rep.passed)
        self.assertFalse(rep.checks["wdev_wrap_active"])

        # 6. CSI callback moved into .flash.text
        fx = self._valid_fixture()
        fx["nm_text"] = fx["nm_text"].replace("40376d9c t ucsi_diag_cb", "4201f000 t ucsi_diag_cb")
        fx["disasm_by_symbol"]["ucsi_diag_cb"] = fx["disasm_by_symbol"]["ucsi_diag_cb"].replace(
            ".iram0.text", ".flash.text"
        )
        rep = compat.evaluate_compat(**fx)
        self.assertFalse(rep.passed)
        self.assertFalse(rep.checks["csi_callbacks_in_iram"])

        # 7. Hardware FPU instruction inside CSI callback
        fx = self._valid_fixture()
        fx["disasm_by_symbol"]["fc_csi_pkt_cb"] = (
            "Disassembly of section .iram0.text:\n\n"
            "40376fac <fc_csi_pkt_cb>:\n"
            "40376fac:\t004136\tentry\ta1, 32\n"
            "40376fb0:\t0a0120\tadd.s\tf0, f1, f2\n"
            "40377096:\tf01d\tretw.n\n"
        )
        rep = compat.evaluate_compat(**fx)
        self.assertFalse(rep.passed)
        self.assertFalse(rep.checks["csi_callbacks_zero_fpu"])

        # 8. Soft-float libm call inside CSI callback
        fx = self._valid_fixture()
        fx["disasm_by_symbol"]["ucsi_diag_cb"] = (
            "Disassembly of section .iram0.text:\n\n"
            "40376d9c <ucsi_diag_cb>:\n"
            "40376d9c:\t00a136\tentry\ta1, 80\n"
            "40376eb3:\t084365\tcall8\t42050000 <sqrtf>\n"
            "40376f9a:\tf01d\tretw.n\n"
        )
        rep = compat.evaluate_compat(**fx)
        self.assertFalse(rep.passed)
        self.assertFalse(rep.checks["csi_callbacks_zero_fpu"])

    def test_local_s3_elfs_pass_when_present(self) -> None:
        local_dirs = [
            Path(r"C:\fg\b_wdt_rca_public_unified"),
            Path(r"C:\fg\b_wdt_rca_rx_only"),
        ]
        present = [d for d in local_dirs if (d / "unified_r2.elf").is_file() and (d / "sdkconfig").is_file()]
        if not present:
            self.skipTest("local S3 ELF build directories not present in this environment")

        for bdir in present:
            with tempfile.TemporaryDirectory() as tmp:
                out_json = Path(tmp) / f"{bdir.name}_compat.json"
                rc = compat.main(["--build-dir", str(bdir), "--json-out", str(out_json), "--quiet"])
                self.assertEqual(rc, 0, f"Compat check failed for {bdir}")
                data = json.loads(out_json.read_text(encoding="utf-8"))
                self.assertTrue(data["passed"], data["failures"])
                for cb in compat.REQUIRED_IRAM_CSI_CALLBACKS:
                    self.assertTrue(data["details"]["csi_callbacks"][cb]["in_iram0_text"])
                    self.assertEqual(data["details"]["csi_callbacks"][cb]["fpu_violation_count"], 0)


if __name__ == "__main__":
    unittest.main()
