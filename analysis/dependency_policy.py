#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""On-demand dependency checks with explicit, reportable degradation.

Optional tools must never make an offline analysis fail at startup. Each tool
is checked only for the stage that actually needs it; availability and the
resulting degradation are returned as structured data for JSON/MD reports.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any


def probe_tool(name: str, explicit: str | None = None) -> dict[str, Any]:
    """Return a structured availability record for one local executable."""
    candidate = explicit or shutil.which(name)
    if candidate and Path(candidate).exists():
        resolved = str(Path(candidate).resolve()).replace("\\", "/")
        return {"name": name, "available": True, "path": resolved, "status": "available"}
    return {
        "name": name,
        "available": False,
        "path": None,
        "status": "missing",
        "detail": f"{name} not found on PATH; install it or pass an explicit path",
    }


def not_required(name: str, reason: str) -> dict[str, Any]:
    return {
        "name": name,
        "available": None,
        "path": None,
        "status": "not-required",
        "detail": reason,
    }


def analysis_dependencies(
    *,
    raw_pcap_available: bool = False,
    offline_recovery_requested: bool = False,
    wireshark_inspection_requested: bool = False,
    explicit: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Check only the dependencies needed by the requested stage.

    Capture classification itself is dependency-free. Password recovery tools
    are checked only when recovery was explicitly requested; tshark is checked
    only when Wireshark-style packet inspection was requested.
    """
    explicit = explicit or {}
    statuses: list[dict[str, Any]] = []
    degradation: list[str] = []

    if offline_recovery_requested:
        for name in ("hashcat", "aircrack-ng", "hcxpcapngtool"):
            record = probe_tool(name, explicit.get(name))
            statuses.append(record)
            if not record["available"]:
                degradation.append(
                    f"{name} missing: offline recovery disabled, material classification retained"
                )
    else:
        reason = "no offline password recovery requested"
        if raw_pcap_available:
            reason += " (raw PCAP was classified without recovery)"
        for name in ("hashcat", "aircrack-ng", "hcxpcapngtool"):
            statuses.append(not_required(name, reason))

    if wireshark_inspection_requested:
        tshark = probe_tool("tshark", explicit.get("tshark"))
        statuses.append(tshark)
        if not tshark["available"]:
            degradation.append("tshark missing: Wireshark display-filter inspection unavailable")
    else:
        statuses.append(not_required("tshark", "no Wireshark inspection requested"))

    return {
        "type": "analysis_dependency_policy",
        "fail_closed": False,
        "raw_pcap_available": bool(raw_pcap_available),
        "tools": statuses,
        "degradation": degradation,
        "note": (
            "Optional tools are checked at the point of use. Missing tools are "
            "recorded here instead of aborting capture classification."
        ),
    }
