---
name: analyze-logs
description: Retrieve and analyze FlipperGotchi session records, validate exports, and produce reproducible reports.
---

# Analyze Logs

Follow [AGENTS.md](../../../AGENTS.md) for the shared workflow and approval rules.

1. Select the actual session and preserve its original local archive. See [evidence policy](../../../docs/evidence_policy.md) and [tools](../../../tools/README.md).
2. The existing PowerShell pull helper can retrieve and analyze a session:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\pull_flippergotchi_logs.ps1 -Analyze -Report
```

3. Analyze retained data using [analysis](../../../analysis/README.md). Keep hardware measurements, synthetic fixtures and simulations clearly labeled. Verify session completion, transport loss, timestamps, sequence integrity and units before interpreting results.
4. Use the existing Wireshark exporter and LaTeX report writer where needed. Pseudo-PCAP wraps structured telemetry records in Ethernet/IPv4/UDP; actual 802.11 frames require the appropriate raw-capture parser.
5. Store raw captures, identifying data and logs locally. Share sanitized summaries and reproducible fixtures. Keep existing numerical results and preserve missing or failed observations.

For scheduler comparisons, follow the [experiment design](../../../experiments/ab_multilocation/README.md) and report the matched conditions and uncertainty. A pull or analysis task does not authorize deleting logs from the device.
