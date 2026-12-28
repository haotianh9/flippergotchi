# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for tools/clean_workspace.py using a temp git repo."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import clean_workspace as cw  # noqa: E402


def _make_temp_repo(base: Path) -> Path:
    repo = base / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)

    # Tracked files (must never be touched).
    tracked = repo / "tools" / "keep.py"
    tracked.parent.mkdir(parents=True)
    tracked.write_text("# tracked\n", encoding="utf-8")

    # Protected directories containing empty subdirs and __pycache__.
    for prot in (
        "vendor/sub/empty_dir",
        "private/local_archive/empty_dir",
        "private/local_archive/__pycache__",
        "tmp/esp_flasher/empty_dir",
        "release/esp_flasher/empty_dir",
        "experiments/device_archive/empty_dir",
        "experiments/session_1/flippergotchi/raw_frames",
        "firmware/esp32_firmware/ESP32Marauder/.git/refs/tags",
        "vendor/sub/__pycache__",
    ):
        (repo / prot).mkdir(parents=True)

    # Tracked file inside a __pycache__ dir (defensive guard check).
    tracked_pc = repo / "docs" / "__pycache__" / "keep.pyc"
    tracked_pc.parent.mkdir(parents=True)
    tracked_pc.write_bytes(b"tracked")

    # Legitimate cleanup targets.
    pc = repo / "tools" / "__pycache__"
    pc.mkdir(parents=True)
    (pc / "mod.cpython-313.pyc").write_bytes(b"1234")
    empty = repo / "scratch_empty_probe"
    empty.mkdir(parents=True)

    subprocess.run(["git", "-C", str(repo), "add", "tools/keep.py", "docs/__pycache__/keep.pyc"], check=True)
    return repo


class TestCleanWorkspace(unittest.TestCase):
    def test_dry_run_makes_no_changes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_temp_repo(Path(td))
            scan = cw.scan_workspace(repo)
            self.assertEqual(scan["pycache_dirs"], ["tools/__pycache__"])
            self.assertEqual(scan["empty_untracked_dirs"], ["scratch_empty_probe"])
            self.assertTrue((repo / "tools" / "__pycache__").exists())
            self.assertTrue((repo / "scratch_empty_probe").exists())

            rc = cw.main(["--root", str(repo), "--dry-run"])
            self.assertEqual(rc, 0)
            self.assertTrue((repo / "tools" / "__pycache__").exists())
            self.assertTrue((repo / "scratch_empty_probe").exists())

    def test_apply_removes_only_safe_targets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_temp_repo(Path(td))
            rc = cw.main(["--root", str(repo), "--apply"])
            self.assertEqual(rc, 0)

            self.assertFalse((repo / "tools" / "__pycache__").exists())
            self.assertFalse((repo / "scratch_empty_probe").exists())

            # Tracked files & protected dirs stay intact.
            self.assertTrue((repo / "tools" / "keep.py").exists())
            self.assertTrue((repo / "docs" / "__pycache__" / "keep.pyc").exists())
            self.assertTrue((repo / "vendor" / "sub" / "empty_dir").exists())
            self.assertTrue((repo / "vendor" / "sub" / "__pycache__").exists())
            self.assertTrue((repo / "private" / "local_archive" / "empty_dir").exists())
            self.assertTrue((repo / "private" / "local_archive" / "__pycache__").exists())
            self.assertTrue((repo / "tmp" / "esp_flasher" / "empty_dir").exists())
            self.assertTrue((repo / "release" / "esp_flasher" / "empty_dir").exists())
            self.assertTrue((repo / "experiments" / "device_archive" / "empty_dir").exists())
            self.assertTrue((repo / "experiments" / "session_1" / "flippergotchi" / "raw_frames").exists())
            self.assertTrue((repo / "firmware" / "esp32_firmware" / "ESP32Marauder" / ".git" / "refs" / "tags").exists())


if __name__ == "__main__":
    unittest.main()
