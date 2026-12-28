#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Scan tracked or staged text files for likely Wi-Fi credentials.

This is a hygiene net, not a proof of safety. It looks for command-line and
key/value forms that would expose a real passphrase in a commit, diff, or
commit message; synthetic fixtures are excluded explicitly. Findings report
only file, line and rule name — never the candidate secret itself — so the
scanner cannot leak credentials into CI logs.

Usage:
    python tools/check_no_secrets.py
    python tools/check_no_secrets.py --staged-only-if-staged
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {"vendor", ".tooling", ".git", "node_modules", "__pycache__"}
EXEMPT_PATHS = {
    "tests/fixtures",
    "tests/test_analysis.py",  # intentionally contains synthetic candidate-secret strings
    "learning/notes/lesson_21_handshake_audit/data/selfcheck.hc22000",
}
TEXT_SUFFIXES = {".md", ".py", ".ps1", ".sh", ".txt", ".json", ".yaml", ".yml", ".c", ".h", ".tex"}
PATTERNS = [
    (
        "wifi-cli-passphrase",
        re.compile(r"(?i)\bwifi\s+[^\n]{0,80}?\s-p\s+(?P<secret>[^\s\"']{8,63})"),
    ),
    (
        "key-value-passphrase",
        re.compile(
            r"(?i)\b(?:passphrase|wpa[-_ ]?psk|wifi[-_ ]?password)\s*[:=]\s*\"?(?P<secret>[^\s\"',}]{8,63})"
        ),
    ),
]

PLACEHOLDERS = {
    "password", "passphrase", "yourpassword", "xxxxxxxx", "redacted",
    "<password>", "<passphrase>", "<redacted>",
}


def scan_text(rel: str, text: str) -> list[str]:
    """Return location + rule name only; never echo candidate secret material."""
    findings: list[str] = []
    for line_no, line in enumerate(text.splitlines(), 1):
        for rule_name, pattern in PATTERNS:
            match = pattern.search(line)
            if not match:
                continue
            secret = match.group("secret").strip("`,;}:")
            if secret.lower() in PLACEHOLDERS or (
                secret.startswith("<") and secret.endswith(">")
            ):
                continue
            findings.append(f"{rel}:{line_no}: {rule_name}")
            break
    return findings


def candidates(staged_only_if_staged: bool) -> list[Path]:
    if staged_only_if_staged:
        staged = subprocess.run(
            ["git", "diff", "--cached", "--name-only"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.splitlines()
        if staged:
            return [ROOT / rel for rel in staged]
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    return [ROOT / rel for rel in tracked]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged-only-if-staged", action="store_true")
    args = parser.parse_args()

    findings: list[str] = []
    checked = 0
    for path in candidates(args.staged_only_if_staged):
        rel = path.relative_to(ROOT).as_posix()
        if any(part in SKIP_DIRS for part in Path(rel).parts):
            continue
        if rel.startswith(tuple(EXEMPT_PATHS)) or rel in EXEMPT_PATHS:
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES or not path.is_file():
            continue
        checked += 1
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        findings.extend(scan_text(rel, text))

    if findings:
        print(f"credential scan FAILED ({len(findings)} finding(s)):")
        for finding in findings:
            print(f"  {finding}")
        return 1
    print(f"credential scan OK ({checked} text files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
