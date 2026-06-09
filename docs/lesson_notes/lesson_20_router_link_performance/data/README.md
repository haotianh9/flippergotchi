# Lesson 20 Data Bundle

## 20A - No-PC Router/Gateway Core

Positive known-profile baseline:

- `experiments/flipper_sd/devrun_2026-06-08_205719_RLink`
  - proves real profile validation and `GOT_IP`

Current v0.7 no-PC diagnostic:

- `experiments/flipper_sd/devrun_2026-06-08_220054_RSpeed`
- `experiments/flipper_sd/devrun_2026-06-08_231202_RSpeed`
- `experiments/flipper_sd/devrun_2026-06-09_002042_RSpeed`
- `experiments/flipper_sd/devrun_2026-06-09_082745_RSpeed`

Key retained evidence:

- `FGCAP`
- `wifi -connect`
- `WIFI_EVENT`
- `WIFI_STATUS`
- legacy `join` fallback

Current retained result:

- `wifi -connect` failed cleanly and emitted:
  - `CONNECTING`
  - `CONNECT_FAILED`
  - `DISCONNECTED`
- after that, legacy `join` was attempted and also failed to reach `IP address` / `Gateway`
- the `2026-06-09_002042_RSpeed` run is the clean preferred diagnostic because it was captured
  after the app-side router-speed sequencing had already been fixed
- the `2026-06-09_082745_RSpeed` rerun confirms that the same blocker persisted even after the
  refreshed blind-flash attempt

## 20B - Receiver-Assisted Throughput

Configured receiver target:

- target IP:
  - `<redacted-target>`
- UDP port:
  - `5001`

Current retained diagnostic:

- `experiments/flipper_sd/devrun_2026-06-08_221844_RSpeed`
- `experiments/flipper_sd/devrun_2026-06-09_002141_RSpeed`
- `experiments/flipper_sd/devrun_2026-06-09_082956_RSpeed`
- receiver-side summary:
  - `experiments/flipper_sd/receiver_2026-06-09_0020_RSpeed20B.json`
  - `experiments/flipper_sd/receiver_2026-06-09_0828_RSpeed20B.json`

Key retained evidence:

- `wifi -throughput -proto udp -target <redacted-target> -port 5001 -duration 5000`

Current retained result:

- throughput command emission is proven
- no retained `SPEED_TEST` event yet because the link did not complete bring-up first
- receiver-side summary confirms:
  - `0` UDP bytes received
  - `0` TCP bytes received
  - `0` TCP connections accepted
- the newer `2026-06-09_0828` summary confirms the same result after rerun

## Lesson 20 Current Conclusion

Both variants are now represented by real current-hardware retained diagnostics:

- `20A`
  - gateway-ping path proven
- `20B`
  - receiver-assisted throughput command path proven

The remaining gap is not lesson structure. It is stable router-session bring-up on the current
runtime so that ping and throughput become successful retained measurements.
