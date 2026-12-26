#!/usr/bin/env python3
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
        ".toml", ".py", ".ps1", ".sh", ".c", ".h", ".cpp", ".hpp", ".tex", ".svg", ".ini"}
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
    "email_like": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
}

def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.PIPE)

def path_category(path: str) -> str | None:
    p = Path(path)
    if path.startswith("tests/fixtures/") or path == SYNTHETIC:
        return None
    if path.startswith(".workbuddy-ai/memory/") or path.startswith(".workbuddy-ai/tmp_"):
        return "private_agent_record"
    if path.startswith(("experiments/", "learning/", "pentest/")) and p.suffix.lower() in RAW:
        return "raw_evidence"
    if (p.name.startswith("wifi_profiles") and p.suffix.lower() not in {".c", ".h", ".cpp", ".hpp", ".py", ".md"}) or p.name in {".env", "id_rsa", "id_ed25519"} or p.suffix.lower() in {".key", ".pem", ".p12", ".pfx"}:
        return "secret_file_candidate"
    return None

def matches(data: str) -> list[str]:
    return [name for name, rx in PATTERNS.items() if rx.search(data)]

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
    current_content, current_other = [], 0
    for p in tracked:
        f = ROOT / p
        if not f.is_file() or f.is_symlink():
            continue
        if f.suffix.lower() not in TEXT:
            current_other += 1
            continue
        try:
            flags = matches(f.read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            raise RuntimeError("working-tree file could not be reviewed") from exc
        if flags:
            current_content.append({"path": p, "categories": flags})
    result = {"current_tracked_paths": len(tracked),
              "current_path_candidates": current_path,
              "current_text_candidates": current_content,
              "current_other_files_not_content_reviewed": current_other}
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
            flags = matches(data)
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
    print("TRIAGE ONLY: manually review text matches, binaries, all remote refs, metadata and GitHub-side surfaces.")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    if args.require_clean_paths and (report["current_path_candidates"] or report.get("history_path_candidates")):
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
