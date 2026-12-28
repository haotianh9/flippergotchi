# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline tests for clean-room TS 38.212 / TS 38.211 5G NR PBCH/MIB Polar vectors."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import nr_mib_vectors as nr  # noqa: E402


class NrMibVectorsTest(unittest.TestCase):
    def test_reliability_table_and_permutations(self) -> None:
        self.assertEqual(len(nr.Q_512), 512)
        self.assertEqual(set(nr.Q_512), set(range(512)))
        self.assertEqual(len(nr.INFO_POSITIONS_56), 56)
        self.assertEqual(len(nr.G_BAR), 32)
        self.assertEqual(set(nr.G_BAR), set(range(32)))
        self.assertEqual(len(nr.J_MAP_512), 512)
        self.assertEqual(set(nr.J_MAP_512), set(range(512)))

    def test_payload_pack_unpack_roundtrip(self) -> None:
        for sfn, scs, kssb, dmrs, pdcch, barred, resel, hf, ssb in (
            (0, 15, 0, 2, 0, 0, 0, 0, 0),
            (513, 30, 11, 3, 129, 1, 0, 1, 5),
            (1023, 30, 15, 3, 255, 1, 1, 1, 7),
        ):
            bits = nr.pack_nr_pbch_payload(sfn, scs, kssb, dmrs, pdcch, barred, resel, hf, ssb)
            self.assertEqual(len(bits), 32)
            # Verify G_bar interleaver bijection too.
            self.assertEqual(nr.deinterleave_pbch_payload(nr.interleave_pbch_payload(bits)), bits)
            parsed = nr.unpack_nr_pbch_payload(bits)
            self.assertEqual(parsed["sfn"], sfn)
            self.assertEqual(parsed["scs_common_khz"], scs)
            self.assertEqual(parsed["ssb_subcarrier_offset"], kssb)
            self.assertEqual(parsed["dmrs_type_a_pos"], dmrs)
            self.assertEqual(parsed["pdcch_cfg_sib1"], pdcch)
            self.assertEqual(parsed["cell_barred"], barred)
            self.assertEqual(parsed["intra_freq_reselection"], resel)
            self.assertEqual(parsed["half_frame"], hf)
            self.assertEqual(parsed["ssb_idx"], ssb)

    def test_crc24c_and_polar_transform_involution(self) -> None:
        payload = nr.pack_nr_pbch_payload(404, 30, 8, 2, 77, 1, 0, 1, 3)
        blk = nr.attach_crc24c(payload)
        self.assertEqual(len(blk), 56)
        self.assertTrue(nr.check_crc24c(blk))
        bad = list(blk)
        bad[17] ^= 1
        self.assertFalse(nr.check_crc24c(bad))

        # Polar transform G_N is an involution over GF(2): G_N * G_N = I.
        coded = nr.polar_encode_512(blk)
        self.assertEqual(len(coded), 512)
        recovered_u = nr.polar_transform(coded)
        for bit, pos in zip(blk, nr.INFO_POSITIONS_56):
            self.assertEqual(recovered_u[pos], bit)

    def test_clean_end_to_end_both_scs_and_pci_range(self) -> None:
        for sfn, scs, ssb, pci in (
            (0, 15, 0, 0),
            (377, 15, 2, 333),
            (612, 30, 5, 666),
            (1023, 30, 7, 1007),
        ):
            enc = nr.encode_nr_pbch(sfn, scs, 9, 2, 120, 1, 0, ssb & 1, ssb, pci)
            self.assertEqual(len(enc["symbols"]), 432)
            dec = nr.decode_nr_pbch(enc["symbols"], pci, noise_var=enc["noise_var"])
            self.assertTrue(dec["decoded"], f"Failed pci={pci} sfn={sfn}")
            self.assertEqual(dec["mib"]["sfn"], sfn)
            self.assertEqual(dec["mib"]["scs_common_khz"], scs)
            self.assertEqual(dec["mib"]["ssb_idx"], ssb)

    def test_awgn_soft_llr_recovery(self) -> None:
        for seed, snr_db in ((4, 0.0), (5, -1.0), (21, 1.5)):
            enc = nr.encode_nr_pbch(719, 30, 6, 3, 200, 1, 0, 1, 6, 742, snr_db=snr_db, seed=seed)
            dec = nr.decode_nr_pbch(enc["symbols"], 742, noise_var=enc["noise_var"], list_size=8)
            self.assertTrue(dec["decoded"], f"AWGN decode failed snr={snr_db} seed={seed}")
            self.assertEqual(dec["mib"]["sfn"], 719)
            self.assertEqual(dec["mib"]["ssb_idx"], 6)

    def test_wrong_pci_and_corrupted_negative_controls(self) -> None:
        enc = nr.encode_nr_pbch(222, 30, 4, 2, 100, 1, 0, 0, 4, 300)
        for wrong_pci in (0, 299, 301, 1007):
            dec = nr.decode_nr_pbch(enc["symbols"], wrong_pci, noise_var=enc["noise_var"])
            self.assertFalse(dec["decoded"], f"Unexpected decode for wrong_pci={wrong_pci}")

        flipped = [-s if (i % 2 == 0) else s for i, s in enumerate(enc["symbols"])]
        dec_bad = nr.decode_nr_pbch(flipped, 300, noise_var=enc["noise_var"])
        self.assertFalse(dec_bad["decoded"])

    def test_cli_selftest_json(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-B", str(ROOT / "analysis" / "nr_mib_vectors.py"), "--selftest"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["schema"], "fg-nr-mib-vectors-selftest-v1")
        self.assertTrue(payload["passed"])
        self.assertEqual(len(payload["cases"]), 7)


if __name__ == "__main__":
    unittest.main()
