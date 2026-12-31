# 真实工程验证（第五轮）：大型多层实板、AI 开源板与跨版本兼容

> 目的：继续用公开真实工程验证工具。本轮重点覆盖：① 大型 6 层真实产品板（Proxmark3 SI3，16,718 段走线 / 951 过孔）与 4 层工业网桥（EthBridge）、4 层开源肌电板（OpenEMG）；② 旧大版本（3.x）与同大版本不同小版本（4.1.123）工程的加载；③ DFM 数值边界与报告聚合；④ AI 生成开源板（easyboard）与多板工程（Volti）。
> 工具版本：v0.2.0 + 本轮修复；EDA：嘉立创 EDA 专业版 `lceda-pro 4.1.128.eafc08c8`；Windows。

## 1. 验证对象

| 工程 | 来源 / 许可 | 说明 |
| --- | --- | --- |
| EthBridge（`EthBridge.eprj3`） | [`BaLuoBiYa/EthBridge_Hardware`](https://github.com/BaLuoBiYa/EthBridge_Hardware)（GPL-3.0） | 多协议工业以太网网桥，4 层 90×70 mm；PCB 由 EasyEDA **3.2.184** 保存 |
| OpenEMG 主板 V1.0B（`OpenEMG-MAIN-V1.0B.eprj3`） | [`makoshan/OpenEMG`](https://github.com/makoshan/OpenEMG)（MIT，45★） | 多通道开源 sEMG 肌电主板，4 层 46.0×36.5 mm，含 IPEX 天线座（`RF1`） |
| easyboard ch340-3v3-mini | [`gjjjjjjjjjy/easyboard`](https://github.com/gjjjjjjjjjy/easyboard)（Apache-2.0，48★） | AI Agent 生成的 CH340 3.3V 最小板，2 层 22.5×16.6 mm |
| easyboard aht20-node | 同上 | AI 生成的 AHT20 温湿度节点板，2 层 32.0×24.0 mm |
| USB-Hub-2.0（`USB Hub.eprj3`） | [`xunjra/USB-Hub-2.0`](https://github.com/xunjra/USB-Hub-2.0)（无 LICENSE，仅本地只读验证） | SL2.1A 四口 USB2 Hub，2 层 85.6×54.0 mm，含 USB-A 槽孔焊盘 |
| Volti（`Volti.eprj3`） | [`julienchavas/Volti`](https://github.com/julienchavas/Volti)（无 LICENSE，仅本地只读验证） | 多 PCB 工程（主控 + 音频/DMX/Pots 扩展板），按入口首板验证，2 层 85×70 mm |
| Proxmark3 SI3-R9G（`si3-r9g-proto.eprj3`） | [`Dingtaiqi/proxmark3-card`](https://github.com/Dingtaiqi/proxmark3-card)（无 LICENSE，仅本地只读验证；仅拉取入口与 PCB 源文件） | Proxmark3 SI3 RFID 安全研究板原型，**6 层** 85.6×54.0 mm，16,718 段走线 / 951 过孔；PCB 由 EasyEDA **4.1.123** 保存（文件名注明 "no fab" 原型） |

## 2. 结果总览

| 工程 | parse 规模（铜层/网络/器件/焊盘/走线/过孔/铺铜） | 板框 mm | risk（修复前 → 修复后） | 数据完整性 |
| --- | --- | --- | --- | --- |
| EthBridge | 4 / 147 / 215 / 800 / 1779 / 343 / 13 | 90.0 × 70.0 | **2 条（1 CRITICAL）→ 0 条** | 不完整（`MISSING_STACKUP`，叠层缺介质参数） |
| OpenEMG V1.0B | 4 / 110 / 139 / 482 / 967 / 267 / 19 | 46.0 × 36.5 | **11 → 10 条**（4 个槽孔环宽误报消除；余 10 条为真实规则输出） | 完整 |
| easyboard ch340 | 2 / 11 / 10 / 54 / 114 / 32 / 2 | 22.504 × 16.612 | 0 → **0** | 完整 |
| easyboard aht20 | 2 / 15 / 25 / 120 / 212 / 91 / 2 | 32.004 × 24.003 | 0 → **0** | 完整 |
| USB-Hub-2.0 | 2 / 20 / 20 / 91 / 214 / 7 / 2 | 85.6 × 53.98 | **1 条 CRITICAL（8 个槽孔环宽为负）→ 0 条** | 完整 |
| Volti（主入口） | 2 / 83 / 87 / 375 / 596 / 66 / 7 | 85.0 × 70.0 | 0 → **0** | 完整 |
| Proxmark3 SI3 | 6 / 202 / 300 / 1142 / 16718 / 951 / 10 | 85.6 × 54.0 | **709 → 36 条**（674 条逐孔环宽合并为 1 条；其余为真实发现） | 完整 |
| H610（回归） | — | — | 3 → **3**（DFM 真实发现；通孔环宽计数 11→10，1 个无网络安装孔被跳过） | 不完整（叠层缺介质参数） |
| X86-PC（回归） | — | — | 5 → **4**（9 个无网络安装槽孔环宽误报消除） | 完整 |

## 3. 本轮发现并修复的问题

| # | 问题 | 真实工程中的表现 | 修复 |
| --- | --- | --- | --- |
| 1 | **mm/mil 单位错位不只在 ELLIPSE 焊盘** | USB-A 插座的 **OVAL 槽孔焊盘** width=1.2（mm）、height=70.9（mil）——运行时把宽度按 mm 返回。USB-Hub 8 个、OpenEMG 4 个槽孔焊盘被判“环宽 -0.385 / -0.286 mm” CRITICAL | `extract_snapshot.js`（scripts/ 与 js/ 同步）与 `normalizer._repair_pad_units` 从"仅 ELLIPSE"推广为**任意带孔焊盘的几何一致性修复**：当焊盘无法容纳自身钻孔时，尝试把某一维按 mm→mil 还原，要求还原后环宽 ≥ 0 且长宽比 ≤ 10:1（H610 的 47 mil 焊盘/96 mil 槽因 39:1 被拒绝，不会被误放大）。修复后 USB-Hub 0 条、OpenEMG 槽孔环宽误报消除 |
| 2 | **无网络安装孔/机械孔被套用环宽规则** | EthBridge 4 个 3.2 mm 无网络金属化安装孔（焊盘=孔径，环宽 0，被视为单位换算差 -0.0002 mm）判 CRITICAL；X86-PC 9 个无网络 `G7` 槽孔安装位（环宽 0.089 mm）判 CRITICAL | `dfm_basic` 的通孔焊盘环宽检查跳过 `net` 为空的焊盘（无网络金属化孔是机械安装孔，零环宽属正常设计） |
| 3 | **DFM 阈值比较无容差** | EthBridge 9 条走线的板边净距为 **0.29972–0.299999 mm**（正好画在 0.30 mm 规则线上），因 float 舍入被报"净距 0.30 mm 低于最小 0.30 mm" | 给 DFM 全部阈值比较加 **1 µm 数值容差**（线宽/测试点直径/板边净距/环宽/钻孔），"恰好等于阈值"不再误报；0.29 mm 仍正常告警 |
| 4 | **过孔环宽逐孔输出，报告爆炸** | Proxmark3 有 951 个过孔，其中 684 个环宽 0.051–0.099 mm；原逻辑每个过孔一条发现，单板 **674 条**CRITICAL，整板 709 条发现 | 与焊盘环宽/过孔钻孔/板边一致，过孔环宽改为**按整板聚合一条**（含数量、最差值、前 20 个图元 ID），Proxmark3 由 709 → 36 条 |
| 5 | **跨版本 PCB 文档阻断只读 `parse`** | EthBridge 的 PCB 由 **3.2.184** 保存（4.1.128 校验器报 273 条 schema/引用差异）；Proxmark3 的 PCB 由 **4.1.123** 保存（`PROHIBITEDREGION` 记录缺 `display` 字段）；两者在 4.1.128 中都能正常打开并提取 | `validate_project_sources(..., allow_legacy_pcb=True)`（只读 `parse` / `analyze` 路径）：当 PCB 文档 `editVersion` 与当前 CLI `bridgeVersion` **不一致**时，把校验错误记为 `tolerated` 告警（含 `document_editor_version` / `current_editor_version`），不再阻断解析；版本一致的 PCB 校验失败仍为硬门禁，写入类命令始终严格校验 |
| 6 | **`parse` 未享受超时重试** | EthBridge `parse` 遇到 EDA 偶发卡顿（300 s）直接失败，而 `risk` 有重试 | `ProjectLoader._open_snapshot` 加入与只读命令一致的“超时换新会话重试一次”；EthBridge `parse` 在 300 s 超时后由新会话成功完成（总 5 分 22 秒） |

单元测试补充（`tests/test_round5_fixes.py`，9 项）：OVAL 槽孔单位修复、39:1 异常槽孔不放大、无网络安装孔跳过、0.2997 mm 容差与 0.29 mm 仍告警、过孔环宽聚合、3.x 旧版/4.1.123 跨小版本只读容忍、同版本仍硬拦截、`ProjectLoader` 超时重试。

## 4. OpenEMG 的 10 条剩余发现（均为真实规则输出）

- `impedance_50ohm`（CRITICAL）：`RF1` 是 **IPEX 天线座**网络，第 1 层 6.0 mil 走线；按真实叠层（Top→Inner1 介质 0.2104 mm / εr 4.4）的一阶 microstrip 估算 Z0≈73.3 Ω，偏离 50 Ω 目标 46.6%（模型反算 50 Ω 需约 14.15 mil）。属于真实设计提示，不是误报；
- `test_point_clearance` ×8：OpenEMG 的 10 个 `pad_type=TEST` 测试点中，有 8 个与异网铜（0.17–0.29 mm）或相邻测试点（0.20–0.66 mm）距离低于默认 RF 工装阈值（0.50 / 2.00 mm）；几何数值来自真实快照，属规则默认阈值下的真实提示；
- `ground_return_continuity`（LOW）：`RF1` 沿线 48.4% 地铜覆盖、14 mm 内 22 个 GND 过孔（≥ 2 个/10 mm）。

## 5. Proxmark3 SI3 的 36 条剩余发现

- `dfm_basic`（8）：684 个过孔环宽 0.051–0.099 mm（0.30 mm 钻孔 / 0.40–0.478 mm 焊盘，低于默认 0.10 mm；文件名即注明原型 "no fab"）、7 组 3.58–3.94 mil 细走线（合计 2436 条）；均已聚合；
- 其余 28 条：16 条测试点避让、5 条 `NRF_3V3` 50Ω 偏差（内层/顶层 3.7–5.7 mil）、4 条 `NRF_3V3` 换层回流/线宽突变、1 条探针干扰、1 条 `NRF_3V3`–`VBUS` 大电流近距离耦合、1 条 `NRF_3V3` 地回流连续性。

## 6. 产物

| 文件 | 说明 |
| --- | --- |
| `docs/real-project-validation/round5/validation_summary.json` | 本轮 7 个工程 + 2 项回归的结构化摘要 |

> 无 LICENSE 的工程（USB-Hub-2.0、Volti、Proxmark3 SI3）仅作本地只读验证，不转载其工程文件或报告。
