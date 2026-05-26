## 2026-05-25 Live Refresh

This folder keeps a small May 25 live-refresh pass that was captured after the core retained
validation set was already closed.

It is split into:

- `accepted/`
  - fresh runs that produced valid teaching evidence and can be cited in lesson notes
- `rejected/`
  - runs that launched but did not produce the expected structured artifacts, so they are kept
    only for traceability and debugging

Current classification:

- `accepted/devrun_2026-05-25_174330_CSIPSum/`
  - accepted as a fresh passive-CSI teaching refresh
  - valid structured `csi_summary` telemetry was captured
- `rejected/devrun_2026-05-25_174235_Beacon/`
  - rejected because the action only showed bootstrap `scanall` traffic and left zero-byte
    telemetry/window outputs
- `rejected/devrun_2026-05-25_174303_Packet/`
  - rejected because the action only showed bootstrap `scanall` traffic and left zero-byte
    telemetry/window outputs
- `rejected/devrun_2026-05-25_174358_RLink/`
  - rejected because Wi-Fi join text appeared in the raw log, but no structured router
    telemetry was emitted
