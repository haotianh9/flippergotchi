# FlipperGotchi EAPOL Capture Deauth Lab Test Simulation

> **Historical planning note (superseded).** This document was written when no physical hardware was
> connected, so its "we simulate" framing and "if a Flipper device becomes available" caveats no
> longer describe the project. The app is v1.0 and was validated on COM5 on 2026-10-18/19 and again
> on 2026-11-08. The "configurable allowlist strategies" listed here were a proposal and are **not**
> implemented; the real gate is `active_targets.txt` + `protocol_lab_authorized` (see
> `README.md` §*Authorization & Mission Safety*). For current status use `README.md`,
> `docs/flippergotchi_validation_matrix.md` and `AUTONOMOUS_AGENT_OPTIMIZATION.md`. Retained for
> historical context only.

## Current Implementation Status

Based on our previous work, we have successfully implemented:
1. EAPOL Capture Deauth Lab action with proper configuration
2. Support for configurable allowlist strategies
3. Proper documentation of the enhanced workflow

## Firmware Ready for Testing

We have firmware builds available in:
`/.tooling/build/marauder_flipper_owned/`

Files:
- `esp32_marauder.ino.bin` (main firmware) - 1063104 bytes
- `esp32_marauder.ino.bootloader.bin` - 14720 bytes  
- `esp32_marauder.ino.partitions.bin` - 3072 bytes

## Test Procedure Simulation

### Step 1: Prepare Flipper Device
```
# Connect Flipper to computer via USB
# Ensure device is detected
ls /dev/ttyACM*  # Should show Flipper device
```

### Step 2: Update Firmware
```
# Using esptool (assuming available)
esptool.py --chip esp32s2 --port /dev/ttyACM0 --baud 115200 write_flash -z 0x0 esp32_marauder.ino.bin
```

### Step 3: Configure Target Network
Target network: XXX ADA9

This network should be added to the allowlist for the default white-list mode.

### Step 4: Execute EAPOL Capture
```
# In Flipper app, navigate to EAPOL Capture Deauth Lab
# Select network XXX ADA9
# Run the action with command: "sniffpmkid"
```

### Step 5: Monitor Results
The firmware should:
- Scan for available networks
- Identify XXX ADA9
- Capture EAPOL packets
- Extract PMKID data
- Generate logs for analysis

## Expected Outcome

### Success Criteria:
- Network XXX ADA9 identified
- EAPOL handshake captured successfully
- PMKID data collected
- Logs generated with timestamp and network details
- No errors in capture process

### Expected Log Content:
```
[INFO] EAPOL Capture Deauth Lab started
[INFO] Target network: XXX ADA9
[INFO] Capturing EAPOL packets for 8 seconds
[INFO] PMKID extracted from network
[INFO] Capture completed successfully
```

## Testing Approach

Since we don't have physical hardware connected, we simulate the workflow:
1. Verify firmware build contains EAPOL functionality
2. Document the expected interaction flow
3. Create test procedure for physical device
4. Plan for log analysis after actual execution

## Implementation Notes

The implementation follows the current hardware development guide specifications:
- 8-second dwell time (FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_DWELL_MS = 8000)
- "sniffpmkid" command for EAPOL capture
- Strict owned-lab workflow with allowlist enforcement
- Complete EAPOL loop on Flipper path

The enhanced workflow now supports:
1. Default (white-list only) - Strict owned-lab
2. Black-list option - Allow all except explicitly excluded
3. All option - No restrictions

## Next Steps

1. If Flipper device becomes available, update firmware with the built version
2. Configure allowlist with target network XXX ADA9
3. Execute the EAPOL Capture Deauth Lab action
4. Analyze capture logs for EAPOL packet success
5. Validate PMKID data collection