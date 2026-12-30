# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = ROOT / "tools" / "audit_public_release.py"
spec = importlib.util.spec_from_file_location("audit_public_release", SCRIPT)
audit = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(audit)

RELEASE_PRIVACY_SCRIPT = ROOT / "tools" / "audit_release_privacy.py"
rp_spec = importlib.util.spec_from_file_location("audit_release_privacy", RELEASE_PRIVACY_SCRIPT)
release_privacy = importlib.util.module_from_spec(rp_spec)
assert rp_spec.loader is not None
rp_spec.loader.exec_module(release_privacy)


class PublicationPrivacyTests(unittest.TestCase):
    def test_profile_source_is_not_secret_file(self):
        for suffix in (".c", ".h"):
            self.assertIsNone(audit.path_category("firmware/services/wifi_profiles" + suffix))
        self.assertEqual(audit.path_category("config/wifi_profiles.txt"), "secret_file_candidate")

    def test_raw_and_memory_paths(self):
        self.assertEqual(audit.path_category("experiments/example/run.log"), "raw_evidence")
        self.assertEqual(audit.path_category("learning/example/raw.ndjson"), "raw_evidence")
        self.assertEqual(audit.path_category(".workbuddy-ai/memory/example.md"), "private_agent_record")
        self.assertEqual(audit.path_category(".agents/memory/example.md"), "private_agent_record")
        self.assertIsNone(audit.path_category(".agents/skills/build-firmware/SKILL.md"))
        self.assertIsNone(audit.path_category("tests/fixtures/minimal_run/logs/session_901.log"))
        self.assertIsNone(audit.path_category(audit.SYNTHETIC))
        self.assertEqual(audit.path_category("learning/example/start_debug.txt"), "private_debug_or_config")
        self.assertEqual(audit.path_category("experiments/example/active_targets.txt"), "private_debug_or_config")
        self.assertEqual(audit.path_category("out/old.log"), "private_scratch_or_build")
        self.assertEqual(audit.path_category("private/reports/original.json"), "private_local_archive")

    def test_correlated_private_values(self):
        values, macs, configured, credentials = audit.private_values([("experiments/example/active_targets.txt", b"primary_ssid=DemoPrivateExample\nprimary_bssid=02:11:22:33:44:55\n"), ("experiments/example/wifi_profiles.txt", b"1|FictionalNetwork|synthetic-test-secret\n")])
        self.assertIn("historical_configured_target_match", audit.correlated_flags("DemoPrivateExample", values, macs, configured, credentials))
        self.assertIn("historical_capture_mac_match", audit.correlated_flags("02:11:22:33:44:55", values, macs))
        self.assertIn("historical_plaintext_profile_credential_match", audit.correlated_flags("synthetic-test-secret", values, macs, configured, credentials))
        self.assertEqual(audit.correlated_flags("unrelated field", values, macs), [])

    def test_pattern_detector_returns_only_categories(self):
        sample = "BSSID: " + ":".join(["02", "00", "00", "00", "00", "01"])
        flags = audit.matches(sample)
        self.assertIn("mac_like", flags)
        self.assertIn("network_identifier_label", flags)
        self.assertTrue(all(x in audit.PATTERNS for x in flags))

    def test_nul_path_list(self):
        self.assertEqual(audit.paths_from(b"\nexperiments/a.log\0\0src/a.c\0"), ["experiments/a.log", "src/a.c"])


class MultiBranchPrivacyAuditTests(unittest.TestCase):
    def _run_git(self, cwd: Path, *args: str) -> str:
        res = subprocess.run(
            ["git", *args],
            cwd=cwd,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        return res.stdout.strip()

    def test_multibranch_refs_audit_on_working_and_bare_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            repo.mkdir()
            self._run_git(repo, "init", "-b", "master")
            self._run_git(repo, "config", "user.name", "Release Tester")
            self._run_git(repo, "config", "user.email", "tester@users.noreply.github.com")

            # Base commit tagged v1.0.0-alpha.1
            (repo / "README.md").write_text("# Demo\nDoc MAC 02:00:00:00:00:01\n", encoding="utf-8")
            self._run_git(repo, "add", "README.md")
            self._run_git(repo, "commit", "-m", "release(v1.0.0-alpha.1): baseline")
            self._run_git(repo, "tag", "-a", "v1.0.0-alpha.1", "-m", "Alpha 1")

            # Advance master with clean hardware asset
            (repo / "hardware").mkdir()
            (repo / "hardware" / "enclosure.md").write_text("# Enclosure\n", encoding="utf-8")
            self._run_git(repo, "add", "hardware/enclosure.md")
            self._run_git(repo, "commit", "-m", "feat(hardware): add enclosure docs")

            # Branch develop from v1.0.0-alpha.1, add feature, merge master
            self._run_git(repo, "checkout", "-b", "develop", "v1.0.0-alpha.1")
            (repo / "feature.md").write_text("# Feature\n", encoding="utf-8")
            self._run_git(repo, "add", "feature.md")
            self._run_git(repo, "commit", "-m", "feat(dev): add sprint feature")
            self._run_git(repo, "merge", "--no-ff", "master", "-m", "merge(hardware): sync master")

            # Create an unrelated leaky branch that must NOT taint scoped canonical refs
            self._run_git(repo, "checkout", "-b", "leaky-scratch", "v1.0.0-alpha.1")
            (repo / "leak.md").write_text("Real MAC 3c:22:fb:11:22:33\n", encoding="utf-8")
            self._run_git(repo, "add", "leak.md")
            self._run_git(repo, "commit", "-m", "temp leak on scratch branch")
            self._run_git(repo, "checkout", "develop")

            canonical_refs = [
                "refs/heads/master",
                "refs/heads/develop",
                "refs/tags/v1.0.0-alpha.1",
            ]
            clean_report = release_privacy.audit_repository(
                repo,
                include_history=True,
                refs=canonical_refs,
            )
            self.assertEqual(clean_report["go_no_go"], "CANDIDATE-CLEAN")
            self.assertEqual(clean_report["refs_audit"]["refs_checked"], canonical_refs)
            self.assertEqual(clean_report["refs_audit"]["total_path_candidates"], 0)
            self.assertEqual(clean_report["refs_audit"]["total_true_sensitive"], 0)
            self.assertEqual(clean_report["refs_audit"]["total_metadata_true_sensitive"], 0)
            self.assertEqual(clean_report["git_history"]["audited_refs"], canonical_refs)

            # Including leaky-scratch in --refs MUST fail closed
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_dirty = release_privacy.main([
                    "--root", str(repo),
                    "--refs", "refs/heads/master", "refs/heads/leaky-scratch",
                    "--fail-on-current-sensitive",
                ])
            self.assertEqual(rc_dirty, 1)
            dirty_summary = json.loads(buf.getvalue())
            self.assertEqual(dirty_summary["refs_audit"]["total_true_sensitive"], 1)

            # Verify bare mirror support with exact tree OID parity across canonical refs
            bare = tmp_path / "mirror.git"
            self._run_git(tmp_path, "clone", "--bare", str(repo), str(bare))
            self._run_git(bare, "update-ref", "-d", "refs/heads/leaky-scratch")
            bare_buf = io.StringIO()
            with redirect_stdout(bare_buf):
                rc_bare = release_privacy.main([
                    "--root", str(bare),
                    "--refs", *canonical_refs,
                    "--history",
                    "--fail-on-any-sensitive",
                ])
            self.assertEqual(rc_bare, 0)
            bare_summary = json.loads(bare_buf.getvalue())
            self.assertEqual(bare_summary["go_no_go"], "CANDIDATE-CLEAN")
            for ref in canonical_refs:
                self.assertEqual(
                    bare_summary["refs_audit"]["per_ref"][ref]["tree"],
                    clean_report["refs_audit"]["refs"][ref]["tree"],
                )

            # Unknown ref must raise cleanly
            with self.assertRaises(RuntimeError):
                release_privacy.audit_repository(repo, refs=["refs/heads/does-not-exist"])

    def test_publication_privacy_runbook_covers_multibranch_refs(self):
        doc_path = ROOT / "docs" / "publication_privacy.md"
        text = doc_path.read_text(encoding="utf-8")
        for token in (
            "refs/heads/master",
            "refs/heads/develop",
            "refs/tags/v1.0.0-alpha.1",
            "flippergotchi_multibranch_backup_2026-12-30.bundle",
            "git-filter-repo",
            "merge-base --is-ancestor",
        ):
            self.assertIn(token, text, f"docs/publication_privacy.md missing multi-branch runbook token: {token}")


if __name__ == "__main__":
    unittest.main()
