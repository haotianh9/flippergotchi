#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Automated reproduction and privacy test for examples/rc1_sample_session/.

Verifies that a clean user with no private maintainer files can run the
documented `analysis/analyze_flippergotchi.py` command on
`examples/rc1_sample_session/` and reproduce the expected summary metrics and
Markdown report verbatim, with zero privacy leaks or real-world identifiers.

Runs under both `python -m unittest discover -s tests -p 'test_*.py' -v` and
`pytest tests/test_rc1_example_repro.py`.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_DIR = ROOT / "examples" / "rc1_sample_session"
ANALYZER = ROOT / "analysis" / "analyze_flippergotchi.py"

ALLOWED_SYNTHETIC_MACS = frozenset(
    {
        "02:00:00:00:00:01",
        "02:00:00:00:00:02",
        "02:00:00:00:00:03",
    }
)

MAC_RE = re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.IGNORECASE)
FORBIDDEN_PRIVACY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "workstation_path",
        re.compile(r"(?:[a-z]:[\\/]+(?:Users|fg\b)|/(?:home|Users)/|Dropbox)", re.IGNORECASE),
    ),
    (
        "private_ipv4",
        re.compile(
            r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|"
            r"172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"
        ),
    ),
    ("flipper_device_name", re.compile(r"\bFLIP_[A-Z0-9]{4,}\b")),
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    (
        "token_or_key",
        re.compile(
            r"(?:-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----|"
            r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[A-Z0-9]{16})\b)"
        ),
    ),
    ("gps_field", re.compile(r"\b(?:latitude|longitude|gps_lat|gps_lon)\b", re.IGNORECASE)),
)


def _canonical_sha256(path: Path) -> str:
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


def _normalize_summary_paths(summary: dict[str, Any], base_dir: Path) -> dict[str, Any]:
    """Return a copy of summary with OS-independent POSIX relative input paths."""
    normalized = json.loads(json.dumps(summary))
    inp = normalized.get("input", {})
    base_resolved = base_dir.resolve()
    for key, value in list(inp.items()):
        if not isinstance(value, list):
            continue
        rel_items: list[str] = []
        for item in value:
            p = Path(item)
            if p.is_absolute():
                try:
                    rel = p.resolve().relative_to(base_resolved).as_posix()
                    rel_items.append(f"examples/rc1_sample_session/{rel}")
                    continue
                except ValueError:
                    pass
            rel_items.append(str(item).replace("\\", "/"))
        inp[key] = rel_items
    return normalized


def _load_secret_scanner():
    path = ROOT / "tools" / "check_no_secrets.py"
    spec = importlib.util.spec_from_file_location("check_no_secrets", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Rc1ExampleReproTest(unittest.TestCase):
    def test_manifest_and_checksums_are_valid(self) -> None:
        manifest_path = EXAMPLE_DIR / "manifest.json"
        self.assertTrue(manifest_path.is_file(), f"missing {manifest_path}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(manifest["schema_version"], "flippergotchi-example-session-v1")
        self.assertEqual(manifest["provenance"], "synthetic-controlled-source")
        self.assertFalse(manifest["hardware_qualification_claim"])
        self.assertFalse(manifest["firmware_context"]["tx_armed_at_boot"])
        self.assertFalse(manifest["firmware_context"]["tx_used_in_session"])

        checksums = manifest["checksums_sha256_lf"]
        self.assertGreaterEqual(len(checksums), 6)
        for rel_path, expected_sha in checksums.items():
            artifact = EXAMPLE_DIR / rel_path
            self.assertTrue(artifact.is_file(), f"missing artifact {rel_path}")
            self.assertEqual(
                _canonical_sha256(artifact),
                expected_sha,
                f"SHA-256 mismatch for {rel_path}",
            )

    def test_documented_command_reproduces_expected_output_verbatim(self) -> None:
        expected_summary = json.loads(
            (EXAMPLE_DIR / "expected_summary.json").read_text(encoding="utf-8")
        )
        expected_report = (
            (EXAMPLE_DIR / "expected_report.md")
            .read_text(encoding="utf-8")
            .replace("\r\n", "\n")
        )

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            json_out = out_dir / "summary.json"
            md_out = out_dir / "report.md"

            proc = subprocess.run(
                [
                    sys.executable,
                    str(ANALYZER),
                    "examples/rc1_sample_session",
                    "--json-out",
                    str(json_out),
                    "--md-out",
                    str(md_out),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue(json_out.is_file())
            self.assertTrue(md_out.is_file())

            actual_report = md_out.read_text(encoding="utf-8").replace("\r\n", "\n")
            self.assertEqual(actual_report, expected_report)

            actual_summary = _normalize_summary_paths(
                json.loads(json_out.read_text(encoding="utf-8")),
                EXAMPLE_DIR,
            )
            self.assertEqual(actual_summary, expected_summary)
            self.assertEqual(actual_summary["input"]["malformed_jsonl_lines"], 0)
            self.assertEqual(actual_summary["totals"]["telemetry_events"], 14)
            self.assertEqual(actual_summary["totals"]["unique_aps"], 3)
            self.assertEqual(actual_summary["totals"]["csi_events"], 3)
            self.assertEqual(actual_summary["recommendation"]["next_channel"], 6)

    def test_isolated_copied_bundle_reproduces_metrics_without_repo_tree(self) -> None:
        """Simulate a standalone downloaded example ZIP outside the repo tree."""
        expected_summary = json.loads(
            (EXAMPLE_DIR / "expected_summary.json").read_text(encoding="utf-8")
        )
        expected_report = (
            (EXAMPLE_DIR / "expected_report.md")
            .read_text(encoding="utf-8")
            .replace("\r\n", "\n")
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            copied_bundle = tmp_path / "rc1_sample_session"
            shutil.copytree(EXAMPLE_DIR, copied_bundle)
            json_out = tmp_path / "out_summary.json"
            md_out = tmp_path / "out_report.md"

            proc = subprocess.run(
                [
                    sys.executable,
                    str(ANALYZER),
                    str(copied_bundle),
                    "--json-out",
                    str(json_out),
                    "--md-out",
                    str(md_out),
                ],
                cwd=tmp_path,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            actual_report = md_out.read_text(encoding="utf-8").replace("\r\n", "\n")
            self.assertEqual(actual_report, expected_report)

            actual_summary = _normalize_summary_paths(
                json.loads(json_out.read_text(encoding="utf-8")),
                copied_bundle,
            )
            self.assertEqual(actual_summary, expected_summary)

    def test_clean_radio_shutdown_and_zero_drops_recorded(self) -> None:
        rows = [
            json.loads(line)
            for line in (EXAMPLE_DIR / "modules" / "module_1.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        ]
        radio_events = [r.get("event") for r in rows if r.get("type") == "radio_state"]
        self.assertIn("stop-command", radio_events)
        self.assertIn("worker-idle", radio_events)

        outcomes = [r for r in rows if r.get("type") == "outcome"]
        self.assertEqual(len(outcomes), 2)
        for out in outcomes:
            self.assertEqual(out["execution"], "completed")
            self.assertEqual(out["observation"], "valid")
            self.assertEqual(out["health"]["uart_dropped"], 0)
            self.assertEqual(out["health"]["parser_errors"], 0)

    def test_zero_privacy_leaks_and_documentation_macs_only(self) -> None:
        scanner = _load_secret_scanner()
        all_files = sorted(p for p in EXAMPLE_DIR.rglob("*") if p.is_file())
        self.assertGreaterEqual(len(all_files), 8)

        for path in all_files:
            rel = path.relative_to(ROOT).as_posix()
            text = path.read_text(encoding="utf-8")

            secret_hits = scanner.scan_text(rel, text)
            self.assertEqual(secret_hits, [], f"credential scanner hit in {rel}: {secret_hits}")

            for rule_name, rx in FORBIDDEN_PRIVACY_PATTERNS:
                self.assertIsNone(
                    rx.search(text),
                    f"forbidden privacy pattern {rule_name!r} matched in {rel}",
                )

            for match in MAC_RE.finditer(text):
                mac = match.group(0).lower().replace("-", ":")
                self.assertIn(
                    mac,
                    ALLOWED_SYNTHETIC_MACS,
                    f"non-documentation MAC {mac!r} found in {rel}",
                )

    def test_docs_reference_reproducible_example_command(self) -> None:
        readme_text = (EXAMPLE_DIR / "README.md").read_text(encoding="utf-8")
        self.assertIn("analysis/analyze_flippergotchi.py examples/rc1_sample_session", readme_text)

        quickstart_text = (ROOT / "docs" / "quickstart.md").read_text(encoding="utf-8")
        self.assertIn("examples/rc1_sample_session", quickstart_text)
        self.assertIn("analysis/analyze_flippergotchi.py", quickstart_text)


if __name__ == "__main__":
    unittest.main()
