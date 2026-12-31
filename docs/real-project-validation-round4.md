# 真实工程验证（第四轮）：开源完整产品板、CBB 复用模块与通用板噪声收敛

> 目的：继续用公开的真实工程验证工具。本轮重点看四类此前没覆盖的样本：① 完整开源硬件产品板（NFC 艺术卡、ESP32-S3 底板，README 带精确板框规格与独立验收记录）；② 嘉立创官方"复用模块"（CBB，**无板框**）；③ 通用主板上的端口/探针噪声是否收敛；④ EDA 偶发卡顿的健壮性。
> 工具版本：v0.2.0 + 本轮修复；EDA：嘉立创 EDA 专业版 `lceda-pro 4.1.128.eafc08c8`；Windows。

## 1. 验证对象

| 工程 | 来源 | 说明 |
| --- | --- | --- |
| CyberCard 手焊版 NFC 卡（`CyberCard-Native-ID.eprj3`） | [`MisingSnow/open-pcb-projects`](https://github.com/MisingSnow/open-pcb-projects)（子项目 MIT） | 真实开源板卡，4.1.128 重绘，README 规格 88.90×50.80 mm / 2 层 / 1.6 mm；工程自带 `verification/ERC-DRC.json`（原工程例检 2 条 `copperThickness1oz` 间距提示） |
| ESP32-S3 爬宠 AI 扩展底板 V3.1（`ESP32S3_Reptile_AI_V3_1.eprj3`） | 同上（子项目 GPL-3.0） | 98.5×74.0 mm / 2 层，46 器件 / 179 焊盘 / 2 块 GND 铺铜，含 42P 模组通孔排针与 4 个 3.2 mm 定位孔 |
| 湖南大学大礼堂 NFC 艺术卡 V5.5 HD（`HNU_NFC_V55_HD_OSP.eprj3`） | 同上（子项目 MIT） | 85.6×54.0 mm / 2 层 / 0.8 mm；工程自带 `verification/V55_Check.txt` 独立回读清点（Gerbonara + GEOS）：85.6×54 外框、28 lands、9 nets、2 个 0.30 mm 钻孔 / 0.85 mm 过孔盘、环宽 0.275 mm、DRC 0 报错 |
| CBB 复用模块 ×11 | [`darwinstudio/lceda-pro-modules`](https://github.com/darwinstudio/lceda-pro-modules)（**仓库无 LICENSE，仅本地只读验证，不转载任何工程文件**） | 嘉立创 EDA 专业版复用模块（`cbb_project: true`，`boards: []`，**无板框**、无原地布线）：AMS1117-3.3、AT24C02、HX711、RS3232双路、STM32F103RCT6_带RTC、TPS5430DDAR-12V-5V、USB_STM32、外接按键、脚踏开关输入、蜂鸣器、负载开关SI2301-5V |
| 回归 | `easyeda/easyeda-viewer` samples（H610 / X86-PC / RA6E2）、`Enter-tainer/gps_tracker`、`lizhixiaowangzi-ops/iso-can-f072`、官方 4 层徽章板 | 验证本轮规则范围调整未引入回归 |

## 2. 结果总览

| 工程 | parse 规模（铜层/网络/器件/焊盘/走线/过孔/铺铜） | 板框 mm（与 README 规格） | risk（修复前 → 修复后） | 数据完整性 |
| --- | --- | --- | --- | --- |
| CyberCard | 2 / 5 / 6 / 18 / 71 / 1 / 0 | 88.90 × 50.80（一致） | 0 条，但 `data_complete=false`（缺地网）→ **0 条、完整** | 完整 |
| ESP32-S3 底板 | 2 / 32 / 46 / 179 / 297 / 88 / 2 | 98.50 × 74.00（一致） | **1 条 CRITICAL（85 个通孔环宽）→ 0 条** | 完整 |
| HNU NFC 卡 | 2 / 9 / 0 / 28 / 54 / 2 / 0（另有 70 条装饰折线） | 85.60 × 54.00（一致） | 默认 7 条（6 条来自 `ANT` 当 50Ω RF + 1 条探针噪声）→ 默认 5 条；**带板级 profile 0 条** | 完整 |
| CBB 模块 ×11 | 每块 4–59 网络 / 4–25 器件 / 8–116 焊盘 / 0–72 走线 | 无板框 | 首轮前 5 块即 69 条“焊盘到板边净距为负”CRITICAL → **11 块全部 0 条** | 如实不完整（`MISSING_BOARD_OUTLINE`；STM32F103 另缺 `MISSING_TRACKS`） |
| H610（回归） | — | — | 410 → **3 条**（全部 DFM） | 不完整（叠层缺介质参数） |
| X86-PC（回归） | — | — | 480 → **5 条**（全部 DFM） | 完整 |
| RA6E2 / gps_tracker / ISO CAN / 官方 4 层板（回归） | — | — | 0 → **0** | 完整 |

### 2.1 与项目自带验收数据的交叉核对

| 指标 | 项目自带 | 本工具 `parse` | 一致 |
| --- | --- | --- | --- |
| HNU 外框 | 85.6 × 54 mm | 85.60 × 54.00 mm | ✓ |
| HNU lands / nets | 28 lands、9 nets | 28 焊盘、9 网络 | ✓ |
| HNU 过孔 | 2 个 0.30 mm 钻孔、0.85 mm 盘、环宽 0.275 mm | 2 个：孔 0.30 mm、盘 0.848 mm → 环宽 0.274 mm | ✓（四舍五入） |
| CyberCard 板框 | 88.90 × 50.80 mm | 88.90 × 50.80 mm | ✓ |
| ESP32-S3 板框 | 98.5 × 74.0 mm | 98.50 × 74.00 mm | ✓ |

## 3. 本轮发现并修复的问题

| # | 问题 | 真实工程中的表现 | 修复 |
| --- | --- | --- | --- |
| 1 | **ELLIPSE 焊盘宽度单位错位**（EDA 运行时怪癖） | ESP32-S3 板上运行时 `getState_Pad()` 对椭圆通孔焊盘返回 `["ELLIPSE", 1.75, 68.9]`——宽度是 mm 值、高度是 mil；源文件 `defaultPad` 实际为 68.89764×68.89764 mil。快照里 89 个椭圆焊盘变成 0.044×1.75 mm，**85 个通孔被判环宽为负（最差 -0.725 mm）→ 1 条 CRITICAL** | `extract_snapshot.js`（scripts/ 与 js/ 同步）与 `normalizer._normalise_pads` 增加几何一致性修复：ELLIPSE 焊盘宽度小于自身钻孔且 `width/0.0254 ≈ height` 时按 mm→mil 还原。修复后 68.9×68.9 mil，risk 0 条 |
| 2 | **地网只认 GND/AGND/PGND/DGND/EARTH/SHIELD** | CyberCard 的地网名为 `VSS`，被报 `MISSING_GROUND_NET` 且 `data_complete=false`（虽然 0 条发现，但把完整工程标成数据缺失） | 所有地网名集合与 `ground_regex` 增加 `VSS`。CyberCard 变为 `data_complete=true`、0 条 |
| 3 | **任意 `J*` 焊盘都当测试端口** | 通用主板上 `J3/J4…` 是排针/连接器引脚，H610 产生 407 条 `test_port_isolation`、X86-PC 475 条（要求 ≥10 mm 端口间距的规则套到排针上） | `port_objects`：裸 `J\d+` 焊盘仅在其网络为 RF 网络（或 profile 显式声明端口）时才算端口 |
| 4 | **`SMA` 封装字样把二极管当射频连接器** | H610 的 `D2/D5` 是 DO-214 封装二极管（`SMA_L4.3-W2.6-LS5.2-RD`），被当成 SMA 同轴连接器成为端口，仍剩 1 条端口隔离（D5–D2 边距 1.05 mm） | 封装含 `SMA` 时仅连接器样式位号（J/CN/P/XP/RF/SMA/ANT…）或 `SMA-K/J/R/E/F/M/EDGE/PCB` 连接器封装才视为端口；`U.FL/MMCX/BNC` 不受影响。H610 最终 3 条（DFM） |
| 5 | **探针干扰规则不区分网络** | HNU 卡上 `TP1`（EH 能量收集）、`TP2`（GND）在默认 900 MHz 下被判 MEDIUM/INFO；这类非射频网络上的测试点与射频探针支线无关 | `probe_interference` 仅评估 RF 网络上的测试焊盘，或 `board_profile.test_points` 显式声明的测试点（样例工装 TP2@VBAT 仍按声明评估） |
| 6 | **无板框时用焊盘外框当板边** | 11 个 CBB 复用模块没有板框；`board_bbox_mil` 退化到焊盘外接框后，每个焊盘都变成“到板边净距为负”，前 5 块模块就产生 69 条 CRITICAL | `rules/base.board_bbox_mm` 只在存在真实 `board_outline` 时返回边界；无板框时跳过板边类检查并由 `MISSING_BOARD_OUTLINE` 如实报告数据缺口 |
| 7 | **默认 GSM 夹具 profile 套用到所有工程** | 未匹配到板级 profile 时，`for_project` 沿用 `config/board_profile.yaml`（GSM 夹具的 J1/J2 端口、TP1/TP2、900 MHz），会污染无关工程 | 默认 profile 增加 `project_names: [gsm_harmonic_fixture]` 门控；不匹配时使用空 profile（`FCT` profile 仍按工程名自动匹配） |
| 8 | **profile 无法排除正则推断的角色** | HNU 的 `ANT` 是 13.56 MHz NFC 线圈，不是 50Ω 射频馈线，但 `^ANT` 正则命中无法在 profile 里关闭 | `net_roles` 支持 `exclude_roles: [rf]`；HNU 带 profile 后 RF 规则不再命中，risk 0 条（profile 示例：`docs/real-project-validation/round4/hnu_nfc_art_card.yaml`） |
| 9 | **EDA 偶发卡顿导致只读分析失败** | 批量验证中 TPS5430（首次）、蜂鸣器、H610（复跑）各出现一次会话卡住 300 s；重新用新会话打开同一工程即 15–20 s 完成 | 新增 `extractor.extract_project_copy`：只读分析（`parse/intent/risk/analyze/ai-analyze`）超时后自动换新会话重试一次；`LcedaSession.__exit__` 关闭失败时调用 `session abort` 兜底，避免残留 alive 会话拖慢后续启动。H610 复跑 300 s 超时后重试成功（总 354 s），最终 3 条 DFM |

单元测试补充（`tests/test_round4_fixes.py`，9 项）：
- `test_normalizer_repairs_ellipse_pad_width_in_mm`：ELLIPSE 宽度 mm/mil 修复；正常椭圆焊盘不受影响；
- `test_port_objects_ignores_j_pads_on_non_rf_nets`、`test_probe_rule_ignores_non_rf_undeclared_test_pads`：端口/探针范围收敛；
- `test_vss_is_recognized_as_ground`、`test_profile_can_exclude_regex_inferred_role`、`test_default_fixture_profile_not_applied_to_foreign_projects`；
- `test_no_board_outline_skips_edge_checks_and_reports_gap`：无板框不再合成板边；
- `test_extract_project_copy_retries_once_after_timeout` / `..._does_not_retry_other_errors`：超时重试一次，非超时不重试。

## 4. 97 个模块/板的发现分类说明

- **H610 剩余 3 条均为真实 DFM 发现**：1177 条 3.5 mil 细线（MEDIUM）、16 个 6 mil 过孔（0.152 mm < 0.20 mm，HIGH）、11 个槽孔/通孔焊盘环宽不足（最差 G2 槽孔 47×96 mil 落在 47 mil 圆盘上，CRITICAL）。`data_complete=false` 是因该工程叠层缺少介质参数，属于真实数据缺口。
- **X86-PC 剩余 5 条均为真实 DFM 发现**：3.0/3.2/3.5 mil 细线（29 / 41 / 11142 条）、6 条 393.7 mil 宽线、9 个 PTH 环宽不足。
- **HNU 默认 5 条**（`impedance_50ohm`×2、`impedance_discontinuity`×2、`ground_return_continuity`×1）全部来自 `ANT` 被默认命名正则当作 50Ω 射频线；这是"按命名推断"的已知边界，用板级 profile 声明 `ANT` 为 13.56 MHz NFC 线圈（`exclude_roles: [rf]`）后为 **0 条**。若板卡真以 `ANT` 命名 2.4 GHz 天线馈线，不加 profile 仍是正确行为。
- **CyberCard**：本工具 11 条规则 0 条；工程自带的 `verification/ERC-DRC.json` 记录了 2 条 `copperThickness1oz` 通用间距提示（0.598 mm），属于通用铜间距检查，不在本工具 11 条规则范围内。
- **CBB 模块**：11 块都没有板框（`boards: []`、`cbb_project: true`），部分模块本身未在原地布线（如 STM32F103RCT6 0 走线）；工具如实给出 `MISSING_BOARD_OUTLINE`（及 `MISSING_TRACKS`）而不是把缺失数据当作 0 风险。首轮前 5 块模块共 69 条虚假 CRITICAL 在修复后全部归零。
- **EDA 偶发卡顿**：观察到的卡住与工程数据无关（同一工程换新会话 15–20 s 完成）；残留的 alive 会话会拖慢/阻塞后续会话，因此除超时重试外还加入了会话关闭失败时的 `abort` 兜底。如遇到连续卡住，可用 `lceda-pro session list` 检查并 `session abort`。

## 5. 产物

| 文件 | 说明 |
| --- | --- |
| `docs/real-project-validation/round4/validation_summary.json` | 本轮 3 块真板 + 11 个模块 + 7 项回归的结构化摘要 |
| `docs/real-project-validation/round4/cybercard_report.html` | CyberCard 风险报告（0 条、数据完整） |
| `docs/real-project-validation/round4/esp32s3_report.html` | ESP32-S3 底板风险报告（修复后 0 条） |
| `docs/real-project-validation/round4/hnu_profile_report.html` | HNU NFC 卡带板级 profile 的风险报告（0 条） |
| `docs/real-project-validation/round4/hnu_nfc_art_card.yaml` | HNU 板级 profile 示例（`exclude_roles` 用法） |

复现：把 `hnu_nfc_art_card.yaml` 复制到 `config/board_profiles/` 后，对其 `.eprj3` 运行 `rf_fixture_agent risk --project ...` 即可得到 0 条结果。
