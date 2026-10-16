# Lesson 21 Note - Authorized Own-Network Handshake Audit

## Status

- `authorized self-audit lesson`
- `built on Lessons 12, 13, 16, 17, and 18`
- `introduces the first offline passphrase-strength check in the course`
- `strictly allowlist-gated and manual; never automatic, never third-party`

## Why This Lesson Exists

Lessons `16` and `18` explain why a Wi-Fi passphrase is not sitting inside a packet capture, and
why the course refused to become a "password guessing" workflow.

This lesson deliberately adds the missing capability **for your own access point only**: capture a
real handshake from your own AP, run a small bounded dictionary against it offline, and compare the
result with the passphrase you already know. The point is to *measure your own password strength*
and to prove that your capture pipeline produces a genuinely usable handshake.

The earlier boundary is not removed - it is **narrowed and enforced in code**:

- the course still refuses arbitrary-target password work
- the new tool refuses to run unless the target is on your owned-BSSID allowlist
- the tool is offline-only: it never captures and never transmits

## Safety Boundary (read before running anything)

This lesson is legal **only** on a network you own or are explicitly authorized in writing to test.

Hard guardrails, all enforced by `analysis/audit_handshake.py` *before* any key derivation:

| Guardrail | Enforcement |
| --- | --- |
| Explicit authorization | refuses to run without `--i-own-this-network` |
| Owned-BSSID allowlist | refuses any capture whose AP MAC is not on your allowlist |
| Offline only | the tool only reads a file; it never captures or transmits |
| Bounded search | small built-in dictionary + optional wordlist, not an exhaustive attack |
| Auditable | writes a JSON record of target, wordlist size, and result |

If you cannot satisfy the allowlist guardrail, the lesson does not apply to you.

## Theory Focus

- a WPA/WPA2 handshake proves knowledge of the passphrase without revealing it
- the passphrase is never transmitted; the AP and client prove possession via a MIC
- offline checking is possible because the proof depends only on the passphrase + public values
- a *dictionary hit* means "this passphrase is weak and guessable"; a miss means only "not in this
  small dictionary" - it is **not** a proof of strength
- PMKID capture needs only one frame; a full 4-way EAPOL handshake needs a client to reconnect

### The key derivation chain

```
PMK    = PBKDF2-HMAC-SHA1(passphrase, SSID, 4096, 32)
PMKID  = HMAC-SHA1(PMK, "PMK Name" || AP_MAC || STA_MAC)[0:16]        # PMKID proof
PTK    = PRF-512(PMK, "Pairwise key expansion", MACs || nonces)      # 4-way proof
KCK    = PTK[0:16]
MIC    = HMAC-SHA1(KCK, EAPOL_frame_with_MIC_zeroed)[0:16]
```

Both proofs are reproducible offline from `(passphrase, SSID, MACs, nonces)` alone - which is exactly
what makes a strength audit possible, and exactly why the allowlist guardrail matters.

## Core Actions

Capture (Flipper, owned AP only):

- `Active -> EAPOL Capture Manual` -> `sniffpmkid` (PMKID, needs one frame)
- `Active -> EAPOL Capture Deauth Lab` -> `sniffpmkid -d` (full 4-way, allowlisted, bounded)

Audit (PC, offline):

- `analysis/audit_handshake.py`

## Procedure

1. Put your own AP in `active_targets.txt` (SSID, BSSID, channel) - this is the allowlist source.
2. On the Flipper run `EAPOL Capture Manual` (or the bounded `EAPOL Capture Deauth Lab`) against
   **that** AP.
3. Convert the raw capture to hashcat mode 22000. The project ships a converter, so no
   hcxtools install is needed:

   ```bash
   python analysis/extract_handshake.py raw_frames/session_NN.pcap -o capture.hc22000
   ```

   It pulls the SSID from a beacon for the same BSSID, and emits both `WPA*02*` (4-way) and
   `WPA*01*` (PMKID) records when present. If you prefer hcxtools,
   `hcxpcapngtool -o capture.hc22000 capture.pcapng` works too.

4. Run the guardrailed audit with your known passphrase:

   ```bash
   python analysis/audit_handshake.py \
       --capture capture.hc22000 \
       --targets-file active_targets.txt \
       --known-password 'MyKnownPassphrase' \
       --i-own-this-network \
       --audit-log audit.json
   ```

5. Read the two results per record:
   - `known password validates capture` -> `True` means your capture is real and usable
   - `dictionary hit` -> a passphrase means **WEAK**; `none` means "not in this small dictionary"

## Parsing Gotchas (learned the hard way)

If you write your own extractor, two things silently produce a hash that *never* validates:

1. **The 4-byte 802.11 FCS.** Marauder/FlipperGotchi captures keep the FCS, so a captured EAPOL
   frame is 4 bytes longer than its declared length. Feeding those bytes into the MIC computation
   breaks it. Always truncate to `4 + <EAPOL length field>`.
   *Symptom:* the computed MIC differs from the captured MIC even with the correct passphrase.
2. **QoS data frames.** EAPOL rides inside QoS data frames (subtype 8), which carry a 2-byte QoS
   control field after the addresses (+4 more if the Order bit is set). Skip it or you will never
   find an EAPOL frame at all.

`analysis/extract_handshake.py` handles both.

## Reading The Result
| known-password validates | dictionary hit | Meaning |
| --- | --- | --- |
| `True` | a passphrase | capture is valid **and** your password is weak - rotate it |
| `True` | `none` | capture is valid and your password is not dictionary-recoverable |
| `False` | any | capture is probably not from this AP/SSID, or the handshake is incomplete |

A `False` known-password result is the most useful debugging signal: it means the pipeline produced
something that is not a usable handshake for your network, so the *capture* needs fixing before any
strength conclusion is drawn.

## Beyond The Built-In Dictionary (Optional, Advanced)

The built-in checker is intentionally small. It answers one question - "is my passphrase trivially
guessable?" - and nothing more. If you want a serious strength measurement, the open-source
ecosystem goes well past a plain wordlist. All of these are still governed by the same rule: **your
own AP only.**

| Tool | What it adds beyond a plain dictionary | Link |
| --- | --- | --- |
| **hashcat** | GPU engine; mode `22000` (WPA-PBKDF2-PMKID+EAPOL); 10 attack modes: wordlist, combination, mask/brute-force, two hybrids, PRINCE, table, PCFG; full rules engine | github.com/hashcat/hashcat |
| **hashcat rules** | Mangling rules that turn a base wordlist into billions of mutations (`best64`, `dive.rule`, OneRuleToRuleThemAll) | github.com/NotSoSecure/password_cracking_rules |
| **hashcat-utils** | `maskprocessor` (charset masks), `kwprocessor` (keyboard-walk), `combinator`, `cap2hccapx` | github.com/hashcat/hashcat-utils |
| **John the Ripper (jumbo)** | `wpapsk` formats, incremental mode, `--fork` CPU scaling | github.com/openwall/john |
| **aircrack-ng + airolib-ng** | Precomputed **PMK tables** per SSID - makes repeated runs against the *same* SSID much faster | github.com/aircrack-ng/aircrack-ng |
| **hcxtools** | `hcxpcapngtool` (pcapng -> `22000`), `hcxhashtool` (merge/filter), `hcxpmktool` | github.com/ZerBea/hcxtools |
| **hcxdumptool** | PMKID + EAPOL capture without waiting for a client | github.com/ZerBea/hcxdumptool |
| **Pyrit / Wi-Fi Coconut** | GPU/CPU PMK precomputation and distributed cracking | github.com/JPaulMora/Pyrit |
| **Hashtopolis** | Distributed multi-agent cracking across machines/GPUs | github.com/hashtopolis/server |
| **Wifite2 / WiFiBroot** | All-in-one capture + crack orchestration (Wifite2 also has a WPA3 downgrade path) | github.com/derv82/wifite2 |

### Driving hashcat From The Tool

The tool can delegate to hashcat for you while keeping the same guardrails:

```bash
python analysis/audit_handshake.py --capture capture.hc22000 \
    --owned-bssid <redacted-bssid> --known-password 'MyPassphrase' \
    --i-own-this-network --use-hashcat --hashcat-rules best64.rule
```

Only the allowlisted records are written to the temporary hash file, so the GPU engine never sees
anything outside your owned-BSSID scope. Extra flags (`--hashcat-args "--force -w 3"`) and a custom
binary (`--hashcat-bin`) are supported. Without `--use-hashcat` the small built-in engine is used,
and `--use-hashcat` errors clearly if hashcat is not installed.

### Attack types, weakest to strongest

1. **Dictionary** - what this lesson does. Fastest, catches only common passwords.
2. **Rules** - dictionary + mutations (`password` -> `P@ssw0rd2024!`). Huge coverage gain, still cheap.
3. **Mask / brute-force** - exhaustive over a pattern (`?u?l?l?l?l?l?d?d`). Only practical for short
   or partially-known passphrases.
4. **Hybrid** - wordlist + mask, or mask + wordlist.
5. **PRINCE / PCFG** - probability-ordered candidate generation; better than brute-force for
   human-chosen passwords.
6. **Precomputed PMK** - trades disk for speed when attacking the same SSID repeatedly.

### WPA3 / SAE is a different problem

WPA3-SAE is not attacked by handshake dictionaries. The research line is the **Dragonblood** attacks
(vanhoefm/dragonslayer): side-channel/timing (`dragontime`), DoS (`dragondrain`), and password-element
recovery (`dragonforce`). Treat that as a separate, advanced topic - out of scope for this lesson.

### Why This Lesson Stays Small

- a small dictionary is reproducible, auditable, and dependency-free
- it proves the *capture pipeline* end to end (the real goal), without a GPU
- heavier attacks belong in dedicated tools with their own guardrails, not in this repo

**Do not** upload your own handshake to online "wpa-sec"/"OnlineHashCrack"-style services: that
sends your SSID and handshake to a third party. Keep it local.

## Retained Data

Lesson-oriented data bundle:

- `learning/lesson_notes/lesson_21_authorized_handshake_audit/data/`

This lesson ships a **synthetic** known-answer fixture only (no real handshake is committed). The
tool's `--self-test` reproduces both a PMKID and an EAPOL vector from a known passphrase, so the
implementation is verifiable without exposing any real network secret.

## Suggested Reading Order

1. `learning/lesson_notes/lesson_13_eapol_reconnect_observation/lesson_13_eapol_reconnect_observation.md`
2. `learning/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/lesson_16_authorized_wifi_decoding_boundary.md`
3. `learning/lesson_notes/lesson_18_password_inference_boundary/lesson_18_password_inference.md`
4. `learning/lesson_notes/lesson_21_authorized_handshake_audit/data/README.md`
5. this note
6. `learning/lesson_notes/lesson_21_authorized_handshake_audit/lesson_21_authorized_handshake_audit_worked_sheet.md`

## What This Lesson Can Answer

- how a WPA/WPA2 handshake proves passphrase knowledge without sending the passphrase
- how to confirm, offline, that a capture from your own AP is usable
- whether your own passphrase is trivially dictionary-recoverable
- why "not found in a small dictionary" is not the same as "strong"

## What This Lesson Cannot Answer Yet

- exhaustive/rule-based cracking (out of scope by design)
- WPA3 / SAE (different, and not breakable this way)
- anything about a network you do not own or are not authorized to test

## Worked Study Sheet

- `learning/lesson_notes/lesson_21_authorized_handshake_audit/lesson_21_authorized_handshake_audit_worked_sheet.md`
