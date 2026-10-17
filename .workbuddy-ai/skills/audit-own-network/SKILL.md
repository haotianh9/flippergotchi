---
name: audit-own-network
description: Authorized own-network WPA/WPA2 handshake audit (Lesson 21). Capture a handshake from your OWN access point, extract it to hashcat mode 22000, and run a guardrailed offline strength check. Only for networks the operator owns.
triggers:
  - audit my wifi
  - my own network handshake
  - own ap password strength
  - capture handshake own network
  - verify my wifi password
  - lesson 21
  - handshake audit
---

# Own-Network Handshake Audit Skill

**Scope: the operator's own access point only.** This skill never targets third-party networks.

## Guardrails (enforced in code, not by convention)

`analysis/audit_handshake.py` refuses to run unless all of these hold:

1. `--i-own-this-network` is passed
2. the capture's AP BSSID matches the owned-BSSID allowlist
3. it is offline only (never captures, never transmits)
4. the search is a small bounded dictionary (plus an optional `--wordlist`)

`analysis/extract_handshake.py` is a pure format converter (no crypto) and is not restricted, but
only ever point it at captures of your own networks.

## Pipeline

```bash
# 1. capture on the Flipper (owned AP only)
#    Discovery -> EAPOL Capture Manual     (sniffpmkid -serial)  [passive, no allowlist]
#    Active    -> EAPOL Capture Deauth Lab (sniffpmkid -d)       [transmits: allowlisted target + client MAC]

# 2. pull the capture
python tools/pull_flippergotchi_logs.ps1          # or storage.py receive

# 3. raw 802.11 pcap -> hashcat mode 22000
python analysis/extract_handshake.py experiments/flipper_sd/<pull>/flippergotchi/raw_frames/*.pcap \
    -o capture.hc22000

# 4. guardrailed audit
python analysis/audit_handshake.py \
    --capture capture.hc22000 \
    --targets-file active_targets.txt \
    --known-password 'MyKnownPassphrase' \
    --i-own-this-network \
    --audit-log audit.json
```

GPU engine (optional): add `--use-hashcat [--hashcat-rules best64.rule]`.

## Interpreting the output

| known-password validates | dictionary hit | meaning |
|---|---|---|
| `True` | a passphrase | capture valid AND your password is weak — rotate it |
| `True` | `none` | capture valid, password not dictionary-recoverable |
| `False` | any | capture is not a usable handshake for this AP/SSID, or wrong passphrase |

`False` on a password you are sure about almost always means a **parsing** problem, not a crypto
problem. Check, in order:

1. **FCS not stripped** — a captured EAPOL frame is 4 bytes longer than its declared length. Truncate
   to `4 + <EAPOL length field>` or the MIC will never match.
2. **QoS control field** — EAPOL rides in QoS data frames (subtype 8); skip the 2-byte QoS control
   (+4 if the Order bit is set) or you will find no EAPOL at all.
3. **Wrong SSID** — the PMK depends on the exact SSID bytes; take it from a beacon for the same BSSID.
4. **Message pairing** — the ANonce (msg 1/3) and the MIC/SNonce (msg 2) must come from the same
   handshake attempt.

## Sanity check the tool itself

```bash
python analysis/audit_handshake.py --self-test
```

Reproduces published PMKID + EAPOL known-answer vectors. The PMK derivation also matches the
published IEEE 802.11i vector (SSID `IEEE`, passphrase `password`).

## Do NOT

- upload a capture to online cracking services (wpa-sec / OnlineHashCrack) — it leaks your SSID +
  handshake to a third party
- commit a real handshake or a real passphrase to the repo
- run this against any network you do not own
