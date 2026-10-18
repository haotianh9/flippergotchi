# Handshake Audit — Data Pack

This folder holds a **synthetic** known-answer fixture for the authorized handshake audit.
It contains no real network secret and no real capture.

## Files

- `selfcheck.hc22000` - three hashcat mode-22000 PMKID records (synthetic)
- `pmk_bench_2026-10-18.json` - measured PMK-derivation rates from `analysis/bench_pmk.py`
  (per-implementation H/s, the 802.11i known-answer check, and candidate-generation rates)

## Real Capture

A real, complete 4-way handshake for the owned AP **`<redacted-target>`** (`<redacted-bssid>`,
client `<redacted-mac>`) exists in the shared evidence store:

```
learning/evidence/manual_reconnect_primary_2026-06-17/flippergotchi/raw_frames/session_25.pcap
```

- source run: `experiments/flipper_sd/devrun_2026-06-17_231522_EAPMan` (channel 11, 18 s dwell)
- md5 `7a0a066e6a78c73687399cd696b01b2b` (byte-identical to the experiment-store original)
- 114 frames, 8 EAPOL-Key: **M1 ×1, M2 ×1, M3 ×5, M4 ×1**; M1 carries a PMKID KDE
- `analysis/extract_handshake.py` yields **2 records** — one `WPA*02` (4-way) and one `WPA*01` (PMKID)

It is **not** in this folder and **not** in git: `*.pcap` is gitignored by policy, so the capture lives
in the working tree only. `git ls-files` will not show it — search the filesystem instead.

```bash
python analysis/extract_handshake.py \
  learning/evidence/manual_reconnect_primary_2026-06-17/flippergotchi/raw_frames/session_25.pcap \
  -o session25.hc22000
```

Auditing that capture against a dictionary is still gated: it must be an owned BSSID in
`active_targets.txt`, and the tool refuses to run without `--i-own-this-network`.

| Record | AP BSSID | Passphrase (synthetic) | Expected result |
| --- | --- | --- | --- |
| 0 | `<redacted-bssid>` (owned) | `password123` | dictionary **hit** -> WEAK |
| 1 | `<redacted-bssid>` (owned) | `correct horse battery staple` | no hit |
| 2 | `de:ad:be:ef:00:01` (foreign) | `password123` | **rejected** by the allowlist |

SSID used by all three fixture records: `Lesson21-Lab`. Client MAC: `aa:bb:cc:dd:ee:ff`.

## Measuring The KDF Rate

The implementation comparison in `../owned_link.md` is measured, not estimated:

```bash
python analysis/bench_pmk.py --seconds 2 --repeat 3 --json-out pmk_bench.json
```

Every backend is verified against the published 802.11i vector (`password` / `IEEE`) before timing,
so a fast-but-wrong binding cannot be reported as a result. `pmk_bench_2026-10-18.json` is the
retained output of one such run; re-run the command on your own machine, because absolute rates are
host-specific (the retained run came from a throttled sandbox).

## How To Run

Prove the implementation first (no hardware):

```bash
python analysis/audit_handshake.py --self-test
```

Then audit the fixture with the owned BSSID allowlisted:

```bash
python analysis/audit_handshake.py \
    --capture learning/notes/c2_owned_link/data/handshake_audit/selfcheck.hc22000 \
    --owned-bssid <redacted-bssid> \
    --known-password 'correct horse battery staple' \
    --i-own-this-network
```

Expected output:

- `3 record(s) parsed, 2 match your owned-BSSID allowlist` (record 2 is rejected)
- record 0 -> dictionary hit `password123`, verdict `WEAK`
- record 1 -> known password validates `True`, no dictionary hit

## Why A Synthetic Fixture

Committing a real handshake would leak a real network secret. A synthetic known-answer fixture lets
the lesson be fully reproducible and lets anyone verify the tool is correct, without exposing any
actual capture.

## Real Captures

Real captures belong in `experiments/flipper_sd/` (or the lesson's own `data/` folder) after a
successful owned-network run, together with the JSON audit log written by the tool. Never commit a
real capture together with the real passphrase.

## Regenerating The Fixture

The fixture is deterministic and can be regenerated from the tool's own key-derivation functions:

```python
from audit_handshake import derive_pmk, compute_pmkid
ssid = b"Lesson21-Lab"
ap = bytes.fromhex("<redacted-mac>")
sta = bytes.fromhex("aabbccddeeff")
pmk = derive_pmk("password123", ssid)
print(f"WPA*01*{compute_pmkid(pmk, ap, sta).hex()}*{ap.hex()}*{sta.hex()}*{ssid.hex()}***")
```
