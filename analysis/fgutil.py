#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Shared helpers for the FlipperGotchi host-side analysis scripts.

The PCAP reader, 802.11 frame helpers, JSONL I/O and window-record parser below
were previously copy-pasted into several scripts. They live here now so there is
a single, tested implementation. Bodies were taken verbatim from
``analysis/inspect_raw_80211_pcap.py`` and ``analysis/analyze_flippergotchi.py``
so behaviour is unchanged.

Where two callers legitimately disagreed (soft vs strict JSONL parse errors,
``ensure_ascii`` on write), the shared helper takes an explicit keyword instead
of silently picking one behaviour. File discovery stays with the caller; only
window-record parsing, deduplication and tick ordering are shared here.

The scripts that use it are standalone command-line tools, so each one adds its
own directory to ``sys.path`` before importing::

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import fgutil

Only the Python standard library is used, so this runs under the uFBT toolchain
Python as well as a normal local Python.
"""

from __future__ import annotations

import json
import struct
from collections.abc import Iterable
from pathlib import Path
from typing import Any

# Wireshark/Linux LINKTYPE values.
DLT_IEEE802_11 = 105
DLT_IEEE802_11_RADIO = 127

PCAP_MAGIC_LE = 0xA1B2C3D4
REPO_ROOT = Path(__file__).resolve().parents[1]


def repo_display(path: Path) -> str:
    """Prefer a repo-relative POSIX path so committed summaries are relocatable."""
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def as_int(value: Any) -> int:
    """Best-effort integer coercion returning 0 for missing or non-numeric values."""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def read_pcap(path: Path) -> tuple[int, list[bytes]]:
    """Return ``(linktype, [frame_bytes])`` for a classic libpcap file.

    Accepts both byte orders and stops cleanly at a truncated final record,
    which is what the Flipper app can leave behind if power is lost mid-write.
    Raises ``ValueError`` when the file is not a readable PCAP.
    """
    raw = Path(path).read_bytes()
    if len(raw) < 24:
        raise ValueError(f"{path} is too short to be a PCAP file")

    magic = struct.unpack("<I", raw[:4])[0]
    if magic == PCAP_MAGIC_LE:
        endian = "<"
    else:
        magic_be = struct.unpack(">I", raw[:4])[0]
        if magic_be != PCAP_MAGIC_LE:
            raise ValueError(f"{path} does not have a valid PCAP header")
        endian = ">"

    _magic, _vmaj, _vmin, _tz, _sig, _snaplen, linktype = struct.unpack(
        f"{endian}IHHIIII", raw[:24]
    )

    offset = 24
    packets: list[bytes] = []
    while offset + 16 <= len(raw):
        _ts_sec, _ts_usec, incl_len, _orig_len = struct.unpack(
            f"{endian}IIII", raw[offset : offset + 16]
        )
        offset += 16
        if offset + incl_len > len(raw):
            break
        packets.append(raw[offset : offset + incl_len])
        offset += incl_len

    return linktype, packets


def is_qos_data_subtype(subtype: int) -> bool:
    """True for QoS data subtypes, which carry a 2-byte QoS control field."""
    return subtype in {8, 9, 10, 11, 12, 14, 15}


def data_header_length(frame: bytes, subtype: int) -> int:
    """Length of the 802.11 MAC header for a data frame."""
    if len(frame) < 24:
        return 24

    flags = frame[1]
    to_ds = (flags & 0x01) != 0
    from_ds = (flags & 0x02) != 0

    header_len = 30 if (to_ds and from_ds) else 24
    if is_qos_data_subtype(subtype):
        header_len += 2
    return header_len


def load_jsonl(
    path: Path,
    *,
    annotate_source: bool = False,
    collect_parse_errors: bool = False,
) -> list[dict[str, Any]]:
    """Read a JSONL file into a list of dicts.

    The two analysis scripts that used to carry their own copies disagreed on
    malformed lines: ``export_wireshark.py`` recorded a ``parse_error`` row and
    kept going, while the LaTeX report let ``json.loads`` raise. Both behaviours
    are selectable here so neither tool changes semantics.

    ``annotate_source`` adds a ``source`` key (without overwriting an existing
    one), matching the export script's provenance tagging.
    """
    rows: list[dict[str, Any]] = []
    path = Path(path)
    if not path.exists():
        return rows

    with path.open("r", encoding="utf-8", errors="replace") as file:
        for line_no, line in enumerate(file, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                if not collect_parse_errors:
                    raise
                rows.append(
                    {
                        "type": "parse_error",
                        "source": str(path),
                        "line": line_no,
                        "error": str(error),
                        "raw": line,
                    }
                )
                continue
            if annotate_source:
                row.setdefault("source", str(path))
            rows.append(row)
    return rows


def write_jsonl(
    path: Path,
    records: Iterable[dict[str, Any]],
    *,
    ensure_ascii: bool = True,
) -> None:
    """Write compact JSONL; ``ensure_ascii=False`` preserves non-ASCII text.

    ``inspect_wireshark.py`` used ``ensure_ascii=False`` while
    ``analyze_flippergotchi.py`` used the default. Both now share this helper
    with their original setting preserved.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        for record in records:
            file.write(json.dumps(record, ensure_ascii=ensure_ascii, separators=(",", ":")) + "\n")


def load_window_records(files: Iterable[Path]) -> list[dict[str, Any]]:
    """Parse ``type == "window"`` records from JSONL files in deterministic order.

    File discovery stays with the caller (calibrate_scheduler uses glob patterns,
    replay_scheduler accepts paths); the parsing, deduplication and tick sort
    live here so the two tools cannot drift on what counts as a window.
    """
    seen: set[Path] = set()
    rows: list[dict[str, Any]] = []
    for f in files:
        f = Path(f)
        if f in seen:
            continue
        seen.add(f)
        for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(d, dict) and d.get("type") == "window":
                rows.append(d)
    rows.sort(key=lambda d: d.get("tick", 0))
    return rows


def executable_exists(path: str | Path | None) -> str | None:
    """Return the string form of ``path`` if it is an existing file, else None."""
    if not path:
        return None
    candidate = Path(path).expanduser()
    return str(candidate) if candidate.is_file() else None


def bundle_relative_run_dir(run_dir: str | Path, bundle: str | Path) -> str:
    """Store a run directory relative to its A/B bundle when possible.

    Older manifests recorded absolute Windows paths, which made the committed
    summary impossible to reproduce from a fresh clone. New manifests use this
    helper so the path survives relocation.
    """
    path = Path(run_dir)
    bundle_path = Path(bundle)
    try:
        return path.resolve().relative_to(bundle_path.resolve()).as_posix()
    except ValueError:
        return str(path)


def resolve_bundle_run_dir(
    raw: str | None,
    bundle: str | Path,
    data_root: str | Path | None = None,
) -> Path | None:
    """Resolve a manifest ``run_dir`` using relocatable paths first.

    Accepts the new relative form, the legacy absolute form (when it still
    exists on this machine), and a ``data_root`` override for a relocated
    capture tree.
    """
    if not raw:
        return None
    path = Path(raw)
    bundle_path = Path(bundle)
    candidates: list[Path] = []
    if path.is_absolute():
        candidates.append(path)
        if data_root:
            root = Path(data_root)
            parts = tuple(path.parts)
            bundle_name = bundle_path.name
            if bundle_name in parts:
                candidates.append(root / Path(*parts[parts.index(bundle_name) :]))
            elif "ab_multilocation" in parts:
                idx = parts.index("ab_multilocation")
                candidates.append(root / Path(*parts[idx:]))
    else:
        candidates.append(bundle_path / path)
        if data_root:
            root = Path(data_root)
            candidates.append(root / bundle_path.name / path)
            candidates.append(root / path)
        candidates.append(path)
    return next((candidate for candidate in candidates if candidate.is_dir()), None)
