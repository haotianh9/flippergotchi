# FlipperGotchi Lesson Notes

This folder holds the retained-evidence study material for FlipperGotchi, organised into **three
clusters**. Each cluster is **one merged document** plus a `data/` tree of curated real-hardware
bundles — not one folder per lesson.

The per-lesson folders (`lesson_XX_<topic>/`) were folded into these three documents. A topic that
used to be its own folder is now a numbered section inside its cluster, so a reader follows one
narrative per cluster instead of re-reading the same authorization boilerplate 17 times.

## The Three Clusters

| # | Cluster | Note | Topics merged in |
|---:|---|---|---|
| 1 | RF & Packet Discovery | [`cluster_1_rf_and_packet_discovery/rf_and_packet_discovery.md`](cluster_1_rf_and_packet_discovery/rf_and_packet_discovery.md) | system structure & log flow (0), AP discovery (1, 2, 3, 15), frame basics (4), RSSI & channel observability (6), passive station observation (5), client evidence repeatability (19), CSI passive vs router (7, 10), Wireshark pseudo-PCAP (14), raw 802.11 / monitor-mode boundary (17), targeted beacon sniffer (11) |
| 2 | Owned Link & Security Audit | [`cluster_2_owned_link_and_security_audit/owned_link_and_security_audit.md`](cluster_2_owned_link_and_security_audit/owned_link_and_security_audit.md) | router link check & performance (9, 20), controlled deauth lab (12), EAPOL / WPA reconnect observation (13), handshake audit (21) |
| 3 | Scheduler & Automation | [`cluster_3_scheduler_and_automation/scheduler_and_automation.md`](cluster_3_scheduler_and_automation/scheduler_and_automation.md) | scheduler policy (8) |

Read them in order. Cluster 1 establishes what the radio can *see*, Cluster 2 what it can *do* on a
network you own, Cluster 3 how the agent decides *which* of those to run next.

### Where the boundary lessons went

Lessons 16 and 18 were pure boundary notes with no retained data of their own. They are now the
"Scope & Authorization Boundary" sections of Clusters 1 and 2: observation is not decoding, and a
passphrase is never sitting inside a packet capture. Nothing was dropped — it stopped being a
separate file.

### Where "Active Validation" went

Lesson 11 was called `Active Validation`, which was a misleading name: the action never transmits.
It is the passive `sniffbeacon` dwell, channel-locked to one configured AP, so it is now
**`Targeted Beacon Sniffer`** and lives inside Cluster 1's AP Discovery topic as a variant of
`Beacon Sniffer`.

## Course Boundary

- Current hardware only: `Flipper Zero + current ESP32 Wi-Fi board + current v0.8 app + current owned
  Marauder-compatible firmware + Flipper SD + Windows analysis tools`
- No new hardware is required for any lesson in these notes
- `GPS`, `ESP32-C5`, `LoRa`, `HaLow`, `openwifi`, multi-node sync, WPA3/SAE attack tooling and similar
  topics are future extensions only — the WPA3 hardware/algorithm boundary is documented in Cluster 2
  precisely so it is *not* attempted on this stack

## Data Layout

```
cluster_N_<name>/
  <name>.md                    the merged cluster note
  data/
    <topic>/README.md          provenance: which experiment-store run, what it proves
    <topic>/<bundle>/          curated copy of a real run
```

- Bundles used by more than one cluster are kept once in `learning/evidence/` and referenced, not
  copied.
- The unedited originals always stay in the experiment store (`experiments/flipper_sd/`).
- [DATA_MANIFEST.md](DATA_MANIFEST.md) is the counted index: which pack backs which topic, how many
  files it holds, and which run it was curated from.

## How To Study A Cluster

1. Open the cluster note and read the topic section you care about.
2. Open that topic's `data/<topic>/README.md` for provenance.
3. Read the listed files in the order the README suggests.
4. Fill one copy of `learning/study_guides/flippergotchi_wifi_study_template.md`.
5. Write your own conclusion before reading the wider repo docs again.

## Related Material

- `learning/study_guides/flippergotchi_wifi_study_plan.md`
- `learning/study_guides/flippergotchi_wifi_study_template.md`
- `docs/current_hardware_development_guide.md`
- `docs/current_hardware_bandwidth_constraints.md`
- `learning/study_guides/future_extensions.md`
- `experiments/flipper_sd/README.md`
- `experiments/flipper_sd/validation_snapshot_2026-05-23.md`
