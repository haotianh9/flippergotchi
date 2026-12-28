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

## 开发验证（2026-12-28）

Milestone 26 **`unified-rc1-2`**（`68c1bd6`，[CI 运行 52259810259](https://github.com/haotianh9/flippergotchi/actions/runs/52259810259) **6/6 全部通过**，`406/406` 项测试，`vendor/` 未初始化，MITNC `Gate G5: CLEAR`，`17/17` CI `SHA256SUMS.txt` 校验一致）修复了 M25 的 53.6 分钟挂起（新增 `app_main` TWDT、RTC 故障诊断、`rf_uncertain` 失效锁定、有界 NimBLE/Wi-Fi 清理、`UBLE_GATT_CLI svc=1` RPA 发现及 TCP 重试），并在实机上独立验收了**精确的 CI 构建产物**（`public_unified` `1,007,440 B` `f0b3f9f6...`、`rx_only` `813,840 B` `dac6954a...`、`public_release` FAP `157,860 B` `3e175ff9...`）：

- **冷启动严格 60 分钟被动与 60 分钟混合（`--ble-peer`）耐力压测全部通过（M26 阶段 3A–3B，RC3 / TX-E）：**
  - **60 分钟被动（`PASSIVE_60MIN_QUALIFIED`，`24/24` PASS）：** 独立冷启动 `boot_id=3c3db584`，S3 连续运行 **`3,613.356 s`**（主机 `3,614.247 s`），`308` 轮，**`1,231` 次跨服务切换**，**`3,091/3,091` 条命令全部应答**，最低内部空闲堆 **`80,380 B`**（`>=60,000 B`），**净堆变化 `0 B`**，`0` 重启/斜坡/故障/丢包，`tx_always_disarmed=True`。
  - **60 分钟混合（`MIXED_60MIN_QUALIFIED`，`28/28` PASS）：** 独立冷启动 `boot_id=fbe7b600`，S3 连续运行 **`3,609.633 s`**（主机 `3,610.570 s`），`150` 轮，**`1,049` 次跨服务切换**，`300` 次低功率实验室发射（`150` SoftAP `<=8 qdBm` + `150` BLE GATT `-9 dBm`，`0` SDR TX），**`149/150` 次真实加密 BLE GATT 双向通信通过**（`298` 写/`298` 读/`298` 通知，`0` CRC 错误），**`2,711/2,711` 条命令全部应答**，最低内部堆 **`75,584 B`**，**净堆变化 `0 B`**，`0` 重启/斜坡/故障/丢包，`rf_owner_final=IDLE`，`final_tx_armed=0`。
- **Wi-Fi STA `10/10`、BLE 服务端 `9/10` + `149/150` 混合、`UFAULT_SELFTEST`、R7/R9 `14/14` 与 CI-FAP `11/11`（M26 阶段 2）：** 真实局域网 Wi-Fi STA 通过 **`10/10`**（`5/5` UDP + `5/5` TCP，`30/30` CRC32，`0` 超时，`75,468 B` 底线）；BLE 服务端 **`9/10`**（`27` 写/`27` 读/`27` 通知，`75,176 B` 底线；第 10 次 S3 `ok=1`，主机 `bleak` 漏扫）叠加混合压测 `149/150`；BLE 客户端（`UBLE_GATT_CLI svc=1`）已验证 RPA `discovered=1` 与 `connected=1`（受 Win11 非打包 Win32 `GattServiceProvider` `auth_reject` 限制，完整加密回环 `0/1`）；阶段 2A `14/15`（`UFAULT_SELFTEST ok=1`；主机 WinRT 异步状态竞态已于测后修复）；R7/R9 **`14/14`**，全部 `11` 项 CI-FAP 动作与禁用排除通过（`0` 丢包/解析错误/重启；Flipper 堆内存 `idle_before=142,632 B`、`running_csipsum=39,432 B`、`idle_after=25,816 B`；`Deauth`/`SDRTx` 失效关闭拒绝）。
- **实机 CI `rx_only`（`6/6`）+ 回滚校验与私有草稿（M26 阶段 4 与 RC5–RC7）：** 实机刷写 CI `rx_only`（`dac6954a...`）通过 `test_rc1_tx_suite.py --profile rx_only --require-fault-selftest` **`6/6`**（全部 `7` 条 TX 命令返回 `build_disabled err=262`，Flipper `LabStat` 记录 `PROFILE:rx_only LAB_TX:0`），并完成回滚至 CI `public_unified` 的 `3/3` 哈希与启动验证（`boot_id=802dfb84`）。保留 M25 的 RC5 干净主机演练、RC6 本地原始文件备份与更新后的 RC1-2 离线 Git 包、RC7 取证档案与 `Gate G5: CLEAR`；**私有仓库草稿预发布**已更新至 `68c1bd6`，仓库保持**私有**且无公开标签。

**正式公开前仍开放的验收门禁（仓库保持私有）：** 校准外部射频功率仪器实测（`sdr_calibrated=0`，TX-B）、非 Win32 BLE 外设上的客户端加密回环与独立 `10/10` BLE 服务端重复测试（当前 `9/10` + 混合 `149/150`）、SoftAP 真实客户端对端（`sta_joined=0`）与第二块 ESP-NOW 对端（TX-C/TX-D/TX-F）、S2 `COM11` 物理重新插拔、空白开发板实机 USB 初次安装与直接回滚（RC5）、维护者执行凭据轮换与在线历史重写及 GitHub 日志清理（RC6 `NO-GO`），以及维护者签署 RC7 MITNC 门禁 G1/G2/G4（RC7 `NO-GO`）与 RC9 公开批准。

详细证据参阅 [M26 RC1-2 实机验收报告](experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md)、[M25 最终验收与挂起根因报告](experiments/sdr_integration/rc1_1_final_qualification_2026-12-28.md)、[M24 RC1-1 报告](experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md)、[RC5 干净主机演练报告](experiments/sdr_integration/rc5_onboarding_rehearsal_2026-12-28.md)、[验证矩阵](docs/flippergotchi_validation_matrix.md)和[开发总结](experiments/sdr_integration/unified_radio_os_campaign_summary_2026-12-25.md)。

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

