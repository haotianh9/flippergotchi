# FlipperGotchi

[English](README.md) | **简体中文**

一个面向 Flipper Zero 和 ESP32-S3 的便携式无线电研究平台。

**当前处于私有开发阶段，首次公开 Alpha 尚未发布。** FlipperGotchi 将 Wi-Fi/CSI、BLE、有限长度的 SDR 测量及经过验收的低功率实验室通信整合进同一个 ESP32-S3 固件，使用统一的 Flipper Zero 界面，自动仲裁共享射频资源，并支持设备端记录及离线分析。

## 快速开始

| 我想…… | 阅读 |
| --- | --- |
| 安装并使用 FlipperGotchi | [快速入门（草稿）](docs/quickstart.md) |
| 了解支持的功能和限制 | [首发 Alpha 范围](docs/first_public_release.md#1-release-promise-and-product-scope)、[更新日志](CHANGELOG.md) |
| 构建固件或参与开发 | [构建](#构建)、[贡献指南](CONTRIBUTING.md) |
| 报告安全问题 | [安全政策](SECURITY.md) |

目前尚无公开下载的发行版本。建议的首发版本为 `v1.0.0-alpha.1`；支持的硬件型号、FAP/API 版本、固件身份及安装恢复流程均须先通过首发验收。

## 第一次公开 Alpha 的计划功能

| 功能 | 计划发布范围 |
| --- | --- |
| Wi-Fi | 被动观测、CSI 统计及经过验收的低功率实验室主动发现和自有链路数据收发 |
| BLE | 被动广播观测、低功率实验室广播及计划中的 GATT 连接通信 |
| SDR | 频谱、功率及有限长度 IQ 快照；不宣称具备绝对射频校准精度 |
| 统一无线电运行时 | 自动独占射频资源仲裁，无须日常切换固件 |
| 数据 | 结构化本地会话、数据导出及离线分析 |
| 实验性研究 | Walk Survey、适应性调度、受控实验室 SDR 发射及 LTE/NR 研究，须单独验证 |

首发主候选版默认被动接收、发射未授权，在同一个运行时提供经过验收的正常低功率 Wi-Fi/BLE 实验室通信。可选真正从编译层面关闭发射的固件；日常使用无需切换固件。现有私有实验台版本不是公开候选版。实验性 SDR 发射保留为独立验收的受控实验室研究；不宣称具备不受限制的任意射频发射、完整蜂窝终端、独立并行接收或连续全速 IQ 流式采集能力。参见[首发范围](docs/first_public_release.md)及[低功率收发规范](docs/low_power_radio_tx.md)。

## 硬件与安装

计划支持的系统由 Flipper Zero、microSD 卡、经过验收的 ESP32-S3 开发板、GPIO UART 连接及用于安装的电脑组成。候选版完成验收后，请按[快速入门](docs/quickstart.md)确认硬件要求、接线、兼容版本并完成首次测量。已有开发用户请参阅[硬件开发与恢复指南](docs/current_hardware_development_guide.md)。安装 FAP 不会自动更新 ESP32 固件。

## 开发验证（2026-12-27）

Milestone 24 **`unified-rc1-1`**（`283c3b9`，[CI 运行 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469) **6/6 全部通过**，`362` 项测试，`vendor/` 未初始化）已解决干净检出 CI 与打包问题，并在**单次连续不间断 `29.0 分钟` 的 ESP32-S3 启动会话（`boot_id=091f2e20`，`0` 重启、`0` 崩溃、`0 B` 堆内存净漂移）**上实机验收了**精确的 CI 构建产物**（`public_unified` `995,024 B` `482bf3c6...`，启动默认 `DISARMED` 且通过 `no_tx: PASS [PUBLIC_UNIFIED]`；可选编译期只收 `rx_only` `806,688 B` `b0a043c3...`，含 `0` 个发射符号；`public_release` FAP `157,856 B` `5da073b9...`，f7 / SDK `1.4.3` / API `87.1`）：

- **单次调用发射安全与真实空口 BLE GATT 对端通信（`tools/test_rc1_tx_suite.py --ble-peer`）：** **`12/12` 项 S3 与真实 BLE 对端检查在 `22.88 s` 内一次通过**（主机 Intel 蓝牙 `bleak-3.1.0` ↔ 实机 S3 `UBLE_GATT_SRV auth=enc`，名义 `-9 dBm`：未鉴权读/写触发 `ATT 0x05` 拒绝、同窗口重广播、配对 LE SC 加密与 **`3/3` IEEE CRC32 写/通知/读往返**、干净停发；`5/5` 未授权拒绝；`USDR_TX build_disabled`；Wi-Fi `2.0 dBm` / BLE `-9 dBm` 驱动回读与上限拦截）。
- **回归测试、Flipper FAP 内存优化与实机截图：** **`r7` `14/14`** 与 **`r9` `14/14`** 通过（`0` CSI 异常斜坡）；`public_release` FAP 空闲堆内存恢复至 **`39,128 B`**（精确 CI FAP `6/6` + v2 实机 `18/18` 动作与禁用排除全部通过，`0` 丢包/解析错误），已在[快速入门](docs/quickstart.md)中嵌入 **7 张脱敏实机 128×64 Flipper RPC 截图**，并完成独立示例包逐字复现（`6/6`）。
- **连续重负载启动 `091f2e20` 上的 10 分钟被动与混合压测：** **10 分钟被动压测（`18/18`，`203` 次切换）**与**10 分钟混合压测（`22/22`，`356` 次切换、`102` 次低功率实验室发射）**均保持 **内部最低可用堆 `60,088 B >= 60,000 B`** 与 **`0 B` 净变化**（如实标注 `PASS_SMOKE_ONLY`，尚未完成 60 分钟 RC3 验收）。
- **隐私、SBOM 与私有草稿暂存：** 当前工作树、解包后的发布资产与截图均通过 `tools/audit_release_privacy.py`（`0` 敏感命中）；离线验证备份与一次性隔离 `git-filter-repo` 演练确认重写历史后有效敏感泄漏为 `0`（未触碰主仓库）；SPDX 2.3 SBOM（[docs/sbom_rc1.spdx.json](docs/sbom_rc1.spdx.json)，`39` 个包 / `59` 条关系）已校验并刷新至 `283c3b9`。当前仅在私有仓库暂存草稿预发布（`v1.0.0-alpha.1-rc1.1-draft`），未创建公开标签。

**正式公开前仍开放的验收门禁（仓库保持私有）：** 完整 60 分钟连续被动与混合壁钟压测（RC3）、校准射频功率仪器实测（`sdr_calibrated=0`，TX-B）、Wi-Fi STA/SoftAP 与第二块 ESP-NOW 对端双向验证（TX-C/TX-F）、独立环境空白板初次安装与恢复演练（RC5）、维护者执行凭据轮换与在线历史重写及 GitHub 日志清理（RC6），以及维护者对 FAP GPL-3.0 链接与 `sdr_rx` 来源的 RC7 许可证门禁 G1/G2 签署。

详细证据参阅 [M24 RC1-1 实机与 CI 验收报告](experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md)、[验证矩阵](docs/flippergotchi_validation_matrix.md)、[M23 RC1-0 报告](experiments/sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md)、[M22 硬件报告](experiments/sdr_integration/r9_4_p0_ram_ota_and_ab_stats_2026-12-26.md)和[开发总结](experiments/sdr_integration/unified_radio_os_campaign_summary_2026-12-25.md)。

## 构建

首发计划提供一套匹配的 FAP/S3 固件。开发者可以普通方式克隆仓库，无需递归初始化子模块：

```sh
git clone https://github.com/haotianh9/flippergotchi.git
cd flippergotchi
```

正式公开之前，仓库访问仍受限制。当前 FAP 开发构建方式：

```sh
cd firmware/flipper_app
ufbt
```

S3 构建参阅[统一 S3 固件构建指南](firmware/esp32_firmware/unified/README.md)及其中的 ESP-IDF 环境要求。独立干净检出的可复现构建、固定工具链与发布打包仍须通过 RC2 验收。[九个可选开发参考子模块](vendor/README.md)不需要为普通使用或计划中的公开构建而下载；历史独立参考固件另有自身依赖。

## 开发者资源

- [文档索引](docs/README.md)：架构、命令、硬件、数据传输及恢复。
- [项目结构](PROJECT_STRUCTURE.md)：固件、工具、分析、测试及实验。
- [首发计划](docs/first_public_release.md)与[长期 Radio OS 路线图](docs/sdr_lte_integration_plan.md)。
- [实验证据](experiments/README.md)、[数据政策](docs/evidence_policy.md)及[公开发布隐私审查](docs/publication_privacy.md)，包括同步前的本地原始资料保全流程。
- [上游参考库](vendor/README.md)与[贡献指南](CONTRIBUTING.md)。

## 默认更新流程

参阅[硬件指南](docs/current_hardware_development_guide.md)中的已验证开发更新与恢复流程。已验证电脑经 Flipper 更新兼容运行中的 S3 固件；空白设备初次安装和无人值守恢复尚未验收。刷写须取得操作者明确授权。

## 主机 USB 数据流

控制 CDC 与主机数据流 CDC 是不同通道。参阅[传输限制](docs/current_hardware_bandwidth_constraints.md)及[开发工作流程](AGENTS.md#usb-cdc-stream)。

## 学习与科研（可选）

[学习课程](learning/README.md)是随项目维护的独立教育资源，不属于安装流程，也不是普通用户必读内容。[文档索引](docs/README.md)还提供科研笔记及实验证据入口。经过整理的课程与固件保留在同一默认分支以维持版本一致性；个人学习记录及可识别的原始数据保留在本地受保护的 Git 忽略目录中，不因公开发布清理而销毁。

## 致谢与许可证

FlipperGotchi 基于 Flipper SDK、ESP-IDF 及其组件。感谢 Flipper Zero firmware、Unleashed、ESP32 Marauder、Flipper Wi-Fi Marauder、Blackmagic ESP32-S2、FZEasyMarauderFlash、ESP-SDR、NoModem 和 **HeroesLament/newmodem（nrwave）** 提供的重要代码、协议、硬件及架构参考。这九个上游项目在可选开发参考库中具有同等地位，但并非全部属于实际链接依赖。本项目的系统工作结合了资源仲裁、仪器控制、数据记录、任务调度与测量验证。

[第三方声明与代码来源](THIRD_PARTY_NOTICES.md)提供准确的上游固定版本、许可证、技术角色、已知复用及尚待确认的代码来源问题。权利明确的原创内容采用自定义 [MITNC-1.0 源码可用许可证](LICENSE)，第三方材料仍遵循其适用许可证。

