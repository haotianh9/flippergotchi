# Raw 802.11 / Monitor-Mode Boundary — Data Pack

## Canonical Flipper-Side Evidence

- `experiments/flipper_sd/devrun_2026-06-08_215129_Packet`
  - retained `FGPKT_SUM`
  - retained `packet_summary`
  - retained packet window counters
- `experiments/flipper_sd/devrun_2026-06-08_221029_Packet`
  - additional packet-summary retained run
- `raw_2026-06-08/`
  - curated copy of:
    - `experiments/flipper_sd/devrun_2026-06-08_224621_Packet`
  - includes:
    - `session_40.log`
    - `session_40.jsonl`
    - `module_40.jsonl`
    - `windows_17.jsonl`
    - `session_0.pcap`
    - `pcap_summary.json`
- `experiments/flipper_sd/devrun_2026-06-08_230522_Packet`
  - confirms the automation path now pulls `raw_frames/session_0.pcap`
  - `run_info.json` records `raw_frame_pcap`
- `experiments/flipper_sd/devrun_2026-06-09_083135_Packet`
  - channel-`6` targeted retry using the Flipper launch-channel override
  - important current-hardware boundary evidence:
    - summaries reported thousands of management/data observations
    - the retained bounded `.pcap` still summarized to a tiny management-only sample
  - use this run when explaining why:
    - `FGPKT_SUM` and window counters are first-class retained evidence
    - the bounded raw `.pcap` is helpful, but not yet a full preserved packet transcript

## Current-Hardware Upper-Bound Evidence

Confirmed in firmware source:

- `firmware/esp32_firmware/ESP32Marauder/esp32_marauder/Buffer.cpp`
  - `saveSerial()` emits `[BUF/BEGIN]...[BUF/CLOSE]`
- `firmware/esp32_firmware/ESP32Marauder/esp32_marauder/WiFiScan.cpp`
  - multiple sniffer paths append packet bytes into the buffer

## Current Lesson Conclusion

Available now in retained lesson artifacts:

- packet-family summary
- packet-window summary
- bounded raw frame-byte `.pcap`

Not yet retained as canonical Flipper-side lesson artifacts:

- canonical raw EAPOL frame-byte examples
- canonical encrypted data-frame byte examples
- a repeatable lesson-time recipe that reliably yields those examples on the current attached board
- a retained bounded `.pcap` whose contents numerically track the packet-summary counters from the
  same run
