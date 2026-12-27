"""Unit tests for tools/backup_local_originals.py (stdlib unittest).

SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_backup_mod():
    path = ROOT / "tools" / "backup_local_originals.py"
    spec = importlib.util.spec_from_file_location("backup_local_originals", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bak = _load_backup_mod()


def _init_temp_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)

    def run_git(*args: str) -> None:
        subprocess.run(
            ["git", *args],
            cwd=repo,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    run_git("init", "-b", "master")
    run_git("config", "user.name", "Test User")
    run_git("config", "user.email", "tester@example.invalid")

    (repo / ".gitignore").write_text(
        "\n".join([
            "__pycache__/",
            "*.pyc",
            ".pytest_cache/",
            ".tooling/",
            "build/",
            "firmware/**/build/",
            "firmware/flipper_app/dist/",
            "firmware/flipper_app/.sconsign*",
            "firmware/flipper_app/.vscode/compile_commands.json",
            "experiments/**/*.log",
            "learning/**/*.ndjson",
            "private/",
            "pentest/**/*.pcap",
            "out/",
            "tmp/",
            "**/wifi_profiles.txt",
        ]) + "\n",
        encoding="utf-8",
    )
    (repo / "README.md").write_text("# Sample Repo\n", encoding="utf-8")
    run_git("add", ".gitignore", "README.md")
    run_git("commit", "-m", "Initial commit")


class TestBackupLocalOriginals(unittest.TestCase):
    def test_inventory_backup_verify_and_clean_restore_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            _init_temp_repo(repo)

            # Create ignored & untracked original research/config files (MUST be archived)
            originals = {
                "experiments/run1/session_1.log": b"raw uart log payload\n\x00\x01\xff",
                "learning/notes/raw_capture.ndjson": b'{"type":"ap","rssi":-52}\n',
                "private/recovered-history/config.txt": b"archived local config\n",
                "pentest/lab/sample.pcap": b"\xd4\xc3\xb2\xa1synthetic_pcap_bytes",
                "out/legacy_2026.log": b"legacy scratch log\n",
                "tmp/runs/2026-12/soak.jsonl": b'{"cycle":1}\n',
                "experiments/flipper_sd/wifi_profiles.txt": b"1|TestLab|SyntheticOnly123\n",
                "untracked_notes.txt": b"fresh untracked note\n",
            }
            for rel, data in originals.items():
                fp = repo / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_bytes(data)

            # Create pure regenerable caches/builds (MUST be excluded)
            caches = [
                "tools/__pycache__/mod.cpython-313.pyc",
                ".pytest_cache/README.md",
                ".tooling/arduino-data/huge_sdk.bin",
                "build/output.o",
                "firmware/esp32_firmware/rf_benchmark/build/fw.elf",
                "firmware/flipper_app/dist/app.fap",
                "firmware/flipper_app/.sconsign.dblite",
                "firmware/flipper_app/.vscode/compile_commands.json",
                "experiments/run1/Thumbs.db",
            ]
            for rel in caches:
                fp = repo / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_bytes(b"cache")

            # Create a clean nested git repo (MUST be listed in excluded_nested_repos, not archived)
            nested = repo / "firmware" / "esp32_firmware" / "NestedTool"
            _init_temp_repo(nested)
            # Mark nested repo ignored in parent .gitignore
            (repo / ".gitignore").write_text(
                (repo / ".gitignore").read_text(encoding="utf-8") + "firmware/esp32_firmware/NestedTool/\n",
                encoding="utf-8",
            )

            # 1. Inventory
            inv = bak.collect_local_originals(repo)
            archived_paths = {row["path"] for row in inv["files"]}
            self.assertEqual(archived_paths, set(originals.keys()))
            self.assertEqual(inv["included_count"], len(originals))
            self.assertEqual(inv["excluded_summary"]["total_files"], len(caches))
            self.assertEqual(len(inv["excluded_nested_repos"]), 1)
            self.assertEqual(inv["excluded_nested_repos"][0]["path"], "firmware/esp32_firmware/NestedTool")
            self.assertTrue(inv["excluded_nested_repos"][0]["clean"])

            # 2. Backup outside repo
            out_dir = tmp_path / "backups"
            archive_zip = out_dir / "originals_test.zip"
            manifest_json = out_dir / "originals_test.manifest.json"
            sha_file = out_dir / "originals_test.sha256"

            res_bak = bak.create_backup(repo, archive_zip)
            self.assertEqual(res_bak["file_count"], len(originals))
            self.assertTrue(archive_zip.is_file())
            self.assertTrue(manifest_json.is_file())
            self.assertTrue(sha_file.is_file())

            # Safety guarantee: raw secret content never written into manifest JSON
            manifest_raw = manifest_json.read_text(encoding="utf-8")
            self.assertNotIn("SyntheticOnly123", manifest_raw)
            manifest = json.loads(manifest_raw)
            self.assertTrue(manifest["verified"])
            self.assertEqual(manifest["file_count"], len(originals))

            # 3. Verify archive + sidecar + source parity
            res_ver = bak.verify_archive(archive_zip, compare_source=repo)
            self.assertTrue(res_ver["verified"])
            self.assertEqual(res_ver["file_count_verified"], len(originals))
            self.assertEqual(res_ver["source_files_checked"], len(originals))
            self.assertEqual(res_ver["mismatch_count"], 0)

            # 4. Restore-verify into clean temp dir with cleanup=True
            restore_dir = out_dir / "restore_test"
            receipt_path = out_dir / "restore_receipt.json"
            rc = bak.main([
                "restore-verify",
                "--archive", str(archive_zip),
                "--restore-dir", str(restore_dir),
                "--compare-source", str(repo),
                "--cleanup",
                "--receipt-out", str(receipt_path),
            ])
            self.assertEqual(rc, 0)
            self.assertFalse(restore_dir.exists(), "temp restore dir must be cleanly removed")
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            self.assertTrue(receipt["verified"])
            self.assertEqual(receipt["extracted_file_count"], len(originals))
            self.assertEqual(receipt["restored_disk_file_count"], len(originals))
            self.assertEqual(receipt["source_files_verified"], len(originals))
            self.assertEqual(receipt["mismatch_count"], 0)
            self.assertTrue(receipt["cleanup_completed"])

    def test_rejects_in_repo_destination_and_tampered_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            _init_temp_repo(repo)
            (repo / "private").mkdir()
            (repo / "private" / "data.bin").write_bytes(b"important research data")

            # Must refuse writing archive inside the source repo
            with self.assertRaises(ValueError):
                bak.create_backup(repo, repo / "private" / "bad.zip")

            # Create valid backup outside repo
            archive_zip = tmp_path / "ext" / "ok.zip"
            bak.create_backup(repo, archive_zip)

            # Mutating source file must be caught by compare_source verification
            (repo / "private" / "data.bin").write_bytes(b"mutated data")
            res_mismatch = bak.verify_archive(archive_zip, compare_source=repo)
            self.assertFalse(res_mismatch["verified"])
            self.assertEqual(res_mismatch["mismatch_count"], 1)
            self.assertEqual(res_mismatch["mismatches"][0]["error"], "source_parity_mismatch")

            # Tampering archive bytes must be caught by manifest/sidecar SHA-256 check
            archive_zip.write_bytes(archive_zip.read_bytes() + b"corrupt")
            with self.assertRaises(RuntimeError):
                bak.verify_archive(archive_zip)

    def test_restore_rejects_zip_slip_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bad_zip = tmp_path / "evil.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escape.txt", b"escaped")
            sz, dig = bak.sha256_file(bad_zip)
            manifest = {
                "schema_version": bak.SCHEMA_VERSION,
                "verified": True,
                "source_head": "deadbeef",
                "archive_name": bad_zip.name,
                "archive_size_bytes": sz,
                "archive_sha256": dig,
                "file_count": 1,
                "total_uncompressed_bytes": 7,
                "files": [{"path": "../escape.txt", "size": 7, "sha256": "0" * 64}],
            }
            bad_zip.with_suffix(".manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(ValueError):
                bak.restore_and_verify(bad_zip, tmp_path / "out", cleanup=True)


if __name__ == "__main__":
    unittest.main()
