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

Milestone 24 **`unified-rc1-1`**（`283c3b9`，[CI 运行 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469) **6/6 全部通过**，`362` 项测试，`vendor/` 未初始化）在**单次连续不间断 `29.0 分钟` 的 ESP32-S3 启动会话（`boot_id=091f2e20`）**上实机验收了**精确的 CI 构建产物**（`public_unified` `995,024 B` `482bf3c6...` 默认 `DISARMED`；可选编译期只收 `rx_only` `806,688 B` `b0a043c3...`；`public_release` FAP `157,856 B` `5da073b9...`）。Milestone 25 随后在该**冻结的 `283c3b9` 产物对（零固件/FAP 修改）**上执行最终实机验收，并合入 RC5/RC6/RC7 非破坏性交付物：

- **真实 Wi-Fi STA 与 10 次 BLE GATT 服务端重复验证（M25 阶段 1–2A）：** 真实局域网 Wi-Fi STA（`UWIFI_JOIN` ↔ 主机 `sta-peer-server`，未中断主机网络）通过 **`9/10`**（`5/5` UDP + `4/5` TCP，`27/27` IEEE CRC32 校验包，`0` 错误，`10/10` 发射后 CSI `0` 异常斜坡；第 10 次偶发 3 s TCP 连接超时后安全回退）。真实 BLE GATT 服务端（`UBLE_GATT_SRV` ↔ Windows `bleak-3.1.0`）通过 **`10/10`**（`10/10` 未鉴权 `ATT 0x05` 拒绝、同窗口重广播、LE SC 配对、`30` 写/`60` 读/`30` 通知、`0` CRC 错误、往返延迟 `56.5–241.0 ms`、`10/10` 停发静默与 CSI 恢复）。BLE 客户端（`UBLE_GATT_CLI`）如实标注为 `BLOCKED_NO_BLE_PERIPHERAL_PEER`（WinRT RPA 地址不可见）。
- **Flipper `public_release` 工作流、异常恢复与实机截图（M24–M25 阶段 3）：** **`r7` `14/14`**、**`r9` `14/14`**，FAP 空闲堆内存 **`39,128 B`**，**`12/12`** 动作与禁用排除 + 单会话交互 `LabArm → BLEAdv（201.9 ms 中途 STOP）→ LabDisarm` + **`12/12`** 异常串口恢复全部通过（`0` 丢包/解析错误/重启），[快速入门](docs/quickstart.md)已嵌入 **7 张脱敏实机截图**并完成示例包逐字复现（`6/6`）。
- **耐力压测现状 — 10 分钟冒烟通过 vs. 阶段 4A 60 分钟被动压测 `FAIL`（M24–M25）：** M24 的 10 分钟被动（`18/18`）与混合（`22/22`）压测均通过（`60,088 B` 底线，`0 B` 漂移，`PASS_SMOKE_ONLY`）。M25 阶段 4A 冷启动 60 分钟被动压测（`boot_id=06ded3f1`）稳定运行 **`53.51 分钟`（`3,210.604 s` S3 运行时间、`2,720/2,720` 命令成功、`1,087` 次切换、`6,508` 次租约、最低堆 `80,428 B`、`0 B` 漂移）** 后在 **`seq=2721`（`USCHED`，后续 `129` 条命令无响应）** 静默挂起，如实判定 **`FAIL`**。根因定位为 `app_main` 未注册 TWDT 且在 `1,627+` 次 NimBLE 完整启停循环中阻塞于 `esp_nimble_hci_deinit()` / `nimble_port_stop()` 无超时等待；耐力评测脚本盲区已修复为失效即关闭（`265380b`）。阶段 4B（60 分钟混合压测）与阶段 5（`rx_only` 抽检与回滚）标注为 **`BLOCKED_S3_HUNG_NEEDS_PHYSICAL_RST`**。
- **RC5/RC6/RC7 非破坏性交付与私有草稿：** RC5 干净主机安装演练通过（[报告](experiments/sdr_integration/rc5_onboarding_rehearsal_2026-12-28.md)，空白第二块板实机刷写待执行）；RC6 完成 `13,679` 个本地原始研究文件备份与临时目录恢复校验（`0` 差异）、`78dced9` 零泄漏历史重写演练与 GitHub 清理清单（[隐私审查](docs/publication_privacy.md)）；RC7 取证档案确认 `vendor/NoModem/components/esp_sdr/` 为 `GPL-3.0-or-later`（非 `AGPL-3.0`）、FAP 共 `50` 个 C/H 文件（`149` 个 `GLOBAL UND` 符号），并新增 `check_source_provenance.py`（`0` 未登记文件）与 SPDX 2.3 SBOM（[docs/sbom_rc1.spdx.json](docs/sbom_rc1.spdx.json)）（[取证档案](docs/rc7_licensing_provenance_dossier.md)）。当前仅在私有仓库暂存草稿预发布（`v1.0.0-alpha.1-rc1.1-draft`），未创建公开标签。

**正式公开前仍开放的验收门禁（仓库保持私有）：** 解决阶段 4A 53.6 分钟挂起（物理按 `RST` 或开启 `unified-rc1-2` 修复 TWDT/NimBLE）并通过冷启动 60 分钟被动与混合压测（RC3）及阶段 5 `rx_only` 抽检、校准射频功率仪器实测（`sdr_calibrated=0`，TX-B）、SoftAP 客户端/非 RPA BLE 外设/第二块 ESP-NOW 对端验证（TX-C/TX-D/TX-F）、空白开发板实机安装与恢复（RC5）、维护者执行凭据轮换与在线历史重写及 GitHub 日志清理（RC6 `NO-GO`），以及维护者签署 RC7 许可证门禁 G1/G2/G4（RC7 `NO-GO`）。

详细证据参阅 [M25 最终验收与挂起根因报告](experiments/sdr_integration/rc1_1_final_qualification_2026-12-28.md)、[M24 RC1-1 实机与 CI 验收报告](experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md)、[RC5 干净主机演练报告](experiments/sdr_integration/rc5_onboarding_rehearsal_2026-12-28.md)、[验证矩阵](docs/flippergotchi_validation_matrix.md)、[M23 RC1-0 报告](experiments/sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md)和[开发总结](experiments/sdr_integration/unified_radio_os_campaign_summary_2026-12-25.md)。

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

