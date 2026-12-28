# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline tests for clean-room TS 36.212 / TS 36.211 LTE PBCH/MIB vectors."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import lte_mib_vectors as mib  # noqa: E402


class LteMibVectorsTest(unittest.TestCase):
    def test_mib_pack_unpack_all_bandwidths(self) -> None:
        for idx, bw in enumerate((1.4, 3.0, 5.0, 10.0, 15.0, 20.0)):
            dur = idx & 1
            res = idx % 4
            sfn_msb8 = (idx * 41) & 0xFF
            bits = mib.pack_mib(bw, dur, res, sfn_msb8)
            self.assertEqual(len(bits), 24)
            parsed = mib.unpack_mib(bits, tti_phase=idx % 4)
            self.assertEqual(parsed["dl_bw_mhz"], bw)
            self.assertEqual(parsed["phich_duration"], dur)
            self.assertEqual(parsed["phich_resource"], res)
            self.assertEqual(parsed["sfn_msb8"], sfn_msb8)
            self.assertEqual(parsed["sfn"], (sfn_msb8 << 2) | (idx % 4))
            self.assertEqual(parsed["spare"], 0)

    def test_crc16_and_tx_port_masks(self) -> None:
        payload = mib.pack_mib(10.0, 0, 2, 128)
        for ports in (1, 2, 4):
            blk = mib.attach_pbch_crc(payload, ports)
            self.assertEqual(len(blk), 40)
            self.assertEqual(mib.check_pbch_crc_blind(blk), ports)
            # Single-bit flip must invalidate CRC across all 3 masks.
            corrupted = list(blk)
            corrupted[5] ^= 1
            self.assertIsNone(mib.check_pbch_crc_blind(corrupted))

    def test_tbcc_and_rate_match_lengths(self) -> None:
        blk = mib.attach_pbch_crc(mib.pack_mib(20.0, 1, 3, 255), 4)
        coded = mib.tbcc_encode(blk)
        self.assertEqual(len(coded), 120)
        rm = mib.rate_match_pbch(coded)
        self.assertEqual(len(rm), 1920)
        # Round-trip hard->LLR->dematch->WAVA matches original 40-bit block.
        llrs = [4.0 if b == 0 else -4.0 for b in rm]
        dec = mib.decode_tbcc_wava(mib.rate_dematch_pbch(llrs))
        self.assertTrue(dec["crc_ok"])
        self.assertEqual(dec["num_tx_ports"], 4)
        self.assertTrue(dec["tail_biting"])
        self.assertEqual(dec["bits40"], blk)

    def test_all_bandwidths_and_tx_ports_end_to_end(self) -> None:
        bws = (1.4, 3.0, 5.0, 10.0, 15.0, 20.0)
        for i, bw in enumerate(bws):
            for ports in (1, 2, 4):
                pci = (i * 79 + ports * 37) % 504
                sfn_msb8 = (i * 31 + ports * 11) % 256
                enc = mib.encode_pbch(bw, i % 2, (i + ports) % 4, sfn_msb8, ports, pci)
                self.assertEqual(len(enc["symbols"]), 960)
                dec = mib.decode_pbch(enc["symbols"], pci, noise_var=enc["noise_var"])
                self.assertTrue(dec["decoded"], f"Failed bw={bw} ports={ports} pci={pci}")
                self.assertEqual(dec["num_tx_ports"], ports)
                self.assertEqual(dec["mib"]["dl_bw_mhz"], bw)
                self.assertEqual(dec["mib"]["sfn_msb8"], sfn_msb8)

    def test_awgn_soft_llr_recovery(self) -> None:
        for seed, snr_db in ((11, 0.0), (42, -3.0), (99, -2.0)):
            enc = mib.encode_pbch(15.0, 0, 1, 201, 2, 333, snr_db=snr_db, seed=seed)
            dec = mib.decode_pbch(enc["symbols"], 333, noise_var=enc["noise_var"])
            self.assertTrue(dec["decoded"], f"AWGN decode failed snr={snr_db} seed={seed}")
            self.assertEqual(dec["num_tx_ports"], 2)
            self.assertEqual(dec["mib"]["dl_bw_mhz"], 15.0)
            self.assertEqual(dec["mib"]["sfn_msb8"], 201)

    def test_single_10ms_frame_blind_tti_phase(self) -> None:
        enc = mib.encode_pbch(5.0, 1, 2, 64, 1, 88)
        for phase in range(4):
            sub = enc["symbols"][phase * 240 : (phase + 1) * 240]
            dec = mib.decode_pbch(sub, 88, noise_var=enc["noise_var"])
            self.assertTrue(dec["decoded"])
            self.assertEqual(dec["tti_phase"], phase)
            self.assertEqual(dec["mib"]["sfn"], (64 << 2) | phase)

    def test_wrong_pci_and_corrupted_negative_controls(self) -> None:
        enc = mib.encode_pbch(10.0, 0, 0, 12, 2, 120)
        for wrong_pci in (0, 119, 121, 503):
            dec = mib.decode_pbch(enc["symbols"], wrong_pci, noise_var=enc["noise_var"])
            self.assertFalse(dec["decoded"], f"Unexpected decode for wrong_pci={wrong_pci}")

        flipped = [-s if (i % 2 == 0) else s for i, s in enumerate(enc["symbols"])]
        dec_bad = mib.decode_pbch(flipped, 120, noise_var=enc["noise_var"])
        self.assertFalse(dec_bad["decoded"])

    def test_cli_selftest_json(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-B", str(ROOT / "analysis" / "lte_mib_vectors.py"), "--selftest"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["schema"], "fg-lte-mib-vectors-selftest-v1")
        self.assertTrue(payload["passed"])
        self.assertEqual(len(payload["cases"]), 10)


if __name__ == "__main__":
    unittest.main()
