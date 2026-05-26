# USB CSI Probe Note

Result: passive CSI receive.

Observed:
- Direct USB serial on COM7 stayed responsive during a 35-second run.
- The probe responded to control commands and continued heartbeating.
- Variant 0 produced repeated CSI RX lines with increasing frame counts, proving board-level CSI receive on the direct USB path.
- This confirms the remaining blocker is in Marauder CSI integration rather than basic ESP32-S2 CSI feasibility.
