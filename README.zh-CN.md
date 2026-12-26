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

## 开发验证（2026-12-26）

最新单固件 `unified-r9-3` 私有实验室版通过了两套各 14 项工程回归及短时 SDR 发射实机试验。其自动授权与未校准发射功率尚不能满足公开低功率验收。10 分钟多服务压力测试没有净堆内存损失或非预期重启，但内部可用内存最低值未达到验收门槛（26,244 B，要求 60,000 B）。LTE/NR 合成 OFDM 信号自测通过；室内环境扫频未检测到有效小区。上述结果不能替代公开统一固件候选版的验收。

[验证矩阵](docs/flippergotchi_validation_matrix.md)记录正式验收状态，[M21 硬件报告](experiments/sdr_integration/r9_3_sdr_tx_trials_2026-12-26.md)和[M20 压力测试](experiments/sdr_integration/r9_2_e2e_mib_and_r8_soak_2026-12-26.md)提供具体实验依据，[开发总结](experiments/sdr_integration/unified_radio_os_campaign_summary_2026-12-25.md)记录统一架构的发展过程。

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

[第三方声明与代码来源](THIRD_PARTY_NOTICES.md)提供准确的上游固定版本、许可证、技术角色、已知复用及尚待确认的代码来源问题。权利明确的原创内容采用自定义 [MITNC-1.0 源码可用许可证](LICENSE)，第三方材料仍遵循其适用许可证。本项目不宣称为 OSI 开源软件。S3/FAP 分发许可仍待确认。

中英文 README 应随同一版本同步更新。其他技术文档目前主要使用英文。
