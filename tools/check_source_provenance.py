#!/usr/bin/env python3
"""Audit the tracked FlipperGotchi source tree against RC7 provenance inventory.

SPDX-License-Identifier: LicenseRef-MITNC-1.0

This tool verifies whole-source-tree provenance clearance (not only release ZIP
allowlists) by inspecting every file tracked in Git (`git ls-files --stage`):

1. Confirms 100% of tracked files fall into an explicitly classified provenance
   zone (flagging any uninventoried files or unexpected third-party drops).
2. Audits SPDX header readiness and syntax across tracked code files
   (`.c`, `.h`, `.cpp`, `.ino`, `.py`, `.ps1`, `.sh`, `.ld`, `.cmake`, `.S`).
3. Verifies every tracked `vendor/` gitlink pin is documented in
   `THIRD_PARTY_NOTICES.md` and required RC7 documents exist.
4. Runs an AST import scan across all tracked Python files in `tools/` and
   `analysis/` for Gate G5 in-process `import flipper` / `from flipper`
   statements (reporting `CLEAR` at 0 hits or `ADVISORY` if any remain).
5. Evaluates open RC7 maintainer decision gates (G1, G2, G4) honestly under
   the owner's MITNC-retention decision without inferring or modifying any license.

Stdlib-only (Windows/Linux). Never modifies repository files.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

CODE_SUFFIXES = frozenset({
    ".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".ino",
    ".py", ".ps1", ".sh", ".ld", ".cmake", ".s",
})

SPDX_LINE_RE = re.compile(r"SPDX-License-Identifier:\s*([^\r\n]+)")
SPDX_EXPR_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9.+-]*(?:\s+(?:AND|OR|WITH)\s+[A-Za-z0-9][A-Za-z0-9.+-]*)*$"
)

REQUIRED_RC7_DOCS = (
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "docs/rc7_licensing_provenance_dossier.md",
    "docs/mitnc_permissions_and_clearance_pack.md",
    "docs/sbom_rc1.spdx.json",
)

# Directories scanned via Python AST for Gate G5 in-process `flipper` imports.
G5_SCAN_PREFIXES = ("tools/", "analysis/")
# Original Python directories audited for Gate G4 SPDX header coverage.
G4_PYTHON_DIRS = ("tools", "analysis", "tests")


@dataclass(frozen=True)
class ProvenanceZone:
    zone_id: str
    classification: str
    allowed_spdx: tuple[str, ...]
    gate: str | None
    in_rc1_binary: bool
    summary: str
    exact_paths: tuple[str, ...] = ()
    prefixes: tuple[str, ...] = ()
    gitlink_prefix: str | None = None


# Ordered rules: more specific prefixes/exact paths MUST precede broader ones.
PROVENANCE_ZONES: tuple[ProvenanceZone, ...] = (
    ProvenanceZone(
        zone_id="vendor_gitlinks",
        classification="vendor_gitlink_uninitialized",
        allowed_spdx=(),
        gate=None,
        in_rc1_binary=False,
        summary="Optional read-only upstream gitlinks (uninitialized in clean CI and RC1 builds).",
        gitlink_prefix="vendor/",
    ),
    ProvenanceZone(
        zone_id="vendor_readme",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary="Repository vendor reference policy documentation.",
        exact_paths=("vendor/README.md",),
    ),
    ProvenanceZone(
        zone_id="s3_unified_sdr_rx",
        classification="s3_sdr_provenance_gate",
        allowed_spdx=("LicenseRef-MITNC-1.0", "GPL-3.0-or-later"),
        gate="G2",
        in_rc1_binary=True,
        summary=(
            "ESP32-S3 raw-IQ RX/TX adapters & SRAM dump-bank guard; acknowledges "
            "hardware register/ROM findings from ESPARGOS/esp-sdr and NoModem/components/esp_sdr "
            "(both GPL-3.0-or-later). sdr_tx execution compiled out of RC1 binaries."
        ),
        prefixes=("firmware/esp32_firmware/unified/components/sdr_rx/",),
    ),
    ProvenanceZone(
        zone_id="s3_unified_clean_room",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=True,
        summary=(
            "Original FlipperGotchi S3 unified runtime components (radio_hal, radio_kernel, "
            "wifi_rx, ble_rx, dsp, observation, safety, flipper_compat, cell_abi, cell_pss, "
            "nr_sync, main, CMake/partitions/sdkconfig) using public ESP-IDF v6.1.1 APIs."
        ),
        prefixes=("firmware/esp32_firmware/unified/",),
    ),
    ProvenanceZone(
        zone_id="esp_sdr_bridge_overlay",
        classification="esp_sdr_gpl3_overlay_excluded",
        allowed_spdx=("GPL-3.0-or-later", "LicenseRef-MITNC-1.0"),
        gate="overlay_advisory",
        in_rc1_binary=False,
        summary=(
            "Historical S2 ESP-SDR bridge overlay (flipper_bridge.h included into GPL-3.0 "
            "vendor/esp-sdr receiver.c at build time). Excluded from RC1 binaries; any combined "
            "bridge binary must follow GPL-3.0-or-later."
        ),
        prefixes=("firmware/esp32_firmware/sdr_bridge/",),
    ),
    ProvenanceZone(
        zone_id="legacy_esp32_helpers",
        classification="original_legacy_excluded",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary=(
            "Original historical Arduino/ESP32 diagnostic & benchmark sketches "
            "(rf_benchmark, uart_stress, usb_cdc_probe, usb_csi_probe) and firmware docs; "
            "excluded from RC1 public binaries."
        ),
        exact_paths=(
            "firmware/README.md",
            "firmware/esp32_firmware/README.md",
            "firmware/esp32_firmware/DEPENDENCIES.md",
            "firmware/esp32_firmware/UPSTREAM.md",
        ),
        prefixes=(
            "firmware/esp32_firmware/rf_benchmark/",
            "firmware/esp32_firmware/uart_stress/",
            "firmware/usb_cdc_probe/",
            "firmware/usb_csi_probe/",
        ),
    ),
    ProvenanceZone(
        zone_id="flipper_app",
        classification="original_fap_gpl3_linkage_gate",
        allowed_spdx=("GPL-3.0-or-later", "LicenseRef-MITNC-1.0"),
        gate="G1/G4",
        in_rc1_binary=True,
        summary=(
            "Original FlipperGotchi Flipper Zero FAP source (50 C/H files, single-owner "
            "history since 191d84e) dynamically resolving 149 symbols against GPL-3.0-or-later "
            "Flipper Zero SDK 1.4.3 (API 87.1). MITNC retained by owner; awaiting documented "
            "rightsholder linking permission or IP-counsel clearance (or distribution hold)."
        ),
        prefixes=("firmware/flipper_app/",),
    ),
    ProvenanceZone(
        zone_id="host_tools_flipper_rpc",
        classification="host_inprocess_flipper_rpc_advisory",
        allowed_spdx=("LicenseRef-MITNC-1.0", "GPL-3.0-or-later"),
        gate="G5_advisory",
        in_rc1_binary=False,
        summary=(
            "Host Python scripts dynamically detected by AST scan as importing user-installed "
            "uFBT flipper.* (GPL-3.0-or-later) in-process. Never bundled; clears automatically "
            "when decoupled to pyserial / external subprocess CLI."
        ),
    ),
    ProvenanceZone(
        zone_id="host_tools_general",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary="Original FlipperGotchi host CLI automation, packaging, verification, and test drivers.",
        prefixes=("tools/",),
    ),
    ProvenanceZone(
        zone_id="analysis_scripts",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary="Original offline Python/PowerShell log analysis, DSP vector, and reporting scripts.",
        prefixes=("analysis/",),
    ),
    ProvenanceZone(
        zone_id="unit_tests",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary="Original host unit tests and synthetic test fixtures.",
        prefixes=("tests/",),
    ),
    ProvenanceZone(
        zone_id="hardware_s3_backpack_enclosure_assets",
        classification="third_party_derived_hardware_assets",
        allowed_spdx=(),
        gate=None,
        in_rc1_binary=False,
        summary=(
            "Adapted ESP32-S3 backpack CAD/STL/3MF models (CC BY-NC-SA snap profiles from "
            "BDizzle / MisterBeaver), Bambu Studio BBL slicer presets, and reference assembly "
            "illustrations. Governed by hardware/s3_backpack/ATTRIBUTION.md, not root MITNC."
        ),
        prefixes=(
            "hardware/s3_backpack/cad/",
            "hardware/s3_backpack/print/",
            "hardware/s3_backpack/build/profiles/",
            "hardware/s3_backpack/images/",
        ),
    ),
    ProvenanceZone(
        zone_id="hardware_s3_backpack_scripts_and_docs",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary=(
            "Original FlipperGotchi hardware enclosure documentation, BOM, attribution notice, "
            "and OpenSCAD/clearance host helper scripts (external openscad-wasm npm tool unbundled)."
        ),
        prefixes=("hardware/s3_backpack/",),
    ),
    ProvenanceZone(
        zone_id="docs_and_sbom",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary="Architecture, release gates, quickstart, screenshots, provenance dossier, and SPDX SBOM.",
        prefixes=("docs/",),
    ),
    ProvenanceZone(
        zone_id="examples_sanitized",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary="Sanitized reproducible RC1 sample session dataset and expected outputs.",
        prefixes=("examples/",),
    ),
    ProvenanceZone(
        zone_id="experiments_evidence",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary="Sanitized experiment reports, manifests, and plots (raw captures gitignored).",
        prefixes=("experiments/",),
    ),
    ProvenanceZone(
        zone_id="learning_curriculum",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary="Original educational lesson notes and synthetic self-check fixture.",
        prefixes=("learning/",),
    ),
    ProvenanceZone(
        zone_id="pentest_notes",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary="Historical research design notes (legacy intrusive workflows excluded from RC1).",
        prefixes=("pentest/",),
    ),
    ProvenanceZone(
        zone_id="ci_and_agent_config",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary="GitHub Actions CI workflow and shared contributor skill notes.",
        prefixes=(".github/", ".agents/skills/"),
    ),
    ProvenanceZone(
        zone_id="root_repo_files",
        classification="original_mitnc",
        allowed_spdx=("LicenseRef-MITNC-1.0",),
        gate=None,
        in_rc1_binary=False,
        summary="Root repository license, notices, governance, changelog, and project documentation.",
        exact_paths=(
            ".gitignore",
            ".gitmodules",
            "AGENTS.md",
            "AUTONOMOUS_AGENT.md",
            "AUTONOMOUS_AGENT_OPTIMIZATION.md",
            "CHANGELOG.md",
            "CONTRIBUTING.md",
            "LICENSE",
            "PROJECT_STRUCTURE.md",
            "README.md",
            "README.zh-CN.md",
            "SECURITY.md",
            "THIRD_PARTY_NOTICES.md",
        ),
    ),
)


def list_tracked_entries(repo: Path) -> list[tuple[str, str, str]]:
    """Return list of (mode, sha, posix_path) from `git ls-files --stage`."""
    proc = subprocess.run(
        ["git", "ls-files", "--stage"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    entries: list[tuple[str, str, str]] = []
    for line in proc.stdout.splitlines():
        if not line.strip() or "\t" not in line:
            continue
        meta, path = line.split("\t", 1)
        parts = meta.split()
        if len(parts) < 2:
            continue
        mode, sha = parts[0], parts[1]
        # Git quotes paths with special characters; unquote simple surrounding quotes if any.
        if path.startswith('"') and path.endswith('"'):
            path = path[1:-1]
        entries.append((mode, sha, path))
    return entries


ZONES_BY_ID: dict[str, ProvenanceZone] = {z.zone_id: z for z in PROVENANCE_ZONES}


def _is_flipper_module_name(name: str | None) -> bool:
    return bool(name and (name == "flipper" or name.startswith("flipper.")))


def scan_file_inprocess_flipper_imports(path: Path) -> list[dict[str, Any]]:
    """AST-scan one Python file for in-process `import flipper` / `from flipper` usage."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(text, filename=str(path))
    except (OSError, SyntaxError):
        return []

    hits: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_flipper_module_name(alias.name):
                    hits.append({
                        "line": node.lineno,
                        "kind": "import",
                        "module": alias.name,
                        "statement": f"import {alias.name}",
                    })
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and _is_flipper_module_name(node.module):
                imported = ", ".join(alias.name for alias in node.names)
                hits.append({
                    "line": node.lineno,
                    "kind": "from_import",
                    "module": node.module,
                    "statement": f"from {node.module} import {imported}",
                })
        elif isinstance(node, ast.Call):
            func_name: str | None = None
            if isinstance(node.func, ast.Name) and node.func.id in ("__import__", "import_module"):
                func_name = node.func.id
            elif isinstance(node.func, ast.Attribute) and node.func.attr == "import_module":
                func_name = "import_module"
            if func_name is None:
                continue
            target_mod: str | None = None
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                target_mod = node.args[0].value
            else:
                for kw in node.keywords:
                    if kw.arg == "name" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        target_mod = kw.value.value
                        break
            if _is_flipper_module_name(target_mod):
                hits.append({
                    "line": node.lineno,
                    "kind": "dynamic_import",
                    "module": target_mod,
                    "statement": f"{func_name}({target_mod!r})",
                })

    hits.sort(key=lambda item: (item["line"], item["module"], item["kind"]))
    return hits


def scan_repo_g5_flipper_imports(
    repo: Path,
    entries: list[tuple[str, str, str]],
) -> dict[str, Any]:
    """AST-scan all tracked `.py` files under `tools/` and `analysis/` for Gate G5."""
    scanned_files = 0
    findings: list[dict[str, Any]] = []
    inprocess_files_set: set[str] = set()

    for mode, _sha, rel in entries:
        if mode == "160000":
            continue
        if not rel.startswith(G5_SCAN_PREFIXES) or not rel.lower().endswith(".py"):
            continue
        scanned_files += 1
        file_hits = scan_file_inprocess_flipper_imports(repo / rel)
        if file_hits:
            inprocess_files_set.add(rel)
            for hit in file_hits:
                findings.append({"path": rel, **hit})

    inprocess_files = sorted(inprocess_files_set)
    findings.sort(key=lambda item: (item["path"], item["line"], item["module"]))
    status = "CLEAR" if not inprocess_files else "ADVISORY"
    return {
        "status": status,
        "scanned_files_count": scanned_files,
        "inprocess_files_count": len(inprocess_files),
        "inprocess_files": inprocess_files,
        "findings": findings,
    }


def classify_entry(
    mode: str,
    rel_path: str,
    *,
    g5_inprocess_files: frozenset[str] = frozenset(),
) -> ProvenanceZone | None:
    """Match a tracked entry to its most specific ProvenanceZone."""
    is_gitlink = mode == "160000"
    if not is_gitlink and rel_path in g5_inprocess_files:
        return ZONES_BY_ID["host_tools_flipper_rpc"]
    for zone in PROVENANCE_ZONES:
        if zone.zone_id == "host_tools_flipper_rpc":
            continue
        if zone.gitlink_prefix is not None:
            if is_gitlink and rel_path.startswith(zone.gitlink_prefix):
                return zone
            continue
        if is_gitlink:
            continue
        if rel_path in zone.exact_paths:
            return zone
        if any(rel_path.startswith(prefix) for prefix in zone.prefixes):
            return zone
    return None


def is_code_file(rel_path: str, mode: str) -> bool:
    if mode == "160000":
        return False
    p = Path(rel_path)
    if p.name == "CMakeLists.txt":
        return False
    return p.suffix.lower() in CODE_SUFFIXES


def extract_spdx_header(path: Path, max_lines: int = 40) -> tuple[str | None, str | None]:
    """Return (clean_spdx, malformed_raw) from top lines of a source file."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, None
    for line in text.splitlines()[:max_lines]:
        m = SPDX_LINE_RE.search(line)
        if not m:
            continue
        raw = m.group(1).strip()
        # Strip C block comment terminator if present on the same line.
        if raw.endswith("*/"):
            raw = raw[:-2].strip()
        # Reject trailing sentence punctuation (e.g. "LicenseRef-MITNC-1.0.") or bad tokens.
        if raw.endswith(".") or raw.endswith(",") or raw.endswith(";"):
            return None, raw
        if not SPDX_EXPR_RE.match(raw):
            return None, raw
        return raw, None
    return None, None


def audit_source_provenance(repo: Path) -> dict[str, Any]:
    """Run complete tracked-tree provenance, Gate G5 AST, and SPDX readiness audit."""
    repo = repo.resolve()
    entries = list_tracked_entries(repo)
    g5 = scan_repo_g5_flipper_imports(repo, entries)
    g5_files_set = frozenset(g5["inprocess_files"])

    zone_counts: Counter[str] = Counter()
    zone_code_counts: Counter[str] = Counter()
    zone_spdx_present: Counter[str] = Counter()
    zone_spdx_missing: Counter[str] = Counter()
    spdx_histogram: Counter[str] = Counter()

    uninventoried: list[str] = []
    spdx_missing: list[dict[str, str]] = []
    spdx_malformed: list[dict[str, str]] = []
    spdx_unexpected: list[dict[str, Any]] = []
    vendor_gitlinks: list[dict[str, str]] = []
    fap_ch_files: list[str] = []
    fap_ch_spdx: list[str] = []
    sdr_rx_files: list[str] = []
    sdr_rx_spdx_tags: dict[str, str | None] = {}
    overlay_files: list[str] = []
    py_spdx_dirs: dict[str, dict[str, Any]] = {
        d: {
            "total": 0,
            "valid": 0,
            "missing": 0,
            "malformed": 0,
            "missing_files": [],
            "malformed_files": [],
        }
        for d in G4_PYTHON_DIRS
    }

    for mode, sha, rel in entries:
        zone = classify_entry(mode, rel, g5_inprocess_files=g5_files_set)
        if zone is None:
            uninventoried.append(rel)
            continue

        zone_counts[zone.zone_id] += 1
        if mode == "160000":
            vendor_gitlinks.append({"path": rel, "sha": sha, "short_sha": sha[:7]})
            continue

        if zone.zone_id == "s3_unified_sdr_rx":
            sdr_rx_files.append(rel)
        elif zone.zone_id == "esp_sdr_bridge_overlay":
            overlay_files.append(rel)

        full_path = repo / rel
        if is_code_file(rel, mode):
            zone_code_counts[zone.zone_id] += 1
            spdx, malformed = extract_spdx_header(full_path)
            top_dir = rel.split("/", 1)[0]
            is_g4_py = top_dir in py_spdx_dirs and Path(rel).suffix.lower() == ".py"
            if is_g4_py:
                py_spdx_dirs[top_dir]["total"] += 1

            if zone.zone_id == "flipper_app" and Path(rel).suffix.lower() in (".c", ".h"):
                fap_ch_files.append(rel)
                if spdx:
                    fap_ch_spdx.append(spdx)

            if zone.zone_id == "s3_unified_sdr_rx":
                sdr_rx_spdx_tags[rel] = spdx

            if malformed is not None:
                spdx_malformed.append({
                    "path": rel,
                    "zone_id": zone.zone_id,
                    "raw_tag": malformed,
                })
                zone_spdx_missing[zone.zone_id] += 1
                if is_g4_py:
                    py_spdx_dirs[top_dir]["malformed"] += 1
                    py_spdx_dirs[top_dir]["malformed_files"].append(rel)
            elif spdx is None:
                spdx_missing.append({
                    "path": rel,
                    "zone_id": zone.zone_id,
                    "gate": zone.gate or "",
                })
                zone_spdx_missing[zone.zone_id] += 1
                if is_g4_py:
                    py_spdx_dirs[top_dir]["missing"] += 1
                    py_spdx_dirs[top_dir]["missing_files"].append(rel)
            else:
                zone_spdx_present[zone.zone_id] += 1
                spdx_histogram[spdx] += 1
                if is_g4_py:
                    py_spdx_dirs[top_dir]["valid"] += 1
                if zone.allowed_spdx and spdx not in zone.allowed_spdx:
                    spdx_unexpected.append({
                        "path": rel,
                        "zone_id": zone.zone_id,
                        "spdx": spdx,
                        "allowed_spdx": list(zone.allowed_spdx),
                    })

    for stats in py_spdx_dirs.values():
        stats["missing_files"].sort()
        stats["malformed_files"].sort()
    python_spdx_summary = {
        "directories": py_spdx_dirs,
        "total_py_files": sum(s["total"] for s in py_spdx_dirs.values()),
        "valid_py_files": sum(s["valid"] for s in py_spdx_dirs.values()),
        "missing_py_files": sum(s["missing"] for s in py_spdx_dirs.values()),
        "malformed_py_files": sum(s["malformed"] for s in py_spdx_dirs.values()),
    }

    # Check required RC7 docs and vendor gitlink documentation in THIRD_PARTY_NOTICES.md.
    missing_required_docs = [doc for doc in REQUIRED_RC7_DOCS if not (repo / doc).is_file()]
    notices_text = ""
    notices_path = repo / "THIRD_PARTY_NOTICES.md"
    if notices_path.is_file():
        notices_text = notices_path.read_text(encoding="utf-8", errors="replace")

    undocumented_vendor_gitlinks: list[dict[str, str]] = []
    for gl in vendor_gitlinks:
        name = Path(gl["path"]).name
        short_sha = gl["short_sha"]
        # Check short SHA (and either exact directory name or case-insensitive reference).
        if short_sha not in notices_text or (
            name.lower() not in notices_text.lower()
            and name.replace("-", " ").lower() not in notices_text.lower()
        ):
            undocumented_vendor_gitlinks.append(gl)

    # Evaluate honest RC7 open gates without inferring or changing any license.
    open_gates: list[dict[str, str]] = []
    fap_license_present = (repo / "firmware" / "flipper_app" / "LICENSE").is_file()
    g1_marked_open = "G1" in notices_text and "OPEN" in notices_text
    if fap_ch_files and (not fap_license_present or g1_marked_open):
        open_gates.append({
            "gate": "G1",
            "status": "OPEN",
            "reason": (
                f"{len(fap_ch_files)} FAP C/H files dynamically link to GPL-3.0-or-later "
                "Flipper Zero SDK (API 87.1); MITNC retained by owner (no permission emails "
                "or GPL conversion) — awaiting verified existing rights basis or explicit "
                "owner-approved distribution hold/withholding."
            ),
        })
    if fap_ch_files and len(fap_ch_spdx) < len(fap_ch_files):
        open_gates.append({
            "gate": "G4",
            "status": "OPEN",
            "reason": (
                f"{len(fap_ch_files) - len(fap_ch_spdx)}/{len(fap_ch_files)} C/H files under "
                "firmware/flipper_app/ lack SPDX-License-Identifier headers (add FAP headers "
                "only after Gate G1 resolution)."
            ),
        })
    if sdr_rx_files:
        # Gate G2 stays OPEN while sdr_rx sources carry LicenseRef-MITNC-1.0 or notices mark G2 OPEN.
        sdr_mitnc = any(v == "LicenseRef-MITNC-1.0" for v in sdr_rx_spdx_tags.values())
        g2_marked_open = "G2" in notices_text and "OPEN" in notices_text
        if sdr_mitnc or g2_marked_open:
            open_gates.append({
                "gate": "G2",
                "status": "OPEN",
                "reason": (
                    f"{len(sdr_rx_files)} tracked files under unified/components/sdr_rx/ "
                    "(including tracked sdr_tx.c) retain MITNC headers while acknowledging "
                    "GPL-3.0-or-later esp-sdr/NoModem hardware findings and Tier-3 touchpoints; "
                    "MITNC retained by owner (no permission emails or GPL conversion) — awaiting "
                    "verified existing rights basis or explicit owner-approved distribution "
                    "hold/withholding."
                ),
            })

    g5_summary = (
        f"CLEAR: 0 in-process flipper imports across {g5['scanned_files_count']} scanned Python "
        "files in tools/ and analysis/."
        if g5["status"] == "CLEAR"
        else (
            f"ADVISORY: {g5['inprocess_files_count']} tracked host Python file(s) import "
            "user-installed uFBT flipper.* (GPL-3.0-or-later) in-process; never bundled."
        )
    )
    advisory_boundaries = [
        {
            "id": "G5_inprocess_flipper_rpc",
            "status": g5["status"],
            "files_count": g5["inprocess_files_count"],
            "files": g5["inprocess_files"],
            "summary": g5_summary,
        },
        {
            "id": "esp_sdr_bridge_overlay",
            "status": "ADVISORY" if overlay_files else "CLEAR",
            "files_count": len(overlay_files),
            "files": sorted(overlay_files),
            "summary": (
                "Historical S2 ESP-SDR bridge overlay (flipper_bridge.h, apply_overlay.py, "
                "sdkconfig.defaults.flipper; excluded from RC1 binaries); any binary combining "
                "flipper_bridge.h with vendor/esp-sdr must follow GPL-3.0-or-later. Withhold "
                "in private local archive under Scope B."
            ),
        },
        {
            "id": "s2_marauder_external_fork",
            "status": "CLEAR",
            "files_count": 0,
            "files": [],
            "summary": (
                "Historical S2 ESP32Marauder working fork (firmware/esp32_firmware/ESP32Marauder/, "
                "MIT, pinned fe356c4) stays gitignored with 0 tracked files and is excluded from "
                "S3 RC1 binaries; tracking files under that path fails closed as uninventoried."
            ),
        },
    ]

    zones_summary: list[dict[str, Any]] = []
    for zone in PROVENANCE_ZONES:
        if zone_counts[zone.zone_id] == 0:
            continue
        zones_summary.append({
            "zone_id": zone.zone_id,
            "classification": zone.classification,
            "gate": zone.gate,
            "in_rc1_binary": zone.in_rc1_binary,
            "tracked_files": zone_counts[zone.zone_id],
            "code_files": zone_code_counts[zone.zone_id],
            "spdx_valid": zone_spdx_present[zone.zone_id],
            "spdx_missing_or_malformed": zone_spdx_missing[zone.zone_id],
            "allowed_spdx": list(zone.allowed_spdx),
        })

    # Group missing SPDX by zone for compact reporting.
    missing_by_zone: dict[str, int] = defaultdict(int)
    for item in spdx_missing:
        missing_by_zone[item["zone_id"]] += 1

    rc7_status = "NO-GO" if (open_gates or uninventoried or spdx_unexpected or missing_required_docs or undocumented_vendor_gitlinks) else "READY"

    return {
        "schema_version": "1.2.0",
        "rc7_status": rc7_status,
        "tracked_entries_total": len(entries),
        "code_files_total": sum(zone_code_counts.values()),
        "spdx_valid_total": sum(zone_spdx_present.values()),
        "spdx_missing_total": len(spdx_missing),
        "spdx_malformed_total": len(spdx_malformed),
        "spdx_unexpected_total": len(spdx_unexpected),
        "spdx_histogram": dict(sorted(spdx_histogram.items())),
        "python_spdx_summary": python_spdx_summary,
        "uninventoried_count": len(uninventoried),
        "uninventoried_files": sorted(uninventoried),
        "missing_required_docs": missing_required_docs,
        "vendor_gitlinks_count": len(vendor_gitlinks),
        "undocumented_vendor_gitlinks": undocumented_vendor_gitlinks,
        "flipper_app_ch_count": len(fap_ch_files),
        "flipper_app_ch_with_spdx": len(fap_ch_spdx),
        "flipper_app_license_present": fap_license_present,
        "sdr_rx_files_count": len(sdr_rx_files),
        "gate_g5_status": g5["status"],
        "gate_g5_scanned_files_count": g5["scanned_files_count"],
        "gate_g5_inprocess_flipper_count": g5["inprocess_files_count"],
        "gate_g5_inprocess_flipper_files": g5["inprocess_files"],
        "gate_g5_inprocess_flipper_imports": g5["findings"],
        "open_gates": open_gates,
        "advisory_boundaries": advisory_boundaries,
        "spdx_missing_by_zone": dict(sorted(missing_by_zone.items())),
        "spdx_malformed_files": spdx_malformed,
        "spdx_unexpected_files": spdx_unexpected,
        "zones": zones_summary,
    }


def evaluate_exit_code(
    report: dict[str, Any],
    *,
    strict_spdx: bool = False,
    fail_on_open_gates: bool = False,
    fail_on_g5_advisory: bool = False,
) -> int:
    """Compute CLI exit code from an audit report."""
    hard_fail = bool(
        report["uninventoried_count"]
        or report["spdx_unexpected_total"]
        or report["missing_required_docs"]
        or report["undocumented_vendor_gitlinks"]
    )
    if hard_fail:
        return 1
    if strict_spdx and (report["spdx_missing_total"] or report["spdx_malformed_total"]):
        return 1
    if fail_on_open_gates and report["open_gates"]:
        return 1
    if fail_on_g5_advisory and report.get("gate_g5_status") != "CLEAR":
        return 1
    return 0


def format_text_report(report: dict[str, Any]) -> str:
    lines = [
        f"Source Provenance Audit — RC7 Status: {report['rc7_status']}",
        (
            f"  Tracked entries: {report['tracked_entries_total']} "
            f"(uninventoried: {report['uninventoried_count']}, "
            f"vendor gitlinks: {report['vendor_gitlinks_count']}, "
            f"undocumented gitlinks: {len(report['undocumented_vendor_gitlinks'])})"
        ),
        (
            f"  Code files: {report['code_files_total']} "
            f"(valid SPDX: {report['spdx_valid_total']}, "
            f"missing SPDX: {report['spdx_missing_total']}, "
            f"malformed SPDX: {report['spdx_malformed_total']}, "
            f"unexpected SPDX: {report['spdx_unexpected_total']})"
        ),
        (
            "  Original Python SPDX (tools/analysis/tests): "
            f"{report['python_spdx_summary']['valid_py_files']}/"
            f"{report['python_spdx_summary']['total_py_files']} "
            f"(tools: {report['python_spdx_summary']['directories']['tools']['valid']}/"
            f"{report['python_spdx_summary']['directories']['tools']['total']}, "
            f"analysis: {report['python_spdx_summary']['directories']['analysis']['valid']}/"
            f"{report['python_spdx_summary']['directories']['analysis']['total']}, "
            f"tests: {report['python_spdx_summary']['directories']['tests']['valid']}/"
            f"{report['python_spdx_summary']['directories']['tests']['total']})"
        ),
        (
            f"  Flipper FAP C/H: {report['flipper_app_ch_count']} "
            f"(with SPDX: {report['flipper_app_ch_with_spdx']}, "
            f"LICENSE present: {report['flipper_app_license_present']})"
        ),
        f"  S3 sdr_rx files: {report['sdr_rx_files_count']}",
        (
            f"  Gate G5 (host in-process flipper imports): {report['gate_g5_status']} "
            f"({report['gate_g5_inprocess_flipper_count']} file(s) across "
            f"{report['gate_g5_scanned_files_count']} scanned .py files in tools/ & analysis/)"
        ),
    ]
    if report["gate_g5_inprocess_flipper_imports"]:
        for item in report["gate_g5_inprocess_flipper_imports"]:
            lines.append(f"    - {item['path']}:{item['line']}: {item['statement']}")
    if report["uninventoried_files"]:
        lines.append("  ERROR — Uninventoried tracked files:")
        for f in report["uninventoried_files"][:25]:
            lines.append(f"    - {f}")
    if report["missing_required_docs"]:
        lines.append("  ERROR — Missing required RC7 documents:")
        for d in report["missing_required_docs"]:
            lines.append(f"    - {d}")
    if report["undocumented_vendor_gitlinks"]:
        lines.append("  ERROR — Vendor gitlinks missing from THIRD_PARTY_NOTICES.md:")
        for gl in report["undocumented_vendor_gitlinks"]:
            lines.append(f"    - {gl['path']} ({gl['short_sha']})")
    if report["spdx_unexpected_files"]:
        lines.append("  ERROR — Unexpected SPDX headers:")
        for item in report["spdx_unexpected_files"]:
            lines.append(
                f"    - {item['path']}: {item['spdx']} (allowed: {', '.join(item['allowed_spdx'])})"
            )
    if report["spdx_malformed_files"]:
        lines.append("  WARN — Malformed SPDX headers:")
        for item in report["spdx_malformed_files"]:
            lines.append(f"    - {item['path']}: {item['raw_tag']!r}")
    if report["open_gates"]:
        lines.append("  OPEN RC7 GATES (MITNC retained; awaiting clearance or distribution hold):")
        for g in report["open_gates"]:
            lines.append(f"    - {g['gate']} ({g['status']}): {g['reason']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT, help="Repository root (default: auto)")
    parser.add_argument("--json", action="store_true", help="Print structured JSON report")
    parser.add_argument("--out", type=Path, default=None, help="Write JSON report to path")
    parser.add_argument(
        "--strict-spdx",
        action="store_true",
        help="Fail if any tracked code file is missing or has a malformed SPDX header",
    )
    parser.add_argument(
        "--fail-on-open-gates",
        action="store_true",
        help="Fail while RC7 owner licensing decision gates (G1/G2/G4) remain open",
    )
    parser.add_argument(
        "--fail-on-g5-advisory",
        action="store_true",
        help="Fail if Gate G5 AST scan detects any in-process flipper imports in tools/ or analysis/",
    )
    args = parser.parse_args(argv)

    report = audit_source_provenance(args.repo)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_text_report(report))

    return evaluate_exit_code(
        report,
        strict_spdx=args.strict_spdx,
        fail_on_open_gates=args.fail_on_open_gates,
        fail_on_g5_advisory=args.fail_on_g5_advisory,
    )


if __name__ == "__main__":
    raise SystemExit(main())
