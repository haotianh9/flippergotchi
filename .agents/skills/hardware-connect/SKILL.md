---
name: hardware-connect
description: Identify the active Flipper and ESP32 hardware, verify the UART link, and diagnose power or CDC problems.
---

# Hardware Connect

Follow [AGENTS.md](../../../AGENTS.md) for the shared workflow and approval rules.

1. Read [Quickstart](../../../docs/quickstart.md) and [hardware guide](../../../docs/current_hardware_development_guide.md). Identify the board revision and existing wiring before changing power or cables.
2. Discover serial ports with `python -m serial.tools.list_ports`. Distinguish Flipper control/RPC, live stream and direct ESP32 USB. Port assignments may change after app launch.
3. Check the current firmware/profile and capabilities using the documented read-only status queries. Verify startup recovery and disarmed state before a supported action.
4. If the link fails, check crossed 3.3 V UART signals, common ground, board supply input and competing supplies. Obtain approval for a physical reset or reconnect. UART back-powering can defeat a software power cycle.
5. Record the detected ports, board/profile, identity and actual outcome in private evidence. Consult the current [radio restore acceptance](../../../docs/radio_state_restore_acceptance.md) for cleanup checks.

Use the S3 unified backend as the default. Historical S2/Marauder and standalone ESP-SDR diagnostics are documented in the [firmware index](../../../firmware/esp32_firmware/README.md).
