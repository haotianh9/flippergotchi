---
name: build-firmware
description: Build, package and verify the current ESP32-S3 unified firmware and matching Flipper application.
---

# Build Firmware

Follow [AGENTS.md](../../../AGENTS.md) for the shared workflow and approval rules.

1. Check the [release checklist](../../../docs/first_public_release.md) and [pinned CI workflow](../../../.github/workflows/build.yml). Record the clean source commit, profile and SDK/API.
2. Build the two main profiles from the repository root:

```powershell
pwsh tools/build_unified_s3.ps1 -Profile public_unified
pwsh tools/build_unified_s3.ps1 -Profile rx_only
```

3. Use the pinned uFBT/SDK configuration for the FAP and verify the selected public-release or development build profile. See [Flipper app](../../../firmware/flipper_app/README.md).
4. Package the matching artifacts with [package_rc1_release.py](../../../tools/package_rc1_release.py). Verify source identity, actual build configuration, partition table, hashes and linked-symbol gates. Keep optional reference checkouts uninitialized.
5. Follow [Quickstart](../../../docs/quickstart.md) for approved installation and rollback. Building or packaging does not authorize flashing. Retain an exact recovery pair.

See [Unified S3](../../../firmware/esp32_firmware/unified/README.md) and [tools](../../../tools/README.md) for the current interfaces. Reference S2/ESP-SDR builds use their own documented SDKs and are separate from the primary alpha. The [MITNC distribution checklist](../../../docs/mitnc_permissions_and_clearance_pack.md) determines what may be published.
