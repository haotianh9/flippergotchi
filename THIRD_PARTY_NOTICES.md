# Third-party notices and code provenance

**Initial pinned-license review completed; distribution clearance remains open.** See [license](LICENSE), [first-public-release gates](docs/first_public_release.md) and [dependency inventory](firmware/esp32_firmware/DEPENDENCIES.md).

## Licensing decision

Retain the custom source-available `LicenseRef-MITNC-1.0` for rights-cleared original FlipperGotchi material only. The root license explicitly preserves third-party rights; it is not standard MIT or OSI open source. Neither the project owner nor the root license can impose its excluded-party restriction on GPL/AGPL-covered upstream material or a combined work whose distribution must comply with those licenses. The public field bundle must not include unresolved derivative code, unverified linked SDK objects, or assets without redistribution permission. The [OSI definition](https://opensource.org/osd), [GPLv3](https://www.gnu.org/licenses/gpl-3.0.en.html) sections 5–7 and 10 and [AGPLv3](https://www.gnu.org/licenses/agpl-3.0.en.html) are relevant. The exact combined-work legal determination is not established by this inventory.

## Verified vendor gitlinks and root license documents

The following eight gitlinks and the separate Marauder working fork were verified at their exact commits against their root LICENSE files. GPLv3/AGPLv3 here denotes the actual license document; individual source notices decide only-versus-or-later applicability. A reference-only gitlink does not by itself establish incorporation into the firmware.

| Project | Pinned commit and license evidence | Role in FlipperGotchi / disposition |
| --- | --- | --- |
| Flipper Zero firmware | [e459e2d — GNU GPL v3](https://github.com/flipperdevices/flipperzero-firmware/blob/e459e2d939db7f292d7dcfe6935b8fb2641409e3/LICENSE) | Hardware API, FAP SDK and firmware reference. Review actual SDK header/library use and FAP distribution terms; do not assume plugin or tool use is automatically a derivative work or automatically exempt. |
| Unleashed firmware | [a96dd64 — GNU GPL v3](https://github.com/DarkFlippers/unleashed-firmware/blob/a96dd64d3520d7643b58e633ab7a99758938c371/LICENSE) | Reference only; not a required alpha backend. |
| ESP32 Marauder | [d9197cf — MIT](https://github.com/justcallmekoko/ESP32Marauder/blob/d9197cf063cede379104ca8673c2d952d66575a3/LICENSE) | Historical S2 baseline and command/behavior reference. Preserve original notices for any reused code. |
| Flipper Wi-Fi Marauder | [13e9318 — GNU GPL v3](https://github.com/0xchocolate/flipperzero-wifi-marauder/blob/13e93181f0d515fcb858cdec555cedc5364c45ea/LICENSE) | UI/protocol and legacy workflow reference. Verify whether any FAP source was copied or adapted; currently unresolved. |
| Blackmagic ESP32-S2 | [9447ee9 — GNU GPL v3](https://github.com/flipperdevices/blackmagic-esp32-s2/blob/9447ee92605c7373d93fe710f6f7e5cc37a7862d/LICENSE) | Independent reference, not a unified-build component. |
| FZEasyMarauderFlash | [86bf39b — GNU GPL v3](https://github.com/SkeletonMan03/FZEasyMarauderFlash/blob/86bf39bcdfd612907cb49b9d1077b5d9eb102328/LICENSE) | Reference for legacy flashing workflows; do not bundle its binary or code without its own compliance. |
| ESP-SDR | [3ab3b65 — GNU GPL v3](https://github.com/ESPARGOS/esp-sdr/blob/3ab3b65bb62f2d9427ee33c2c3b627427e729294/LICENSE) | Standalone SDR baseline; source header in our unified SDR adapter acknowledges its hardware findings. Review expression/code reuse before redistribution. |
| NoModem | [c47d28d — GNU AGPL v3](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/LICENSE) | LTE UE research reference and source of hardware findings acknowledged in SDR adapter. Not a linked UE runtime in the unified CMake configuration reviewed. |
| Owned ESP32Marauder fork (gitignored separate checkout) | [fe356c4 — MIT](https://github.com/haotianh9/ESP32Marauder/blob/fe356c4c6115899ed87237344189cdb742188dbc/LICENSE) | S2 legacy build dependency; original upstream notice retained. Not required by the proposed public S3 build. |

## Actual implemented work vs dependencies

| Component | Origin and evidence | Distribution decision |
| --- | --- | --- |
| S3 unified runtime, Radio HAL, scheduler, observations, Flipper compatibility, TX safety and shared DSP | Project-specific architecture under [unified firmware](firmware/esp32_firmware/unified/README.md). CMake uses ESP-IDF component interfaces; vendor gitlinks are reference trees, not a concatenated build. | Audit file-level authorship and actual linked objects. No unconditional clean-room claim. |
| S3 Wi-Fi/BLE | Public ESP-IDF 6.1.1 Wi-Fi and NimBLE APIs, project resource/measurement logic. [ESP-IDF v6.1.1 root license: Apache-2.0](https://github.com/espressif/esp-idf/blob/v6.1.1/LICENSE). | Verify actual ESP-IDF commit and per-component licenses, precompiled libraries, notices and build-map SBOM. The root Apache license alone is not a full inventory. |
| S3 SDR RX | [Adapter source](firmware/esp32_firmware/unified/components/sdr_rx/sdr_rx.c) identifies hardware register and ROM/librftest findings from ESP-SDR and NoModem. [Component build](firmware/esp32_firmware/unified/components/sdr_rx/CMakeLists.txt) lists local adapter and ESP-IDF requirements. | **Red gate.** Independent implementation is stated in source, not established by independent comparison. Check provenance and similarity against exact upstream source. If protectable upstream expression is incorporated, preserve its license and use a compatible authorized combined-work license or omit/reimplement/obtain permission. Do not rely on the current SPDX label. |
| LTE PSS/SSS/PBCH/MIB and NR synchronization/Polar decoder | The [LTE source](firmware/esp32_firmware/unified/components/cell_pss/fg_lte_pss.c), [LTE MIB](firmware/esp32_firmware/unified/components/cell_pss/fg_lte_mib.c), [NR sync](firmware/esp32_firmware/unified/components/nr_sync/fg_nr_sync.c) and [NR MIB](firmware/esp32_firmware/unified/components/nr_sync/fg_nr_mib.c) identify 3GPP TS 36.211/36.212 and 38.211/38.212 algorithms and Python vectors. NoModem and newmodem are research references; code copying or standards table reuse rights require review. | Synthetic tests are engineering evidence, not proof of clean-room implementation, standard compliance, patent freedom or live network decoding. Not a core alpha release promise. |
| Flipper FAP | [Application](firmware/flipper_app/README.md), Flipper SDK APIs, project action catalog, UART, storage, UI, agent and instrument logic; original Wi-Fi workflows were inspired by Marauder. | **Open:** trace code history and actual SDK dependencies, including copied source, headers, linked objects and generated assets. |
| Build tooling | uFBT is an independently licensed [GPLv3 tool](https://github.com/flipperdevices/flipperzero-ufbt) and is not the FAP itself. Actual installed uFBT version, SDK/API and license pin still need recording. | Build-tool license alone does not determine output license. |
| ESP PHY / other SDK libraries | [ESP PHY libraries](https://github.com/espressif/esp-phy-lib) document Apache-2.0 binary licensing; actual SDK submodule pins/linkage have not been independently recovered from the candidate build. | Include required license/notice texts in the exact bundle and SBOM after identifying every linked object. |
| Host analysis, experiments, teaching text and figures | Project measurement/analysis code, synthetic fixtures, summarized local experimental evidence and independently referenced educational sources. | Review authorship, data rights, quoted/derived figures and Python dependency licenses. Do not publish private raw captures. |

Other projects in [roadmap §8.13](docs/sdr_lte_integration_plan.md#813-upstream-project-roles-provenance-and-labreference-architecture-2026-12-23), including newmodem/nrwave, ChipCell, BirriaSDR, GNSS-SDR, OpenRTX and OpenTitan, are study/reference projects, not established dependencies of the current S3 image. Their documented roles do not prove local implementations, licenses of copied material, or qualification.

## Targeted source similarity screening (2026-12-26)

A first read-only comparison used the project's current S3 SDR adapter, main FAP and UART transport and the exact upstream pins above. C comments and whitespace were removed; a simple lexical tokenizer preserved identifiers, operators, numbers and strings. Each overlapping sequence of at least 24 tokens was counted, and coverage is the union of matching positions divided by the project's file token count. This is a conservative screening method, not semantic or legal proof; it can match ordinary API usage/register declarations and miss rewritten or renamed code.

| Our file | Upstream file | Matching 24-token windows | Longest exact token sequence | Our file coverage |
| --- | --- | ---: | ---: | ---: |
| `sdr_rx.c` (2,170 tokens) | [ESP-SDR S3 receiver](https://github.com/ESPARGOS/esp-sdr/blob/3ab3b65bb62f2d9427ee33c2c3b627427e729294/main/targets/esp32s3/receiver.c) | 23 | 46 | 2.12% |
| Same | [NoModem esp_sdr.c](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/components/esp_sdr/src/esp_sdr.c) | 0 | 0 | 0% |
| Same | [NoModem esp_sdr_rx.c](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/components/esp_sdr/src/esp_sdr_rx.c) | 0 | 0 | 0% |
| Same | [NoModem private header](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/components/esp_sdr/src/esp_sdr_priv.h) | 33 | 41 | 4.70% |
| `flippergotchi.c` (37,431 tokens) | [Marauder main app](https://github.com/0xchocolate/flipperzero-wifi-marauder/blob/13e93181f0d515fcb858cdec555cedc5364c45ea/wifi_marauder_app.c) | 11 | 30 | 0.15% |
| `uart_link.c` (1,022 tokens) | [Marauder UART](https://github.com/0xchocolate/flipperzero-wifi-marauder/blob/13e93181f0d515fcb858cdec555cedc5364c45ea/wifi_marauder_uart.c) | 0 | 0 | 0% |

These six pairwise comparisons show limited verbatim token overlap in the selected files, not proof of independent authorship. The SDR header already discloses upstream hardware research; review matched sequences and other upstream files, source history, standards tables, actual SDK linkage and earlier FAP implementations. Keep the SDR/FAP distribution gates open.

**Release disposition:** retain the same repository and the scoped custom license for original work; GPL/AGPL upstream rights are unconditional under their own terms. Prefer verified independent S3/FAP implementations and rights-cleared documentation. If an inseparable copyleft-derived combination is established, do not distribute it under MITNC; obtain permission or make a separate authorized compatible licensing decision for the affected combination, or replace/exclude the affected code. An OSI-approved license would require removing the excluded-party restriction for the work covered by it. The maintainer's explicit restriction is not silently discarded.

## Remaining release blockers

1. Produce file-level provenance and compare the SDR adapter and FAP history against relevant pinned upstream code. Record independently implemented logic versus copied/adapted expression and any required permissions. Do not claim all files are owned merely from root license text.
2. Extract linked objects from the exact RC build maps and SDK pins; generate actual artifact SBOM, component-specific license texts, copyright/attribution, and any required corresponding source/build instructions.
3. For any mandatory GPL/AGPL combination, use a compatible license for that distribution with explicit rights-holder decision or independently separate/replace the affected component. Do not distribute incompatible artifacts. Retain the custom license on separable original work only.
4. Verify rights in documentation, figures and data; standards licensing/patents and local RF use are separate from source licensing. This is a technical inventory, not legal advice or legal clearance.

The original upstream license files remain authoritative. Do not relicense vendor submodules, change their pins or present this document as a completed legal sign-off.
