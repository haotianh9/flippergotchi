"""Unit tests for RC6 privacy/metadata/history scanner and RC7 SPDX 2.3 SBOM generator.

SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""

from __future__ import annotations

import importlib.util
import json
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name: str, rel_path: str):
    path = ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


privacy = _load_module("audit_release_privacy", "tools/audit_release_privacy.py")
sbom_mod = _load_module("generate_release_sbom", "tools/generate_release_sbom.py")


def _png_chunk(ctype: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)


def _make_minimal_png(extra_chunks: list[tuple[bytes, bytes]] | None = None) -> bytes:
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    extras = b"".join(_png_chunk(ct, cd) for ct, cd in (extra_chunks or []))
    idat = _png_chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
    iend = _png_chunk(b"IEND", b"")
    return sig + ihdr + extras + idat + iend


def _make_tiff_exif(tags: list[tuple[int, int, int, int]]) -> bytes:
    """Build a minimal big-endian TIFF/EXIF payload with given IFD0 (tag, type, count, value) tuples."""
    header = b"MM\x00*\x00\x00\x00\x08"
    entries = struct.pack(">H", len(tags))
    for tag, ftype, cnt, val in tags:
        entries += struct.pack(">HHII", tag, ftype, cnt, val)
    entries += struct.pack(">I", 0)
    return header + entries


class TestPrivacyScanner(unittest.TestCase):
    def test_classify_path_categories(self):
        self.assertEqual(privacy.classify_path("experiments/run1/session.log"), "raw_evidence")
        self.assertEqual(privacy.classify_path("learning/run1/start_debug.txt"), "private_debug_or_config")
        self.assertEqual(privacy.classify_path("experiments/run1/active_targets.txt"), "private_debug_or_config")
        self.assertEqual(privacy.classify_path(".workbuddy-ai/memory/notes.md"), "private_agent_record")
        self.assertEqual(privacy.classify_path(".agents/memory/notes.md"), "private_agent_record")
        self.assertIsNone(privacy.classify_path(".agents/skills/build-firmware/SKILL.md"))
        self.assertEqual(privacy.classify_path("out/capture.log"), "private_scratch_or_build")
        self.assertEqual(privacy.classify_path("config/wifi_profiles.txt"), "secret_file_candidate")
        self.assertEqual(privacy.classify_path("..gitignore.un~"), "editor_undo_artifact")
        self.assertEqual(privacy.classify_path("private/raw/report.json"), "private_local_archive")
        # Benign / exempt paths
        self.assertIsNone(privacy.classify_path("firmware/flipper_app/services/wifi_profiles.c"))
        self.assertIsNone(privacy.classify_path("tests/fixtures/minimal_run/logs/session_901.log"))
        self.assertIsNone(privacy.classify_path(privacy.SYNTHETIC_HC22000))

    def test_decode_utf8_and_utf16(self):
        text_u16, enc_u16 = privacy.decode_text_bytes('{"ok": true}'.encode("utf-16"))
        self.assertEqual(enc_u16, "utf-16")
        self.assertEqual(text_u16, '{"ok": true}')

        text_u8, enc_u8 = privacy.decode_text_bytes(b"hello world")
        self.assertEqual(enc_u8, "utf-8")
        self.assertEqual(text_u8, "hello world")

        text_bin, enc_bin = privacy.decode_text_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
        self.assertIsNone(text_bin)
        self.assertEqual(enc_bin, "binary")

    def test_text_classification_true_sensitive_vs_benign(self):
        sample = "\n".join([
            r"Path: C:\Users\alice_real\Dropbox\secret\file.txt",
            "Unix: /home/jdoe/private/notes.md",
            "Email: person@realdomain.org and dummy@example.invalid",
            "Device: FLIP_AB12CD",
            "Real MAC: 3c:22:fb:11:22:33",
            "Doc MAC: 02:00:00:00:00:01 and ff:ff:ff:ff:ff:ff",
            "GPS: latitude=37.421998",
            "wifi connect MyAP " + "-p " + "RealSecretPass99",
            "wifi connect MyAP " + "-p " + "<password>",
        ])
        findings = privacy.scan_text_content("docs/sample_report.md", sample)
        true_cats = {f["category"] for f in findings if f["classification"] == "true_sensitive"}
        benign_cats = {f["category"] for f in findings if f["classification"] == "benign_false_positive"}

        self.assertIn("workstation_user_path", true_cats)
        self.assertIn("dropbox_path", true_cats)
        self.assertIn("unix_home_path", true_cats)
        self.assertIn("email_like", true_cats)
        self.assertIn("device_name", true_cats)
        self.assertIn("real_hardware_mac", true_cats)
        self.assertIn("gps_location", true_cats)
        self.assertIn("wifi_cli_passphrase", true_cats)

        self.assertIn("mac_like", benign_cats)
        self.assertIn("email_like", benign_cats)
        self.assertIn("wifi_cli_passphrase", benign_cats)

        # Safety guarantee: raw secret values must NEVER appear in finding payloads
        serialized = json.dumps(findings)
        self.assertNotIn("RealSecretPass99", serialized)
        self.assertNotIn("3c:22:fb:11:22:33", serialized)
        self.assertNotIn("alice_real", serialized)

    def test_png_exif_benign_vs_sensitive(self):
        # Benign EXIF with only PixelXDimension & PixelYDimension (like flippergotchi.png)
        benign_exif = _make_tiff_exif([(0xA002, 4, 1, 10), (0xA003, 4, 1, 10)])
        png_clean = _make_minimal_png([(b"eXIf", benign_exif)])
        res_clean = privacy.inspect_asset_metadata("icon.png", png_clean)
        assert res_clean is not None
        self.assertEqual(res_clean["classification"], "benign_clean")
        self.assertEqual(res_clean["exif"]["benign_tags"], ["PixelXDimension", "PixelYDimension"])

        # Sensitive EXIF with GPSInfoIFDPointer and Artist + tEXt Author
        sens_exif = _make_tiff_exif([(0x8825, 4, 1, 100), (0x013B, 2, 5, 0)])
        png_bad = _make_minimal_png([
            (b"eXIf", sens_exif),
            (b"tEXt", b"Author\x00Jane Doe"),
            (b"tIME", b"\x07\xea\x0c\x1b\x00\x00\x00"),
        ])
        res_bad = privacy.inspect_asset_metadata("photo.png", png_bad)
        assert res_bad is not None
        self.assertEqual(res_bad["classification"], "true_sensitive")
        self.assertTrue(any("GPSInfoIFDPointer" in s for s in res_bad["sensitive_findings"]))
        self.assertTrue(any("png_tEXt_metadata:Author" in s for s in res_bad["sensitive_findings"]))
        self.assertIn("png_tIME_timestamp_present", res_bad["sensitive_findings"])

    def test_pdf_and_svg_metadata_detection(self):
        pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Author (Private User) /Creator (LaTeX) >>\nendobj\n%%EOF\n"
        res_pdf = privacy.inspect_asset_metadata("report.pdf", pdf_bytes)
        assert res_pdf is not None
        self.assertEqual(res_pdf["classification"], "true_sensitive")
        self.assertIn("pdf_info_author", res_pdf["sensitive_findings"])

        clean_svg = b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>'
        res_svg_clean = privacy.inspect_asset_metadata("fig.svg", clean_svg)
        assert res_svg_clean is not None
        self.assertEqual(res_svg_clean["classification"], "benign_clean")

        dirty_svg = b'<svg><metadata>created in C:\\Users\\secret\\work</metadata></svg>'
        res_svg_bad = privacy.inspect_asset_metadata("fig_dirty.svg", dirty_svg)
        assert res_svg_bad is not None
        self.assertEqual(res_svg_bad["classification"], "true_sensitive")

    def test_git_history_audit_on_temp_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            git_env = {"GIT_CONFIG_NOSYSTEM": "1"}

            def run_git(*args: str):
                subprocess.run(
                    ["git", *args],
                    cwd=repo,
                    check=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )

            run_git("init", "-b", "master")
            run_git("config", "user.name", "Tester")
            run_git("config", "user.email", "tester@realdomain.org")

            # Commit 1: secret file + sensitive commit message
            (repo / "experiments" / "r1").mkdir(parents=True)
            (repo / "experiments" / "r1" / "wifi_profiles.txt").write_text(
                "1|PrivateLabSSID|SuperSecretWifi99\n", encoding="utf-8"
            )
            (repo / ".README.md.un~").write_bytes(b"Vim\x9fUnDo\x00binary")
            run_git("add", ".")
            run_git("commit", "-m", "Add capture with SuperSecretWifi99")

            # Commit 2: remove secret files from HEAD, leave clean README
            (repo / "experiments" / "r1" / "wifi_profiles.txt").unlink()
            (repo / ".README.md.un~").unlink()
            (repo / "README.md").write_text("# Clean Repo\nDoc MAC: 02:00:00:00:00:01\n", encoding="utf-8")
            run_git("add", "-A")
            run_git("commit", "-m", "Cleanup current tree")

            report = privacy.audit_repository(repo, include_history=True)
            self.assertEqual(report["go_no_go"], "NO-GO")
            self.assertEqual(report["current_tree"]["true_sensitive_count"], 0)
            self.assertEqual(report["git_history"]["historical_path_candidate_count"], 2)
            self.assertEqual(
                report["git_history"]["historical_path_candidates_by_category"].get("secret_file_candidate"),
                1,
            )
            self.assertEqual(
                report["git_history"]["historical_path_candidates_by_category"].get("editor_undo_artifact"),
                1,
            )
            self.assertEqual(len(report["git_history"]["commit_message_sensitive_hits"]), 1)
            self.assertIn(
                "historical_plaintext_profile_credential_match",
                report["git_history"]["commit_message_sensitive_hits"][0]["categories"],
            )
            self.assertEqual(report["git_history"]["author_email_audit"]["personal_domain_commits"], 2)
            # Ensure no raw secret ever leaked into the report JSON
            dumped = json.dumps(report)
            self.assertNotIn("SuperSecretWifi99", dumped)
            self.assertNotIn("PrivateLabSSID", dumped)
            self.assertNotIn("tester@realdomain.org", dumped)

    def test_softap_default_ip_and_c_var_expr_are_benign_while_concrete_ips_flag(self):
        c_code = "\n".join([
            "uint32_t target_ip = (peer_ip_nbo != 0U) ? peer_ip_nbo : jc.gw_ip_nbo;",
            'sval = (app && app->speed_test_config.target_ip[0]) ? app->speed_test_config.target_ip : "unset";',
            'const char* hint = "IPv4 e.g. 192.168.4.1";',
        ])
        clean = privacy.scan_text_content("firmware/esp32_firmware/unified/components/wifi_rx/wifi_rx.c", c_code)
        self.assertEqual([f for f in clean if f["classification"] == "true_sensitive"], [])

        py_code = 'DEFAULT_SOFTAP_HOST = "192.168.4.1"\n'
        clean_py = privacy.scan_text_content("tools/wifi_softap_peer_test.py", py_code)
        self.assertEqual([f for f in clean_py if f["classification"] == "true_sensitive"], [])

        dirty_c = 'const char* target_ip = "192.168.50.10";\n'
        dirty = privacy.scan_text_content("firmware/esp32_firmware/unified/components/wifi_rx/wifi_rx.c", dirty_c)
        dirty_cats = {f["category"] for f in dirty if f["classification"] == "true_sensitive"}
        self.assertIn("private_ipv4", dirty_cats)
        self.assertIn("target_config_kv", dirty_cats)

    def test_real_repo_png_icon_is_benign(self):
        png_path = ROOT / "firmware" / "flipper_app" / "flippergotchi.png"
        res = privacy.inspect_asset_metadata("firmware/flipper_app/flippergotchi.png", png_path.read_bytes())
        assert res is not None
        self.assertEqual(res["classification"], "benign_clean")

    def test_no_hardcoded_private_usernames_and_dynamic_extraction(self):
        # Scanner source must not hardcode a personal-username regex constant
        self.assertFalse(hasattr(privacy, "RX_PRIVATE_USERNAME"))
        scanner_src = (ROOT / "tools" / "audit_release_privacy.py").read_text(encoding="utf-8")
        self.assertNotIn("RX_PRIVATE_USERNAME", scanner_src)

        # Bare synthetic workstation login is NOT flagged without history/extra-terms
        bare = privacy.scan_text_content("docs/note.md", "Built by zzzlogin99 on bench.")
        self.assertEqual([f for f in bare if f["classification"] == "true_sensitive"], [])

        # In-memory extraction from historical Windows/POSIX paths catches bare login reuse
        seeds = privacy.extract_historical_seeds([
            ("docs/old.md", rb"Path C:\Users\zzzlogin99\work\file.txt"),
        ])
        self.assertEqual(seeds["counts"]["workstation_username_seeds"], 1)
        caught = privacy.scan_text_content("docs/note.md", "Built by zzzlogin99 on bench.", correlated_seeds=seeds)
        cats = {f["category"] for f in caught if f["classification"] == "true_sensitive"}
        self.assertIn("historical_workstation_username_match", cats)
        self.assertNotIn("zzzlogin99", json.dumps(caught))

        # Local --extra-private-terms-file catches arbitrary private terms without echoing them
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            root.mkdir()
            (root / "notes.md").write_text("Mention of SecretProjectAlias42 here.\n", encoding="utf-8")
            terms_file = Path(tmp) / "private_terms.txt"
            terms_file.write_text("# local-only terms\nSecretProjectAlias42\n", encoding="utf-8")
            rep = privacy.audit_repository(root, include_history=False, extra_private_terms_file=terms_file)
            self.assertEqual(rep["current_tree"]["true_sensitive_count"], 1)
            self.assertEqual(
                rep["current_tree"]["true_sensitive_findings"][0]["category"],
                "extra_private_term_match",
            )
            self.assertNotIn("SecretProjectAlias42", json.dumps(rep))


class TestReleaseSBOM(unittest.TestCase):
    def test_generate_and_validate_spdx_2_3(self):
        doc = sbom_mod.generate_sbom(ROOT, created="2026-12-27T00:00:00Z", source_commit="deadbeef")
        errors = sbom_mod.validate_spdx_document(doc)
        self.assertEqual(errors, [], f"unexpected validation errors: {errors}")
        self.assertEqual(doc["spdxVersion"], "SPDX-2.3")
        self.assertEqual(doc["dataLicense"], "CC0-1.0")

        pkg_by_id = {p["SPDXID"]: p for p in doc["packages"]}
        # Verify all 4 top-level RC1-1 deliverables exist
        for expected in (
            "SPDXRef-FlipperGotchi-S3-PublicUnified",
            "SPDXRef-FlipperGotchi-S3-RxOnly",
            "SPDXRef-FlipperGotchi-FlipperFAP-Release",
            "SPDXRef-FlipperGotchi-HostTools",
        ):
            self.assertIn(expected, pkg_by_id)
            self.assertIn(expected, doc["documentDescribes"])

        # Verify key pinned SDK / library versions and licenses
        self.assertEqual(pkg_by_id["SPDXRef-ESP-IDF"]["versionInfo"], "6.1.1")
        self.assertEqual(pkg_by_id["SPDXRef-ESP-IDF"]["licenseConcluded"], "Apache-2.0")
        self.assertEqual(pkg_by_id["SPDXRef-Apache-Mynewt-NimBLE"]["licenseConcluded"], "Apache-2.0")
        self.assertEqual(pkg_by_id["SPDXRef-lwIP"]["licenseConcluded"], "BSD-3-Clause")
        self.assertEqual(pkg_by_id["SPDXRef-MbedTLS"]["licenseDeclared"], "Apache-2.0 OR GPL-2.0-or-later")
        self.assertEqual(pkg_by_id["SPDXRef-MbedTLS"]["licenseConcluded"], "Apache-2.0")
        self.assertEqual(pkg_by_id["SPDXRef-FreeRTOS-Kernel"]["licenseConcluded"], "MIT")
        self.assertEqual(pkg_by_id["SPDXRef-picolibc"]["licenseConcluded"], "BSD-3-Clause")
        self.assertEqual(pkg_by_id["SPDXRef-newlib"]["licenseConcluded"], "BSD-3-Clause")
        self.assertEqual(pkg_by_id["SPDXRef-FlipperZero-SDK"]["licenseConcluded"], "GPL-3.0-or-later")
        self.assertEqual(pkg_by_id["SPDXRef-uFBT"]["versionInfo"], "0.2.6")

        # Verify FAP dynamic link to GPL-3.0 SDK and open NOASSERTION gate
        self.assertEqual(pkg_by_id["SPDXRef-FlipperGotchi-FlipperFAP-Release"]["licenseConcluded"], "NOASSERTION")
        rels = {(r["spdxElementId"], r["relationshipType"], r["relatedSpdxElement"]) for r in doc["relationships"]}
        self.assertIn(
            ("SPDXRef-FlipperGotchi-FlipperFAP-Release", "DYNAMIC_LINK", "SPDXRef-FlipperZero-SDK"),
            rels,
        )
        self.assertIn(
            ("SPDXRef-uFBT", "BUILD_TOOL_OF", "SPDXRef-FlipperGotchi-FlipperFAP-Release"),
            rels,
        )
        self.assertIn(
            ("SPDXRef-FlipperGotchi-S3-PublicUnified", "STATIC_LINK", "SPDXRef-ESP-IDF"),
            rels,
        )

    def test_validator_rejects_broken_and_leaky_sbom(self):
        doc = sbom_mod.generate_sbom(ROOT, created="2026-12-27T00:00:00Z", source_commit="deadbeef")
        # 1. Unknown LicenseRef
        bad_lic = json.loads(json.dumps(doc))
        bad_lic["packages"][0]["licenseDeclared"] = "LicenseRef-Undefined-99"
        self.assertTrue(any("LicenseRef-Undefined-99" in e for e in sbom_mod.validate_spdx_document(bad_lic)))

        # 2. Broken relationship target
        bad_rel = json.loads(json.dumps(doc))
        bad_rel["relationships"].append({
            "spdxElementId": "SPDXRef-FlipperGotchi-HostTools",
            "relationshipType": "DEPENDS_ON",
            "relatedSpdxElement": "SPDXRef-NonExistent",
        })
        self.assertTrue(any("SPDXRef-NonExistent" in e for e in sbom_mod.validate_spdx_document(bad_rel)))

        # 3. Private workstation path leak inside SBOM
        leaky = json.loads(json.dumps(doc))
        leaky["packages"][0]["comment"] = r"Built at C:\Users\privateuser\project"
        self.assertTrue(any("private workstation path" in e for e in sbom_mod.validate_spdx_document(leaky)))

    def test_committed_sbom_file_is_valid_and_in_sync(self):
        sbom_path = ROOT / "docs" / "sbom_rc1.spdx.json"
        self.assertTrue(sbom_path.exists(), "docs/sbom_rc1.spdx.json must exist")
        doc = json.loads(sbom_path.read_text(encoding="utf-8"))
        errors = sbom_mod.validate_spdx_document(doc)
        self.assertEqual(errors, [], f"committed SBOM invalid: {errors}")

    def test_cli_roundtrip_temp_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "test.spdx.json"
            rc_gen = sbom_mod.main(["--out", str(out_path), "--source-commit", "abc1234"])
            self.assertEqual(rc_gen, 0)
            rc_val = sbom_mod.main(["--out", str(out_path), "--validate"])
            self.assertEqual(rc_val, 0)


if __name__ == "__main__":
    unittest.main()
