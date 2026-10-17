# FlipperGotchi Lesson Notes

This folder holds the retained-evidence study material for FlipperGotchi, organised into **three
clusters**. Each cluster is **one merged document** plus a `data/` tree of curated real-hardware
bundles — not one folder per lesson.

The per-lesson folders (`lesson_XX_<topic>/`) were folded into these three documents. A topic that
used to be its own folder is now a numbered section inside its cluster, so a reader follows one
narrative per cluster instead of re-reading the same authorization boilerplate 17 times.

## The Three Clusters

Read them in order. Cluster 1 establishes what the radio can **see**, Cluster 2 what it can **do** on
a network you own, Cluster 3 how the agent decides **which** of those to run next.

### Cluster 1 — RF & Packet Discovery → [`c1_rf_discovery/rf_discovery.md`](c1_rf_discovery/rf_discovery.md)

Nine topics in a deliberate reading order, from "how evidence exists" to "what it cannot see":

| # | Topic | Former lessons |
|---:|---|---|
| 1 | System Structure & Log Flow | 0 |
| 2 | AP Discovery (incl. Targeted Beacon Sniffer) | 1, 2, 3, 11, 15 |
| 3 | Frame Basics | 4 |
| 4 | RSSI & Channel Observability | 6 |
| 5 | CSI: Passive vs Router | 7, 10 |
| 6 | Passive Station / Client Observation | 5 |
| 7 | Client Evidence Repeatability | 19 |
| 8 | Wireshark Pseudo-PCAP | 14 |
| 9 | Current-Hardware Raw 802.11 Boundary | 17 |

The progression is: evidence source → what is out there → what the traffic is → the signal layer
(coarse RSSI, then fine CSI) → who is present → whether you can trust it → the exported artifacts →
the hard capture limits.

### Cluster 2 — Owned Link & Security Audit → [`c2_owned_link/owned_link.md`](c2_owned_link/owned_link.md)

| # | Topic | Former lessons |
|---:|---|---|
| 1 | Router Link Check & Performance | 9, 20 |
| 2 | Controlled Deauth Lab | 12 |
| 3 | EAPOL & WPA Reconnect Observation | 13 |
| 4 | Handshake Audit | 21 |
| — | WPA3 / SAE: hardware + algorithm boundary | — |

The progression is: measure the link → learn what deauth does to it → capture what a reconnect
exposes → conclude offline what that capture can prove → state plainly what remains out of reach.

### Cluster 3 — Scheduler & Automation → [`c3_scheduler/scheduler.md`](c3_scheduler/scheduler.md)

One topic: why a scheduler is needed, the two automation actions, the exact selection order the policy
engine implements, and what the retained bench/auto runs do and do not prove.

### Naming convention

Folder and file names are deliberately short (`c1_rf_discovery`, `data/csi`, `rep_2026-06-08_220552`)
so the deepest retained evidence path stays at 215 characters absolute — inside the Windows limit
without relying on `core.longpaths`. Bundle names keep the run date and time, because that is what
maps a curated copy back to its experiment-store original.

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
