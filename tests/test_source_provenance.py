"""Unit tests for RC7 whole-source-tree provenance and SPDX readiness checker.

SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name: str, rel_path: str):
    path = ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


prov = _load_module("check_source_provenance", "tools/check_source_provenance.py")


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _init_minimal_repo(tmp: Path) -> Path:
    repo = tmp / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "master")
    _git(repo, "config", "user.name", "Tester")
    _git(repo, "config", "user.email", "tester@example.invalid")

    (repo / "docs").mkdir(parents=True)
    (repo / "tools").mkdir(parents=True)
    (repo / "LICENSE").write_text("SPDX-License-Identifier: LicenseRef-MITNC-1.0\n", encoding="utf-8")
    (repo / "THIRD_PARTY_NOTICES.md").write_text(
        "# Notices\n\n- esp-sdr: 3ab3b65\n", encoding="utf-8"
    )
    (repo / "docs" / "rc7_licensing_provenance_dossier.md").write_text("# Dossier\n", encoding="utf-8")
    (repo / "docs" / "mitnc_permissions_and_clearance_pack.md").write_text(
        "# MITNC Clearance Pack\n", encoding="utf-8"
    )
    (repo / "docs" / "sbom_rc1.spdx.json").write_text("{}\n", encoding="utf-8")
    (repo / "tools" / "helper.py").write_text(
        '"""Helper.\n\nSPDX-License-Identifier: LicenseRef-MITNC-1.0\n"""\n',
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return repo


class TestSourceProvenanceRealRepo(unittest.TestCase):
    def test_real_repo_is_100_percent_inventoried_and_honestly_no_go(self):
        report = prov.audit_source_provenance(ROOT)
        self.assertEqual(report["uninventoried_count"], 0, f"uninventoried: {report['uninventoried_files']}")
        self.assertEqual(report["spdx_unexpected_total"], 0, f"unexpected: {report['spdx_unexpected_files']}")
        self.assertEqual(report["missing_required_docs"], [])
        self.assertEqual(report["undocumented_vendor_gitlinks"], [])
        self.assertEqual(report["vendor_gitlinks_count"], 9)

        # Exact audited counts for FAP (50 C/H files) and sdr_rx (6 files).
        self.assertEqual(report["flipper_app_ch_count"], 50)
        self.assertEqual(report["flipper_app_ch_with_spdx"], 0)
        self.assertFalse(report["flipper_app_license_present"])
        self.assertEqual(report["sdr_rx_files_count"], 6)

        # RC7 must honestly stay NO-GO until owner resolves G1/G2/G4 clearance.
        self.assertEqual(report["rc7_status"], "NO-GO")
        open_gate_ids = {g["gate"] for g in report["open_gates"]}
        self.assertEqual(open_gate_ids, {"G1", "G2", "G4"})

        # Gate G5 AST scan reports CLEAR once 0 in-process flipper imports remain,
        # or ADVISORY while any remain (compatible before and after G5 decoupling merges).
        self.assertIn(report["gate_g5_status"], ("CLEAR", "ADVISORY"))
        self.assertGreater(report["gate_g5_scanned_files_count"], 50)
        if report["gate_g5_inprocess_flipper_count"] == 0:
            self.assertEqual(report["gate_g5_status"], "CLEAR")
            self.assertEqual(report["gate_g5_inprocess_flipper_files"], [])
            self.assertEqual(report["gate_g5_inprocess_flipper_imports"], [])
            self.assertEqual(prov.evaluate_exit_code(report, fail_on_g5_advisory=True), 0)
        else:
            self.assertEqual(report["gate_g5_status"], "ADVISORY")
            self.assertEqual(
                len(report["gate_g5_inprocess_flipper_files"]),
                report["gate_g5_inprocess_flipper_count"],
            )
            self.assertGreaterEqual(
                len(report["gate_g5_inprocess_flipper_imports"]),
                report["gate_g5_inprocess_flipper_count"],
            )
            self.assertEqual(prov.evaluate_exit_code(report, fail_on_g5_advisory=True), 1)

        # Default exit code passes inventory/unexpected checks; strict flags fail honestly.
        self.assertEqual(prov.evaluate_exit_code(report), 0)
        self.assertEqual(prov.evaluate_exit_code(report, fail_on_open_gates=True), 1)
        self.assertEqual(prov.evaluate_exit_code(report, strict_spdx=True), 1)

        # Ensure no private workstation paths leak into JSON report.
        dumped = json.dumps(report)
        self.assertNotIn("C:\\Users\\", dumped)
        self.assertNotIn("Dropbox", dumped)

    def test_real_repo_cli_json_output(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = prov.main(["--repo", str(ROOT), "--json"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["rc7_status"], "NO-GO")
        self.assertEqual(payload["uninventoried_count"], 0)
        self.assertEqual(payload["flipper_app_ch_count"], 50)
        self.assertIn(payload["gate_g5_status"], ("CLEAR", "ADVISORY"))


class TestSourceProvenanceSyntheticRepos(unittest.TestCase):
    def test_clean_repo_passes_strict_spdx_and_open_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_minimal_repo(Path(tmp))
            report = prov.audit_source_provenance(repo)
            self.assertEqual(report["rc7_status"], "READY")
            self.assertEqual(report["gate_g5_status"], "CLEAR")
            self.assertEqual(report["gate_g5_inprocess_flipper_count"], 0)
            self.assertEqual(report["uninventoried_count"], 0)
            self.assertEqual(report["spdx_missing_total"], 0)
            self.assertEqual(report["spdx_malformed_total"], 0)
            self.assertEqual(
                prov.evaluate_exit_code(
                    report,
                    strict_spdx=True,
                    fail_on_open_gates=True,
                    fail_on_g5_advisory=True,
                ),
                0,
            )

    def test_g5_ast_scan_clear_with_comments_strings_and_subprocess_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_minimal_repo(Path(tmp))
            (repo / "analysis").mkdir()
            (repo / "tools" / "clean_cli.py").write_text(
                '"""Clean CLI helper.\n\n'
                "SPDX-License-Identifier: LicenseRef-MITNC-1.0\n\n"
                'Note: replaces `from flipper.storage import FlipperStorage` with subprocess.\n'
                '"""\n'
                "# import flipper\n"
                "import subprocess\n"
                "CMD = ['python', 'storage.py', 'receive']\n"
                "DOC = 'from flipper.storage import FlipperStorage'\n",
                encoding="utf-8",
            )
            (repo / "analysis" / "clean_analysis.py").write_text(
                "# SPDX-License-Identifier: LicenseRef-MITNC-1.0\n"
                "import json\n"
                "TEXT = 'import flipper.utils'\n",
                encoding="utf-8",
            )
            _git(repo, "add", "tools/clean_cli.py", "analysis/clean_analysis.py")
            report = prov.audit_source_provenance(repo)
            self.assertEqual(report["gate_g5_status"], "CLEAR")
            self.assertEqual(report["gate_g5_inprocess_flipper_count"], 0)
            self.assertEqual(report["gate_g5_inprocess_flipper_files"], [])
            self.assertEqual(report["gate_g5_scanned_files_count"], 3)
            self.assertEqual(prov.evaluate_exit_code(report, fail_on_g5_advisory=True), 0)

    def test_g5_ast_scan_detects_inprocess_imports_in_tools_and_analysis(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_minimal_repo(Path(tmp))
            (repo / "analysis").mkdir()
            (repo / "tools" / "uses_from.py").write_text(
                "# SPDX-License-Identifier: LicenseRef-MITNC-1.0\n"
                "from flipper.storage import FlipperStorage\n",
                encoding="utf-8",
            )
            (repo / "analysis" / "uses_import.py").write_text(
                "# SPDX-License-Identifier: LicenseRef-MITNC-1.0\n"
                "import flipper\n"
                "import importlib\n"
                "mod = importlib.import_module('flipper.utils')\n",
                encoding="utf-8",
            )
            _git(repo, "add", "tools/uses_from.py", "analysis/uses_import.py")
            report = prov.audit_source_provenance(repo)
            self.assertEqual(report["gate_g5_status"], "ADVISORY")
            self.assertEqual(report["gate_g5_inprocess_flipper_count"], 2)
            self.assertEqual(
                report["gate_g5_inprocess_flipper_files"],
                ["analysis/uses_import.py", "tools/uses_from.py"],
            )
            kinds = {(f["path"], f["kind"], f["module"]) for f in report["gate_g5_inprocess_flipper_imports"]}
            self.assertIn(("tools/uses_from.py", "from_import", "flipper.storage"), kinds)
            self.assertIn(("analysis/uses_import.py", "import", "flipper"), kinds)
            self.assertIn(("analysis/uses_import.py", "dynamic_import", "flipper.utils"), kinds)
            # Default exit code stays advisory (0), while --fail-on-g5-advisory fails closed (1).
            self.assertEqual(prov.evaluate_exit_code(report), 0)
            self.assertEqual(prov.evaluate_exit_code(report, fail_on_g5_advisory=True), 1)

            # Removing the imports transitions Gate G5 cleanly back to CLEAR.
            (repo / "tools" / "uses_from.py").write_text(
                "# SPDX-License-Identifier: LicenseRef-MITNC-1.0\nimport serial\n",
                encoding="utf-8",
            )
            (repo / "analysis" / "uses_import.py").write_text(
                "# SPDX-License-Identifier: LicenseRef-MITNC-1.0\nimport json\n",
                encoding="utf-8",
            )
            report_clear = prov.audit_source_provenance(repo)
            self.assertEqual(report_clear["gate_g5_status"], "CLEAR")
            self.assertEqual(report_clear["gate_g5_inprocess_flipper_count"], 0)
            self.assertEqual(prov.evaluate_exit_code(report_clear, fail_on_g5_advisory=True), 0)

    def test_flags_uninventoried_tracked_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_minimal_repo(Path(tmp))
            (repo / "third_party_drop").mkdir()
            (repo / "third_party_drop" / "copied.c").write_text("int x = 1;\n", encoding="utf-8")
            _git(repo, "add", "third_party_drop/copied.c")
            report = prov.audit_source_provenance(repo)
            self.assertEqual(report["uninventoried_count"], 1)
            self.assertIn("third_party_drop/copied.c", report["uninventoried_files"])
            self.assertEqual(report["rc7_status"], "NO-GO")
            self.assertEqual(prov.evaluate_exit_code(report), 1)

    def test_flags_unexpected_spdx_license_in_clean_room_zone(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_minimal_repo(Path(tmp))
            (repo / "tools" / "foreign.py").write_text(
                "# SPDX-License-Identifier: AGPL-3.0-only\nprint('hi')\n",
                encoding="utf-8",
            )
            _git(repo, "add", "tools/foreign.py")
            report = prov.audit_source_provenance(repo)
            self.assertEqual(report["spdx_unexpected_total"], 1)
            self.assertEqual(report["spdx_unexpected_files"][0]["spdx"], "AGPL-3.0-only")
            self.assertEqual(prov.evaluate_exit_code(report), 1)

    def test_flags_malformed_spdx_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_minimal_repo(Path(tmp))
            (repo / "tools" / "typo.py").write_text(
                "# SPDX-License-Identifier: LicenseRef-MITNC-1.0.\n",
                encoding="utf-8",
            )
            _git(repo, "add", "tools/typo.py")
            report = prov.audit_source_provenance(repo)
            self.assertEqual(report["spdx_malformed_total"], 1)
            self.assertEqual(report["spdx_malformed_files"][0]["raw_tag"], "LicenseRef-MITNC-1.0.")
            self.assertEqual(prov.evaluate_exit_code(report), 0)
            self.assertEqual(prov.evaluate_exit_code(report, strict_spdx=True), 1)

    def test_flags_undocumented_vendor_gitlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_minimal_repo(Path(tmp))
            # Register a synthetic gitlink mode 160000 in the index without needing a network clone.
            _git(
                repo,
                "update-index",
                "--add",
                "--cacheinfo",
                "160000,deadbeefdeadbeefdeadbeefdeadbeefdeadbeef,vendor/unlisted-lib",
            )
            report = prov.audit_source_provenance(repo)
            self.assertEqual(report["vendor_gitlinks_count"], 1)
            self.assertEqual(len(report["undocumented_vendor_gitlinks"]), 1)
            self.assertEqual(report["undocumented_vendor_gitlinks"][0]["path"], "vendor/unlisted-lib")
            self.assertEqual(prov.evaluate_exit_code(report), 1)

    def test_cli_writes_json_report_to_out_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_minimal_repo(Path(tmp))
            out_file = Path(tmp) / "out" / "prov.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = prov.main(["--repo", str(repo), "--out", str(out_file)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_file.is_file())
            data = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(data["rc7_status"], "READY")


if __name__ == "__main__":
    unittest.main()
