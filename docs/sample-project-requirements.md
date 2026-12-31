# 样例工程需求：FCT 射频探针工装板（4 层）

## 0. 文档定位

本文档定义一块用于验证 **射频测试工装 AI 改版与风险评估 Agent** 的 FCT 射频探针工装板。它只用于功能验收和演示，不是复杂射频产品，也不是量产设计文件。

当前版本的所有验证都只依赖以下要素：

- 嘉立创 EDA Pro 与真实 `.eprj3` 工程；
- `config/board_profile.yaml` 的板级网络/端口/测试点定义；
- `config/rules.yaml` 的 11 条固定规则；
- 工程师在嘉立创 EDA 中人工核对修改前后的工程。

本样例不包含 HFSS、ADS、CST、TDR、S 参数、场求解或实验室实测数据；仿真与 TDR 实测属于后续落地验证环节，不属于当前交付范围，也不是运行本工具的前提。

当前仓库已带有可直接运行的 2 层 `sample/gsm_harmonic_fixture` 演示工程；本文档定义的是新增 4 层 FCT 探针工装板，需按第 2–4 节在 EDA 中建立对应 `.eprj3` 后，再按第 9 节复现。

建议工程目录：

```text
sample/fct_rf_probe_fixture_4l/
├─ fct_rf_probe_fixture_4l.eprj3
└─ pcb/PCB1.epcb2
```

---

## 1. 工程名称与用途

### 1.1 工程信息

| 项目 | 内容 |
| --- | --- |
| 工程名称 | `fct_rf_probe_fixture_4l` |
| 中文名称 | FCT 射频探针工装板（4 层） |
| 板框尺寸 | 4000 mil × 2400 mil（101.6 mm × 60.96 mm） |
| 层数 | 4 层 |
| 板厚 | 1.60 mm |
| 板材 | FR4 |
| 用途 | 模组射频发射测试（GSM 频段）用 FCT 探针工装 |
| 主要接口 | J1（SMA/射频测试端口）、TP1/TP2（射频探针点）、TP3（VBAT 探针点） |
| 演示对象 | `rf_fixture_agent` 的工程读取、自然语言改版、11 条规则评估、HTML 报告和 GUI 操作 |

### 1.2 业务用途

这块工装板用于模组射频发射测试：

- 被测模组（DUT）的射频发射信号由 **TP1** 探针接入；
- 射频信号经 50Ω 传输线送到 **J1**（接 CMW500 或等效测试仪表）；
- **TP2** 为谐波测量支路探针点，用于演示谐波耦合风险；
- **TP3** 为 VBAT 供电探针点，用于演示射频与大电流走线隔离；
- 板上保留匹配焊盘 **M1/M2**，供后续串联/并联匹配元件使用。

### 1.3 演示边界

- 本板是**缺陷预埋板**，故意保留典型射频/DFM 问题，不能直接作为生产板使用；
- 所有风险结论来自嘉立创 EDA 快照 + 固定规则，不输出仿真数据、S 参数或 TDR 曲线；
- 丝印、阻焊开窗、探针压力等制造细节由工程师人工核对；
- 真实生产前必须按板厂工艺、叠层公差和探针规格重新校准规则阈值。

---

## 2. 叠层设置

### 2.1 叠层参数

在嘉立创 EDA 的层管理器/叠层管理器中按下列参数配置。铜层厚度按 1 oz（0.035 mm）填写。

| 顺序 | 层名 | EDA 层 ID | 类型 | 材料 | 厚度（mm） | 厚度（mil） | εr | tanδ |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| L1 | Top Layer | 1 | 信号/铜 | 铜箔 | 0.035 | 1.38 | — | — |
| PP1 | Prepreg 1 | 361 | 介质 | FR4 PP | 0.20 | 7.87 | 4.2 | 0.020 |
| L2 | Inner1_GND | 15 | 平面/铜 | 铜箔 | 0.035 | 1.38 | — | — |
| Core | Core | 362 | 介质 | FR4 | 1.06 | 41.73 | 4.5 | 0.020 |
| L3 | Inner2_PWR | 16 | 平面/铜 | 铜箔 | 0.035 | 1.38 | — | — |
| PP2 | Prepreg 2 | 363 | 介质 | FR4 PP | 0.20 | 7.87 | 4.2 | 0.020 |
| L4 | Bottom Layer | 2 | 信号/铜 | 铜箔 | 0.035 | 1.38 | — | — |

**总厚度校验：**

```text
0.035 + 0.20 + 0.035 + 1.06 + 0.035 + 0.20 + 0.035 = 1.60 mm
```

> 嘉立创 EDA `getStackup()` 返回值包含上下阻焊层（默认各 0.01 mm），因此工具读取的总厚度约为
> 1.62 mm；本表的铜箔+介质合计仍为 1.60 mm，两者不矛盾。

### 2.2 EDA 配置步骤

1. 新建或打开 `fct_rf_probe_fixture_4l.eprj3`；
2. 在层管理器中启用 4 个铜层：`Top Layer`、`Inner1_GND`、`Inner2_PWR`、`Bottom Layer`；
3. 按上表设置介质厚度、介电常数和损耗角；
4. L2 指定为 GND 参考平面，L3 指定为 VBAT 电源平面；
5. 板框层使用 `Board Outline Layer`（ID 11），板框范围 `(0,0)` 到 `(4000,2400)` mil；
6. 保存后执行一次格式校验，确认工程可被 `lceda-pro` 真实打开。

### 2.3 50Ω 设计基准

L1 的射频走线按**微带线**处理，参考 L2 的 GND 平面：

- 介质厚度：0.20 mm；
- 介电常数：4.2；
- 铜厚：0.035 mm；
- 目标阻抗：50Ω ± 10%；
- 一阶工程估算的目标线宽约 **0.35 mm（13.8 mil）**，本文档统一取 **14 mil** 作为合格参考值。

本样例的预埋缺陷是：`RF_TX` 和 `RF_HARM` 均使用 **8 mil** 线宽。按同一阶模型估算约 65Ω，偏离 50Ω 目标约 30%，应命中 `impedance_50ohm`。

> 上述 50Ω 数值是规则引擎的一阶工程估算，不是场求解结果；报告必须保留“不能替代射频仿真或实验室测量”的声明。

---

## 3. 网络定义

### 3.1 网络表

| 网络名 | 角色 | 关键参数 | 用途 | 初始线宽 |
| --- | --- | --- | --- | ---: |
| `RF_TX` | RF | 900 MHz，50Ω 目标 | DUT 射频发射主通路（TP1 → M1 → J1） | 8 mil（预埋偏差） |
| `RF_HARM` | RF | 900 MHz 基频，关注 2/3 次谐波 | 谐波测量支路（TP2 → M2） | 8 mil（预埋偏差） |
| `VBAT` | 电源/大电流 | 4.2 V，2 A | DUT 供电通路（PWR1 → TP3 → PWR2） | 50 mil |
| `GND` | 地 | 0 V | 参考平面、端口地、屏蔽地 | 覆铜 |

### 3.2 board_profile 配置建议

当前版本从 `config/board_profile.yaml` 读取默认板级定义；四层样例已提供独立 profile：
`config/board_profiles/fct_rf_probe_fixture_4l.yaml`。CLI 会按 `.eprj3` 工程名自动选择该
profile，不需要修改 2 层 `gsm_harmonic_fixture` 的默认配置。profile 内容如下：

```yaml
board_name: "FCT_RF_PROBE_FIXTURE_4L"
default_frequency_mhz: 900.0

nets:
  RF_TX:
    role: rf
    frequency_mhz: 900.0
  RF_HARM:
    role: rf
    frequency_mhz: 900.0
  VBAT:
    roles: [power, high_current]
    current_a: 2.0
  GND:
    role: ground

ports:
  J1:
    type: SMA
    net: RF_TX
    aliases: ["主射频端口", "DUT端口", "射频测试端口"]

test_points:
  TP1:
    net: RF_TX
  TP2:
    net: RF_HARM
  TP3:
    net: VBAT
```

### 3.3 网络约束

- `RF_TX` 与 `RF_HARM` 不得在未评估的情况下靠近或并行；
- `VBAT` 作为大电流网络，不应与射频走线长距离并行；
- `GND` 必须在 L2 连续，并在射频端口附近提供局部地铜和地孔；
- 所有网络名称、端口位号和测试点位号必须与 `.eprj3` 中的真实对象一致。

---

## 4. 版图布局要求

### 4.1 板框与坐标系

- 板框：`(0, 0)` 到 `(4000, 2400)` mil；
- 坐标原点：左下角；
- 坐标单位：mil（EDA PCB API 原始单位）；
- 所有走线只使用水平/垂直直线段，避免复杂自动布线；
- 不添加复杂元件、封装或三维结构。

### 4.2 焊盘/探针点位

| 位号 | 类型 | 网络 | 中心坐标（mil） | 焊盘尺寸（mil） | 用途 |
| --- | --- | --- | ---: | ---: | --- |
| `J1` | NORMAL | `RF_TX` | (200, 1500) | 100 × 100 | SMA/射频测试端口 |
| `TP1` | TEST | `RF_TX` | (700, 1500) | 60 × 60 | DUT 射频探针点 |
| `TP2` | TEST | `RF_HARM` | (700, 1440) | 60 × 60 | 谐波测量探针点 |
| `TP3` | TEST | `VBAT` | (1800, 1800) | 80 × 80 | VBAT 探针点 |
| `M1` | NORMAL | `RF_TX` | (1200, 1500) | 40 × 40 | 射频匹配焊盘 |
| `M2` | NORMAL | `RF_HARM` | (1200, 1440) | 40 × 40 | 谐波匹配焊盘 |
| `GND1` | NORMAL | `GND` | (200, 1350) | 60 × 60 | J1 局部地 |
| `GND2` | NORMAL | `GND` | (200, 1650) | 60 × 60 | J1 局部地 |
| `PWR1` | NORMAL | `VBAT` | (200, 1800) | 100 × 100 | VBAT 输入焊盘 |
| `PWR2` | NORMAL | `VBAT` | (3800, 1800) | 100 × 100 | VBAT 输出焊盘 |

补充：

- `TP1` 与 `TP2` 的焊盘边缘净距为 **0 mm**，用于演示探针焊盘距离过近/缺少隔离地；
- `TP1/TP2` 周围 3 mm 内不放置 GND 焊盘或 GND 过孔；
- `J1` 周围放置 `GND1/GND2` 和至少 2 个 GND 缝合过孔。

### 4.3 射频走线与电源走线

| 走线 ID | 网络 | 层 | 起点（mil） | 终点（mil） | 线宽（mil） | 说明 |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `l_rf_tx` | `RF_TX` | L1 | (200, 1500) | (1200, 1500) | 8 | 预埋 50Ω 线宽偏差 |
| `l_rf_harm` | `RF_HARM` | L1 | (700, 1440) | (1200, 1440) | 8 | 与 RF_TX 近距离平行 |
| `l_vbat` | `VBAT` | L1 | (200, 1800) | (3800, 1800) | 50 | 大电流供电 |

布局关系：

- `l_rf_tx` 与 `l_rf_harm` 的中心距为 60 mil（1.52 mm），边距约 1.32 mm；
- `l_vbat` 与 `l_rf_tx` 的中心距为 300 mil（7.62 mm），用于演示“隔离地铜皮”动作的可用空间；
- 所有走线端点与焊盘中心对齐，确保 EDA 中能形成真实网络连接。

### 4.4 铜皮与分割

| 铜皮 ID | 网络 | 层 | 区域（mil） | 说明 |
| --- | --- | --- | --- | --- |
| `GND_L2_LEFT` | `GND` | L2 | (0, 0) — (500, 2400) | L2 左侧 GND 参考平面 |
| `GND_L2_RIGHT` | `GND` | L2 | (900, 0) — (4000, 2400) | L2 右侧 GND 参考平面 |
| `GND_L1_LEFT` | `GND` | L1 | (0, 0) — (300, 2400) | 顶层左侧局部地 |
| `GND_L1_RIGHT` | `GND` | L1 | (1100, 0) — (4000, 2400) | 顶层右侧局部地 |
| `GND_L4_BOTTOM` | `GND` | L4 | (0, 0) — (4000, 2400) | 底层完整 GND |
| `VBAT_L3` | `VBAT` | L3 | (0, 0) — (4000, 2400) | L3 VBAT 电源平面 |

预埋缺陷：

- L2 在 x=500–900 mil 之间留出 **400 mil 宽**的 GND 分割缺口，正好跨过 `RF_TX` 和 `RF_HARM` 的走线区域；
- L1 顶层 GND 在 x=300–1100 mil 之间留出 **800 mil 宽**的大面积分割区，且该区域紧邻射频通路；
- 形成“射频走线参考地被挖断”和“射频通路旁边有大面积分割铜皮”两个可检测风险。

### 4.5 丝印/禁布区

为了验证 DFM/人工核验边界，额外放置：

- `SILK_RF_TX`：顶层丝印层（Layer 3）直线，起点 `(600, 1520)`，终点 `(1300, 1520)`，线宽 6 mil；
- `KEEPOUT_RF`：机械层（Layer 14）矩形框，范围 `(600, 1480)` — `(1300, 1560)`；
- 丝印与禁布框不得与焊盘重叠，但故意靠近 `RF_TX` 走线（中心距约 20 mil，边缘距约 16 mil）。

> 当前 11 条固定规则不包含丝印/禁布区自动识别。该处作为“人工核验项”保留，用于展示工具边界；不要把它写成自动检测结果。

---

## 5. 预埋风险清单

| 编号 | 预埋缺陷 | 位置/对象 | 期望规则 | 期望结果 | 检测方式 |
| --- | --- | --- | --- | --- | --- |
| R1 | 50Ω 传输线线宽不匹配叠层 | `RF_TX`、`RF_HARM`，8 mil | `impedance_50ohm` | `HIGH` | 固定规则自动 |
| R2 | 射频走线参考地被挖断 | L2 GND 在 x=500–900 mil 处断开，跨过 `RF_TX`/`RF_HARM` | `ground_return_continuity` | `LOW–MEDIUM` | 固定规则自动 |
| R3 | 探针焊盘距离过近、缺少隔离地 | `TP1` 与 `TP2` 中心距 60 mil，边缘净距 0；附近无 GND 焊盘/地孔 | `test_point_clearance`、`probe_interference` | `HIGH–CRITICAL` | 固定规则自动 |
| R4 | 射频通路旁边有大面积分割铜皮 | L1 顶层 GND 在 x=300–1100 mil 处大面积断开 | `ground_return_continuity` | `LOW–MEDIUM` | 固定规则自动（与 R2 按网络/坐标汇总） |
| R5 | 丝印、禁布区靠近射频走线 | `SILK_RF_TX`、`KEEPOUT_RF` 靠近 `RF_TX` | 无自动规则 | 人工核验项 | 人工检查 |
| R6 | 谐波耦合（附加演示） | `RF_TX` 与 `RF_HARM` 平行段 500 mil，边距约 1.32 mm | `harmonic_coupling` | `HIGH` | 固定规则自动 |

说明：

- R1–R4、R6 是固定规则的自动命中项；R5 明确作为人工核验项，避免误导评委以为工具已覆盖丝印分析；
- 风险等级按 `config/rules.yaml` 默认评分阈值计算，实际等级可能因 EDA 图元/覆铜填充差异在相邻等级波动；
- 本表不使用“仿真结果”或“实测结果”作为判定依据。

### 5.1 预期命中的规则 ID

本样例至少应覆盖以下规则：

```text
impedance_50ohm
ground_return_continuity
test_point_clearance
probe_interference
harmonic_coupling
```

如果 EDA 实际快照中的覆铜填充、地孔或焊盘数量不同，`ground_return_continuity` 和 `probe_interference` 的分数会变化，但风险类型和坐标应能对应到本表。

---

## 6. 测试用自然语言指令（GUI 直接输入）

### 6.1 单动作验证指令

以下四条分别验证四种受控动作，建议逐条运行并查看 `change_log.json`：

```text
把 RF_TX 顶层走线宽度从 8 mil 改成 14 mil。
```

```text
在 TP1 右侧 2 mm 处新增一个直径 1.5 mm 的 RF_TX 测试点，放到顶层。
```

```text
在 RF_TX 和 VBAT 的平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5。
```

```text
将 J1 向板内平移 2 mm，保持现有简单直线连接。
```

### 6.2 组合演示指令

演示时可直接把下面整段粘贴到 GUI 的需求输入框：

```text
把 RF_TX 顶层走线宽度从 8 mil 改成 14 mil；
在 TP1 右侧 2 mm 处新增一个直径 1.5 mm 的 RF_TX 测试点，放到顶层；
在 RF_TX 和 VBAT 的平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5；
将 J1 向板内平移 2 mm，保持现有简单直线连接。
```

预期解析结果：四个动作均为 `ready`，可生成一个包含四类动作的 `ChangePlan`。

### 6.3 GUI 操作步骤

1. 启动 GUI：`python run_gui.py`，或双击 `dist\RFFixtureAgent\RFFixtureAgent.exe`；
2. 点击“浏览 .eprj3”，选择 `sample/fct_rf_probe_fixture_4l/fct_rf_probe_fixture_4l.eprj3`；
3. 等待 GUI 调用 CLI 完成 `parse` 和 `risk --no-llm` 预扫描；
4. 在“需求输入”中粘贴 6.2 的组合指令；
5. 可先勾选“仅预检”，确认四个动作参数和板框/叠层校验通过；
6. 点击“开始 AI 改版评估”，等待进度条完成；
7. 查看变更清单、`report.html`、风险 CSV 和新版 `.eprj3`。

### 6.4 失败保护验证

在任一工作副本上输入：

```text
将 J1 向板框外平移 10 mm。
```

预期：`PrecheckError`/`PRECHECK_FAILED`，不打开修改会话、不保存工程，原始工程哈希保持不变。

---

## 7. 预期结果

### 7.1 改版前风险识别（参考）

按本文档第 2–4 节坐标和 `config/rules.yaml` 默认阈值，在内部快照推演中应得到如下风险类型（分数为参考值，不是仿真数据）：

| 规则 ID | 期望等级 | 参考分数 | 关键证据 |
| --- | --- | ---: | --- |
| `harmonic_coupling` | `HIGH` | ≈ 69 | `RF_TX` 与 `RF_HARM` 平行约 12.7 mm，边距约 1.32 mm |
| `test_point_clearance` | `CRITICAL` | ≈ 80 | `TP1`/`TP2` 焊盘边缘净距约 0，测试点间距 0 |
| `probe_interference` | `HIGH` | ≈ 69 | `TP1`/`TP2` 探针焊盘 1.52 mm，最近地约 10 mm |
| `impedance_50ohm` | `HIGH` | ≈ 66 | `RF_TX`/`RF_HARM` 8 mil，估算约 65Ω，偏离 50Ω 约 30% |
| `ground_return_continuity` | `MEDIUM`/`LOW` | ≈ 33–46 | L2/L1 GND 分割缺口导致回流覆盖率下降 |

预期报告中应能看到：

- 风险坐标位于 `TP1/TP2` 附近、`RF_TX`/`RF_HARM` 平行段和 L2 GND 缺口处；
- 每条风险有 `severity`、`reason`、`recommendation`、`cost_assessment`；
- 固定规则与可选 LLM 辅助风险分列，LLM 不覆盖固定规则；
- 数据完整性为 `data_complete=true`（叠层、板框、网络、走线、焊盘均完整）；
- `core_rules_executed=true`（四条核心规则均执行）。

### 7.2 组合指令执行后的预期修改

| 动作 | 预期真实修改 | 验证证据 |
| --- | --- | --- |
| `change_trace_width` | `RF_TX` 顶层 `l_rf_tx` 从 8 mil 改为 14 mil | `change_log.json` 中 LINE `before_width=8`、`after_width=14`；风险分重新计算 |
| `add_test_point` | 在 TP1 右侧 2 mm 新增 `TP4`（RF_TX，直径 1.5 mm，顶层） | 新 PAD 图元 ID、网络、坐标、`pad_type=TEST` 可回读 |
| `add_isolation_copper` | 在 `RF_TX` 与 `VBAT` 之间新增 GND 覆铜 `ISO_RF_TX_VBAT`，宽度 3 mm，优先级 5 | 新 POUR 图元、GND 网络、`rebuildCopperRegionsByLayer` 执行记录 |
| `adjust_port_layout` | J1 向板内平移约 2 mm，联动 `l_rf_tx` 起点 | PAD 前后坐标、LINE 端点差分、`adjust_port_layout` 证据 |

预期风险变化：

- `RF_TX` 的 `impedance_50ohm` 应消失（14 mil 接近 50Ω）；
- `RF_HARM` 仍保留 8 mil 线宽，`impedance_50ohm` 应继续存在；
- `ground_return_continuity`、`harmonic_coupling`、`test_point_clearance`、`probe_interference` 可能继续存在，报告应如实列出，不应伪造“全部清零”；
- 新增测试点/隔离铜皮后，报告应重新计算探针和地回流指标；
- DRC 前后对比应 `pass`，修改后的 `.eprj3` 重新打开后格式校验通过；
- 原始 `.eprj3` 的 `source_hash` 不变，所有修改只发生在 `runs/<run_id>/work/` 副本。

### 7.3 报告与变更记录

每次 `run` 应生成：

```text
runs/<run_id>/
├─ 01_before/design_snapshot.json
├─ 02_plan/concrete_actions.json
├─ 03_after/change_log.json
├─ 03_after/risk_findings.json
├─ 03_after/risk_assessment.json
├─ 03_after/drc_compare.json
├─ 04_report/report.html
└─ work/fct_rf_probe_fixture_4l_rev/
```

报告必须包含风险坐标、等级、原因、工程化建议、变更记录和免责声明；不得出现 S 参数、TDR 曲线或伪造的仿真结论。

---

## 8. 验证方法

### 8.1 嘉立创 EDA 人工核对

在嘉立创 EDA 中打开修改后的 `.eprj3`，逐项核对：

- [ ] 叠层仍是 4 层，L2=GND、L3=VBAT，总厚度 1.60 mm；
- [ ] L1/L2 的 GND 分割缺口位置与基线一致，未被误改；
- [ ] `RF_TX` 顶层走线从 8 mil 变为 14 mil；
- [ ] 新增 `TP4` 的位号、网络 `RF_TX`、坐标、直径 1.5 mm、顶层均正确；
- [ ] 新增 `ISO_RF_TX_VBAT` 为 GND 网络、顶层、宽度 3 mm；
- [ ] `J1` 向板内移动约 2 mm，且连接走线端点同步；
- [ ] 新增/修改对象未造成短路、断线、板框越界或网络丢失；
- [ ] 丝印/禁布区仍与射频走线保持人工确认的安全距离（R5 人工项）；
- [ ] 原始工程文件哈希未变化。

### 8.2 CLI 复现命令

```powershell
cd <project_root>
$env:PYTHONPATH = "src"

# 0. 生成四层样例工程（仓库已带样例时可跳过）
python -m rf_fixture_agent --root . build-fct-demo --output sample --overwrite

# 1. EDA 与工程可读性
python -m rf_fixture_agent --root . doctor
lceda-pro format validate --file "sample\fct_rf_probe_fixture_4l\pcb\PCB1.epcb2" --max-problems 50

# 2. 读取工程并输出快照
python -m rf_fixture_agent --root . parse `
  --project sample\fct_rf_probe_fixture_4l\fct_rf_probe_fixture_4l.eprj3 `
  --output runs\fct_parse.json

# 3. 只做固定规则风险评估
python -m rf_fixture_agent --root . risk `
  --project sample\fct_rf_probe_fixture_4l\fct_rf_probe_fixture_4l.eprj3 `
  --output runs\fct_risk.json --csv runs\fct_risk.csv --html runs\fct_risk.html --no-llm

# 4. 解析组合指令（不写工程）
python -m rf_fixture_agent --root . intent `
  --project sample\fct_rf_probe_fixture_4l\fct_rf_probe_fixture_4l.eprj3 `
  --instruction "把 RF_TX 顶层走线宽度从 8 mil 改成 14 mil；在 TP1 右侧 2 mm 处新增一个直径 1.5 mm 的 RF_TX 测试点，放到顶层；在 RF_TX 和 VBAT 的平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5；将 J1 向板内平移 2 mm，保持现有简单直线连接。"

# 5. 执行改版
python -m rf_fixture_agent --root . run `
  --project sample\fct_rf_probe_fixture_4l\fct_rf_probe_fixture_4l.eprj3 `
  --instruction "把 RF_TX 顶层走线宽度从 8 mil 改成 14 mil；在 TP1 右侧 2 mm 处新增一个直径 1.5 mm 的 RF_TX 测试点，放到顶层；在 RF_TX 和 VBAT 的平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5；将 J1 向板内平移 2 mm，保持现有简单直线连接。"
```

> Windows PowerShell 下如果 `--instruction` 中文被代码页改写，可将组合指令保存为 UTF-8 文件后改用
> `--instruction-file <文件>`；`demo-fct` 内置同一段 UTF-8 指令，适合直接演示。

### 8.3 通过标准

- `parse` 能从真实 `.eprj3` 读出 4 个铜层、至少 4 个网络、TP1/TP2/TP3 和 RF 走线；
- `risk --no-llm` 的 `summary.data_complete=true`、`summary.core_rules_executed=true`；
- `risk_list` 至少包含 R1–R4、R6 对应的规则；
- 组合指令 `intent` 返回 `status=ok`，四个动作均为 `ready`；
- `run` 的 `run_manifest.json` 为 `status=success`，`verification.status=pass`，`drc_compare.status=pass`；
- 修改后的 `.eprj3` 能被 EDA 重新打开，`format validate` 无 error；
- 报告中风险坐标、原因、建议、变更记录完整可追溯；
- 原始工程哈希与改版前一致。

---

## 9. 可写入 README 的测试说明

下面这段可直接追加到项目 `README.md` 的“测试与复现”章节：

```markdown
### 四层 FCT 射频探针工装样例（复现全部功能）

本样例用于验证 Agent 的完整链路，只依赖嘉立创 EDA 和 `.eprj3` 工程，不需要 HFSS、ADS、TDR 或任何仪器。样例规格见 [`docs/sample-project-requirements.md`](docs/sample-project-requirements.md)。

样例工程：`sample/fct_rf_probe_fixture_4l/fct_rf_probe_fixture_4l.eprj3`

在项目根目录执行：

```powershell
$env:PYTHONPATH = "src"

# 1. 环境检查
python -m rf_fixture_agent --root . doctor

# 2. 解析真实工程
python -m rf_fixture_agent --root . parse `
  --project sample\fct_rf_probe_fixture_4l\fct_rf_probe_fixture_4l.eprj3 `
  --output runs\fct_parse.json

# 3. 固定规则风险清单 + HTML + CSV
python -m rf_fixture_agent --root . risk `
  --project sample\fct_rf_probe_fixture_4l\fct_rf_probe_fixture_4l.eprj3 `
  --output runs\fct_risk.json --csv runs\fct_risk.csv --html runs\fct_risk.html --no-llm

# 4. GUI 演示
python run_gui.py
```

在 GUI 中选择上述 `.eprj3`，粘贴以下组合指令：

```text
把 RF_TX 顶层走线宽度从 8 mil 改成 14 mil；
在 TP1 右侧 2 mm 处新增一个直径 1.5 mm 的 RF_TX 测试点，放到顶层；
在 RF_TX 和 VBAT 的平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5；
将 J1 向板内平移 2 mm，保持现有简单直线连接。
```

预期：

- `risk` 输出 `impedance_50ohm`、`ground_return_continuity`、`test_point_clearance`、`probe_interference`、`harmonic_coupling` 等风险；
- `run` 完成四类修改，生成新的 `.eprj3`、`change_log.json` 和 `report.html`；
- 在嘉立创 EDA 重新打开修改后的工程，按 [验证方法](docs/sample-project-requirements.md#8-验证方法) 人工核对；
- 全流程不使用 HFSS、ADS、TDR、S 参数或仿真数据。
```

---

## 10. 交付边界与风险说明

- 本样例是**功能验证板**，故意包含缺陷，不是可直接投产的射频工装；
- 本样例的 50Ω、谐波、回流、探针和 DFM 结论都是一阶工程规则筛查，不是场求解或实测；
- 丝印/禁布区 R5 当前为人工核验项，不是 11 条固定规则的自动检测项；
- 规则阈值、叠层参数和探针规格在实际项目中使用前必须按板厂和探针厂商资料校准；
- 仿真、TDR 实测和 S 参数对比属于后续落地验证环节，不属于当前交付范围，也不构成本样例的运行依赖。
