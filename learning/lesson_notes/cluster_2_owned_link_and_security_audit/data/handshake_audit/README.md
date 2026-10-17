# Lesson 21 Data Bundle

This folder holds a **synthetic** known-answer fixture for the authorized handshake audit.
It contains no real network secret and no real capture.

## Files

- `selfcheck.hc22000` - three hashcat mode-22000 PMKID records

| Record | AP BSSID | Passphrase (synthetic) | Expected result |
| --- | --- | --- | --- |
| 0 | `<redacted-bssid>` (owned) | `password123` | dictionary **hit** -> WEAK |
| 1 | `<redacted-bssid>` (owned) | `correct horse battery staple` | no hit |
| 2 | `de:ad:be:ef:00:01` (foreign) | `password123` | **rejected** by the allowlist |

SSID used by all three records: `Lesson21-Lab`. Client MAC: `aa:bb:cc:dd:ee:ff`.

## How To Run

Prove the implementation first (no hardware):

```bash
python analysis/audit_handshake.py --self-test
```

Then audit the fixture with the owned BSSID allowlisted:

```bash
python analysis/audit_handshake.py \
    --capture learning/lesson_notes/cluster_2_owned_link_and_security_audit/data/handshake_audit/selfcheck.hc22000 \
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
