# FlipperGotchi

**English** | [简体中文](#readme-zh-cn)

<a name="readme-english"></a>

A portable radio research platform for Flipper Zero and ESP32-S3. It combines Wi-Fi, Bluetooth LE, SDR observations, and laboratory communications in one radio runtime.

**Status (2027-01-02):** Resynchronized [`v1.0.0-alpha.1` GitHub Pre-Release](https://github.com/haotianh9/flippergotchi/releases/tag/v1.0.0-alpha.1) (`635c5d65`, Pre-Release ID `505750016`, `6/6` CI GREEN) and the printed, assembled [`hardware/s3_backpack/`](hardware/s3_backpack/README.md) enclosure are live on public `master` (`016a1a4`). Active integration on `develop` adds Native USB (`303A:1001`) 16k IQ batch capture, a decoupled local Radio Observatory + loopback UI, CSI RX-descriptor bounds protection, a completed **12-hour unattended Space Observatory run** (`29,884/29,884` CRC32), and **`WP-HW1`–`WP-HW5` connected-hardware hardening** (live recovery + retry, slew-aware windowed UTC clock fit `46.56 → 1.46 ms`, Theil–Sen BLE drift, concurrent dual-RX `SALSAT` pass with negative-control refutation, and `1,017/1,017` 5-modality live scheduler replay parity) under the [Post-Release Development Plan](docs/sdr_lte_integration_plan.md#9-post-release-development-plan).

## Start here

| Task | Guide |
| --- | --- |
| Download `v1.0.0-alpha.1` pre-release | [Release `v1.0.0-alpha.1`](https://github.com/haotianh9/flippergotchi/releases/tag/v1.0.0-alpha.1) |
| Install and use | [Quickstart](docs/quickstart.md) |
| Supported scope, limits, and governance | [First public release](docs/first_public_release.md) |
| Post-release 7-stage roadmap & `develop` workflow | [Post-release development plan](docs/sdr_lte_integration_plan.md#9-post-release-development-plan) |
| Build or contribute | [Build](#build), [Contributing](CONTRIBUTING.md) |

## Features

| Feature | Scope |
| --- | --- |
| Wi-Fi | Passive scanning, CSI, and STA communication with an owned network |
| BLE | Passive observation, authorized advertising and encrypted GATT server communications |
| SDR | Spectrum, relative power, and bounded IQ snapshots |
| Unified radio runtime | Shared RF resource management and authorized lab sessions within one firmware |
| Data | Local session recording, export and offline analysis |

The firmware starts in passive receive mode. Users can authorize Wi-Fi and BLE communication sessions. The radio runtime manages transmit power, task duration, and RF resources. The project also builds an RX-only firmware for passive experiments. See the [release checklist](docs/first_public_release.md) for feature status and [power policy](docs/low_power_radio_tx.md) for settings.

## Hardware and installation

You need a Flipper Zero, microSD card, ESP32-S3 board, UART wiring, and a computer. See [Quickstart](docs/quickstart.md) and the [hardware guide](docs/current_hardware_development_guide.md) for the tested setup and firmware installation. An optional 3D-printed and assembled clip-on enclosure for the short-form `57 × 28 mm` ESP32-S3 board and silicone-sleeved Flipper Zero is in [hardware/s3_backpack/](hardware/s3_backpack/README.md) (CC BY-NC-SA derived CAD/STL/3MF models; see [attribution](hardware/s3_backpack/ATTRIBUTION.md)).

## Release and `develop` bench evidence (`2026-12-28` – `2026-12-31`)

- **`v1.0.0-alpha.1` (`635c5d65`, `master` `016a1a4`):** The M26 RC1-2 ESP32-S3 firmware passed two independent 60-minute runs from separate boots (passive `24/24`, `3,613.356 s`, `80,380 B` heap floor; mixed `--ble-peer` `28/28`, `3,609.633 s`, `75,584 B` heap floor, `0 B` net leak, `0` unintended resets), Wi-Fi STA `10/10` (`30/30` CRC32), BLE GATT server `158/160` real peer exchanges (`9/10` standalone + `149/150` mixed) plus post-fix `14/14` smoke and silence verification, and live `rx_only` `6/6` with verified rollback. The scoped `public_release` Flipper FAP (`152,812 B`, `36` qualified actions) passed live `8/8` qualified actions and `5/5` fail-closed exclusions (`LabAP`, `GattCli`, `LabESPNow`, `Deauth`, `SDRTx`). SoftAP (`LabAP`), BLE GATT client (`GattCli`), and ESP-NOW (`LabESPNow`) remain in `dev`; `sdr_calibrated=0` and `LTE_RX:0`.
- **`develop` (`88de856`, `v1.0.0-alpha.2` bench candidate & Space Observatory Phase 1):** Passed Native USB (`303A:1001`) `100/100` 16,380-sample IQ8 bursts (`359.31 KB/s`, `0` CRC errors), Flipper CC1101 passive observation (`dev` compile-gated), `2 × 60 min` fresh-boot passive/mixed soaks (`75,104 B` / `70,304 B` heap floors, `0 B` drift, `19` malformed HT A-MPDU CSI frames safely recycled by the `libpp.a` descriptor guard), 1-hour segmented Observatory + concurrent UI soak (`235/235` segments, `2,350` bursts, `0` UI HTTP errors), and live `rx_only` + rollback ([2026-12-31 report](experiments/sdr_integration/alpha2_candidate_endurance_observatory_qual_2026-12-31.md)). Space Observatory Phase 1 adds clean-room receiver diagnostics (`R01–R09`), BLE 1M GFSK raw-IQ decoding, UTC clock mapping, OMM/TLE + SatNOGS catalogs, Vallado SGP4 verification, Doppler-aligned tracking, and constrained $\chi^2_s$ attribution ([§9.11](docs/sdr_lte_integration_plan.md#911-sprint-6-reliability-hardening-and-space-observatory-roadmap-so-01so-09)).

Live multi-branch RC6 Git history cleanup and remote purge completed on `2026-12-31` (`0` effective sensitive leaks across live history), and owner publication governance follow-ups (RC6 outside-Git items and RC7 G1/G2/FAP-G4 scope) closed by owner sign-off on `2027-01-01`. All tracked original Python files across `tools/`, `analysis/`, and `tests/` carry `100%` `LicenseRef-MITNC-1.0` SPDX headers and Gate G5 is `CLEAR`. See the [M26 report](experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md), [2026-12-31 `alpha.2` bench report](experiments/sdr_integration/alpha2_candidate_endurance_observatory_qual_2026-12-31.md), [Space Observatory live report](experiments/sdr_integration/space_observatory_live_diagnostics_ble_sat_2026-12-31.md), [12-hour desktop campaign report](experiments/sdr_integration/space_observatory_12h_desktop_campaign_2027-01-01.md), [2027-01-02 live hardware hardening & scheduler parity report](experiments/sdr_integration/live_hw_hardening_dual_sat_sched_2027-01-02.md), [validation matrix](docs/flippergotchi_validation_matrix.md), [release checklist](docs/first_public_release.md), and [publication privacy audit](docs/publication_privacy.md) for measured evidence, failures, and remaining physical/field experiments.

## Post-release development and branching

`master` tracks validated releases (`v1.0.0-alpha.1` `635c5d65` + `hardware/s3_backpack/` `016a1a4`); active development integrates on `develop` (`88de856`) via short-lived `feature/*` branches under the same 6-job CI, CSI guard compatibility gate, and privacy rules. The [Post-Release Development Plan](docs/sdr_lte_integration_plan.md#9-post-release-development-plan) orders Stages 1–7 alongside Sprint 6 reliability hardening and Space Observatory (`SO-01..SO-09`): standard communications and portable `3 × 30 min` Walk Survey (`alpha.2`), shared 16k IQ/DSP and receiver characterization (`alpha.3`), live LTE/NR Band 1/7 broadcast decoding (`alpha.3–alpha.4`), local Radio & Space Observatory + Flipper Sub-GHz CC1101 (`alpha.4`), autonomous cross-protocol scheduling (`beta.1`), and conditional hardware extensions.

## Build

Clean CI uses pinned ESP-IDF 6.1.1 and uFBT 0.2.6 / Flipper SDK 1.4.3 (API 87.1). Start with a normal clone. The main build uses the pinned SDK; the reference submodules are optional. See [Unified S3](firmware/esp32_firmware/unified/README.md), [FAP](firmware/flipper_app/README.md) and [pinned references](vendor/README.md). Historical reference builds have separate dependencies.

## Developer resources

[Documentation](docs/README.md) · [Project structure](PROJECT_STRUCTURE.md) · [3D-printed S3 enclosure](hardware/s3_backpack/README.md) · [Radio OS roadmap](docs/sdr_lte_integration_plan.md) · [Post-release plan](docs/sdr_lte_integration_plan.md#9-post-release-development-plan) · [Experiments](experiments/README.md) · [Data policy](docs/evidence_policy.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md)

## Default Update Path

The tested update and rollback procedure uses the Flipper bridge. Follow the [hardware development and recovery guide](docs/current_hardware_development_guide.md). Obtain operator approval before flashing.

## Host USB Stream

Control and host-stream CDC are distinct; see [transport limits](docs/current_hardware_bandwidth_constraints.md).

## Learning and research (optional)

[Learning materials](learning/README.md) cover the underlying radio and networking concepts. The original research and identifying raw evidence remain protected in local ignored archives. See [publication privacy](docs/publication_privacy.md).

## Acknowledgements and license

We acknowledge the Flipper SDK, ESP-IDF and the nine peer references: Flipper Zero firmware, Unleashed, ESP32 Marauder, Flipper Wi-Fi Marauder, Blackmagic ESP32-S2, FZEasyMarauderFlash, ESP-SDR, NoModem and HeroesLament/newmodem (nrwave). [Pinned reference library](vendor/README.md) and [third-party notices](THIRD_PARTY_NOTICES.md) explain their technical roles and actual reuse. Original material with established distribution rights uses the [MITNC-1.0 source-available license](LICENSE). Third-party material retains its applicable license. See the [distribution checklist](docs/mitnc_permissions_and_clearance_pack.md).

[简体中文](#readme-zh-cn)

---

<a name="readme-zh-cn"></a>

## 简体中文

[English](#readme-english) | **简体中文**

FlipperGotchi 是面向 Flipper Zero 和 ESP32-S3 的便携式无线电研究平台。项目将 Wi-Fi、低功耗蓝牙（BLE）、SDR 观测及实验室通信整合到同一套无线电固件中。

**当前状态（2027-01-02）：** 公开仓库 `master` 分支（`016a1a4`）包含已重新同步的 [`v1.0.0-alpha.1` GitHub 预发布版](https://github.com/haotianh9/flippergotchi/releases/tag/v1.0.0-alpha.1)（`635c5d65`，Pre-Release ID `505750016`，`6/6` CI 通过）与已完成打印装配的 3D 打印外壳 [`hardware/s3_backpack/`](hardware/s3_backpack/README.md)。`develop` 分支按[首发后开发计划](docs/sdr_lte_integration_plan.md#9-post-release-development-plan)推进原生 USB（`303A:1001`）16k IQ 批量采集、解耦本地无线电观测站与回环 UI、CSI RX 描述符越界保护、**12 小时无人值守桌面长跑**（`29,884/29,884` CRC32）以及 **`WP-HW1`–`WP-HW5` 实机加固**（`revert_baud_and_recover_idle` 恢复重试、窗口化 UTC 时钟模型 `46.56 → 1.46 ms`、Theil–Sen 稳健 BLE 漂移、双接收机并发 `SALSAT` 过境与负对照证伪，以及 `1,017/1,017` 5 模态实机调度回放一致性验证）。

### 快速开始

| 需求 | 文档 |
| --- | --- |
| 下载 `v1.0.0-alpha.1` 预发布版 | [Release `v1.0.0-alpha.1`](https://github.com/haotianh9/flippergotchi/releases/tag/v1.0.0-alpha.1) |
| 安装与使用 | [快速入门](docs/quickstart.md) |
| 首发功能范围、限制与治理状态 | [首发计划](docs/first_public_release.md) |
| 首发后 7 阶段路线图与 `develop` 分支流程 | [首发后开发计划](docs/sdr_lte_integration_plan.md#9-post-release-development-plan) |
| 构建和参与开发 | [构建](#构建)、[贡献指南](CONTRIBUTING.md) |

### 功能

| 功能 | 范围 |
| --- | --- |
| Wi-Fi | 被动扫描、CSI 测量及自有网络的 STA 通信 |
| BLE | 被动广播观测、经授权的广播及加密 GATT 服务端通信 |
| SDR | 频谱、相对功率及有限长度的 IQ 快照 |
| 统一无线电运行时 | 在同一固件中统一管理射频资源和实验室通信任务 |
| 数据 | 本地会话记录、导出及离线分析 |

固件默认处于被动接收状态。用户授权后，可开展 Wi-Fi 和 BLE 通信实验。系统统一管理发射功率、任务时长和射频资源。项目同时提供纯接收固件的构建选项。各项功能的开发进度见[首发计划](docs/first_public_release.md)，功率设置见[收发规范](docs/low_power_radio_tx.md)。

### 硬件与安装

准备 Flipper Zero、microSD 卡、ESP32-S3 开发板、UART 接线和电脑。已测试的硬件及固件安装流程见[快速入门](docs/quickstart.md)和[硬件指南](docs/current_hardware_development_guide.md)。适配 `57 × 28 mm` 短板 ESP32-S3 与硅胶套 Flipper Zero 的可选 3D 打印背夹外壳（已完成打印与装配）见 [hardware/s3_backpack/](hardware/s3_backpack/README.md)（衍生 CAD/STL/3MF 模型遵循 CC BY-NC-SA，见[原作署名](hardware/s3_backpack/ATTRIBUTION.md)）。

### 发布与 `develop` 实机验证（2026-12-28 – 2026-12-31）

- **`v1.0.0-alpha.1`（`635c5d65`，`master` `016a1a4`）：** M26 RC1-2 的 ESP32-S3 固件通过两次独立启动的 60 分钟实机测试（被动 `24/24`、`3,613.356 s`、最低内部堆 `80,380 B`；混合 `--ble-peer` `28/28`、`3,609.633 s`、最低内部堆 `75,584 B`，无净泄漏、无非预期重启）、Wi-Fi STA `10/10`（`30/30` CRC32）、BLE GATT 服务端合计 `158/160` 次真实通信（独立 `9/10` + 混合 `149/150`）及修复后 `14/14` 套件与停发静默验证，以及 `rx_only` `6/6` 与回滚验证。`public_release` Flipper 应用（`152,812 B`、`36` 项已验证动作）通过实机 `8/8` 已支持动作与 `5/5` 默认拒绝测试（`LabAP`、`GattCli`、`LabESPNow`、`Deauth`、`SDRTx`）。`LabAP`、`GattCli` 和 `LabESPNow` 保留在 `dev` 配置中；`sdr_calibrated=0`、`LTE_RX:0`。
- **`develop`（`88de856`，`v1.0.0-alpha.2` 台架候选与空间观测站第一阶段）：** 已通过原生 USB（`303A:1001`）`100/100` 组 16,380 采样 IQ8 采集（`359.31 KB/s`、`0` CRC 错误）、Flipper CC1101 被动观测（`dev` 编译门控）、`2 × 60 min` 独立冷启动被动/混合耐久测试（最低堆 `75,104 B` / `70,304 B`、`0 B` 净漂移，`libpp.a` 描述符边界保护安全回收 `19` 帧截断 HT A-MPDU CSI 异常帧）、1 小时分段观测站与并发 UI 压测（`235/235` 分段、`2,350` 组突发、`0` HTTP 错误）以及实机 `rx_only` 与回滚（[2026-12-31 报告](experiments/sdr_integration/alpha2_candidate_endurance_observatory_qual_2026-12-31.md)）。空间观测站第一阶段新增原创接收机诊断（`R01–R09`）、BLE 1M GFSK 原始 IQ 解码、UTC 时钟映射、OMM/TLE + SatNOGS 目录、Vallado SGP4 校验、多普勒对齐弱信号积分与约束 $\chi^2_s$ 归因（[§9.11](docs/sdr_lte_integration_plan.md#911-sprint-6-reliability-hardening-and-space-observatory-roadmap-so-01so-09)）。

多分支 RC6 Git 历史清理与远端清除已于 `2026-12-31` 完成（在线远端历史 `0` 项有效敏感泄漏），RC6 仓库外后续与 RC7（G1/G2/FAP-G4）发布治理项已于 `2027-01-01` 经所有者确认关闭。`tools/`、`analysis/` 和 `tests/` 下全部原创 Python 文件保持 `100%` `LicenseRef-MITNC-1.0` SPDX 声明，Gate G5 为 `CLEAR`。完整实验数据、失败记录及剩余物理外场实验见 [M26 报告](experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md)、[2026-12-31 `alpha.2` 台架报告](experiments/sdr_integration/alpha2_candidate_endurance_observatory_qual_2026-12-31.md)、[空间观测站实机报告](experiments/sdr_integration/space_observatory_live_diagnostics_ble_sat_2026-12-31.md)、[12 小时桌面长跑报告](experiments/sdr_integration/space_observatory_12h_desktop_campaign_2027-01-01.md)、[2027-01-02 实机加固与调度回放一致性报告](experiments/sdr_integration/live_hw_hardening_dual_sat_sched_2027-01-02.md)、[验证矩阵](docs/flippergotchi_validation_matrix.md)、[首发计划](docs/first_public_release.md)与[公开发布隐私审查](docs/publication_privacy.md)。

### 首发后开发与分支流程

`master` 保存已验证发布（`v1.0.0-alpha.1` `635c5d65` 及 `hardware/s3_backpack/` `016a1a4`）；日常开发在 `develop`（`88de856`）及短期 `feature/*` 分支集成，并沿用 6 项 CI、CSI 描述符保护兼容性门禁与隐私规则。[首发后开发计划](docs/sdr_lte_integration_plan.md#9-post-release-development-plan)整合 7 阶段路线图、Sprint 6 可靠性加固与空间观测站（`SO-01..SO-09`）：标准通信与便携式 `3 × 30 min` Walk Survey（`alpha.2`）、16k IQ/DSP 与接收机表征（`alpha.3`）、Band 1/7 真实 LTE/NR 广播解码（`alpha.3–alpha.4`）、本地无线电与空间观测站及 Flipper Sub-GHz CC1101（`alpha.4`）、跨协议自主观测调度（`beta.1`）以及按需硬件扩展。

### 构建

干净 CI 固定 ESP-IDF 6.1.1、uFBT 0.2.6 与 Flipper SDK 1.4.3（API 87.1）。普通克隆即可。主固件使用固定版本的 SDK 构建，参考子模块供开发时选用。参见[统一 S3 固件](firmware/esp32_firmware/unified/README.md)、[Flipper 应用](firmware/flipper_app/README.md)及[固定版本参考库](vendor/README.md)。历史参考固件另有自身依赖。

### 开发者资源

[文档索引](docs/README.md) · [项目结构](PROJECT_STRUCTURE.md) · [3D 打印 S3 背夹外壳](hardware/s3_backpack/README.md) · [Radio OS 路线图](docs/sdr_lte_integration_plan.md) · [首发后开发计划](docs/sdr_lte_integration_plan.md#9-post-release-development-plan) · [实验](experiments/README.md) · [数据政策](docs/evidence_policy.md) · [更新日志](CHANGELOG.md) · [安全政策](SECURITY.md)

### 默认更新流程

固件更新与回滚采用已经验证的 Flipper 桥接流程，参阅[硬件开发与恢复指南](docs/current_hardware_development_guide.md)。刷写前须取得操作者授权。

### 主机 USB 数据流

控制与主机数据流 CDC 是不同通道，参见[传输限制](docs/current_hardware_bandwidth_constraints.md)。

### 学习与科研（可选）

[学习课程](learning/README.md)介绍无线电与网络通信的基本原理。原始科研数据和可识别的实验记录完整保留在本地受保护的 Git 忽略目录中，参见[公开发布隐私政策](docs/publication_privacy.md)。

### 致谢与许可证

感谢 Flipper SDK、ESP-IDF 及九个同等地位的上游参考项目：Flipper Zero firmware、Unleashed、ESP32 Marauder、Flipper Wi-Fi Marauder、Blackmagic ESP32-S2、FZEasyMarauderFlash、ESP-SDR、NoModem、HeroesLament/newmodem（nrwave）。具体技术贡献、固定版本及复用来源见[参考库](vendor/README.md)和[第三方声明](THIRD_PARTY_NOTICES.md)。权利明确的原创材料采用 [MITNC-1.0 源码可用许可证](LICENSE)，第三方材料遵循各自的许可证。分发范围见[许可证审查清单](docs/mitnc_permissions_and_clearance_pack.md)。

[返回 English](#readme-english)
