# Handshake Audit — Data Pack

This directory contains a fully synthetic known-answer fixture and an aggregate KDF benchmark for authorized laboratory education. It contains no real capture, live network identifier or actual credential.

## Files

- `selfcheck.hc22000` — deterministic synthetic records using a fictional SSID, locally administered example addresses, and deliberately synthetic test inputs. This replaces the earlier fixture, which inadvertently retained a real AP identifier despite using synthetic test credentials.
- `pmk_bench_2026-10-18.json` — retained aggregate computation benchmark. This is not a measurement of the strength of any real network credential.

Use the existing synthetic self-test in the analysis tool to check numerical correctness. No access to a real network or actual credential is required.

## Privacy and scientific evidence

An earlier owned-network experiment demonstrated a complete handshake in one retained private capture (114 frames, 8 EAPOL-Key frames). It also revealed a separate operational security problem: plaintext device profile data had entered Git history. The scientific lesson is that cryptographic protocol correctness does not protect an insecure credential store or indiscriminate log exports.

The original capture, network/device identifiers, credential values and characteristics, proof values, and personal operational details are withheld from public distribution. Rotate any credentials that appeared in historical Git objects and keep real captures in a protected local archive. See the [publication privacy review](../../../../../docs/publication_privacy.md) and [evidence policy](../../../../../docs/evidence_policy.md).

Synthetic test material must use entirely fictional identifiers and must not incorporate any field copied from a real capture or device configuration. A synthetic passphrase alone is not enough to make a dataset anonymous.
