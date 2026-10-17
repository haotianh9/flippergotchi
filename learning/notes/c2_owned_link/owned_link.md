# Owned Link & Security Audit — Learning Cluster

This document merges the former lessons on the *owned-network* side of FlipperGotchi:
router link check & performance (9 + 20), controlled deauth lab (12),
EAPOL / WPA reconnect observation (13), and handshake audit (21). All four topics share one
boundary — they act on a network you own or are authorized to test — so the shared policy is
stated **once** in the Guardrails section and is not repeated in every topic below.

> Note: the passive `Targeted Beacon Sniffer` action (formerly "Active Validation", Lesson 11) is now
> documented in the *RF & Packet Discovery* cluster as a channel-locked variant of `Beacon Sniffer`,
> because it is passive on the air. It is no longer an owned-network topic here.

Evidence bundles for this cluster live under `./data/<topic>/<bundle>/`. Shared-evidence bundles
that several lessons use are referenced from `../../evidence/` (relative to this file).

---

## Owned-Network Guardrails (stated once)

| Action | Air behavior | Transmits? | Allowlist | Automation |
| --- | --- | --- | --- | --- |
| `Router Link Check` | associates to your own AP (router session) | yes — joins | not needed (your own saved profile) | yes |
| `EAPOL Capture Manual` | passive observe (`sniffpmkid -serial`) | **no** | **not needed** (passive) | no |
| `EAPOL Capture Deauth Lab` | deauths a client to force a 4-way | yes — deauth | **required** (own-BSSID allowlist + client MAC) | no |
| `Active Deauth` | transmits management frames | yes — deauth | **required** (own-BSSID allowlist) | yes, but **only** for allowlisted targets |
| `Handshake Audit` | offline only, PC-side | **no** | own-BSSID allowlist + `--i-own-this-network` | **never** |

The allowlist column follows one rule, the same one the firmware enforces (`requires_allowlist` in
`action_registry.c`): **only actions that transmit toward a specific BSSID carry the gate.** Passive
actions never do, and the offline audit carries a *tool-level* guard instead of a device-level one.

Hard rules, enforced in code and in these notes:

- The course boundary is that a Wi-Fi passphrase is **never** sitting inside a packet capture.
- Active Deauth is allowlist-gated: it can only run against BSSIDs on your own allowlist, and it is
  manual and bounded by default. Once a target is explicitly allowlisted, the automated workflow **may**
  invoke deauth for that target (still bounded and logged), but it is **never** automatic for
  non-allowlisted targets. (Older text that claimed "Active Deauth: no allowlist required" was wrong
  and has been corrected here.)
- The handshake audit tool refuses to run unless the target is on your owned-BSSID allowlist,
  is offline-only (never captures, never transmits), and never uploads anything to third parties.
- Everything here is for **your own access point only**.

---

## 1. Router Link Check & Performance (former Lessons 9 + 20)

### Theory Focus

- In a router session the ESP32 acts as a station rather than only a passive observer.
- Association, IP assignment, maintain, and reconnect are part of session lifecycle.
- `WIFI_EVENT` and `WIFI_STATUS` are lifecycle signals; `RSSI_LINK` is connected-link RSSI, not
  the same as passive observed RSSI.
- With a known saved profile the stack can additionally show `GOT_IP`, gateway reachability,
  `link_ping`, and receiver-assisted throughput — none of which passive-only sensing can produce.

### Core Actions

- `Router Link Check` — `wifi -connect`, `wifi -status`, `wifi -maintain`
- `Router CSI` (see Cluster 1 CSI topic) is the sensing extension of this same session.
- `20A` no-PC link test — `wifi -connect` + `link_ping` to the gateway
- `20B` receiver-assisted throughput — `speed_test` UDP to a LAN receiver

### Retained Data

- `data/router_link/link_support/` — session `106` router-link run (lifecycle +
  `RSSI_LINK`)
- `data/router_link/rejected_router/` — the May 25 rejected refresh, kept only
  for traceability (empty structured telemetry)
- `../../evidence/router_link_primary_2026-06-17/` — `20A` accepted run (`GOT_IP`, gateway ping)
- `../../evidence/router_speed_20a_primary_2026-06-17/` — `20A` no-PC speed-test core
- `../../evidence/router_speed_20b_primary_2026-06-17/` — `20B` receiver-assisted UDP run
- combined analyzer report: `../../generated/signal_model_overview_2026-06-17.md` and
  `signal_model_full_current_hardware_2026-06-17.md`

### Actual Retained Observations

- The retained router-link run validates end-to-end `wifi -connect`, `wifi -status`, and
  `wifi -maintain` on the Flipper path: it reached SSID `<redacted-target>`, IP `192.0.2.1`,
  channel `6`, and streamed `RSSI_LINK` between `-43` and `-28 dBm` (16 samples, avg ≈ `-33.6`).
- `20A` really joined the AP and reached `GOT_IP` (e.g. `192.0.2.1`, channel `11`), pinged the
  gateway (`RTT_MS:8`, `LOSS_PCT:0`), and disconnected cleanly.
- `20B` really emitted a retained `SPEED_TEST` event and the LAN receiver confirmed the transfer
  (`bytes_received = 3072`, `packets_received = 3`). The retained firmware line prints
  `DURATION_MS:5` even though the request was `-duration 5000`; treat `throughput_mbps_x100 = 491`
  and `bytes = 3072` as accepted artifacts, and note the duration field still needs firmware-side
  normalization in future versions.

### Data Figures

#### Connected-Link RSSI Sequence

```mermaid
xychart-beta
    title "Router Link RSSI Sequence"
    x-axis [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
    y-axis "RSSI dBm" -45 --> -25
    line [-43, -29, -43, -28, -30, -29, -30, -31, -30, -28, -30, -43, -43, -42, -30, -29]
```

#### Connected-Link RSSI Summary

| Metric | Value |
| --- | ---: |
| samples | 16 |
| minimum | -43 |
| maximum | -28 |
| average | -33.6 |

#### 20A vs 20B

| Version | Required Capability | Accepted Retained Result |
| --- | --- | --- |
| `20A` no-PC | known saved profile only | `GOT_IP`, gateway ping success, `RSSI_LINK`, clean disconnect |
| `20B` receiver-assisted | known profile + LAN receiver | UDP `speed_test` telemetry + matching receiver bytes |

### Key Limits

- Passive-only sensing can never produce `GOT_IP`, gateway ping, or throughput.
- `RSSI_LINK` is a joined-link signal; passive RSSI is not the same thing.
- Stable canonical TCP throughput and firmware-normalized duration semantics are still future work.

---

## 2. Controlled Deauth Lab (former Lesson 12)

### Theory Focus

- Deauth is a management action, not a passive sensing signal.
- In this course it exists **only** as a controlled owned-network lab.
- It must stay manual, bounded, allowlisted, and separately logged (see Guardrails).

### Core Action

- `Active Deauth` — `attack -t deauth -s <bssid> -d ff:ff:ff:ff:ff:ff` for a bounded trial.

### Retained Data

- `data/deauth_lab/deauth_primary/` — session `79` bounded owned-network run.

### Actual Retained Observations

- The retained run proves a bounded owned-network deauth path, not a free-running default behavior.
- `module_73.jsonl` records: `armed` → `start` → `complete`.
- Trial metadata: channel `1`, `trial_ms = 1000`, BSSID `<redacted-bssid>`.
- The project lesson is not "how to deauth" — it is that this action is separate, manual,
  allowlist-gated, time-bounded, and auditable. It can optionally induce a reconnect scenario used
  by the EAPOL observation topic, but it is never automatic and never outside the allowlist.

### Data Figures

| Phase | Meaning | Retained Value |
| --- | --- | --- |
| `armed` | operator explicitly started the lab | yes |
| `start` | bounded active deauth began | `trial_ms = 1000` |
| `complete` | trial stopped by time cap | `time limit reached` |

### Key Limits

- General-purpose deauth experimentation outside owned hardware is out of scope.
- The current manual/allowlist guardrails are not removable.

---

## 3. EAPOL & WPA Reconnect Observation (former Lesson 13)

### Theory Focus

- `EAPOL` belongs to Wi-Fi security setup and reconnect behavior; channel identity matters — a
  capture pinned to the wrong channel can miss a reconnect that really happened.
- Having a Wi-Fi password is not the same as decoding arbitrary encrypted data frames.
- The project can observe reconnect-related counters and session state; it is **not** a cracking
  workflow, and Wi-Fi security and HTTPS are different layers.

### Core Actions

- `EAPOL Capture Manual`, `Packet Sniffer`, `Router Link Check`, optional controlled comparison with
  `Active Deauth`.

### Retained Data

- `data/eapol/deauth_support/` — supporting deauth context.
- `../../evidence/manual_reconnect_primary_2026-06-17/` — the strongest retained manual reconnect
  run (session `87`, windows `47`, `session_25.pcap`).
- `../../evidence/` router-link run for the station-side lifecycle (`CONNECTING → GOT_IP →
  CONNECTED → MAINTAIN_ON`).

### Actual Retained Observations

- The manual reconnect run succeeded only after correcting the target from stale `channel 6` to
  actual `channel 11`.
- `module_87.jsonl`: `observed_eapol = 8`, `transport_kind = passive`, `dwell_ms = 15000`.
- `windows_47.jsonl`: `mgmt_frames = 9829`, `data_frames = 1936`, `eapol = 8`, `ch = 11`.
- Retained bounded raw `.pcap`: `total_packets = 114`, `data_frames = 8`, `eapol_like_frames = 8`,
  `protected_data_frames = 0`.
- Raw log shows repeated `Received EAPOL: ...` and `Complete EAPOL: 1`.
- This supports the boundary we want: reconnect-related Wi-Fi events and `EAPOL` can be observed,
  but this does **not** mean the project is decoding arbitrary encrypted application payloads.

### Data Figures

| Layer | Retained Evidence | What It Means |
| --- | --- | --- |
| packet counter | `windows_47.jsonl -> eapol = 8` | passive reconnect window captured handshake-related frames |
| raw bounded sample | `session_25.pcap -> eapol_like_frames = 8` | Flipper-side path retained packet bytes consistent with EAPOL |
| handshake completion | `Complete EAPOL: 1` | firmware handshake tracker saw one complete 4-way set |
| router lifecycle | `CONNECTING → GOT_IP → CONNECTED → MAINTAIN_ON` | station-side session progressed normally |
| controlled trigger | bounded deauth lab | reconnect scenarios induced only in the owned-network boundary |

### Key Limits

- Not a raw handshake-cracking or password-recovery workflow.
- Not proof of payload decryption; not a reason to collapse Wi-Fi security and HTTPS.

---

## 4. Handshake Audit (former Lesson 21)

### Theory Focus

- A WPA/WPA2 handshake proves knowledge of the passphrase without revealing it.
- The passphrase is never transmitted; AP and client prove possession via a MIC.
- Offline checking is possible because the proof depends only on passphrase + public values.
- A *dictionary hit* means "this passphrase is weak and guessable"; a miss means only "not in this
  small dictionary" — not a proof of strength.
- PMKID capture needs one frame; a full 4-way EAPOL handshake needs a client to reconnect.

#### Key derivation chain

```
PMK    = PBKDF2-HMAC-SHA1(passphrase, SSID, 4096, 32)
PMKID  = HMAC-SHA1(PMK, "PMK Name" || AP_MAC || STA_MAC)[0:16]
PTK    = PRF-512(PMK, "Pairwise key expansion", MACs || nonces)
KCK    = PTK[0:16]
MIC    = HMAC-SHA1(KCK, EAPOL_frame_with_MIC_zeroed)[0:16]
```

Both proofs are reproducible offline from `(passphrase, SSID, MACs, nonces)` — which is exactly what
makes a strength audit possible, and exactly why the allowlist guardrail matters.

### Capture (Flipper, owned AP only)

- `Discovery → EAPOL Capture Manual` → `sniffpmkid -serial -l -c <ch>` (PMKID, one frame; passive,
  no allowlist)
- `Active → EAPOL Capture Deauth Lab` → `sniffpmkid -d -l -c <ch>` (full 4-way; transmits deauth,
  allowlisted + client MAC required, bounded)

### Audit (PC, offline)

- `analysis/audit_handshake.py`

### Procedure

1. Put your own AP in `active_targets.txt` (SSID, BSSID, channel) — the allowlist source.
2. On the Flipper run `EAPOL Capture Manual` (or the bounded `EAPOL Capture Deauth Lab`) against
   **that** AP.
3. Convert the raw capture to hashcat mode 22000 (the project ships a converter, no hcxtools
   needed):

   ```bash
   python analysis/extract_handshake.py raw_frames/session_NN.pcap -o capture.hc22000
   ```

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
   - `known password validates capture` → `True` means your capture is real and usable.
   - `dictionary hit` → a passphrase means **WEAK**; `none` means "not in this small dictionary".

### Parsing Gotchas (learned the hard way)

1. **The 4-byte 802.11 FCS.** Marauder/FlipperGotchi captures keep the FCS, so a captured EAPOL
   frame is 4 bytes longer than its declared length. Always truncate to `4 + <EAPOL length field>`.
2. **QoS data frames.** EAPOL rides inside QoS data frames (subtype 8), which carry a 2-byte QoS
   control field after the addresses (+4 more if the Order bit is set). Skip it or you will never
   find an EAPOL frame.

`analysis/extract_handshake.py` handles both.

### Reading The Result

| known-password validates | dictionary hit | Meaning |
| --- | --- | --- |
| `True` | a passphrase | capture is valid **and** your password is weak — rotate it |
| `True` | `none` | capture is valid and your password is not dictionary-recoverable |
| `False` | any | capture is probably not from this AP/SSID, or the handshake is incomplete |

A `False` known-password result is the most useful debugging signal: fix the *capture* before any
strength conclusion.

### Beyond The Built-In Dictionary (Optional, Advanced)

The built-in checker is intentionally small — it answers "is my passphrase trivially guessable?"
and nothing more. Heavier tooling (hashcat, rules, mask/brute-force, PRINCE/PCFG, PMK tables,
hcxtools, Wifite2) is governed by the same rule: **your own AP only**. `audit_handshake.py` can
delegate to hashcat with `--use-hashcat` while keeping the allowlist guardrail; only allowlisted
records are written to the temporary hash file.

**Do not** upload your own handshake to online "wpa-sec"/"OnlineHashCrack"-style services: that
sends your SSID and handshake to a third party. Keep it local.

#### Comparing The Recovery Methods

Every method below attacks the **same** quantity — the PMK, `PBKDF2-HMAC-SHA1(passphrase, SSID, 4096)` —
so they all pay the same 4096-iteration cost per candidate. What differs is *which* candidates get
tried and *in what order*. Rates are indicative orders of magnitude on one modern consumer GPU
(hashcat mode `22000` / `22001`); they move with hardware and drivers, so read them as classes, not
benchmarks.

| Method | Mechanism | Indicative rate | Candidates actually reached | Where it wins / dies |
| --- | --- | ---: | --- | --- |
| Built-in bounded dictionary (`audit_handshake.py`) | small curated list, pure Python | ~10³ cand/s | 10²–10⁴ words | Wins on setup cost (seconds, no GPU); dies on anything mangled — it only answers "trivially guessable?" |
| Dictionary only (`-a 0`) | wordlist straight through | ~10⁵–10⁶ H/s | 10⁵–10⁷ words | Catches leaked and common passwords; dies on `Summer2024!`-style mangling |
| Dictionary + rules (`best64`, `OneRuleToRuleThemAll`, `dive`) | each word expanded by mutation rules | same H/s, 10²–10⁴ variants/word | 10⁷–10¹⁰ effective | **Best return per hour for human-chosen passwords** — the default choice |
| Mask / brute force (`-a 3`) | exhaustive over a character set | ~10⁵–10⁶ H/s | exact, e.g. `?l?l?l?l?l?l?l?l` | Only viable up to ~10¹⁰–10¹¹ candidates; dies immediately on length |
| Hybrid (`-a 6`/`-a 7`) | dictionary ⊕ mask | ~10⁵–10⁶ H/s | `word` + 4 digits ≈ 10⁴ per word | Good for `word`+year/suffix patterns; poor for free-form |
| Combinator (`-a 1`) | pairwise product of two lists | ~10⁵–10⁶ H/s | \|A\|×\|B\| | Two-word passphrases only; explodes fast |
| PRINCE | chains word products, probability-ordered | ~10⁵–10⁶ H/s | same product space as combinator | Better *ordering* than combinator — hits earlier for the same budget |
| Markov / PCFG (`statsgen` + `maskprocessor`) | candidates generated in corpus-probability order | ~10⁵–10⁶ H/s | learned from a leaked corpus | Same peak rate, earlier hit; needs a representative corpus to be worth it |
| Precomputed PMK / PMKID tables | lookup instead of compute | O(1) per lookup | SSID-bound by construction | Impractical: the PMK depends on the SSID, so tables must be rebuilt per network and storage explodes |
| FPGA / ASIC PBKDF2 | dedicated silicon | ~10–100× GPU | same keyspace | Drops cost per guess by 1–2 orders of magnitude — and still loses to +4 characters |
| Online cracking service | someone else's cluster | ~10⁸–10⁹ H/s aggregate | same keyspace | **Prohibited here** — it ships your SSID and handshake to a third party |

Two distinctions that matter more than the rate column:

- **Peak rate ≠ effective hit rate.** Rules, PRINCE and Markov do not raise H/s at all; they raise the
  probability that the *first N* candidates contain the password. A 10⁵-word dictionary with good rules
  routinely beats 10¹¹ brute-force candidates, because human-chosen passwords are not uniformly random.
- **Capture cost ≠ cracking cost.** `PMKID` needs a single frame from the AP and no client at all,
  while `EAPOL` needs a client reconnect to produce a 4-way handshake. Cracking cost is identical —
  same PBKDF2 — but the *acquisition* cost differs by orders of magnitude. That asymmetry, not GPU
  speed, is why PMKID changed the practical threat model.

#### What The Arithmetic Actually Says

At an indicative 10⁶ H/s, against the full keyspace (worst case, no dictionary help):

| Passphrase shape | Keyspace | Exhaustive time at 10⁶ H/s |
| --- | ---: | --- |
| 8 lowercase letters | 26⁸ ≈ 2.1×10¹¹ | ≈ 2.4 days |
| 8 lowercase + digits | 36⁸ ≈ 2.8×10¹² | ≈ 33 days |
| 8 printable ASCII | 95⁸ ≈ 6.6×10¹⁵ | ≈ 210 years |
| 12 lowercase + digits | 36¹² ≈ 4.7×10¹⁸ | ≈ 1.5×10⁵ years |
| 12 mixed case + digits | 62¹² ≈ 3.2×10²¹ | ≈ 1.0×10⁸ years |

The conclusion for your own AP is the same at every hardware tier: **length dominates, and
non-dictionary words dominate more.** A 12+ character random string, or four unrelated words, puts every
method in the table above out of reach — including the FPGA and the rented cluster. Choosing a
dictionary word with a capital letter and a `!` does not.

### Retained Data

- `data/handshake_audit/selfcheck.hc22000` — synthetic known-answer fixture only (no real handshake
  committed). The tool's `--self-test` reproduces both a PMKID and an EAPOL vector from a known
  passphrase, so the implementation is verifiable without exposing any real network secret.

### Key Limits

- Exhaustive/rule-based cracking is out of scope by design.
- WPA3 / SAE is a different problem (next subsection).
- Anything about a network you do not own or are not authorized to test is out of scope.

---

## WPA3 / SAE: Why The Current Hardware Is Constrained

WPA3-SAE is **not** attacked by the handshake-dictionary method above. The research line is the
**Dragonblood** attacks (vanhoefm/dragonslayer): side-channel/timing (`dragontime`), DoS
(`dragondrain`), and password-element recovery (`dragonforce`). These are out of scope for this
cluster, but the question "why can't the Flipper + ESP32 stack do them?" deserves a direct answer.

### Why current hardware is constrained

1. **SAE removes the crackable single capture.** WPA2's 4-way handshake yields a hashcat-22000 hash
   derivable offline from one capture. SAE's anti-bruteforce mechanism (hashing-to-element / PWE
   with a deliberately expensive iteration count, plus a commit/confirm exchange) means there is no
   equivalent single artifact to feed a dictionary.
2. **`dragontime` needs precise timing.** It recovers the password element from the *timing* of SAE
   Confirm frames between AP and client. That needs monitor-mode capture with hardware timestamping
   and enough observed handshakes to build a side channel. The current ESP32/Marauder path is a
   passive UART text stream with a *bounded, sampled* raw `.pcap`; it cannot inject, cannot
   timestamp at the needed precision, and does not observe enough SAE exchanges.
3. **`dragonforce` / `dragondrain` need injection.** Password-element recovery and the DoS variant
   both require forcing re-authentication (sending deauth/authentication frames). The current
   product path is read-only passive observation; it does not transmit management frames outside the
   bounded, allowlisted deauth lab, and even that lab is not wired into a Dragonblood workflow.
4. **Computational weight.** The dominant cost is not hashing but an **elliptic-curve scalar
   multiplication on P-256 per candidate** (plus a second one for the confirm exchange), which is one
   to two orders of magnitude slower per candidate than WPA2's PBKDF2-SHA1. PWE derivation itself is
   cheap by comparison: the classic hunting-and-pecking loop needs only a small *variable* number of
   HMAC-SHA256 iterations (geometric, mean ≈ 2). The ESP32 lacks the throughput for any high-rate
   guessing, and the audit is offline on a PC anyway — but it still needs the *right* captured
   material, which the current stack cannot produce.
5. **No Wi-Fi radio on the Flipper.** The Flipper Zero has no RF; the ESP32 is a sniffer/station on
   a UART link, not a full monitor-mode, injection-capable NIC. The "bounded raw frame-byte `.pcap`"
   is a sampled subset, not a full monitor-mode capture, so it lacks both the volume and the timing
   precision Dragonblood needs.

### Is a more advanced *algorithm* needed?

Hardware alone does not explain the gap, so it is fair to ask whether a better algorithm would close
it. The honest answer: the algorithmic work that exists is real, but it changes constant factors and
attack *ordering* — it does not turn SAE into a single-capture offline problem.

**What the standard already changed.** WPA3 originally used *hunting-and-pecking* to derive the
password element: hash a counter, test whether the result is a valid curve point, retry. The number of
retries is small (mean ≈ 2) but **variable**, and that variance is exactly what `dragontime` measures.
WPA3 v3.0 replaced this with **hash-to-element (H2E)**, a constant-time map, precisely to remove the
timing signal. So part of "a more advanced algorithm" was the *defence* moving first — on H2E-enabled
APs the `dragontime` line of attack is largely closed.

**What `dragonforce` actually is.** It is not a throughput attack; it is a *partitioning* attack. The
timing leak is used as a cheap oracle to split the candidate space into groups, so the expensive
elliptic-curve operation is paid only on a small surviving subset instead of on every candidate. That
is an algorithmic reduction in work of roughly two to three orders of magnitude for the same dictionary
— and it still requires the timing leak from a non-H2E AP, which is why it dies on hardened targets.

**What a researcher would still need to build:**

| Layer | What is required | Why the current stack cannot supply it |
| --- | --- | --- |
| Capture | many complete SAE commit/confirm exchanges, hardware-timestamped | sampled passive `.pcap` from a UART text stream |
| Oracle | timing analysis over that corpus (clustering / t-test style statistics), not crypto | no timestamp precision, no corpus volume |
| Forcing | injection to provoke re-association at will | passive-only path |
| Core cost | a fast P-256 scalar-multiplication pipeline (GPU big-integer, FPGA, or an optimized bignum library) | ESP32 has no throughput for this |
| Target validity | a non-H2E AP (WPA3 v3.0 removed the leak) | not selectable from this stack |

**Conclusion.** No known algorithm makes WPA3-SAE recoverable from one passive capture. The binding
constraints are ordered: (1) capture material, (2) injection, (3) timing precision, (4) EC throughput —
and algorithmic work only improves (4) and the ordering of the search. A faster GPU does not create the
missing side channel.

### What new hardware would be needed

| Need | Current stack | Hardware that would be required |
| --- | --- | --- |
| Monitor mode + frame injection | passive UART sniffer, no injection | A Wi-Fi NIC with native monitor mode **and** injection (e.g. Atheros AR9271 / ALFA AWUS036NHA, or rtl88xxau / ALFA AWUS036ACH for 2.4 + 5 GHz) |
| Precise timing side-channel (`dragontime`) | sampled `.pcap`, no HW timestamps | Hardware-timestamped monitor capture, or an SDR front-end (USRP / HackRF / dedicated 802.11 SDR) for sample-accurate timing |
| Forcing re-auth (`dragondrain`/`dragonforce`) | read-only passive | The injection-capable NIC above, driven by a Linux host |
| Running the tooling | ESP32 (no Linux) | A Linux host (Raspberry Pi + the NIC above, or a laptop) to run dragonslayer / hashcat iteration |
| WPA3 on 5 GHz / Wi-Fi 6 | 2.4 GHz-centric | Dual-band capable hardware |

Even with this hardware, the authorization boundary does not change: these techniques apply to
**your own AP only**. This subsection documents the hardware boundary for completeness; it is not an
endorsed workflow and is intentionally out of scope for the FlipperGotchi stack.

---

## What This Cluster Covers / Does Not Cover

**Covers:** owned-network join lifecycle, connected-link RSSI, gateway ping and throughput, the
controlled deauth lab, EAPOL/reconnect observation, and an allowlist-gated offline handshake strength
audit for your own AP.

**Does not cover:** arbitrary-target password work, cracking workflows, payload decryption, and
WPA3/SAE Dragonblood attacks (hardware-constrained — see above).
