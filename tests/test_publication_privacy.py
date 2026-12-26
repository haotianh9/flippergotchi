from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "audit_public_release.py"
spec = importlib.util.spec_from_file_location("audit_public_release", SCRIPT)
audit = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(audit)


class PublicationPrivacyTests(unittest.TestCase):
    def test_profile_source_is_not_secret_file(self):
        for suffix in (".c", ".h"):
            self.assertIsNone(audit.path_category("firmware/services/wifi_profiles" + suffix))
        self.assertEqual(audit.path_category("config/wifi_profiles.txt"), "secret_file_candidate")

    def test_raw_and_memory_paths(self):
        self.assertEqual(audit.path_category("experiments/example/run.log"), "raw_evidence")
        self.assertEqual(audit.path_category("learning/example/raw.ndjson"), "raw_evidence")
        self.assertEqual(audit.path_category(".workbuddy-ai/memory/example.md"), "private_agent_record")
        self.assertIsNone(audit.path_category("tests/fixtures/minimal_run/logs/session_901.log"))
        self.assertIsNone(audit.path_category(audit.SYNTHETIC))

    def test_pattern_detector_returns_only_categories(self):
        sample = "BSSID: " + ":".join(["02", "00", "00", "00", "00", "01"])
        flags = audit.matches(sample)
        self.assertIn("mac_like", flags)
        self.assertIn("network_identifier_label", flags)
        self.assertTrue(all(x in audit.PATTERNS for x in flags))

    def test_nul_path_list(self):
        self.assertEqual(audit.paths_from(b"\nexperiments/a.log\0\0src/a.c\0"), ["experiments/a.log", "src/a.c"])


if __name__ == "__main__":
    unittest.main()
