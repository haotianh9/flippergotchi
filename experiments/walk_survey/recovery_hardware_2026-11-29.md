# Walk Survey analysis

Bundle: `experiments/flipper_sd/devrun_2026-11-29_112156_Beacon` · exported None · device COM5

**Exploratory unless the confirmatory gate explicitly passes.** A Walk Survey is one continuous device session; any A/B here uses adjacent time blocks in a varying environment and must not be reported as a stationary multi-location discovery win.

## Session and provenance

- Walk session ID: `unknown`
- Schema: legacy · build: unknown
- Config hash: `unknown` · FAP SHA-256: `unavailable`
- Receive-only: unknown · privacy: unknown
- UTC valid: unknown · time: n/a
- Export privacy: legacy/unknown

## Discovery

- Unique BSSIDs observed: **47**
- Discovery curve points: 47

## First crackable material timeline

- Raw PCAP evidence available: **False**
- Tick-aligned to Walk Survey: **False**
- Handshake / PMKID BSSIDs: 0 / 0
- Crackable BSSIDs: **0**
- Offline-only classifier: airgorah-style-bitmask-v1; no password recovery is performed.
- Optional tool checks: hashcat=not-required, aircrack-ng=not-required, hcxpcapngtool=not-required, tshark=not-required

No crackable material found (or no raw PCAP was exported).

## RF context segmentation

- Segments detected: **0** (on-device tags: 0)
- Reference scans: 0
- Method: reference-scan telemetry BSSID fingerprint Jaccard overlap

no reference scans found; run with the Walk Survey firmware

| Reference tick | BSSIDs | Overlap | Segment |
|---|---|---|---|

## Automated AB/BA crossover (exploratory)

- Classification: **insufficient paired data — cannot judge A/B effect**
- Decision: **insufficient-data** · paired units: 0
adaptive − baseline rate: None discoveries/s (arm_new_total / observed_ms_total * 1000)
- 95% CI all pairs: [0.0, 0.0] · reliability-clean: [0.0, 0.0]
- Time basis: actual_dwell_ms for each window: real observation including start/stop overhead inside that cycle; inter-cycle waits excluded
- Discovery basis: per-arm first sightings derived from telemetry within each predeclared (pair, arm) block; global new_in_session retained separately for legacy context
- Co-primary crackable-material metric: arm_capture_material_total / observed_ms_total * 1000 · available: **False**
adaptive − baseline capture rate: None materials/s (clean 95% CI: [0.0, 0.0])
- Co-primary gate passed: **None** (None = raw PCAP evidence unavailable)
- Reliability gate passed: **False**
- Exclusions: {'warmup': 0, 'reference': 0, 'failed_observation': 0, 'unknown_arm': 0, 'missing_time': 0}

Rates remove unequal dwell length as a confound, and per-arm first sightings remove the global discovery-order advantage. A positive paired interval is still exploratory: action mix and RF environment vary between adjacent blocks. Confirmatory claims need stable-site ground truth, time-balanced pairs and the reliability gate.

## Stable-site confirmatory gate

- Distinct annotated stable sites: 0
- Pairs per site: {}
- Confirmatory gate passed: **False**
  - no independent stable-site annotations
  - fewer than 3 distinct annotated stable sites
  - fewer than 5 balanced pairs at each of 3 sites
  - UART reliability gate failed

RF context segments and MARK presses are candidates, not physical site ground truth. Only operator annotations or timestamp-aligned external notes can supply that, and they remain optional.

## MARK events

No MARK events recorded.

## Device reliability

- Health records: 0, outcome records: 1
- Radio startup recovery: 1 (normal stop is the cleanup contract)
- Radio cleanup logged: **True** (stop-command 1, worker-idle 1, router-teardown 0, commands stopscan)
- UART dropped (cumulative max): 0
- RX queue peak: 0 / 2048 (below cap)
- Parser errors (max): 0
- Battery: None–None %
- SD free (min): None bytes
- Heap free (min): None bytes
- Max heap block (min): None bytes

Counters are cumulative per record. A rising uart_dropped and a 2048-byte queue peak indicate RX saturation, which confounds any discovery-rate comparison for the affected windows.
