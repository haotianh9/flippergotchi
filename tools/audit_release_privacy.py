#!/usr/bin/env python3
"""Reproducible RC6 privacy, metadata, and git-history auditor (READ-ONLY).

SPDX-License-Identifier: LicenseRef-MITNC-1.0

Scans three publication surfaces without modifying Git history or files:
  (a) Current working tree text & code (UTF-8 and UTF-16 BOM) for private
      workstation paths, Dropbox paths, personal emails, usernames, SSIDs,
      BSSIDs/MACs, credentials/tokens/private keys, device names, private IPs,
      and GPS/location coordinates — classifying every finding as
      ``true_sensitive`` vs ``benign_false_positive``.
  (b) Binary, image, SVG, PCAP, and PDF metadata in the current tree (PNG
      tEXt/zTXt/iTXt/tIME/eXIf IFD tags, JPEG EXIF/COM/XMP, PDF /Info & XMP,
      SVG metadata/comments, PCAP frames, editor undo files).
  (c) Reachable Git history objects, path aliases, refs, commit messages, and
      commit author identities (strictly read-only via ``git rev-list``,
      ``git log``, ``git for-each-ref``, and single-pass ``git cat-file``).

SAFETY GUARANTEE: Raw matched credentials, passphrases, real SSIDs, real MACs,
and private email local-parts are NEVER printed to stdout or written to JSON
reports. Only file paths, line numbers, rule names, classifications, and counts
are emitted.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = "1.0.0"

RAW_SUFFIXES = {
    ".log", ".ndjson", ".jsonl", ".pcap", ".pcapng",
    ".csv", ".iq", ".raw", ".hc22000", ".part",
}
SYNTHETIC_HC22000 = "learning/notes/c2_owned_link/data/handshake_audit/selfcheck.hc22000"
SYNTHETIC_PCAP = "tests/fixtures/minimal_run/raw_frames/session_901.pcap"

SKIP_DIRS = {"vendor", ".tooling", ".git", "node_modules", "__pycache__"}

# RFC 7042 / locally administered / documentation / null / broadcast MACs.
BENIGN_DOC_MACS = {
    "00:00:00:00:00:00",
    "ff:ff:ff:ff:ff:ff",
    "aa:bb:cc:dd:ee:ff",
    "aa:bb:cc:dd:ee:01",
    "aa:bb:cc:dd:ee:02",
    "02:00:00:00:00:01",
    "02:00:00:00:00:02",
    "02:00:00:00:00:aa",
    "02:11:22:33:44:55",
    "de:ad:be:ef:00:01",
}

PLACEHOLDER_EMAIL_DOMAINS = {
    "example.com",
    "example.org",
    "example.net",
    "example.invalid",
    "flippergotchi.local",
    "users.noreply.github.com",
    "localhost",
}

PLACEHOLDER_SECRETS = {
    "password", "passphrase", "yourpassword", "mypassword", "xxxxxxxx",
    "redacted", "changeme", "placeholder", "example", "testpass123",
    "dummy", "none", "null", "unset", "true", "false",
}

# Files intentionally containing synthetic scanner/crypto test cases or patterns.
CREDENTIAL_RULE_EXEMPT_FILES = {
    "tests/test_analysis.py",
    "tests/test_privacy_and_sbom.py",
    "tests/test_publication_privacy.py",
    "tools/check_no_secrets.py",
    "tools/audit_public_release.py",
    "tools/audit_release_privacy.py",
    "analysis/audit_handshake.py",
    SYNTHETIC_HC22000,
}

# Synthetic documentation RFC 1918 IPs used by Wireshark pseudo-PCAP exporter.
SYNTHETIC_WIRESHARK_IP_FILES = {
    "analysis/export_wireshark.py",
    ".workbuddy-ai/skills/analyze-logs/SKILL.md",  # historical synthetic-IP example
    "docs/publication_privacy.md",
    "tools/audit_release_privacy.py",
}
SYNTHETIC_WIRESHARK_IPS = {"10.70.1.1", "10.70.6.1", "10.70.255.1"}
SCANNER_SELF_TEST_FILES = {
    "tests/test_privacy_and_sbom.py",
    "tests/test_publication_privacy.py",
}

PLACEHOLDER_USERNAMES = {
    "<user>", "user", "username", "youruser", "alice", "bob", "example",
    "runner", "ubuntu", "ci", "admin", "root", "default", "public",
}

# Regexes for content scanning.
RX_WIN_USER_PATH = re.compile(
    r"(?i)(?:[a-z]:[\\/]+(?:Users|Documents and Settings)[\\/]+)([^\s/\\'\"`<>|]+)"
)
RX_UNIX_HOME_PATH = re.compile(r"(?i)/(?:home|Users)/([^\s/\\'\"`<>|]+)")
RX_DROPBOX_PATH = re.compile(r"(?i)\bDropbox[\\/][^\s'\"`<>|]+")
RX_LOCAL_BENCH_PATH = re.compile(r"(?i)\bC:[\\/]fg[\\/][^\s'\"`<>|]*")
RX_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
RX_DEVICE_NAME = re.compile(r"\bFLIP_[A-Z0-9]{4,}\b")
RX_MAC = re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.I)
RX_COMPACT_HEX12 = re.compile(r"(?i)(?<![0-9a-f])[0-9a-f]{12}(?![0-9a-f])")
RX_PRIVATE_IPV4 = re.compile(
    r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    r"|192\.168\.\d{1,3}\.\d{1,3}"
    r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"
)
RX_GPS_COORDS = re.compile(
    r"(?i)\b(?:latitude|longitude|gps_lat|gps_lon|lat_deg|lon_deg)\s*[:=]\s*[-+]?\d{1,3}\.\d{3,}"
)
RX_WIFI_CLI_PASS = re.compile(
    r"(?i)\bwifi\s+[^\n]{0,80}?\s-p\s+(?P<secret>[^\s\"']{6,63})"
)
RX_CREDENTIAL_KV = re.compile(
    r"(?i)\b(?:passphrase|wpa[-_ ]?psk|wifi[-_ ]?password|api[_-]?key|access[_-]?token|secret[_-]?key)\s*[:=]\s*[\"']?(?P<secret>[^\s\"',}\]]{6,64})"
)
RX_PRIVATE_KEY = re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")
RX_TOKEN = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[A-Z0-9]{16})\b"
)
RX_HANDSHAKE = re.compile(r"\bWPA\*0[12]\*[0-9a-f]{16,}\*", re.I)
RX_SSID_BSSID_KV = re.compile(
    r"""(?i)\b(?:primary_ssid|secondary_ssid|primary_bssid|secondary_bssid|target_ip|device_serial|serial_number)\s*[:=]\s*["']?(?P<val>[^\s"',}\]]+)"""
)

# Historical operational seed extractors (values stay strictly in-memory!).
RX_SOURCE_DEFAULTS = re.compile(
    r'(?m)^\s*#define\s+FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_(?:SSID|BSSID|CLIENT_MAC)(?:_2)?\s+"([^"]+)"'
)
RX_PROFILE_ROW = re.compile(r"(?m)^\s*\d+\|([^|\r\n]+)\|([^|\r\n]+)\s*$")
RX_CONFIG_VALUE = re.compile(
    r"(?im)^\s*(?:primary_ssid|secondary_ssid|primary_bssid|secondary_bssid|target_ip|ssid|bssid|passphrase|password|psk)\s*=\s*(.+?)\s*$"
)
RX_SSID_VALUE = re.compile(
    r'''(?i)\bSSID\s*[:=]\s*(?:"([^"\r\n]+)"|'([^'\r\n]+)'|([^\s,;}\]]+))'''
)
CONFIG_FILENAMES = {"active_targets.txt", "router_speed_test.txt"}

# EXIF tags that carry only benign geometry/format metadata vs sensitive metadata.
EXIF_BENIGN_TAGS = {
    0x0100: "ImageWidth",
    0x0101: "ImageLength",
    0x0102: "BitsPerSample",
    0x0103: "Compression",
    0x0106: "PhotometricInterpretation",
    0x0112: "Orientation",
    0x011A: "XResolution",
    0x011B: "YResolution",
    0x0128: "ResolutionUnit",
    0x8769: "ExifIFDPointer",
    0xA001: "ColorSpace",
    0xA002: "PixelXDimension",
    0xA003: "PixelYDimension",
}
EXIF_SENSITIVE_TAGS = {
    0x010E: "ImageDescription",
    0x010F: "Make",
    0x0110: "Model",
    0x0131: "Software",
    0x0132: "DateTime",
    0x013B: "Artist",
    0x013C: "HostComputer",
    0x8298: "Copyright",
    0x8825: "GPSInfoIFDPointer",
    0x9003: "DateTimeOriginal",
    0x9004: "DateTimeDigitized",
    0x9286: "UserComment",
    0xA430: "CameraOwnerName",
    0xA431: "BodySerialNumber",
    0xA435: "LensSerialNumber",
}


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=repo, stderr=subprocess.PIPE)


def _paths_from_nul(data: bytes) -> list[str]:
    return sorted(
        {
            x.decode("utf-8", "surrogateescape").strip("\n")
            for x in data.split(b"\0")
            if x.strip(b"\n")
        }
    )


def classify_path(rel_path: str) -> str | None:
    """Classify a repo-relative path into a privacy-sensitive path category, or None."""
    p = Path(rel_path)
    if rel_path.startswith("private/"):
        return "private_local_archive"
    if rel_path.startswith("tests/fixtures/") or rel_path == SYNTHETIC_HC22000:
        return None
    if p.suffix.lower() == ".un~" or p.name.endswith(".un~"):
        return "editor_undo_artifact"
    if rel_path.startswith(".agents/") and not rel_path.startswith(".agents/skills/"):
        return "private_agent_record"
    # Preserve detection of legacy private agent records in historical commits.
    if rel_path.startswith(".workbuddy-ai/memory/") or rel_path.startswith(".workbuddy-ai/tmp_"):
        return "private_agent_record"
    data_track = rel_path.startswith(("experiments/", "learning/", "pentest/"))
    if data_track and p.name.lower() in {"start_debug.txt", "active_targets.txt", "router_speed_test.txt"}:
        return "private_debug_or_config"
    if rel_path.startswith(("out/", "tmp/", "release/")):
        return "private_scratch_or_build"
    if data_track and p.suffix.lower() in RAW_SUFFIXES:
        return "raw_evidence"
    if (
        (p.name.startswith("wifi_profiles") and p.suffix.lower() not in {".c", ".h", ".cpp", ".hpp", ".py", ".md"})
        or p.name in {".env", "id_rsa", "id_ed25519"}
        or (p.name.startswith(".env.") and p.name != ".env.example")
        or p.suffix.lower() in {".key", ".pem", ".p12", ".pfx"}
    ):
        return "secret_file_candidate"
    return None


def decode_text_bytes(raw: bytes) -> tuple[str | None, str]:
    """Decode bytes as UTF-16 (if BOM present) or UTF-8. Returns (text_or_none, encoding)."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            return None, "binary"
    if b"\0" in raw[:8192]:
        return None, "binary"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return None, "non-utf8"


def _is_placeholder_value(val: str) -> bool:
    v = val.strip("`,;}:'\"<>").lower()
    if not v or v in PLACEHOLDER_SECRETS:
        return True
    if val.startswith("<") and val.endswith(">"):
        return True
    if val.startswith(("%", "{", "$")):
        return True
    if "example" in v or "demo" in v or "synthetic" in v or "dummy" in v:
        return True
    return False


def _is_doc_mac(mac_raw: str) -> bool:
    norm = mac_raw.lower().replace("-", ":")
    if norm in BENIGN_DOC_MACS:
        return True
    # RFC 7042 / locally administered documentation range 02:00:00:00:00:XX
    if norm.startswith("02:00:00:00:00:"):
        return True
    return False


def scan_text_content(
    rel_path: str,
    text: str,
    *,
    correlated_seeds: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Scan decoded text and return categorized findings without echoing secrets."""
    findings: list[dict[str, Any]] = []
    in_tests = rel_path.startswith("tests/")
    in_self_test = rel_path in SCANNER_SELF_TEST_FILES
    cred_exempt = rel_path in CREDENTIAL_RULE_EXEMPT_FILES or rel_path.startswith("tests/fixtures/")
    is_privacy_doc = rel_path in {"docs/publication_privacy.md", "tools/audit_release_privacy.py"}

    for line_no, line in enumerate(text.splitlines(), 1):
        # 1. Private workstation & Dropbox paths
        for m in RX_WIN_USER_PATH.finditer(line):
            user = m.group(1).lower()
            if user in PLACEHOLDER_USERNAMES or is_privacy_doc or in_self_test:
                findings.append({
                    "path": rel_path, "line": line_no, "category": "workstation_user_path",
                    "classification": "benign_false_positive",
                    "reason": "placeholder username, scanner self-test, or runbook documentation",
                })
            else:
                findings.append({
                    "path": rel_path, "line": line_no, "category": "workstation_user_path",
                    "classification": "true_sensitive",
                    "reason": "concrete Windows user directory path",
                })
        for m in RX_UNIX_HOME_PATH.finditer(line):
            user = m.group(1).lower()
            if user in PLACEHOLDER_USERNAMES or is_privacy_doc or in_self_test:
                findings.append({
                    "path": rel_path, "line": line_no, "category": "unix_home_path",
                    "classification": "benign_false_positive",
                    "reason": "placeholder/CI user path, scanner self-test, or runbook documentation",
                })
            else:
                findings.append({
                    "path": rel_path, "line": line_no, "category": "unix_home_path",
                    "classification": "true_sensitive",
                    "reason": "concrete POSIX home directory path",
                })
        if RX_DROPBOX_PATH.search(line) and not is_privacy_doc:
            findings.append({
                "path": rel_path, "line": line_no, "category": "dropbox_path",
                "classification": "benign_false_positive" if in_self_test else "true_sensitive",
                "reason": "scanner self-test fixture" if in_self_test else "personal cloud storage path",
            })
        if RX_LOCAL_BENCH_PATH.search(line):
            findings.append({
                "path": rel_path, "line": line_no, "category": "local_bench_path",
                "classification": "benign_false_positive",
                "reason": "non-personal dev-bench directory convention (C:\\fg\\...)",
            })

        # 2. Emails
        for m in RX_EMAIL.finditer(line):
            domain = m.group(1).lower()
            if domain in PLACEHOLDER_EMAIL_DOMAINS or domain.endswith(".invalid") or domain.endswith(".example") or in_self_test:
                findings.append({
                    "path": rel_path, "line": line_no, "category": "email_like",
                    "classification": "benign_false_positive",
                    "reason": "placeholder/noreply email domain or scanner self-test",
                })
            else:
                findings.append({
                    "path": rel_path, "line": line_no, "category": "email_like",
                    "classification": "true_sensitive",
                    "reason": "non-placeholder email address",
                })

        # 3. Flipper device names
        if RX_DEVICE_NAME.search(line) and not is_privacy_doc:
            findings.append({
                "path": rel_path, "line": line_no, "category": "device_name",
                "classification": "benign_false_positive" if in_tests else "true_sensitive",
                "reason": "synthetic test device name" if in_tests else "identifying Flipper device name",
            })

        # 5. MAC / BSSID addresses
        for m in RX_MAC.finditer(line):
            mac = m.group(0)
            if _is_doc_mac(mac) or in_tests:
                findings.append({
                    "path": rel_path, "line": line_no, "category": "mac_like",
                    "classification": "benign_false_positive",
                    "reason": "RFC 7042/documentation/broadcast/null or test MAC",
                })
            else:
                findings.append({
                    "path": rel_path, "line": line_no, "category": "real_hardware_mac",
                    "classification": "true_sensitive",
                    "reason": "non-documentation hardware OUI MAC/BSSID",
                })

        # 6. Private IPv4s
        for m in RX_PRIVATE_IPV4.finditer(line):
            ip = m.group(0)
            if (rel_path in SYNTHETIC_WIRESHARK_IP_FILES and ip in SYNTHETIC_WIRESHARK_IPS) or in_tests:
                findings.append({
                    "path": rel_path, "line": line_no, "category": "private_ipv4",
                    "classification": "benign_false_positive",
                    "reason": "synthetic pseudo-PCAP or unit-test RFC 1918 IP",
                })
            elif (rel_path.endswith((".md", ".py", ".c", ".h")) or is_privacy_doc) and ip == "192.168.4.1":
                findings.append({
                    "path": rel_path, "line": line_no, "category": "private_ipv4",
                    "classification": "benign_false_positive",
                    "reason": "standard ESP-IDF SoftAP default gateway IP (192.168.4.1)",
                })
            elif (rel_path.endswith(".md") or is_privacy_doc) and ip in {"192.168.1.1", "10.0.0.1"}:
                findings.append({
                    "path": rel_path, "line": line_no, "category": "private_ipv4",
                    "classification": "benign_false_positive",
                    "reason": "standard documentation default gateway IP",
                })
            else:
                findings.append({
                    "path": rel_path, "line": line_no, "category": "private_ipv4",
                    "classification": "true_sensitive",
                    "reason": "non-documentation RFC 1918 local network IP",
                })

        # 7. GPS coordinates
        if RX_GPS_COORDS.search(line) and not in_tests and not is_privacy_doc:
            findings.append({
                "path": rel_path, "line": line_no, "category": "gps_location",
                "classification": "true_sensitive",
                "reason": "numeric latitude/longitude coordinate",
            })

        # 8. Credentials, tokens, private keys, handshakes
        if RX_PRIVATE_KEY.search(line) and not cred_exempt:
            findings.append({
                "path": rel_path, "line": line_no, "category": "private_key_header",
                "classification": "true_sensitive",
                "reason": "PEM private key header",
            })
        if RX_TOKEN.search(line) and not cred_exempt:
            findings.append({
                "path": rel_path, "line": line_no, "category": "secret_token",
                "classification": "true_sensitive",
                "reason": "GitHub/AWS credential token pattern",
            })
        if RX_HANDSHAKE.search(line) and rel_path != SYNTHETIC_HC22000 and not cred_exempt:
            findings.append({
                "path": rel_path, "line": line_no, "category": "handshake_record",
                "classification": "true_sensitive",
                "reason": "WPA hc22000 handshake record outside synthetic fixture",
            })
        if not cred_exempt:
            for rx, cat in ((RX_WIFI_CLI_PASS, "wifi_cli_passphrase"), (RX_CREDENTIAL_KV, "credential_kv")):
                m = rx.search(line)
                if m:
                    sec = m.group("secret").strip("`,;}:")
                    if _is_placeholder_value(sec):
                        findings.append({
                            "path": rel_path, "line": line_no, "category": cat,
                            "classification": "benign_false_positive",
                            "reason": "placeholder or format string in credential field",
                        })
                    else:
                        findings.append({
                            "path": rel_path, "line": line_no, "category": cat,
                            "classification": "true_sensitive",
                            "reason": "non-placeholder credential value",
                        })

        # 9. Explicit target/device config key-values
        for m in RX_SSID_BSSID_KV.finditer(line):
            val = m.group("val")
            is_c_var_expr = (
                rel_path.endswith((".c", ".h"))
                and '"' not in m.group(0)
                and "'" not in m.group(0)
                and re.match(
                    r"^\s*(?:static\s+)?(?:const\s+)?(?:u?int(?:8|16|32|64)_t|size_t|bool|int)\s+",
                    line,
                )
                is not None
                and not val[0].isdigit()
            )
            if (
                _is_placeholder_value(val)
                or in_tests
                or rel_path.startswith("firmware/flipper_app/services/")
                or rel_path.startswith("tools/")
                or is_c_var_expr
            ):
                findings.append({
                    "path": rel_path, "line": line_no, "category": "target_config_kv",
                    "classification": "benign_false_positive",
                    "reason": "code format template, C variable expression, placeholder, or unit test",
                })
            else:
                findings.append({
                    "path": rel_path, "line": line_no, "category": "target_config_kv",
                    "classification": "true_sensitive",
                    "reason": "concrete target SSID/BSSID/IP/serial configuration value",
                })

    # 10. Correlated historical private operational seeds (O(N) compiled regexes)
    if correlated_seeds:
        for cat in match_correlated_seeds(text, correlated_seeds):
            findings.append({
                "path": rel_path, "line": 0, "category": cat,
                "classification": "true_sensitive",
                "reason": "matches value extracted from historical private operational record",
            })

    return findings


def _parse_tiff_exif_tags(exif_bytes: bytes) -> dict[str, Any]:
    """Parse TIFF/EXIF IFD0 and ExifIFD tag IDs from raw EXIF bytes (stdlib-only)."""
    result: dict[str, Any] = {"parsed": False, "benign_tags": [], "sensitive_tags": [], "unknown_tags": []}
    if len(exif_bytes) < 8:
        return result
    if exif_bytes.startswith(b"Exif\x00\x00"):
        exif_bytes = exif_bytes[6:]
    if len(exif_bytes) < 8:
        return result
    byte_order = exif_bytes[:2]
    if byte_order == b"MM":
        endian = ">"
    elif byte_order == b"II":
        endian = "<"
    else:
        return result
    magic, ifd0_offset = struct.unpack(endian + "HI", exif_bytes[2:8])
    if magic != 42 or ifd0_offset >= len(exif_bytes):
        return result

    result["parsed"] = True
    seen_offsets: set[int] = set()

    def walk_ifd(offset: int) -> None:
        if offset in seen_offsets or offset + 2 > len(exif_bytes):
            return
        seen_offsets.add(offset)
        count = struct.unpack(endian + "H", exif_bytes[offset:offset + 2])[0]
        pos = offset + 2
        for _ in range(count):
            if pos + 12 > len(exif_bytes):
                break
            tag, _ftype, _cnt, val_or_off = struct.unpack(endian + "HHII", exif_bytes[pos:pos + 12])
            pos += 12
            if tag in EXIF_SENSITIVE_TAGS:
                result["sensitive_tags"].append(EXIF_SENSITIVE_TAGS[tag])
            elif tag in EXIF_BENIGN_TAGS:
                result["benign_tags"].append(EXIF_BENIGN_TAGS[tag])
                if tag == 0x8769 and val_or_off < len(exif_bytes):
                    walk_ifd(val_or_off)
            else:
                result["unknown_tags"].append(f"0x{tag:04x}")

    walk_ifd(ifd0_offset)
    result["benign_tags"] = sorted(set(result["benign_tags"]))
    result["sensitive_tags"] = sorted(set(result["sensitive_tags"]))
    result["unknown_tags"] = sorted(set(result["unknown_tags"]))
    return result


def inspect_png_metadata(raw: bytes) -> dict[str, Any]:
    """Inspect PNG chunks (tEXt, zTXt, iTXt, tIME, eXIf) for privacy-relevant metadata."""
    info: dict[str, Any] = {
        "format": "png",
        "chunks": [],
        "text_keys": [],
        "has_time_chunk": False,
        "exif": None,
        "sensitive_findings": [],
    }
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        info["sensitive_findings"].append("invalid_png_signature")
        return info
    pos = 8
    while pos + 12 <= len(raw):
        length = struct.unpack(">I", raw[pos:pos + 4])[0]
        ctype = raw[pos + 4:pos + 8].decode("ascii", "replace")
        cdata = raw[pos + 8:pos + 8 + length]
        info["chunks"].append(ctype)
        if ctype == "tIME":
            info["has_time_chunk"] = True
            info["sensitive_findings"].append("png_tIME_timestamp_present")
        elif ctype in ("tEXt", "zTXt", "iTXt"):
            key = cdata.split(b"\x00", 1)[0].decode("latin-1", "replace")
            info["text_keys"].append(key)
            val_text = ""
            if ctype == "tEXt" and b"\x00" in cdata:
                val_text = cdata.split(b"\x00", 1)[1].decode("latin-1", "replace")
            elif ctype == "zTXt" and b"\x00" in cdata:
                rest = cdata.split(b"\x00", 1)[1]
                if len(rest) > 1:
                    try:
                        val_text = zlib.decompress(rest[1:]).decode("latin-1", "replace")
                    except zlib.error:
                        val_text = ""
            elif ctype == "iTXt":
                val_text = cdata.decode("utf-8", "replace")
            if (
                key.lower() in {"author", "artist", "source", "comment", "software", "creation time"}
                or RX_WIN_USER_PATH.search(val_text)
                or RX_UNIX_HOME_PATH.search(val_text)
                or RX_DROPBOX_PATH.search(val_text)
                or RX_EMAIL.search(val_text)
            ):
                info["sensitive_findings"].append(f"png_{ctype}_metadata:{key}")
        elif ctype == "eXIf":
            exif = _parse_tiff_exif_tags(cdata)
            info["exif"] = exif
            if exif["sensitive_tags"]:
                info["sensitive_findings"].append(
                    "png_exif_sensitive_tags:" + ",".join(exif["sensitive_tags"])
                )
            elif not exif["parsed"]:
                info["sensitive_findings"].append("png_exif_unparsed")
        pos += 12 + length
    return info


def inspect_jpeg_metadata(raw: bytes) -> dict[str, Any]:
    """Inspect JPEG APP1 (EXIF/XMP) and COM segments for privacy-relevant metadata."""
    info: dict[str, Any] = {"format": "jpeg", "exif": None, "has_xmp": False, "has_comment": False, "sensitive_findings": []}
    if not raw.startswith(b"\xff\xd8"):
        info["sensitive_findings"].append("invalid_jpeg_signature")
        return info
    pos = 2
    while pos + 4 <= len(raw):
        if raw[pos] != 0xFF:
            break
        marker = raw[pos + 1]
        if marker in (0xD9, 0xDA):  # EOI or SOS
            break
        seg_len = struct.unpack(">H", raw[pos + 2:pos + 4])[0]
        seg_data = raw[pos + 4:pos + 2 + seg_len]
        if marker == 0xE1:  # APP1
            if seg_data.startswith(b"Exif\x00\x00"):
                exif = _parse_tiff_exif_tags(seg_data)
                info["exif"] = exif
                if exif["sensitive_tags"]:
                    info["sensitive_findings"].append("jpeg_exif_sensitive_tags:" + ",".join(exif["sensitive_tags"]))
            elif b"http://ns.adobe.com/xap/1.0/" in seg_data[:64]:
                info["has_xmp"] = True
                info["sensitive_findings"].append("jpeg_xmp_metadata_present")
        elif marker == 0xFE:  # COM
            info["has_comment"] = True
            info["sensitive_findings"].append("jpeg_comment_present")
        pos += 2 + seg_len
    return info


def inspect_pdf_metadata(raw: bytes) -> dict[str, Any]:
    """Inspect PDF /Info fields and XMP metadata without third-party dependencies."""
    info: dict[str, Any] = {"format": "pdf", "info_fields": [], "has_xmp": False, "sensitive_findings": []}
    text = raw.decode("latin-1", "replace")
    for field in ("Author", "Creator", "Producer", "Title", "Subject", "Keywords", "CreationDate", "ModDate"):
        m = re.search(rf"/{field}\s*\(([^)]*)\)", text)
        if m and m.group(1).strip():
            info["info_fields"].append(field)
            val = m.group(1)
            if field in {"Author", "Creator"} or RX_WIN_USER_PATH.search(val) or RX_UNIX_HOME_PATH.search(val) or RX_EMAIL.search(val):
                info["sensitive_findings"].append(f"pdf_info_{field.lower()}")
    if "<x:xmpmeta" in text or "rdf:RDF" in text:
        info["has_xmp"] = True
        info["sensitive_findings"].append("pdf_xmp_metadata_present")
    return info


def inspect_svg_metadata(text: str) -> dict[str, Any]:
    """Inspect SVG XML for <metadata>, <desc>, comments, or editor export paths."""
    info: dict[str, Any] = {"format": "svg", "sensitive_findings": []}
    if re.search(r"<metadata\b", text, re.I):
        info["sensitive_findings"].append("svg_metadata_element")
    if re.search(r"inkscape:export-filename|sodipodi:docname", text, re.I):
        info["sensitive_findings"].append("svg_editor_export_path")
    if RX_WIN_USER_PATH.search(text) or RX_UNIX_HOME_PATH.search(text) or RX_DROPBOX_PATH.search(text):
        info["sensitive_findings"].append("svg_private_path")
    return info


def inspect_pcap_metadata(rel_path: str, raw: bytes) -> dict[str, Any]:
    """Inspect PCAP/PCAPNG file for real MACs or unexpected non-synthetic capture data."""
    info: dict[str, Any] = {"format": "pcap", "size_bytes": len(raw), "sensitive_findings": []}
    if rel_path == SYNTHETIC_PCAP:
        info["synthetic_fixture"] = True
        return info
    if rel_path.startswith("tests/fixtures/"):
        info["synthetic_fixture"] = True
        return info
    info["sensitive_findings"].append("non_fixture_pcap_capture")
    return info


def inspect_asset_metadata(rel_path: str, raw: bytes) -> dict[str, Any] | None:
    """Inspect binary/media/document metadata for supported asset types."""
    suf = Path(rel_path).suffix.lower()
    if suf == ".png":
        res = inspect_png_metadata(raw)
    elif suf in {".jpg", ".jpeg"}:
        res = inspect_jpeg_metadata(raw)
    elif suf == ".pdf":
        res = inspect_pdf_metadata(raw)
    elif suf == ".svg":
        res = inspect_svg_metadata(raw.decode("utf-8", "replace"))
    elif suf in {".pcap", ".pcapng"}:
        res = inspect_pcap_metadata(rel_path, raw)
    elif suf == ".un~" or rel_path.endswith(".un~"):
        res = {"format": "vim_undo", "size_bytes": len(raw), "sensitive_findings": ["editor_undo_artifact"]}
    else:
        return None
    res["path"] = rel_path
    res["classification"] = "true_sensitive" if res["sensitive_findings"] else "benign_clean"
    return res


def load_extra_private_terms(terms_file: Path | None) -> set[str]:
    """Load optional local-only private terms (one per line, # comments ignored)."""
    if terms_file is None:
        return set()
    terms: set[str] = set()
    for raw_line in terms_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if 3 <= len(line) <= 128:
            terms.add(line)
    return terms


def _compile_word_rx(items: set[str], *, ignore_case: bool = False) -> re.Pattern[str] | None:
    if not items:
        return None
    flags = re.IGNORECASE if ignore_case else 0
    return re.compile(
        r"(?<![\w-])(?:" + "|".join(re.escape(v) for v in sorted(items, key=len, reverse=True)) + r")(?![\w-])",
        flags,
    )


def extract_historical_seeds(
    blob_records: list[tuple[str, bytes]],
    *,
    extra_private_terms: set[str] | None = None,
) -> dict[str, Any]:
    """Extract private operational seeds and workstation usernames strictly in-memory."""
    values: set[str] = set()
    captured_macs: set[str] = set()
    configured: set[str] = set()
    credentials: set[str] = set()
    workstation_usernames: set[str] = set()

    for path, payload in blob_records:
        cat = classify_path(path)
        source_default = path.endswith("/services/app_config.h")
        text, _ = decode_text_bytes(payload)
        if text is None:
            continue
        # Discover concrete non-placeholder workstation usernames from historical paths in-memory.
        if path not in SCANNER_SELF_TEST_FILES and path not in {"docs/publication_privacy.md", "tools/audit_release_privacy.py"}:
            for rx in (RX_WIN_USER_PATH, RX_UNIX_HOME_PATH):
                for m in rx.finditer(text):
                    user = m.group(1).strip().strip("`'\".,;:()[]{}<>")
                    if 3 <= len(user) <= 48 and user.lower() not in PLACEHOLDER_USERNAMES and re.fullmatch(r"[A-Za-z0-9._-]+", user):
                        workstation_usernames.add(user)
        if not source_default and cat not in {
            "raw_evidence", "private_debug_or_config",
            "secret_file_candidate", "private_scratch_or_build",
        }:
            continue
        if source_default:
            configured.update(m.group(1).strip() for m in RX_SOURCE_DEFAULTS.finditer(text))
        name = Path(path).name
        if name in CONFIG_FILENAMES or name.startswith("wifi_profiles"):
            configured.update(m.group(1).strip("\"' ") for m in RX_CONFIG_VALUE.finditer(text))
        if name.startswith("wifi_profiles"):
            for m in RX_PROFILE_ROW.finditer(text):
                configured.add(m.group(1).strip())
                credentials.add(m.group(2).strip())
        if cat in {"raw_evidence", "private_debug_or_config"}:
            captured_macs.update(m.group(0).lower().replace("-", ":") for m in RX_MAC.finditer(text))
            for m in RX_SSID_VALUE.finditer(text):
                val = next((v for v in m.groups() if v), "")
                if val:
                    values.add(val)

    generic = PLACEHOLDER_SECRETS | {"ssid", "bssid", "unknown", "test", "your_ssid", "your_password"}

    def _usable(v: str) -> bool:
        return 4 <= len(v) <= 128 and v.lower() not in generic and not any(ch in v for ch in "<>\r\n")

    values = {v for v in values if _usable(v) and not re.fullmatch(r"[\d.:+-]+", v)}
    configured = {v for v in configured if _usable(v)}
    credentials = {v for v in credentials if _usable(v)}
    extra_terms = {t for t in (extra_private_terms or set()) if 3 <= len(t) <= 128}
    captured_macs.update(v.lower().replace("-", ":") for v in configured if RX_MAC.fullmatch(v))
    captured_macs -= BENIGN_DOC_MACS

    compact_macs = {m.replace(":", "") for m in captured_macs}
    rx_cred = (
        re.compile("|".join(re.escape(v) for v in sorted(credentials, key=len, reverse=True)))
        if credentials
        else None
    )
    return {
        "counts": {
            "private_value_seeds": len(values),
            "captured_mac_seeds": len(captured_macs),
            "configured_target_seeds": len(configured),
            "plaintext_credential_seeds": len(credentials),
            "workstation_username_seeds": len(workstation_usernames),
            "extra_private_term_seeds": len(extra_terms),
        },
        "captured_macs": captured_macs,
        "compact_macs": compact_macs,
        "rx_values": _compile_word_rx(values),
        "rx_configured": _compile_word_rx(configured),
        "rx_credentials": rx_cred,
        "rx_usernames": _compile_word_rx(workstation_usernames, ignore_case=True),
        "rx_extra_terms": _compile_word_rx(extra_terms, ignore_case=True),
    }


def match_correlated_seeds(text: str, seeds: dict[str, Any]) -> list[str]:
    """Return correlated seed match categories (never values)."""
    flags: list[str] = []
    if seeds.get("rx_values") and seeds["rx_values"].search(text):
        flags.append("historical_private_value_match")
    if seeds.get("rx_configured") and seeds["rx_configured"].search(text):
        flags.append("historical_configured_target_match")
    if seeds.get("captured_macs") and (
        any(m.group(0).lower().replace("-", ":") in seeds["captured_macs"] for m in RX_MAC.finditer(text))
        or any(m.group(0).lower() in seeds["compact_macs"] for m in RX_COMPACT_HEX12.finditer(text))
    ):
        flags.append("historical_capture_mac_match")
    if seeds.get("rx_credentials") and seeds["rx_credentials"].search(text):
        flags.append("historical_plaintext_profile_credential_match")
    if seeds.get("rx_usernames") and seeds["rx_usernames"].search(text):
        flags.append("historical_workstation_username_match")
    if seeds.get("rx_extra_terms") and seeds["rx_extra_terms"].search(text):
        flags.append("extra_private_term_match")
    return flags


def scan_blob_categories_fast(
    rel_path: str,
    text: str,
    *,
    correlated_seeds: dict[str, Any] | None = None,
) -> tuple[set[str], set[str]]:
    """Fast whole-blob classification for git history (returns true_cats, benign_cats)."""
    true_cats: set[str] = set()
    benign_cats: set[str] = set()
    in_tests = rel_path.startswith("tests/")
    in_self_test = rel_path in SCANNER_SELF_TEST_FILES
    cred_exempt = rel_path in CREDENTIAL_RULE_EXEMPT_FILES or rel_path.startswith("tests/fixtures/")
    is_privacy_doc = rel_path in {"docs/publication_privacy.md", "tools/audit_release_privacy.py"}

    for m in RX_WIN_USER_PATH.finditer(text):
        user = m.group(1).lower()
        if user in PLACEHOLDER_USERNAMES or is_privacy_doc or in_self_test:
            benign_cats.add("workstation_user_path")
        else:
            true_cats.add("workstation_user_path")
            break
    for m in RX_UNIX_HOME_PATH.finditer(text):
        user = m.group(1).lower()
        if user in PLACEHOLDER_USERNAMES or is_privacy_doc or in_self_test:
            benign_cats.add("unix_home_path")
        else:
            true_cats.add("unix_home_path")
            break
    if RX_DROPBOX_PATH.search(text) and not is_privacy_doc:
        (benign_cats if in_self_test else true_cats).add("dropbox_path")
    if RX_LOCAL_BENCH_PATH.search(text):
        benign_cats.add("local_bench_path")
    for m in RX_EMAIL.finditer(text):
        domain = m.group(1).lower()
        if domain in PLACEHOLDER_EMAIL_DOMAINS or domain.endswith(".invalid") or domain.endswith(".example") or in_self_test:
            benign_cats.add("email_like")
        else:
            true_cats.add("email_like")
            break
    if RX_DEVICE_NAME.search(text) and not is_privacy_doc:
        (benign_cats if in_tests else true_cats).add("device_name")
    for m in RX_MAC.finditer(text):
        if _is_doc_mac(m.group(0)) or in_tests:
            benign_cats.add("mac_like")
        else:
            true_cats.add("real_hardware_mac")
            break
    for m in RX_PRIVATE_IPV4.finditer(text):
        ip = m.group(0)
        if (rel_path in SYNTHETIC_WIRESHARK_IP_FILES and ip in SYNTHETIC_WIRESHARK_IPS) or in_tests:
            benign_cats.add("private_ipv4")
        elif (rel_path.endswith(".md") or is_privacy_doc) and ip in {"192.168.4.1", "192.168.1.1", "10.0.0.1"}:
            benign_cats.add("private_ipv4")
        else:
            true_cats.add("private_ipv4")
            break
    if RX_GPS_COORDS.search(text) and not in_tests and not is_privacy_doc:
        true_cats.add("gps_location")
    if not cred_exempt:
        if RX_PRIVATE_KEY.search(text):
            true_cats.add("private_key_header")
        if RX_TOKEN.search(text):
            true_cats.add("secret_token")
        if RX_HANDSHAKE.search(text) and rel_path != SYNTHETIC_HC22000:
            true_cats.add("handshake_record")
        for rx, cat in ((RX_WIFI_CLI_PASS, "wifi_cli_passphrase"), (RX_CREDENTIAL_KV, "credential_kv")):
            for m in rx.finditer(text):
                sec = m.group("secret").strip("`,;}:")
                if _is_placeholder_value(sec):
                    benign_cats.add(cat)
                else:
                    true_cats.add(cat)
                    break
    if correlated_seeds:
        for cat in match_correlated_seeds(text, correlated_seeds):
            true_cats.add(cat)
    return true_cats, benign_cats


def _detect_git_repo(repo: Path) -> tuple[bool, bool]:
    """Return (is_git_repo, is_bare_repo) without mutating repository state."""
    if (repo / ".git").exists():
        return True, False
    if (repo / "HEAD").is_file() and (repo / "objects").is_dir():
        try:
            is_bare = _git(repo, "rev-parse", "--is-bare-repository").strip() == b"true"
            return True, is_bare
        except subprocess.CalledProcessError:
            return False, False
    return False, False


def _read_blobs_by_oid(repo: Path, oid_paths: list[tuple[bytes, str]]) -> list[tuple[str, bytes]]:
    """Read blob payloads for (oid_bytes, rel_path) pairs in a single git cat-file pass."""
    if not oid_paths:
        return []
    proc = subprocess.Popen(
        ["git", "cat-file", "--batch"],
        cwd=repo,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None and proc.stdout is not None
    records: list[tuple[str, bytes]] = []
    try:
        for oid, rel_path in oid_paths:
            proc.stdin.write(oid + b"\n")
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) != 3:
                raise RuntimeError("git object unavailable; audit incomplete")
            objtype, size = header[1], int(header[2])
            payload = proc.stdout.read(size)
            if len(payload) != size or proc.stdout.read(1) != b"\n":
                raise RuntimeError("git object read incomplete")
            if objtype == b"blob":
                records.append((rel_path, payload))
    finally:
        proc.stdin.close()
        proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()
        if proc.wait() != 0:
            raise RuntimeError("git object inspection failed")
    return records


def _read_tree_blobs(repo: Path, ref: str) -> tuple[str, str, list[tuple[str, bytes]]]:
    """Read all committed blobs from a single Git ref tree (works on bare and non-bare repos)."""
    try:
        commit_oid = _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").decode("ascii").strip()
        tree_oid = _git(repo, "rev-parse", "--verify", f"{ref}^{{tree}}").decode("ascii").strip()
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"unable to resolve git ref: {ref}") from exc
    raw_tree = _git(repo, "ls-tree", "-r", "-z", commit_oid)
    oid_paths: list[tuple[bytes, str]] = []
    for entry in raw_tree.split(b"\0"):
        if not entry:
            continue
        meta, _, path_b = entry.partition(b"\t")
        parts = meta.split()
        if len(parts) != 3 or parts[1] != b"blob":
            continue
        oid_paths.append((parts[2], path_b.decode("utf-8", "surrogateescape")))
    return commit_oid, tree_oid, _read_blobs_by_oid(repo, oid_paths)


def _audit_blob_entries(
    entries: list[tuple[str, bytes]],
    *,
    seeds: dict[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Audit a collection of (rel_path, raw_bytes) tree entries without echoing secrets."""
    path_candidates: list[dict[str, str]] = []
    true_sensitive: list[dict[str, Any]] = []
    benign: list[dict[str, Any]] = []
    metadata_results: list[dict[str, Any]] = []
    encoding_counts: collections.Counter[str] = collections.Counter()

    for rel, raw in entries:
        if any(part in SKIP_DIRS for part in Path(rel).parts):
            continue
        cat = classify_path(rel)
        if cat:
            path_candidates.append({"path": rel, "category": cat})
        asset = inspect_asset_metadata(rel, raw)
        if asset is not None:
            metadata_results.append(asset)
        text, enc = decode_text_bytes(raw)
        encoding_counts[enc] += 1
        if text is None:
            continue
        for item in scan_text_content(rel, text, correlated_seeds=seeds):
            if item["classification"] == "true_sensitive":
                true_sensitive.append(item)
            else:
                benign.append(item)

    meta_true_sensitive = [m for m in metadata_results if m["classification"] == "true_sensitive"]
    tree_summary = {
        "tracked_files": len(entries),
        "encoding_counts": dict(encoding_counts),
        "path_candidates": path_candidates,
        "true_sensitive_count": len(true_sensitive),
        "true_sensitive_findings": true_sensitive,
        "benign_false_positive_count": len(benign),
        "benign_by_category": dict(collections.Counter(x["category"] for x in benign)),
    }
    meta_summary = {
        "assets_inspected": len(metadata_results),
        "true_sensitive_count": len(meta_true_sensitive),
        "assets": metadata_results,
    }
    return tree_summary, meta_summary


def _read_all_history_blobs(repo: Path, *, refs: list[str] | None = None) -> list[tuple[str, bytes]]:
    """Single-pass read-only load of reachable blobs via git rev-list + cat-file."""
    rev_args = ["rev-list", "--objects", *(refs if refs else ["--all"])]
    objects = _git(repo, *rev_args).splitlines()
    oid_paths: list[tuple[bytes, str]] = []
    for record in objects:
        oid, _, path_b = record.partition(b" ")
        oid_paths.append((oid, path_b.decode("utf-8", "replace")))
    return _read_blobs_by_oid(repo, oid_paths)


def audit_repository(
    repo: Path,
    *,
    include_history: bool = False,
    extra_private_terms_file: Path | None = None,
    refs: list[str] | None = None,
) -> dict[str, Any]:
    """Run complete read-only privacy, metadata, multi-ref, and optional git-history audit."""
    repo = repo.resolve()
    ref_list = [r for r in (refs or []) if r]
    is_git, is_bare = _detect_git_repo(repo)
    if ref_list and not is_git:
        raise RuntimeError("--refs requires a Git repository")

    if is_git:
        try:
            git_head = _git(repo, "rev-parse", "HEAD").decode("ascii").strip()
        except subprocess.CalledProcessError:
            if ref_list:
                git_head = _git(repo, "rev-parse", "--verify", f"{ref_list[0]}^{{commit}}").decode("ascii").strip()
            else:
                raise
        tracked = [] if is_bare else _paths_from_nul(_git(repo, "ls-files", "-z"))
    else:
        git_head = "not-a-git-repo"
        tracked = sorted(
            p.relative_to(repo).as_posix()
            for p in repo.rglob("*")
            if p.is_file() and not any(part in SKIP_DIRS for part in p.relative_to(repo).parts)
        )

    extra_terms = load_extra_private_terms(extra_private_terms_file)
    blob_records: list[tuple[str, bytes]] = []
    seeds: dict[str, Any] | None = None
    if include_history:
        if not is_git:
            raise RuntimeError("--history requires a Git repository")
        if _git(repo, "rev-parse", "--is-shallow-repository").strip() == b"true":
            raise RuntimeError("full clone required for --history")
        blob_records = _read_all_history_blobs(repo, refs=ref_list or None)
        seeds = extract_historical_seeds(blob_records, extra_private_terms=extra_terms)
    elif extra_terms:
        seeds = extract_historical_seeds([], extra_private_terms=extra_terms)

    if is_bare:
        primary_ref = ref_list[0] if ref_list else "HEAD"
        _, _, head_entries = _read_tree_blobs(repo, primary_ref)
        current_tree_summary, metadata_audit_summary = _audit_blob_entries(head_entries, seeds=seeds)
    else:
        current_path_candidates: list[dict[str, str]] = []
        current_true_sensitive: list[dict[str, Any]] = []
        current_benign: list[dict[str, Any]] = []
        metadata_results: list[dict[str, Any]] = []
        encoding_counts: collections.Counter[str] = collections.Counter()

        for rel in tracked:
            if any(part in SKIP_DIRS for part in Path(rel).parts):
                continue
            cat = classify_path(rel)
            if cat:
                current_path_candidates.append({"path": rel, "category": cat})
            fpath = repo / rel
            if not fpath.is_file() or fpath.is_symlink():
                continue
            raw = fpath.read_bytes()
            asset = inspect_asset_metadata(rel, raw)
            if asset is not None:
                metadata_results.append(asset)
            text, enc = decode_text_bytes(raw)
            encoding_counts[enc] += 1
            if text is None:
                continue
            for item in scan_text_content(rel, text, correlated_seeds=seeds):
                if item["classification"] == "true_sensitive":
                    current_true_sensitive.append(item)
                else:
                    current_benign.append(item)

        meta_true_sensitive = [m for m in metadata_results if m["classification"] == "true_sensitive"]
        current_tree_summary = {
            "tracked_files": len(tracked),
            "encoding_counts": dict(encoding_counts),
            "path_candidates": current_path_candidates,
            "true_sensitive_count": len(current_true_sensitive),
            "true_sensitive_findings": current_true_sensitive,
            "benign_false_positive_count": len(current_benign),
            "benign_by_category": dict(collections.Counter(x["category"] for x in current_benign)),
        }
        metadata_audit_summary = {
            "assets_inspected": len(metadata_results),
            "true_sensitive_count": len(meta_true_sensitive),
            "assets": metadata_results,
        }

    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "git_head": git_head,
        "current_tree": current_tree_summary,
        "metadata_audit": metadata_audit_summary,
    }

    refs_has_sensitive = False
    if ref_list:
        per_ref: dict[str, Any] = {}
        total_ref_paths = 0
        total_ref_true = 0
        total_ref_meta = 0
        for ref_name in ref_list:
            commit_oid, tree_oid, ref_entries = _read_tree_blobs(repo, ref_name)
            ref_tree, ref_meta = _audit_blob_entries(ref_entries, seeds=seeds)
            total_ref_paths += len(ref_tree["path_candidates"])
            total_ref_true += ref_tree["true_sensitive_count"]
            total_ref_meta += ref_meta["true_sensitive_count"]
            per_ref[ref_name] = {
                "commit": commit_oid,
                "tree": tree_oid,
                "tracked_files": ref_tree["tracked_files"],
                "path_candidates": ref_tree["path_candidates"],
                "true_sensitive_count": ref_tree["true_sensitive_count"],
                "true_sensitive_findings": ref_tree["true_sensitive_findings"],
                "benign_false_positive_count": ref_tree["benign_false_positive_count"],
                "metadata_assets_inspected": ref_meta["assets_inspected"],
                "metadata_true_sensitive_count": ref_meta["true_sensitive_count"],
            }
        refs_has_sensitive = bool(total_ref_paths or total_ref_true or total_ref_meta)
        report["refs_audit"] = {
            "refs_checked": ref_list,
            "total_path_candidates": total_ref_paths,
            "total_true_sensitive": total_ref_true,
            "total_metadata_true_sensitive": total_ref_meta,
            "refs": per_ref,
        }

    history_has_sensitive = False
    if include_history and seeds is not None:
        # Refs inventory
        raw_refs = _git(repo, "for-each-ref", "--format=%(refname) %(objecttype)").decode("utf-8", "replace").splitlines()
        refs_info = [{"ref": r.split()[0], "type": r.split()[1]} for r in raw_refs if len(r.split()) >= 2]
        nonstandard_refs = [
            r["ref"]
            for r in refs_info
            if not r["ref"].startswith(("refs/heads/", "refs/remotes/", "refs/tags/"))
        ]

        log_scope = ref_list if ref_list else ["--all"]
        # Historical paths
        hist_paths = _paths_from_nul(_git(repo, "log", *log_scope, "--format=", "--name-only", "--no-renames", "-z"))
        hist_path_cands = [
            {"path": p, "category": c} for p in hist_paths if (c := classify_path(p))
        ]
        hist_path_by_cat = dict(collections.Counter(x["category"] for x in hist_path_cands))

        # Historical blobs (text vs binary)
        utf8_blobs = 0
        utf16_blobs = 0
        binary_blobs = 0
        binary_by_ext: collections.Counter[str] = collections.Counter()
        binary_sensitive_count = 0
        binary_benign_count = 0
        hist_text_true_blobs = 0
        hist_text_benign_only_blobs = 0
        hist_true_by_cat: collections.Counter[str] = collections.Counter()
        hist_benign_by_cat: collections.Counter[str] = collections.Counter()

        for rel, payload in blob_records:
            text, enc = decode_text_bytes(payload)
            if text is None:
                binary_blobs += 1
                suf = Path(rel).suffix.lower() or "(noext)"
                key = f"{suf}({enc})" if enc == "non-utf8" else suf
                binary_by_ext[key] += 1
                if classify_path(rel) is not None:
                    binary_sensitive_count += 1
                else:
                    asset = inspect_asset_metadata(rel, payload)
                    if asset is not None and asset["classification"] == "true_sensitive":
                        binary_sensitive_count += 1
                    else:
                        binary_benign_count += 1
                continue

            if enc == "utf-16":
                utf16_blobs += 1
            else:
                utf8_blobs += 1
            true_cats, benign_cats = scan_blob_categories_fast(rel, text, correlated_seeds=seeds)
            if not true_cats and not benign_cats:
                continue
            if true_cats:
                hist_text_true_blobs += 1
                for c in true_cats:
                    hist_true_by_cat[c] += 1
            elif benign_cats:
                hist_text_benign_only_blobs += 1
                for c in benign_cats:
                    hist_benign_by_cat[c] += 1

        # Commit messages and author metadata (never serialize personal email local-parts!)
        log_raw = _git(repo, "log", *log_scope, "--format=%H%x1f%cs%x1f%an%x1f%ae%x1f%B%x1e").decode(
            "utf-8", "replace"
        )
        commit_count = 0
        commit_msg_hits: list[dict[str, Any]] = []
        placeholder_email_commits = 0
        non_placeholder_email_commits = 0
        non_placeholder_domains: collections.Counter[str] = collections.Counter()
        for rec in log_raw.split("\x1e"):
            rec = rec.strip()
            if not rec:
                continue
            parts = rec.split("\x1f", 4)
            if len(parts) < 5:
                continue
            commit_count += 1
            sha, dt, _an, ae, body = parts
            domain = ae.split("@")[-1].lower() if "@" in ae else ae.lower()
            if domain in PLACEHOLDER_EMAIL_DOMAINS or domain.endswith(".invalid"):
                placeholder_email_commits += 1
            else:
                non_placeholder_email_commits += 1
                non_placeholder_domains[domain] += 1
            msg_findings = [
                f["category"]
                for f in scan_text_content("<commit-message>", body, correlated_seeds=seeds)
                if f["classification"] == "true_sensitive"
            ]
            if msg_findings:
                commit_msg_hits.append({
                    "commit": sha[:12],
                    "date": dt,
                    "categories": sorted(set(msg_findings)),
                })

        history_has_sensitive = bool(
            hist_path_cands
            or hist_text_true_blobs
            or binary_sensitive_count
            or commit_msg_hits
            or non_placeholder_email_commits
        )
        report["git_history"] = {
            "audited_refs": ref_list if ref_list else ["--all"],
            "commit_count": commit_count,
            "ref_count": len(refs_info),
            "nonstandard_refs": nonstandard_refs,
            "seed_counts": seeds["counts"],
            "historical_unique_paths": len(hist_paths),
            "historical_path_candidate_count": len(hist_path_cands),
            "historical_path_candidates_by_category": hist_path_by_cat,
            "blob_summary": {
                "total_reachable_blobs": len(blob_records),
                "utf8_text_blobs": utf8_blobs,
                "utf16_text_blobs": utf16_blobs,
                "binary_or_nonutf8_blobs": binary_blobs,
                "binary_by_extension": dict(binary_by_ext),
                "binary_true_sensitive_count": binary_sensitive_count,
                "binary_benign_count": binary_benign_count,
            },
            "historical_text_candidates": {
                "true_sensitive_blob_count": hist_text_true_blobs,
                "benign_only_blob_count": hist_text_benign_only_blobs,
                "true_sensitive_by_category": dict(hist_true_by_cat),
                "benign_only_by_category": dict(hist_benign_by_cat),
            },
            "commit_message_sensitive_hits": commit_msg_hits,
            "author_email_audit": {
                "placeholder_or_noreply_commits": placeholder_email_commits,
                "personal_domain_commits": non_placeholder_email_commits,
                "personal_domains": dict(non_placeholder_domains),
            },
        }

    current_has_sensitive = bool(
        current_tree_summary["path_candidates"]
        or current_tree_summary["true_sensitive_count"]
        or metadata_audit_summary["true_sensitive_count"]
        or refs_has_sensitive
    )
    report["go_no_go"] = (
        "NO-GO" if (current_has_sensitive or history_has_sensitive or not include_history) else "CANDIDATE-CLEAN"
    )
    report["go_no_go_reasons"] = []
    if current_tree_summary["path_candidates"]:
        report["go_no_go_reasons"].append(f"{len(current_tree_summary['path_candidates'])} sensitive path(s) in current tree")
    if current_tree_summary["true_sensitive_count"]:
        report["go_no_go_reasons"].append(f"{current_tree_summary['true_sensitive_count']} true-sensitive content finding(s) in current tree")
    if metadata_audit_summary["true_sensitive_count"]:
        report["go_no_go_reasons"].append(f"{metadata_audit_summary['true_sensitive_count']} binary/media metadata finding(s) in current tree")
    if refs_has_sensitive:
        ra = report["refs_audit"]
        report["go_no_go_reasons"].append(
            f"multi-ref audit found {ra['total_path_candidates']} sensitive path(s), "
            f"{ra['total_true_sensitive']} content finding(s), and "
            f"{ra['total_metadata_true_sensitive']} metadata finding(s) across {len(ref_list)} ref(s)"
        )
    if not include_history:
        report["go_no_go_reasons"].append("git history not scanned in this invocation (pass --history)")
    elif history_has_sensitive:
        report["go_no_go_reasons"].append("reachable git history still contains sensitive paths/blobs/commit metadata pending verified backup + git-filter-repo")
    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT, help="Repository or directory root to audit (read-only)")
    ap.add_argument("--history", action="store_true", help="Audit all reachable Git history objects, refs, and commit messages")
    ap.add_argument(
        "--refs",
        nargs="+",
        default=None,
        help="Optional Git refs (branches/tags) to audit across their trees and, with --history, scoped reachable history",
    )
    ap.add_argument("--extra-private-terms-file", type=Path, default=None, help="Optional local untracked file of extra private terms (one per line, never logged)")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON report path (use an ignored local path)")
    ap.add_argument("--fail-on-current-sensitive", action="store_true", help="Exit 1 if current tree (or any --refs tree) has any true_sensitive finding")
    ap.add_argument("--fail-on-any-sensitive", action="store_true", help="Exit 1 if current tree, --refs, or history has any true_sensitive finding")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = audit_repository(
        args.root,
        include_history=args.history,
        extra_private_terms_file=args.extra_private_terms_file,
        refs=args.refs,
    )
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")

    summary: dict[str, Any] = {
        "schema_version": report["schema_version"],
        "git_head": report["git_head"],
        "go_no_go": report["go_no_go"],
        "go_no_go_reasons": report["go_no_go_reasons"],
        "current_tracked_files": report["current_tree"]["tracked_files"],
        "current_path_candidates": len(report["current_tree"]["path_candidates"]),
        "current_true_sensitive": report["current_tree"]["true_sensitive_count"],
        "current_true_sensitive_locations": [
            f"{f['path']}:{f['line']} [{f['category']}]"
            for f in report["current_tree"]["true_sensitive_findings"]
        ],
        "current_benign_false_positives": report["current_tree"]["benign_false_positive_count"],
        "metadata_assets_inspected": report["metadata_audit"]["assets_inspected"],
        "metadata_true_sensitive": report["metadata_audit"]["true_sensitive_count"],
    }
    if "refs_audit" in report:
        ra = report["refs_audit"]
        summary["refs_audit"] = {
            "refs_checked": ra["refs_checked"],
            "total_path_candidates": ra["total_path_candidates"],
            "total_true_sensitive": ra["total_true_sensitive"],
            "total_metadata_true_sensitive": ra["total_metadata_true_sensitive"],
            "per_ref": {
                rname: {
                    "commit": info["commit"][:12],
                    "tree": info["tree"],
                    "tracked_files": info["tracked_files"],
                    "path_candidates": len(info["path_candidates"]),
                    "true_sensitive": info["true_sensitive_count"],
                    "metadata_assets_inspected": info["metadata_assets_inspected"],
                    "metadata_true_sensitive": info["metadata_true_sensitive_count"],
                }
                for rname, info in ra["refs"].items()
            },
        }
    if "git_history" in report:
        gh = report["git_history"]
        summary["history"] = {
            "audited_refs": gh["audited_refs"],
            "commits": gh["commit_count"],
            "refs": gh["ref_count"],
            "nonstandard_refs": len(gh["nonstandard_refs"]),
            "path_candidates": gh["historical_path_candidate_count"],
            "path_candidates_by_category": gh["historical_path_candidates_by_category"],
            "blobs": gh["blob_summary"],
            "text_true_sensitive_blobs": gh["historical_text_candidates"]["true_sensitive_blob_count"],
            "text_benign_only_blobs": gh["historical_text_candidates"]["benign_only_blob_count"],
            "commit_message_sensitive_hits": len(gh["commit_message_sensitive_hits"]),
            "author_email_audit": gh["author_email_audit"],
        }
    print(json.dumps(summary, indent=2, ensure_ascii=True))

    cur_bad = (
        len(report["current_tree"]["path_candidates"])
        + report["current_tree"]["true_sensitive_count"]
        + report["metadata_audit"]["true_sensitive_count"]
    )
    if "refs_audit" in report:
        ra = report["refs_audit"]
        cur_bad += (
            ra["total_path_candidates"]
            + ra["total_true_sensitive"]
            + ra["total_metadata_true_sensitive"]
        )
    if args.fail_on_current_sensitive and cur_bad > 0:
        return 1
    if args.fail_on_any_sensitive and report["go_no_go"] != "CANDIDATE-CLEAN":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
