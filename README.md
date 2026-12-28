# FlipperGotchi

**English** | [简体中文](#readme-zh-cn)

<a name="readme-english"></a>

A portable radio research platform for Flipper Zero and ESP32-S3, combining Wi-Fi, Bluetooth LE, bounded SDR observations and controlled standard laboratory communications in one radio runtime.

**Status:** private development; RC1-2 hardware baseline tested, first public alpha not yet published. Original rights-cleared material uses [MITNC-1.0](LICENSE), a custom source-available license. Distribution clearance remains open.

## Start here

| Task | Guide |
| --- | --- |
| Install and use | [Quickstart](docs/quickstart.md) |
| Download firmware when published | [Releases](https://github.com/haotianh9/flippergotchi/releases) |
| Supported scope and limitations | [First public release](docs/first_public_release.md) |
| Build or contribute | [Build](#build), [Contributing](CONTRIBUTING.md) |

## Planned first public alpha

| Feature | Scope |
| --- | --- |
| Wi-Fi | Passive observation/CSI and tested ordinary owned-link STA communications |
| BLE | Passive observation, authorized advertising and encrypted GATT server communications |
| SDR | Relative spectrum/power and bounded IQ observations, subject to source-rights clearance |
| Unified radio runtime | Shared RF resource arbitration, explicit bounded lab authorization, no routine firmware switching |
| Data | Local session recording, export and offline analysis |

The main development candidate boots passive/disarmed and uses conservative **nominal driver power settings** for standard Wi-Fi/BLE lab communication. No absolute RF calibration, independently measured emission ceiling, regulatory certification or complete cellular modem is claimed. BLE client and SoftAP are optional pending end-to-end peer tests; ESP-NOW peer communication and advanced SDR TX remain deferred research. Unqualified TX services must not be admitted as supported public actions. The optional compile-time RX-only image has separate live verification.

## Hardware and installation

Flipper Zero, microSD, supported ESP32-S3 board, GPIO UART connection and a computer. The currently demonstrated board/host and recovery workflow are described in [Quickstart](docs/quickstart.md) and the [hardware guide](docs/current_hardware_development_guide.md). Installation of the FAP does not flash the ESP32. No additional board or calibrated RF instrument is a first-alpha project requirement.

## Development evidence (2026-12-28)

The exact M26 RC1-2 CI pair (`68c1bd6`) completed two strict fresh-boot 60-minute tests (passive 24/24; mixed 28/28), Wi-Fi STA 10/10, BLE server 158/160 real peer exchanges across standalone and mixed runs, and live RX-only 6/6 plus verified rollback. Mixed minimum internal heap was 75,584 B, zero net leak and zero unintended resets. BLE client encryption and SoftAP client exchange are not yet qualified. Final M26 CI (`2cb3d1e`) passed all six jobs. See the [M26 report](experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md) and [validation matrix](docs/flippergotchi_validation_matrix.md) for exact evidence and failures.

The first release is proposed as `v1.0.0-alpha.1`. The current draft remains private until the [minimum release checklist](docs/first_public_release.md), distribution rights and approved history cleanup are complete.

## Build

Clean CI uses pinned ESP-IDF 6.1.1 and uFBT 0.2.6 / Flipper SDK 1.4.3 (API 87.1). Start with a normal clone; do not initialize optional reference submodules for the main build. See [Unified S3](firmware/esp32_firmware/unified/README.md), [FAP](firmware/flipper_app/README.md) and [pinned references](vendor/README.md). Historical reference builds have separate dependencies.

## Developer resources

[Documentation](docs/README.md) · [Project structure](PROJECT_STRUCTURE.md) · [Radio OS roadmap](docs/sdr_lte_integration_plan.md) · [Experiments](experiments/README.md) · [Data policy](docs/evidence_policy.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md)

## Default Update Path

Use the [hardware development and recovery guide](docs/current_hardware_development_guide.md). Flipper-bridge flash and rollback are demonstrated; independent blank-board onboarding is not claimed. Flash only with explicit approval.

## Host USB Stream

Control and host-stream CDC are distinct; see [transport limits](docs/current_hardware_bandwidth_constraints.md).

## Learning and research (optional)

[Learning materials](learning/README.md) are optional and not required for installation. The original research and identifying raw evidence remain protected in local ignored archives. See [publication privacy](docs/publication_privacy.md).

## Acknowledgements and license

We acknowledge the Flipper SDK, ESP-IDF and the nine peer references: Flipper Zero firmware, Unleashed, ESP32 Marauder, Flipper Wi-Fi Marauder, Blackmagic ESP32-S2, FZEasyMarauderFlash, ESP-SDR, NoModem and HeroesLament/newmodem (nrwave). [Pinned reference library](vendor/README.md) and [third-party notices](THIRD_PARTY_NOTICES.md) explain their technical roles and actual reuse. Original rights-cleared work is under [MITNC-1.0](LICENSE); third-party rights are preserved. No OSI open-source or unresolved distribution-rights claim is made.

[返回中文 / 简体中文](#readme-zh-cn)

---

<a name="readme-zh-cn"></a>

## 简体中文

[English](#readme-english) | **简体中文**

一个面向 Flipper Zero 和 ESP32-S3 的便携式无线电研究平台，将 Wi-Fi、Bluetooth LE、有限长度的 SDR 观测和受控标准实验室通信整合进同一无线电运行时。

**当前状态：** 私有开发，RC1-2 实机基线已测试，首次公开 Alpha 尚未发布。权利明确的原创材料采用自定义 [MITNC-1.0 源码可用许可证](LICENSE)，分发权利审查仍未完成。

### 快速开始

| 需求 | 文档 |
| --- | --- |
| 安装与使用 | [快速入门](docs/quickstart.md) |
| 发行后下载固件 | [Releases](https://github.com/haotianh9/flippergotchi/releases) |
| 首发功能范围与限制 | [首发计划](docs/first_public_release.md) |
| 构建和参与开发 | [构建](#构建)、[贡献指南](CONTRIBUTING.md) |

### 第一次公开 Alpha 的计划功能

| 功能 | 范围 |
| --- | --- |
| Wi-Fi | 被动观测、CSI 及经过实测的自有 STA 链路正常通信 |
| BLE | 被动广播观测、经授权的广播及加密 GATT 服务端通信 |
| SDR | 相对频谱、功率及有限长度 IQ 观测，须完成源码分发权利审查 |
| 统一无线电运行时 | 共享射频资源仲裁、明确的有界实验室授权，无须日常切换固件 |
| 数据 | 本地会话记录、导出及离线分析 |

主开发候选版默认被动接收、发射未授权，标准 Wi-Fi/BLE 实验室通信采用保守的**驱动标称功率设置**。不宣称具备绝对射频校准精度、独立实测发射功率上限、无线电合规认证或完整蜂窝通信终端。BLE 客户端与 SoftAP 须完成真实对端实验才纳入支持；ESP-NOW 双向通信及高级 SDR 发射推迟至后续研究。未验收的 TX 服务不得作为正式支持的公开操作。可选编译期纯接收固件已单独进行实机验证。

### 硬件与安装

Flipper Zero、microSD、受支持的 ESP32-S3 开发板、GPIO UART 连接及电脑。已测试硬件、主机和恢复流程见[快速入门](docs/quickstart.md)和[硬件指南](docs/current_hardware_development_guide.md)。安装 FAP 不会自动刷写 ESP32。首发项目不要求额外开发板或校准射频仪器。

### 开发验证（2026-12-28）

M26 RC1-2 的准确 CI 固件（`68c1bd6`）通过两次独立冷启动的严格60分钟测试（被动 24/24、混合 28/28）、Wi-Fi STA 10/10、BLE 服务端独立及混合实验合计 158/160 次真实通信，以及纯接收固件 6/6 和回滚验证。混合测试最低内部堆为 75,584 B，无净内存泄漏或非预期重启。BLE 客户端加密交换及 SoftAP 客户端通信尚未验收。最终 M26 CI（`2cb3d1e`）六项任务全部通过。具体实验及失败记录见 [M26 报告](experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md)及[验证矩阵](docs/flippergotchi_validation_matrix.md)。

首发拟定版本为 `v1.0.0-alpha.1`。完成[最小首发清单](docs/first_public_release.md)、分发权利审查及已批准的历史清理前，发布草稿仍保持私有。

### 构建

干净 CI 固定 ESP-IDF 6.1.1、uFBT 0.2.6 与 Flipper SDK 1.4.3（API 87.1）。普通克隆即可，主固件构建不要求初始化可选参考子模块。参见[统一 S3 固件](firmware/esp32_firmware/unified/README.md)、[Flipper 应用](firmware/flipper_app/README.md)及[固定版本参考库](vendor/README.md)。历史参考固件另有自身依赖。

### 开发者资源

[文档索引](docs/README.md) · [项目结构](PROJECT_STRUCTURE.md) · [Radio OS 路线图](docs/sdr_lte_integration_plan.md) · [实验](experiments/README.md) · [数据政策](docs/evidence_policy.md) · [更新日志](CHANGELOG.md) · [安全政策](SECURITY.md)

### 默认更新流程

参阅[硬件开发与恢复指南](docs/current_hardware_development_guide.md)。已验证经 Flipper 的固件更新及回滚；不宣称已完成独立空白板安装。刷写须取得明确授权。

### 主机 USB 数据流

控制与主机数据流 CDC 是不同通道，参见[传输限制](docs/current_hardware_bandwidth_constraints.md)。

### 学习与科研（可选）

[学习课程](learning/README.md)不是普通安装的必要步骤。原始科研数据和可识别的实验记录完整保留在本地受保护的 Git 忽略目录中，参见[公开发布隐私政策](docs/publication_privacy.md)。

### 致谢与许可证

感谢 Flipper SDK、ESP-IDF 及九个同等地位的上游参考项目：Flipper Zero firmware、Unleashed、ESP32 Marauder、Flipper Wi-Fi Marauder、Blackmagic ESP32-S2、FZEasyMarauderFlash、ESP-SDR、NoModem、HeroesLament/newmodem（nrwave）。具体技术贡献、固定版本及复用来源见[参考库](vendor/README.md)和[第三方声明](THIRD_PARTY_NOTICES.md)。权利明确的原创内容保留 [MITNC-1.0](LICENSE)，第三方权利不变；不宣称为 OSI 开源软件，也不将待审分发权利写为已解决。

[返回 English](#readme-english)
