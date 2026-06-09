# Lesson 17 Curated Raw Packet Bundle - 2026-06-08

Source run:

- `experiments/flipper_sd/devrun_2026-06-08_224621_Packet`

Curated files:

- `session_40.log`
- `session_40.jsonl`
- `module_40.jsonl`
- `windows_17.jsonl`
- `session_0.pcap`
- `pcap_summary.json`
- `analysis_summary_230522.json`
- `analysis_summary_230522.md`
- `run_info.json`
- `start_debug.txt`

Why this bundle matters:

- it proves the normal Flipper product path now retains a bounded raw frame-byte `.pcap`
- it still does **not** yet provide:
  - a canonical raw `EAPOL` exemplar
  - a canonical protected/encrypted data-frame exemplar

Current retained packet summary:

- `14` total packets
- `10` management
- `2` data
- `0` EAPOL-like
- `0` protected data
