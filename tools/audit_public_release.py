#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Read-only privacy triage. No matched values are printed or stored.

Run in a private full clone. The optional JSON is for private local review.
The inventory is not proof of sanitization. Review findings, binary assets,
GitHub-side logs/artifacts and all refs separately. No deletion or rewriting.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEXT = {".md", ".txt", ".json", ".jsonl", ".ndjson", ".log", ".csv", ".yaml", ".yml",
        ".toml", ".py", ".ps1", ".sh", ".c", ".h", ".cpp", ".hpp", ".tex", ".svg", ".ini",
        ".ino", ".cmake", ".ld", ".fam", ".projbuild", ".defaults", ".ble", ".lab", ".flipper"}
RAW = {".log", ".ndjson", ".jsonl", ".pcap", ".pcapng", ".csv", ".iq", ".raw", ".hc22000", ".part"}
SYNTHETIC = "learning/notes/c2_owned_link/data/handshake_audit/selfcheck.hc22000"
PATTERNS = {
    "mac_like": re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.I),
    "network_identifier_label": re.compile(r"\b(?:b?ssid|client_mac|peer_mac)\s*[:=]", re.I),
    "credential_label": re.compile(r"\b(?:passphrase|password|psk|api[_-]?key|access[_-]?token|secret)\s*[:=]", re.I),
    "private_key_header": re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"),
    "token_like": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[A-Z0-9]{16})\b"),
    "workstation_user_path": re.compile(r"(?:[a-z]:[\\/]+Users[\\/]+|/(?:home|Users)/)[^\s/\\]+", re.I),
    "device_name": re.compile(r"\bFLIP_[A-Z0-9]{4,}\b"),
    "private_ipv4": re.compile(r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"),
    "identifier_value": re.compile(r'''(?i)["']?(?:primary_ssid|secondary_ssid|primary_bssid|secondary_bssid|bssid|ssid|client_mac|peer_mac|target_ip|serial_number|device_serial|device_id|latitude|longitude|gps_lat|gps_lon)["']?\s*[:=]\s*["']?[^<\s"',}\]]'''),
    "handshake_record": re.compile(r"\bWPA\*0[12]\*[0-9a-f]{16,}\*", re.I),
    "private_path_extended": re.compile(r"(?:[a-z]:[\\/]+(?:Users|Documents and Settings)[\\/]+|/(?:home|Users)/)[^\s/\\]+", re.I),
    "email_like": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
}

def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.PIPE)

def path_category(path: str) -> str | None:
    p = Path(path)
    if path.startswith("private/"):
        return "private_local_archive"
    if path.startswith("tests/fixtures/") or path == SYNTHETIC:
        return None
    if path.startswith(".agents/") and not path.startswith(".agents/skills/"):
        return "private_agent_record"
    # Historical local-agent paths remain part of the history audit.
    if path.startswith(".workbuddy-ai/memory/") or path.startswith(".workbuddy-ai/tmp_"):
        return "private_agent_record"
    data_track = path.startswith(("experiments/", "learning/", "pentest/"))
    if data_track and p.name.lower() in {"start_debug.txt", "active_targets.txt", "router_speed_test.txt"}:
        return "private_debug_or_config"
    if path.startswith(("out/", "tmp/", "release/")):
        return "private_scratch_or_build"
    if data_track and p.suffix.lower() in RAW:
        return "raw_evidence"
    if (p.name.startswith("wifi_profiles") and p.suffix.lower() not in {".c", ".h", ".cpp", ".hpp", ".py", ".md"}) or p.name in {".env", "id_rsa", "id_ed25519"} or p.suffix.lower() in {".key", ".pem", ".p12", ".pfx"}:
        return "secret_file_candidate"
    return None

def matches(data: str) -> list[str]:
    return [name for name, rx in PATTERNS.items() if rx.search(data)]

# Read historical private operational records only to detect repeats in otherwise
# useful text. Values never appear in the report, stdout, or an artifact.
CONFIG_NAMES = {"active_targets.txt", "router_speed_test.txt"}
SOURCE_DEFAULTS = re.compile(r'(?m)^\s*#define\s+FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_(?:SSID|BSSID|CLIENT_MAC)(?:_2)?\s+"([^"]+)"')
PROFILE_ROW = re.compile(r"(?m)^\s*\d+\|([^|\r\n]+)\|([^|\r\n]+)\s*$")
CONFIG_VALUE = re.compile(r"(?im)^\s*(?:primary_ssid|secondary_ssid|primary_bssid|secondary_bssid|target_ip|ssid|bssid|passphrase|password|psk)\s*=\s*(.+?)\s*$")
RAW_MAC = PATTERNS["mac_like"]
SSID_VALUE = re.compile(r'''(?i)\bSSID\s*[:=]\s*(?:"([^"\r\n]+)"|'([^'\r\n]+)'|([^\s,;}\]]+))''')

def private_values(records):
    values, captured_macs, credentials, configured = set(), set(), set(), set()
    for path, payload in records:
        cat = path_category(path)
        source_default = path.endswith("/services/app_config.h")
        if not source_default and cat not in {"raw_evidence", "private_debug_or_config", "secret_file_candidate", "private_scratch_or_build"}:
            continue
        try:
            s = payload.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if source_default:
            configured.update(m.group(1).strip() for m in SOURCE_DEFAULTS.finditer(s))
        if Path(path).name in CONFIG_NAMES or Path(path).name.startswith("wifi_profiles"):
            configured.update(m.group(1).strip("\"' ") for m in CONFIG_VALUE.finditer(s))
        if Path(path).name.startswith("wifi_profiles"):
            for m in PROFILE_ROW.finditer(s):
                configured.add(m.group(1).strip())
                credentials.add(m.group(2).strip())
        if cat in {"raw_evidence", "private_debug_or_config"}:
            captured_macs.update(m.group(0).lower().replace("-", ":") for m in RAW_MAC.finditer(s))
            for m in SSID_VALUE.finditer(s):
                value = next((v for v in m.groups() if v), "")
                if value:
                    values.add(value)
    generic = {"ssid", "bssid", "password", "passphrase", "redacted", "unknown", "none", "null", "true", "false", "test", "example", "your_ssid", "your_password"}
    def usable(v):
        return 4 <= len(v) <= 128 and v.lower() not in generic and not any(ch in v for ch in '<>\r\n')
    values = {v for v in values if usable(v) and not re.fullmatch(r"[\d.:+-]+", v)}
    configured = {v for v in configured if usable(v)}
    credentials = {v for v in credentials if usable(v)}
    captured_macs.update(v.lower().replace("-", ":") for v in configured if RAW_MAC.fullmatch(v))
    captured_macs -= {"00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"}
    return values, captured_macs, configured, credentials

def correlated_flags(data, values, captured_macs, configured=(), credentials=()):
    found = []
    def exact(v):
        return re.search(r"(?<![\w-])" + re.escape(v) + r"(?![\w-])", data) is not None
    if any(exact(v) for v in values):
        found.append("historical_private_value_match")
    if any(exact(v) for v in configured):
        found.append("historical_configured_target_match")
    # Also detect compact and separator-form MACs carried over into test data.
    if any(m.group(0).lower().replace("-", ":") in captured_macs for m in RAW_MAC.finditer(data)) or any(re.search(r"(?i)(?<![0-9a-f])"+re.escape(v.replace(":", ""))+r"(?![0-9a-f])", data) for v in captured_macs):
        found.append("historical_capture_mac_match")
    if any(v in data for v in credentials):
        found.append("historical_plaintext_profile_credential_match")
    return found

def paths_from(data: bytes) -> list[str]:
    return sorted({x.decode("utf-8", "surrogateescape").strip("\n") for x in data.split(b"\0") if x.strip(b"\n")})

def historical_blobs():
    # git rev-list emits one representative pathname per object. All historical
    # path aliases are separately inventoried using git log --name-only.
    objects = git("rev-list", "--objects", "--all").splitlines()
    proc = subprocess.Popen(["git", "cat-file", "--batch"], cwd=ROOT,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)
    assert proc.stdin is not None and proc.stdout is not None
    try:
        for record in objects:
            oid, _, path = record.partition(b" ")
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
                yield path.decode("utf-8", "replace"), payload
    finally:
        proc.stdin.close()
        proc.stdout.close()
        if proc.wait() != 0:
            raise RuntimeError("git object inspection failed")

def run(history: bool):
    tracked = paths_from(git("ls-files", "-z"))
    current_path = [{"path": p, "category": c} for p in tracked if (c := path_category(p))]
    if history and git("rev-parse", "--is-shallow-repository").strip() == b"true":
        raise RuntimeError("full clone required")
    values, captured_macs, configured, credentials = private_values(historical_blobs()) if history else (set(), set(), set(), set())
    current_content, current_other = [], 0
    for p in tracked:
        f = ROOT / p
        if not f.is_file() or f.is_symlink():
            continue
        try:
            raw = f.read_bytes()
            if b"\0" in raw[:8192]:
                current_other += 1
                continue
            try:
                data = raw.decode("utf-8")
            except UnicodeDecodeError:
                current_other += 1
                continue
            flags = matches(data) + correlated_flags(data, values, captured_macs, configured, credentials)
        except OSError as exc:
            raise RuntimeError("working-tree file could not be reviewed") from exc
        if flags:
            current_content.append({"path": p, "categories": flags})
    result = {"current_tracked_paths": len(tracked),
              "current_path_candidates": current_path,
              "current_text_candidates": current_content,
              "current_other_files_not_content_reviewed": current_other,
              "private_value_seed_count": len(values), "capture_mac_seed_count": len(captured_macs),
              "configured_target_seed_count": len(configured), "historical_plaintext_profile_credential_seed_count": len(credentials)}
    if history:
        if git("rev-parse", "--is-shallow-repository").strip() == b"true":
            raise RuntimeError("full clone required")
        historical_paths = paths_from(git("log", "--all", "--format=", "--name-only", "--no-renames", "-z"))
        result["history_path_candidates"] = [{"path": p, "category": c}
                                             for p in historical_paths if (c := path_category(p))]
        hist_content, blobs, binary, text_checked = [], 0, 0, 0
        for p, payload in historical_blobs():
            blobs += 1
            if b"\0" in payload[:8192]:
                binary += 1
                continue
            try:
                data = payload.decode("utf-8")
            except UnicodeDecodeError:
                binary += 1
                continue
            text_checked += 1
            flags = matches(data) + correlated_flags(data, values, captured_macs, configured, credentials)
            if flags:
                hist_content.append({"path": p, "categories": flags})
        result["history_blob_count"] = blobs
        result["history_text_checked"] = text_checked
        result["history_binary_or_undecodable"] = binary
        result["history_text_candidates"] = hist_content
        result["commit_message_categories"] = matches(git("log", "--all", "--format=%B").decode("utf-8", "replace"))
    return result

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--history", action="store_true", help="inspect reachable objects in full clone")
    ap.add_argument("--out", type=Path, help="private path inventory; choose ignored local directory")
    ap.add_argument("--current-candidate-indices", action="store_true", help="emit only sorted tracked-path indices and categories, never path/value text")
    ap.add_argument("--require-clean-current-paths", action="store_true", help="fail if any local-only path is tracked at HEAD")
    ap.add_argument("--require-clean-paths", action="store_true", help="fail if raw/private path candidates remain")
    args = ap.parse_args()
    report = run(args.history)
    counts = {}
    for key, value in report.items():
        if isinstance(value, list):
            counts[key] = len(value)
            if value and isinstance(value[0], dict):
                counts[key + "_by_category"] = dict(collections.Counter(
                    cat for row in value for cat in row.get("categories", [row.get("category")])
                    if cat))
        else:
            counts[key] = value
    print(json.dumps(counts, sort_keys=True))
    if args.current_candidate_indices:
        indices = {p: i for i, p in enumerate(paths_from(git("ls-files", "-z")))}
        print("CURRENT_CANDIDATE_INDICES " + json.dumps([[indices[row["path"]], row["categories"]] for row in report["current_text_candidates"]], separators=(",", ":")))
    print("TRIAGE ONLY: manually review text matches, binaries, all remote refs, metadata and GitHub-side surfaces.")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    if args.require_clean_current_paths and report["current_path_candidates"]:
        return 1
    if args.require_clean_paths and (report["current_path_candidates"] or report.get("history_path_candidates")):
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
