# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Synthetic repository only: no access to real evidence or remote services."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "preserve_private_evidence.py"
spec = importlib.util.spec_from_file_location("preserve_private_evidence", SCRIPT)
preserve = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(preserve)


@unittest.skipUnless(shutil.which("git"), "requires local Git")
class PreservePrivateEvidenceTests(unittest.TestCase):
    def test_backup_restore_and_old_history(self):
        with tempfile.TemporaryDirectory() as root:
            top = Path(root).resolve()
            repo = top / "repo"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(
                    ["git", "-C", str(repo), *args], stderr=subprocess.STDOUT
                ).decode().strip()
            def put(rel, data):
                p = repo / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
            git("init", "-b", "master")
            git("config", "user.email", "test@example.invalid")
            git("config", "user.name", "Synthetic Test")
            put(".gitignore", b"/private/\n*.log\n**/wifi_profiles.txt\n")
            put("experiments/deleted-earlier.log", b"synthetic historical evidence")
            put("experiments/live.log", b"synthetic current evidence")
            put("experiments/wifi_profiles.txt", b"1|Fictional|test-only\n")
            put("report.md", b"synthetic original report")
            git("add", "-f", ".gitignore", "experiments/deleted-earlier.log", "experiments/live.log",
                "experiments/wifi_profiles.txt", "report.md")
            git("commit", "-m", "synthetic initial data")
            old = git("rev-parse", "HEAD")
            git("rm", "experiments/deleted-earlier.log", "experiments/wifi_profiles.txt")
            put("report.md", b"synthetic public derivative")
            git("add", "report.md")
            git("commit", "-m", "synthetic first cleanup")
            put("learning/local.log", b"local-only measurement")
            put("private/notes/diary.md", b"local-only notes")
            archive = top / "protected-local-backup"
            preserve.backup(repo, archive, [])
            self.assertTrue(preserve.read_manifest(archive)["verified"])
            self.assertEqual((archive / "worktree/private/notes/diary.md").read_bytes(), b"local-only notes")
            git("rm", "experiments/live.log")
            git("commit", "-m", "synthetic second cleanup")
            preserve.restore_raw(repo, archive)
            self.assertEqual((repo / "experiments/live.log").read_bytes(), b"synthetic current evidence")
            self.assertEqual((repo / "learning/local.log").read_bytes(), b"local-only measurement")
            preserve.recover_history(repo, archive, True)
            self.assertEqual((repo / "experiments/deleted-earlier.log").read_bytes(), b"synthetic historical evidence")
            self.assertTrue((repo / "private/recovered-history/experiments/wifi_profiles.txt").is_file())
            self.assertFalse((repo / "experiments/wifi_profiles.txt").exists())
            preserve.recover_file(repo, archive, old, "report.md")
            self.assertEqual((repo / "private/recovered" / old / "report.md").read_bytes(),
                             b"synthetic original report")
            self.assertEqual((repo / "report.md").read_bytes(), b"synthetic public derivative")
            self.assertEqual(git("status", "--porcelain"), "")
            with self.assertRaises((RuntimeError, ValueError)):
                preserve.recover_file(repo, archive, old, "../outside")

    def test_classification(self):
        self.assertTrue(preserve.private_history_path("experiments/raw.log"))
        self.assertTrue(preserve.private_history_path("experiments/wifi_profiles.txt"))
        self.assertTrue(preserve.private_history_path(".workbuddy-ai/memory/sample.md"))
        self.assertTrue(preserve.private_history_path(".agents/memory/sample.md"))
        self.assertFalse(preserve.private_history_path(".agents/skills/build-firmware/SKILL.md"))
        self.assertTrue(preserve.private_history_path("private/notes/local.md"))
        self.assertFalse(preserve.raw_restore_path("experiments/wifi_profiles.txt"))
        self.assertFalse(preserve.raw_restore_path("experiments/active_targets.txt"))
        self.assertFalse(preserve.private_history_path("tests/fixtures/sample.log"))


if __name__ == "__main__":
    unittest.main()
