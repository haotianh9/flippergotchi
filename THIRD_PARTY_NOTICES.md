# Third-party notices and distribution review

**Draft inventory — not legal clearance or a complete notice file.** The root [LICENSE](LICENSE) is a custom LicenseRef-MITNC-1.0, not standard MIT or OSI-approved. Do not assume it applies to third-party material or is compatible with every dependency. No license is changed here.

For the first public release, record exact pins, original license text, attribution, whether each item is compiled/linked/copied or reference-only, redistribution and corresponding-source obligations, and reviewer decision. See [release gates](docs/first_public_release.md) RC7 and [dependency inventory](firmware/esp32_firmware/DEPENDENCIES.md).

| Component | Current role | Required verification |
| --- | --- | --- |
| ESP-IDF 6.1.1 and bundled FreeRTOS/NimBLE/PHY | S3 unified runtime/toolchain | Actual commit, component licenses, linked libraries, notices and redistribution terms |
| Flipper firmware SDK and uFBT | FAP interface/build | Exact tested API/SDK pin, generated artifact rights, required notices |
| [Flipper firmware](https://github.com/flipperdevices/flipperzero-firmware) and [Unleashed](https://github.com/DarkFlippers/unleashed-firmware) | Pinned references | Gitlink/license; no untested firmware compatibility claim |
| [ESP32Marauder](https://github.com/justcallmekoko/ESP32Marauder) and [Flipper Marauder](https://github.com/0xchocolate/flipperzero-wifi-marauder) | Historical/reference and separate legacy backend | Original and fork provenance; not a required public S3 backend |
| [Blackmagic ESP32-S2](https://github.com/flipperdevices/blackmagic-esp32-s2) and [FZEasyMarauderFlash](https://github.com/SkeletonMan03/FZEasyMarauderFlash) | Reference tools | Determine whether any assets/code are distributed |
| [ESP-SDR](https://github.com/ESPARGOS/esp-sdr) | Reference and separate RX baseline | Review S3 RF dump-register implementation provenance and derived code; unresolved |
| [NoModem](https://github.com/jonathanmuller/NoModem) | Cellular reference | Verify pin/license and whether code/fixtures are derived |
| Host tooling, Python packages, UI assets, figures and fixtures | Build/analysis/documentation | Version locks, licenses and origin of distributed items |

Maintain a machine-readable SBOM for actual release artifacts, not every research reference. Preserve original notices for included material; exclude unresolved material or obtain permission. The [submodule list](.gitmodules) identifies references, not permission to redistribute them. Fill actual license IDs and required texts after reviewing pinned sources; do not guess.
