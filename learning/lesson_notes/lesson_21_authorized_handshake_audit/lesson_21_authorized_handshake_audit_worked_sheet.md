# Lesson 21 Worked Sheet - Authorized Own-Network Handshake Audit

This sheet walks the audit end to end. Fill one copy per audit run. Keep it with your retained
evidence. **Only ever run this against your own AP.**

## Part 0 - Authorization Check

Answer all three before touching the tool. Any "no" means stop.

| Question | Answer |
| --- | --- |
| Do I own this AP, or have written authorization to test it? | |
| Is its BSSID in my `active_targets.txt` allowlist? | |
| Am I running fully offline (no capture, no transmit, no third-party target)? | |

## Part 1 - Reproduce The Implementation (no hardware needed)

Run the built-in known-answer self-test first. This proves your local copy of the tool is correct
before you trust any result on real data.

```bash
python learning/tools/audit_handshake.py --self-test
```

Expected: `self-test OK: PMKID + EAPOL known-answer vectors recovered correctly`

- Observed result: ____________________

## Part 2 - Capture Your Own Handshake

| Step | Action | Value |
| --- | --- | --- |
| Owned SSID | from `active_targets.txt` | |
| Owned BSSID | from `active_targets.txt` | |
| Owned channel | from `active_targets.txt` | |
| Flipper action used | `EAPOL Capture Manual` / `EAPOL Capture Deauth Lab` | |
| Capture file produced | | |
| Converted to mode 22000 | `hcxpcapngtool -o capture.hc22000 <capture>` | |

## Part 3 - Run The Guardrailed Audit

```bash
python learning/tools/audit_handshake.py \
    --capture capture.hc22000 \
    --targets-file active_targets.txt \
    --known-password 'MyKnownPassphrase' \
    --i-own-this-network \
    --audit-log audit.json
```

Record the output:

| Field | Value |
| --- | --- |
| Records parsed | |
| Records matching allowlist | |
| Records rejected (foreign AP) | |
| `known password validates capture` | |
| `dictionary hit` | |
| `verdict` | |

## Part 4 - Interpret

Work through each branch. Write the sentence that matches your run.

1. **known-password = `True`, dictionary hit = a passphrase**
   > My capture is valid, and my passphrase is trivially guessable. I should rotate it.

2. **known-password = `True`, dictionary hit = `none`**
   > My capture is valid and my passphrase was not recovered by this small dictionary. This is
   > encouraging but **not** a proof of strength - a larger wordlist or rule set might still find it.

3. **known-password = `False`**
   > My capture is not a usable handshake for my network. The capture pipeline needs fixing before
   > any strength claim. Check: correct SSID, complete 4-way (or PMKID), correct BSSID.

Your conclusion:

_______________________________________________________________________________

_______________________________________________________________________________

## Part 5 - Guardrail Verification (prove the tool refuses misuse)

Run these two and confirm both are blocked:

```bash
# missing consent flag
python learning/tools/audit_handshake.py --capture capture.hc22000 --owned-bssid <your-bssid>

# foreign BSSID not on the allowlist
python learning/tools/audit_handshake.py --capture capture.hc22000 \
    --owned-bssid <redacted-mac> --i-own-this-network
```

- Both blocked? `yes` / `no`: ______

## Part 6 - Remediation Notes

| If your password is... | Do this |
| --- | --- |
| in the dictionary | rotate to a long random passphrase (20+ chars) |
| short (< 12 chars) | lengthen it; length beats complexity for offline resistance |
| reused elsewhere | stop reusing it; use a password manager |
| already long and random | keep it; consider WPA3/SAE if your AP supports it |

## Part 7 - Boundary Statement

Write, in your own words, why this lesson stays safe:

> This lesson is bounded by ______________________________________________________

> The tool refuses to run when __________________________________________________

> The result "not in the dictionary" does **not** mean __________________________

## Retained Evidence

- capture file: ____________________
- audit log: ____________________
- date: ____________________
