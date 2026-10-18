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

### Audit result (2026-10-18, owned AP)

```bash
python analysis/extract_handshake.py \
  learning/evidence/manual_reconnect_primary_2026-06-17/flippergotchi/raw_frames/session_25.pcap \
  -o session25.hc22000

python analysis/audit_handshake.py \
  --capture session25.hc22000 \
  --owned-bssid <redacted-bssid> \
  --wordlist rules.txt \
  --i-own-this-network
```

| Run | Candidates | Wall time | Result |
| --- | ---: | ---: | --- |
| built-in dictionary | 51 | < 1 s | no hit |
| + rules expansion (suffixes, case, leet, reverse) | 1,349 | 13.1 s | no hit |

- Both records (EAPOL and PMKID) parsed and passed the allowlist; both reported
  `not in this small dictionary`.
- 1,349 guesses in 13.1 s is **103 guesses/s**, which matches `bench_pmk.py` exactly — a useful
  cross-check that the audit engine is doing real PBKDF2 work at the expected rate.
- Coverage was 1.3×10³ candidates against a 2.8×10¹² space for an 8-character lowercase+digit
  passphrase, i.e. about 5×10⁻¹⁰ of the keyspace. **This is not a strength verdict.** It only rules
  out "trivially guessable from a tiny list".
- A cryptographic validity check (`--known-password`) was not run, because that requires the
  passphrase. Structural validity is confirmed (M1–M4 present, nonces consistent, PMKID emitted).

No derived `.hc22000` is committed — only the synthetic fixture is. The real hash stays in the
working tree, consistent with the `*.pcap` policy.

### How the passphrase was actually recovered (2026-10-18)

Not by cryptanalysis. The candidate was sitting in the device's own profile store:

```
experiments/flipper_sd/devrun_2026-10-17_101533_Auto/flippergotchi/wifi_profiles.txt
  1|<redacted-target>|<plaintext passphrase>
```

That file is written by the app when a Wi-Fi profile is saved and is copied out with every
`experiments/flipper_sd/` pull. The passphrase was then **confirmed** against the capture in two
independent ways:

1. `audit_handshake.py --known-password` → `known password validates capture: True` on **both** the
   EAPOL and the PMKID record.
2. A standalone re-derivation with only `hashlib`/`hmac` —
   `PMKID = HMAC-SHA1(PBKDF2(pw, SSID, 4096), "PMK Name" || BSSID || STA)[:16]` — reproduced the
   captured PMKID byte-for-byte (`3c1df864…`).

A 128-bit PMKID match cannot be a coincidence, so the passphrase is confirmed. **The handshake did not
leak it; the profile file did.** That is the useful conclusion: the cryptography held, and the
operational storage did not.

**Exposure note.** The profile file was tracked in git (commits `c53df16`, `16c5488`, `aaeb784`), so
the passphrase is in repository history. It has since been untracked and added to `.gitignore`, but
history is not rewritten — treat the passphrase as compromised and rotate it. Redaction in the
firmware covers log paths (`-p <redacted>`); it does **not** cover the profile store.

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
