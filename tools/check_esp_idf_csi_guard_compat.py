#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Verify ESP-IDF v6.1.1 CSI RX-descriptor guard & IRAM callback compatibility on built S3 ELFs.

Stdlib-only (Windows/Linux). Inspects a built ESP32-S3 Unified Radio OS ELF,
``sdkconfig``, optional ``project_description.json``, and optional GNU linker
``.map`` file to enforce four release-readiness invariants:

  (a) Pinned ESP-IDF ``v6.1.1`` and ``CONFIG_IDF_TARGET_ESP32S3=y``;
  (b) ``__wrap_wdev_funcs_init``, ``fg_guarded_process_rx_suc_data``,
      ``wDev_ProcessRxSucData``, ``wDev_DiscardFrame``, and
      ``__wrap_esp_panic_handler`` are linked and actively wired (not dead code);
  (c) ``session_csi_cb``, ``ucsi_diag_cb``, and ``fc_csi_pkt_cb`` reside strictly
      inside ``.iram0.text`` with zero Xtensa FPU instructions, zero FP register
      operands, zero soft-float libcalls, and zero printf/logging calls;
  (d) ``CONFIG_ESP_INT_WDT=y`` and ``CONFIG_ESP_TASK_WDT=y`` are enabled.

Usage:
    python3 tools/check_esp_idf_csi_guard_compat.py --build-dir firmware/esp32_firmware/unified/build_public_unified
    python3 tools/check_esp_idf_csi_guard_compat.py --build-dir C:\\fg\\b_wdt_rca_rx_only --json-out out.json
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_EXPECTED_IDF_VERSION = "v6.1.1"
DEFAULT_EXPECTED_TARGET = "esp32s3"
DEFAULT_TOOL_PREFIX = "xtensa-esp32s3-elf-"

REQUIRED_LINKED_SYMBOLS: tuple[str, ...] = (
    "__wrap_wdev_funcs_init",
    "fg_guarded_process_rx_suc_data",
    "wDev_ProcessRxSucData",
    "wDev_DiscardFrame",
    "__wrap_esp_panic_handler",
    "wdev_funcs_init",
    "esp_panic_handler",
)

REQUIRED_IRAM_CSI_CALLBACKS: tuple[str, ...] = (
    "session_csi_cb",
    "ucsi_diag_cb",
    "fc_csi_pkt_cb",
)

OPTIONAL_IRAM_CSI_HELPERS: tuple[str, ...] = (
    "ucsi_isqrt_u32",
    "fc_csi_isqrt_u32",
)

# Xtensa hardware FPU / floating-point coprocessor opcodes (ESP32-S3 single-precision FPU).
XTENSA_FPU_MNEMONICS: frozenset[str] = frozenset(
    {
        "lsi",
        "lsiu",
        "lsx",
        "lsxu",
        "ssi",
        "ssiu",
        "ssx",
        "ssxu",
        "rfr",
        "wfr",
        "add.s",
        "sub.s",
        "mul.s",
        "madd.s",
        "msub.s",
        "maddn.s",
        "div0.s",
        "divn.s",
        "recip0.s",
        "rsqrt0.s",
        "sqrt0.s",
        "const.s",
        "float.s",
        "ufloat.s",
        "trunc.s",
        "utrunc.s",
        "round.s",
        "floor.s",
        "ceil.s",
        "abs.s",
        "neg.s",
        "mov.s",
        "moveqz.s",
        "movnez.s",
        "movltz.s",
        "movgez.s",
        "movf.s",
        "movt.s",
        "un.s",
        "oeq.s",
        "ueq.s",
        "olt.s",
        "ult.s",
        "ole.s",
        "ule.s",
        "addexp.s",
        "addexpm.s",
        "div0.d",
        "mkdadj.s",
        "mksadj.s",
        "nexp01.s",
        "rur.fcr",
        "rur.fsr",
        "wur.fcr",
        "wur.fsr",
    }
)

FORBIDDEN_CSI_CALL_TARGETS: frozenset[str] = frozenset(
    {
        # Soft-float & double-precision libgcc helpers
        "__addsf3",
        "__subsf3",
        "__mulsf3",
        "__divsf3",
        "__adddf3",
        "__subdf3",
        "__muldf3",
        "__divdf3",
        "__floatsisf",
        "__floatunsisf",
        "__floatsidf",
        "__floatunsidf",
        "__fixsfsi",
        "__fixunssfsi",
        "__fixdfsi",
        "__fixunsdfsi",
        "__extendsfdf2",
        "__truncdfsf2",
        "__eqsf2",
        "__nesf2",
        "__ltsf2",
        "__lesf2",
        "__gtsf2",
        "__gesf2",
        "__eqdf2",
        "__nedf2",
        "__ltdf2",
        "__ledf2",
        "__gtdf2",
        "__gedf2",
        # libm float/double entry points
        "sqrtf",
        "sqrt",
        "logf",
        "log10f",
        "sinf",
        "cosf",
        "atan2f",
        "powf",
        "expf",
        # Non-ISR-safe formatting/logging calls
        "printf",
        "vprintf",
        "snprintf",
        "esp_log_write",
        "esp_log_writev",
    }
)

_FP_REG_RE = re.compile(r"\bf(?:1[0-5]|[0-9])\b")
_FP_UREG_RE = re.compile(r"\b(?:fcr|fsr)\b", re.IGNORECASE)
_SYM_TARGET_RE = re.compile(r"<([^>+\s]+)(?:\+0x[0-9a-fA-F]+)?>")
_SDKCONFIG_IDF_RE = re.compile(r"ESP-IDF\)\s+v?([0-9]+\.[0-9]+(?:\.[0-9]+)?(?:[-+][A-Za-z0-9._-]+)?)")
_NM_LINE_RE = re.compile(r"^\s*([0-9a-fA-F]+)?\s+([A-Za-z?])\s+(\S+)\s*$")
_SECTION_LINE_RE = re.compile(
    r"^\s*\[\s*\d+\]\s+(\S+)\s+\S+\s+([0-9a-fA-F]+)\s+[0-9a-fA-F]+\s+([0-9a-fA-F]+)\b"
)
_OBJDUMP_SEC_RE = re.compile(r"^Disassembly of section\s+(\S+):\s*$")
_OBJDUMP_FUNC_RE = re.compile(r"^([0-9a-fA-F]+)\s+<([^>]+)>:\s*$")
_OBJDUMP_INSN_RE = re.compile(r"^\s*([0-9a-fA-F]+):\s+[0-9a-fA-F ]+\t([A-Za-z0-9_.]+)(?:\s+(.*))?$")


@dataclass
class CompatReport:
    passed: bool
    expected_idf_version: str
    expected_target: str
    elf_path: str
    sdkconfig_path: str
    checks: dict[str, bool] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)


def _normalize_idf_ver(ver: str) -> str:
    return ver.strip().lstrip("vV")


def parse_sdkconfig(text: str) -> dict[str, Any]:
    """Parse key Kconfig flags and ESP-IDF header version from ``sdkconfig`` text."""
    idf_header_version: str | None = None
    flags: dict[str, str | bool] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            if idf_header_version is None:
                m_ver = _SDKCONFIG_IDF_RE.search(line)
                if m_ver:
                    idf_header_version = m_ver.group(1)
            m_unset = re.match(r"^#\s+(CONFIG_[A-Z0-9_]+)\s+is not set$", line)
            if m_unset:
                flags[m_unset.group(1)] = False
            continue
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if val == "y":
            flags[key] = True
        elif val == "n":
            flags[key] = False
        elif len(val) >= 2 and val[0] == '"' and val[-1] == '"':
            flags[key] = val[1:-1]
        else:
            flags[key] = val
    return {"idf_header_version": idf_header_version, "flags": flags}


def parse_nm_symbols(text: str) -> dict[str, tuple[int, str]]:
    """Parse ``nm`` output into ``{symbol_name: (address, sym_type)}``.

    Undefined symbols (``U``/``u``) are recorded with address ``-1``.
    Defined entries take precedence if a symbol appears multiple times.
    """
    symbols: dict[str, tuple[int, str]] = {}
    for raw in text.splitlines():
        m = _NM_LINE_RE.match(raw)
        if not m:
            continue
        addr_hex, sym_type, name = m.group(1), m.group(2), m.group(3)
        addr = int(addr_hex, 16) if addr_hex else -1
        if name not in symbols or (symbols[name][1].upper() == "U" and sym_type.upper() != "U"):
            symbols[name] = (addr, sym_type)
    return symbols


def parse_readelf_sections(text: str) -> dict[str, tuple[int, int]]:
    """Parse ``readelf -S -W`` output into ``{section_name: (vaddr, size)}``."""
    sections: dict[str, tuple[int, int]] = {}
    for raw in text.splitlines():
        m = _SECTION_LINE_RE.match(raw)
        if not m:
            continue
        name = m.group(1)
        vaddr = int(m.group(2), 16)
        size = int(m.group(3), 16)
        sections[name] = (vaddr, size)
    return sections


def parse_objdump_function_disassembly(
    text: str, symbol: str
) -> tuple[str | None, list[tuple[int, str, str]]]:
    """Extract ``(section_name, [(addr, mnemonic, operands), ...])`` for ``symbol``."""
    current_section: str | None = None
    in_target = False
    found_section: str | None = None
    instructions: list[tuple[int, str, str]] = []

    for raw in text.splitlines():
        m_sec = _OBJDUMP_SEC_RE.match(raw.strip())
        if m_sec:
            current_section = m_sec.group(1)
            in_target = False
            continue
        m_fn = _OBJDUMP_FUNC_RE.match(raw.strip())
        if m_fn:
            fn_name = m_fn.group(2)
            if fn_name == symbol:
                in_target = True
                found_section = current_section
            else:
                in_target = False
            continue
        if not in_target:
            continue
        m_insn = _OBJDUMP_INSN_RE.match(raw)
        if m_insn:
            addr = int(m_insn.group(1), 16)
            mnemonic = m_insn.group(2).strip().lower()
            operands = (m_insn.group(3) or "").strip()
            instructions.append((addr, mnemonic, operands))

    return found_section, instructions


def extract_referenced_symbols(instructions: list[tuple[int, str, str]]) -> set[str]:
    """Collect all symbolic references ``<sym>`` / ``<sym+0x..>`` from disassembled operands."""
    refs: set[str] = set()
    for _addr, _mnem, ops in instructions:
        for m in _SYM_TARGET_RE.finditer(ops):
            refs.add(m.group(1))
    return refs


def find_fpu_violations(instructions: list[tuple[int, str, str]]) -> list[str]:
    """Return any Xtensa FPU instructions, FP register operands, soft-float or log calls."""
    violations: list[str] = []
    for addr, mnem, ops in instructions:
        # Strip trailing objdump annotations like "(400011f4 <memcpy>)" before checking registers.
        ops_no_sym = _SYM_TARGET_RE.sub("", ops)
        ops_core = ops_no_sym.split("(", 1)[0]
        if mnem in XTENSA_FPU_MNEMONICS or mnem.endswith(".s") or mnem.endswith(".d"):
            violations.append(f"0x{addr:08x}: FPU opcode '{mnem} {ops}'")
            continue
        if mnem in ("rur", "wur") and _FP_UREG_RE.search(ops_core):
            violations.append(f"0x{addr:08x}: FPU state register '{mnem} {ops}'")
            continue
        if _FP_REG_RE.search(ops_core):
            violations.append(f"0x{addr:08x}: FPU register operand '{mnem} {ops}'")
            continue
        for target in _SYM_TARGET_RE.findall(ops):
            if target in FORBIDDEN_CSI_CALL_TARGETS:
                violations.append(f"0x{addr:08x}: forbidden call/ref '<{target}>' in '{mnem} {ops}'")
    return violations


def parse_map_wrap_callers(text: str, symbols: tuple[str, ...]) -> dict[str, list[str]]:
    """Parse GNU ld ``Cross Reference Table`` to list object files referencing each symbol.

    The first entry for a symbol is its defining object; subsequent indented lines
    are referencing (calling) objects.
    """
    callers: dict[str, list[str]] = {s: [] for s in symbols}
    target_set = set(symbols)
    in_xref = False
    active_sym: str | None = None
    seen_def = False

    for raw in text.splitlines():
        if not in_xref:
            if raw.strip() == "Cross Reference Table":
                in_xref = True
            continue
        if not raw.strip():
            active_sym = None
            seen_def = False
            continue
        if raw[0] not in (" ", "\t"):
            parts = raw.split()
            if parts and parts[0] in target_set:
                active_sym = parts[0]
                seen_def = len(parts) >= 2
            else:
                active_sym = None
                seen_def = False
        elif active_sym is not None:
            obj = raw.strip()
            if not obj:
                continue
            if not seen_def:
                seen_def = True
            else:
                callers[active_sym].append(obj)
    return callers


def _check(rep: CompatReport, name: str, ok: bool, detail: str = "") -> None:
    rep.checks[name] = bool(ok)
    if not ok:
        rep.failures.append(f"{name}: {detail}" if detail else name)


def evaluate_compat(
    *,
    sdkconfig_text: str,
    nm_text: str,
    readelf_sections_text: str,
    disasm_by_symbol: dict[str, str],
    project_description: dict[str, Any] | None = None,
    map_text: str | None = None,
    expected_idf_version: str = DEFAULT_EXPECTED_IDF_VERSION,
    expected_target: str = DEFAULT_EXPECTED_TARGET,
    elf_path: str = "<memory>",
    sdkconfig_path: str = "<memory>",
) -> CompatReport:
    """Evaluate all ESP-IDF v6.1.1 CSI guard & IRAM compatibility gates (pure, unit-testable)."""
    rep = CompatReport(
        passed=False,
        expected_idf_version=expected_idf_version,
        expected_target=expected_target,
        elf_path=elf_path,
        sdkconfig_path=sdkconfig_path,
    )

    sdk = parse_sdkconfig(sdkconfig_text)
    flags: dict[str, Any] = sdk["flags"]
    syms = parse_nm_symbols(nm_text)
    sections = parse_readelf_sections(readelf_sections_text)

    # (a) Pinned ESP-IDF version & ESP32-S3 target
    want_ver = _normalize_idf_ver(expected_idf_version)
    sdk_ver = sdk["idf_header_version"]
    proj_ver = str((project_description or {}).get("git_revision") or "").strip() or None
    proj_target = str((project_description or {}).get("target") or "").strip() or None

    ver_sources: dict[str, str] = {}
    ver_matches: list[bool] = []
    if sdk_ver is not None:
        ver_sources["sdkconfig_header"] = sdk_ver
        ver_matches.append(_normalize_idf_ver(sdk_ver) == want_ver)
    if proj_ver is not None:
        ver_sources["project_description"] = proj_ver
        ver_matches.append(_normalize_idf_ver(proj_ver).startswith(want_ver))

    idf_ver_ok = bool(ver_matches) and all(ver_matches)
    _check(
        rep,
        "idf_version_pinned",
        idf_ver_ok,
        f"expected ESP-IDF {expected_idf_version!r}, observed {ver_sources or 'none'}",
    )

    target_flag_key = f"CONFIG_IDF_TARGET_{expected_target.upper()}"
    cfg_target_bool = flags.get(target_flag_key) is True
    cfg_target_str = flags.get("CONFIG_IDF_TARGET")
    target_str_ok = cfg_target_str is None or str(cfg_target_str).lower() == expected_target.lower()
    proj_target_ok = proj_target is None or proj_target.lower() == expected_target.lower()
    _check(
        rep,
        "target_esp32s3",
        cfg_target_bool and target_str_ok and proj_target_ok,
        f"{target_flag_key}={flags.get(target_flag_key)!r}, "
        f"CONFIG_IDF_TARGET={cfg_target_str!r}, project_description.target={proj_target!r}",
    )

    # (d) Watchdogs & CSI config enabled
    int_wdt = flags.get("CONFIG_ESP_INT_WDT") is True
    task_wdt = flags.get("CONFIG_ESP_TASK_WDT") is True
    csi_enabled = flags.get("CONFIG_ESP_WIFI_CSI_ENABLED") is True
    _check(
        rep,
        "int_wdt_enabled",
        int_wdt,
        f"CONFIG_ESP_INT_WDT={flags.get('CONFIG_ESP_INT_WDT')!r} (must be y)",
    )
    _check(
        rep,
        "task_wdt_enabled",
        task_wdt,
        f"CONFIG_ESP_TASK_WDT={flags.get('CONFIG_ESP_TASK_WDT')!r} (must be y)",
    )
    _check(
        rep,
        "csi_config_enabled",
        csi_enabled,
        f"CONFIG_ESP_WIFI_CSI_ENABLED={flags.get('CONFIG_ESP_WIFI_CSI_ENABLED')!r} (must be y)",
    )

    # (b) Required guard & panic symbols linked and active
    missing_syms: list[str] = []
    symbol_addrs: dict[str, str] = {}
    for sym in REQUIRED_LINKED_SYMBOLS:
        entry = syms.get(sym)
        if entry is None or entry[1].upper() == "U" or entry[0] < 0:
            missing_syms.append(sym)
        else:
            symbol_addrs[sym] = f"0x{entry[0]:08x} ({entry[1]})"
    _check(
        rep,
        "guard_symbols_linked",
        not missing_syms,
        f"missing/undefined symbols: {missing_syms}",
    )

    # Verify active disassembly wiring for __wrap_wdev_funcs_init, fg_guarded_process_rx_suc_data, __wrap_esp_panic_handler
    wrap_wdev_sec, wrap_wdev_insns = parse_objdump_function_disassembly(
        disasm_by_symbol.get("__wrap_wdev_funcs_init", ""), "__wrap_wdev_funcs_init"
    )
    wrap_wdev_refs = extract_referenced_symbols(wrap_wdev_insns)
    wrap_wdev_req = {"wdev_funcs_init", "pp_wdev_funcs", "wDev_ProcessRxSucData", "fg_guarded_process_rx_suc_data"}
    wrap_wdev_missing = sorted(wrap_wdev_req - wrap_wdev_refs)

    guard_fn_sec, guard_fn_insns = parse_objdump_function_disassembly(
        disasm_by_symbol.get("fg_guarded_process_rx_suc_data", ""), "fg_guarded_process_rx_suc_data"
    )
    guard_fn_refs = extract_referenced_symbols(guard_fn_insns)
    guard_fn_req = {"wDev_DiscardFrame", "wDevCtrl"}
    guard_fn_missing = sorted(guard_fn_req - guard_fn_refs)

    wrap_panic_sec, wrap_panic_insns = parse_objdump_function_disassembly(
        disasm_by_symbol.get("__wrap_esp_panic_handler", ""), "__wrap_esp_panic_handler"
    )
    wrap_panic_refs = extract_referenced_symbols(wrap_panic_insns)
    wrap_panic_missing = sorted({"esp_panic_handler"} - wrap_panic_refs)

    map_callers: dict[str, list[str]] = {}
    map_wdev_ok = True
    map_panic_ok = True
    if map_text is not None:
        map_callers = parse_map_wrap_callers(
            map_text, ("__wrap_wdev_funcs_init", "__wrap_esp_panic_handler")
        )
        map_wdev_ok = bool(map_callers["__wrap_wdev_funcs_init"])
        map_panic_ok = bool(map_callers["__wrap_esp_panic_handler"])

    _check(
        rep,
        "wdev_wrap_active",
        bool(wrap_wdev_insns)
        and bool(guard_fn_insns)
        and not wrap_wdev_missing
        and not guard_fn_missing
        and map_wdev_ok,
        f"wrap_insns={len(wrap_wdev_insns)} wrap_missing_refs={wrap_wdev_missing} "
        f"guard_insns={len(guard_fn_insns)} guard_missing_refs={guard_fn_missing} "
        f"map_callers={map_callers.get('__wrap_wdev_funcs_init')}",
    )

    iram_range = sections.get(".iram0.text")
    iram_ok = iram_range is not None and iram_range[1] > 0
    _check(
        rep,
        "iram0_section_present",
        iram_ok,
        f".iram0.text section={iram_range!r}",
    )

    def _in_iram(sym_name: str, disasm_sec: str | None) -> tuple[bool, str]:
        entry = syms.get(sym_name)
        if entry is None or entry[1].upper() == "U" or entry[0] < 0:
            return False, "symbol missing"
        if not iram_ok:
            return False, ".iram0.text missing"
        assert iram_range is not None
        start, size = iram_range
        end = start + size
        in_range = start <= entry[0] < end
        sec_match = disasm_sec == ".iram0.text"
        return (in_range and sec_match), f"addr=0x{entry[0]:08x} iram=[0x{start:08x},0x{end:08x}) sec={disasm_sec!r}"

    panic_in_iram, panic_iram_detail = _in_iram("__wrap_esp_panic_handler", wrap_panic_sec)
    _check(
        rep,
        "panic_wrap_active",
        bool(wrap_panic_insns) and not wrap_panic_missing and panic_in_iram and map_panic_ok,
        f"insns={len(wrap_panic_insns)} missing_refs={wrap_panic_missing} "
        f"iram=({panic_iram_detail}) map_callers={map_callers.get('__wrap_esp_panic_handler')}",
    )

    # (c) CSI callbacks in .iram0.text with 0 FPU instructions
    csi_iram_failures: list[str] = []
    csi_fpu_failures: list[str] = []
    csi_summary: dict[str, Any] = {}

    check_fns: list[str] = list(REQUIRED_IRAM_CSI_CALLBACKS)
    for opt_fn in OPTIONAL_IRAM_CSI_HELPERS:
        if opt_fn in syms and syms[opt_fn][1].upper() != "U" and opt_fn in disasm_by_symbol:
            check_fns.append(opt_fn)

    for fn in check_fns:
        fn_sec, fn_insns = parse_objdump_function_disassembly(disasm_by_symbol.get(fn, ""), fn)
        ok_iram, detail_iram = _in_iram(fn, fn_sec)
        if not ok_iram or not fn_insns:
            csi_iram_failures.append(f"{fn}: {detail_iram} insns={len(fn_insns)}")
        fpu_hits = find_fpu_violations(fn_insns)
        if fpu_hits:
            csi_fpu_failures.append(f"{fn}: {fpu_hits[:5]}")
        csi_summary[fn] = {
            "section": fn_sec,
            "in_iram0_text": ok_iram,
            "instruction_count": len(fn_insns),
            "fpu_violation_count": len(fpu_hits),
            "fpu_violations": fpu_hits[:10],
        }

    _check(
        rep,
        "csi_callbacks_in_iram",
        not csi_iram_failures,
        "; ".join(csi_iram_failures),
    )
    _check(
        rep,
        "csi_callbacks_zero_fpu",
        not csi_fpu_failures and all(csi_summary[fn]["instruction_count"] > 0 for fn in REQUIRED_IRAM_CSI_CALLBACKS),
        "; ".join(csi_fpu_failures) if csi_fpu_failures else "missing CSI callback disassembly",
    )

    rep.passed = all(rep.checks.values())
    rep.details = {
        "idf_version_sources": ver_sources,
        "sdkconfig_flags": {
            "CONFIG_IDF_TARGET_ESP32S3": flags.get("CONFIG_IDF_TARGET_ESP32S3"),
            "CONFIG_IDF_TARGET": flags.get("CONFIG_IDF_TARGET"),
            "CONFIG_ESP_INT_WDT": flags.get("CONFIG_ESP_INT_WDT"),
            "CONFIG_ESP_TASK_WDT": flags.get("CONFIG_ESP_TASK_WDT"),
            "CONFIG_ESP_WIFI_CSI_ENABLED": flags.get("CONFIG_ESP_WIFI_CSI_ENABLED"),
            "CONFIG_FG_LAB_TX_ENABLE": flags.get("CONFIG_FG_LAB_TX_ENABLE"),
        },
        "iram0_text": (
            {"start": f"0x{iram_range[0]:08x}", "size": iram_range[1]} if iram_range else None
        ),
        "linked_symbols": symbol_addrs,
        "wrap_wiring": {
            "__wrap_wdev_funcs_init_section": wrap_wdev_sec,
            "__wrap_wdev_funcs_init_refs": sorted(wrap_wdev_refs),
            "fg_guarded_process_rx_suc_data_section": guard_fn_sec,
            "fg_guarded_process_rx_suc_data_refs": sorted(guard_fn_refs),
            "__wrap_esp_panic_handler_section": wrap_panic_sec,
            "__wrap_esp_panic_handler_refs": sorted(wrap_panic_refs),
            "map_callers": map_callers,
        },
        "csi_callbacks": csi_summary,
    }
    return rep


def resolve_toolchain_bin(
    tool_name: str,
    *,
    tool_prefix: str = DEFAULT_TOOL_PREFIX,
    toolchain_dir: Path | None = None,
    project_description: dict[str, Any] | None = None,
) -> Path:
    """Locate ``xtensa-esp32s3-elf-{nm,readelf,objdump}`` on PATH or via build metadata."""
    exe_names = [f"{tool_prefix}{tool_name}.exe", f"{tool_prefix}{tool_name}"]

    candidates: list[Path] = []
    if toolchain_dir is not None:
        for exe in exe_names:
            candidates.append(toolchain_dir / exe)

    for exe in exe_names:
        found = shutil.which(exe)
        if found:
            return Path(found)

    c_compiler = str((project_description or {}).get("c_compiler") or "").strip()
    if c_compiler:
        comp_dir = Path(c_compiler).parent
        for exe in exe_names:
            candidates.append(comp_dir / exe)

    idf_tools = os.environ.get("IDF_TOOLS_PATH")
    search_roots = [Path(idf_tools)] if idf_tools else []
    search_roots.extend([Path(r"C:\fg\espressif"), Path("/opt/esp")])
    for root in search_roots:
        if not root.exists():
            continue
        for pat in (
            "tools/xtensa-esp-elf/*/xtensa-esp-elf/bin",
            "tools/xtensa-esp32s3-elf/*/xtensa-esp32s3-elf/bin",
        ):
            for matched_dir in sorted(glob.glob(str(root / pat))):
                for exe in exe_names:
                    candidates.append(Path(matched_dir) / exe)

    for cand in candidates:
        if cand.is_file():
            return cand

    raise FileNotFoundError(
        f"Unable to locate '{tool_prefix}{tool_name}' on PATH, project_description.json, or IDF_TOOLS_PATH"
    )


def _run_tool(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed (rc={proc.returncode}): {' '.join(cmd)}\n{proc.stderr.strip()}"
        )
    return proc.stdout


def inspect_build_dir(
    build_dir: Path,
    *,
    elf_path: Path | None = None,
    sdkconfig_path: Path | None = None,
    map_path: Path | None = None,
    project_description_path: Path | None = None,
    toolchain_dir: Path | None = None,
    tool_prefix: str = DEFAULT_TOOL_PREFIX,
    expected_idf_version: str = DEFAULT_EXPECTED_IDF_VERSION,
    expected_target: str = DEFAULT_EXPECTED_TARGET,
) -> CompatReport:
    """Run all ESP-IDF v6.1.1 CSI guard compatibility checks against a real S3 build directory."""
    build_dir = build_dir.resolve()
    proj_path = project_description_path or (build_dir / "project_description.json")
    proj_data: dict[str, Any] | None = None
    if proj_path.is_file():
        proj_data = json.loads(proj_path.read_text(encoding="utf-8"))

    if elf_path is None:
        app_elf_name = str((proj_data or {}).get("app_elf") or "unified_r2.elf")
        elf_path = build_dir / app_elf_name
    elf_path = elf_path.resolve()
    if not elf_path.is_file():
        raise FileNotFoundError(f"S3 ELF not found: {elf_path}")

    sdk_path = (sdkconfig_path or (build_dir / "sdkconfig")).resolve()
    if not sdk_path.is_file():
        raise FileNotFoundError(f"sdkconfig not found: {sdk_path}")

    resolved_map = map_path
    if resolved_map is None:
        cand_map = elf_path.with_suffix(".map")
        if cand_map.is_file():
            resolved_map = cand_map
    map_text = resolved_map.read_text(encoding="utf-8", errors="replace") if (resolved_map and resolved_map.is_file()) else None

    nm_bin = resolve_toolchain_bin(
        "nm", tool_prefix=tool_prefix, toolchain_dir=toolchain_dir, project_description=proj_data
    )
    readelf_bin = resolve_toolchain_bin(
        "readelf", tool_prefix=tool_prefix, toolchain_dir=toolchain_dir, project_description=proj_data
    )
    objdump_bin = resolve_toolchain_bin(
        "objdump", tool_prefix=tool_prefix, toolchain_dir=toolchain_dir, project_description=proj_data
    )

    nm_text = _run_tool([str(nm_bin), "-n", str(elf_path)])
    readelf_text = _run_tool([str(readelf_bin), "-S", "-W", str(elf_path)])

    syms = parse_nm_symbols(nm_text)
    disasm_targets = [
        "__wrap_wdev_funcs_init",
        "fg_guarded_process_rx_suc_data",
        "__wrap_esp_panic_handler",
        *REQUIRED_IRAM_CSI_CALLBACKS,
    ]
    for opt_fn in OPTIONAL_IRAM_CSI_HELPERS:
        if opt_fn in syms and syms[opt_fn][1].upper() != "U":
            disasm_targets.append(opt_fn)

    disasm_by_symbol: dict[str, str] = {}
    for sym in disasm_targets:
        if sym in syms and syms[sym][1].upper() != "U":
            disasm_by_symbol[sym] = _run_tool(
                [str(objdump_bin), "-d", f"--disassemble={sym}", str(elf_path)]
            )

    return evaluate_compat(
        sdkconfig_text=sdk_path.read_text(encoding="utf-8", errors="replace"),
        nm_text=nm_text,
        readelf_sections_text=readelf_text,
        disasm_by_symbol=disasm_by_symbol,
        project_description=proj_data,
        map_text=map_text,
        expected_idf_version=expected_idf_version,
        expected_target=expected_target,
        elf_path=str(elf_path),
        sdkconfig_path=str(sdk_path),
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--build-dir",
        type=Path,
        required=True,
        help="ESP-IDF S3 build directory containing unified_r2.elf and sdkconfig",
    )
    ap.add_argument("--elf", type=Path, default=None, help="Optional explicit path to S3 .elf")
    ap.add_argument("--sdkconfig", type=Path, default=None, help="Optional explicit path to sdkconfig")
    ap.add_argument("--map", type=Path, default=None, help="Optional explicit path to linker .map")
    ap.add_argument(
        "--project-description",
        type=Path,
        default=None,
        help="Optional explicit path to project_description.json",
    )
    ap.add_argument(
        "--expected-idf-version",
        default=DEFAULT_EXPECTED_IDF_VERSION,
        help=f"Pinned ESP-IDF version (default: {DEFAULT_EXPECTED_IDF_VERSION})",
    )
    ap.add_argument(
        "--expected-target",
        default=DEFAULT_EXPECTED_TARGET,
        help=f"Expected IDF target (default: {DEFAULT_EXPECTED_TARGET})",
    )
    ap.add_argument("--toolchain-dir", type=Path, default=None, help="Explicit Xtensa bin directory")
    ap.add_argument("--tool-prefix", default=DEFAULT_TOOL_PREFIX, help=f"Toolchain prefix (default: {DEFAULT_TOOL_PREFIX})")
    ap.add_argument("--json-out", type=Path, default=None, help="Optional path to write JSON report")
    ap.add_argument("--quiet", action="store_true", help="Suppress human-readable stdout summary")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        rep = inspect_build_dir(
            args.build_dir,
            elf_path=args.elf,
            sdkconfig_path=args.sdkconfig,
            map_path=args.map,
            project_description_path=args.project_description,
            toolchain_dir=args.toolchain_dir,
            tool_prefix=args.tool_prefix,
            expected_idf_version=args.expected_idf_version,
            expected_target=args.expected_target,
        )
    except Exception as exc:
        print(f"[FAIL] ESP-IDF CSI guard compatibility check error: {exc}", file=sys.stderr)
        return 1

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(asdict(rep), indent=2) + "\n", encoding="utf-8")

    if not args.quiet:
        status = "PASS" if rep.passed else "FAIL"
        print(
            f"[{status}] ESP-IDF CSI Guard & IRAM Compatibility Check "
            f"(target={rep.expected_target}, idf={rep.expected_idf_version})"
        )
        for name, ok in rep.checks.items():
            print(f"  - [{'PASS' if ok else 'FAIL'}] {name}")
        if rep.failures:
            print("Failures:")
            for fail in rep.failures:
                print(f"  * {fail}")

    return 0 if rep.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
