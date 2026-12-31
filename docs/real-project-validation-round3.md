# 真实工程验证（第三轮）：通用数字板与图形铜箔边界

> 目的：继续用公开的真实工程验证工具，本轮重点看**非射频的通用数字板**上射频规则是否误报、**板边/封装几何**类 DFM 计算是否准确，以及非电路类 PCB（图形铜箔艺术板）的边界表现。
> 工具版本：v0.2.0（含本轮修复）；EDA：嘉立创 EDA 专业版 `lceda-pro 4.1.128.eafc08c8`；Windows。

## 1. 验证对象

| 工程 | 来源 | 说明 |
| --- | --- | --- |
| ISO CAN · F072（`ISO-CAN-F072-R1.eprj3`） | [`lizhixiaowangzi-ops/iso-can-f072`](https://github.com/lizhixiaowangzi-ops/iso-can-f072)（MIT） | 真实完整硬件项目：单路 USB 转隔离 CAN 模块（STM32F072CBT6 + CA-IS3050CG + F0505XT-1WR3），2 层 59.945×29.0 mm，含 3 页原理图、PCB、固件、外壳；工程保存版本较新，`parse` 默认严格校验直接通过 |
| REI-00 艺术板（`REI-00-Phase1.eprj3`） | [`daiz95526-lang/rei-00-pcb-art`](https://github.com/daiz95526-lang/rei-00-pcb-art)（仓库无 LICENSE 文件，仅本地只读验证，不转载其文件） | 真实完成的双面 PCB 同人艺术板：65×95 mm、1.6 mm FR-4，铜箔/阻焊/丝印为 `IMAGE` 图形图元，**0 网络 / 0 焊盘 / 0 过孔**（工程文档记录 V4.1.78 验收、DRC 通过） |
| 回归 | `easyeda/easyeda-viewer` samples（H610 / RA6E2 / X86-PC）+ official-4layer（第二轮已用） | 回归验证本轮修复未改变 DFM 结果 |

## 2. 结果总览

| 工程 | parse 规模（铜层/网络/器件/焊盘/走线/过孔/铺铜） | 板框（mm） | risk（修复前 → 修复后） | 数据完整性 |
| --- | --- | --- | --- | --- |
| ISO CAN F072 | 2 / 34 / 54 / 194 / 323 / 45 / 4 | 59.945 × 29.0 | **12 条（9 CRITICAL）→ 0 条** | 完整（`data_complete=true`） |
| REI-00 艺术板 | 2 / 0 / 1 / 0 / 0 / 0 / 0 | 65.0 × 95.0（与规格一致） | 0 条 | **不完整**（`MISSING_NETS` / `MISSING_PADS` / `MISSING_GROUND_NET`，`core_rules_executed=false`），未误报为"无风险" |
| H610（回归） | — | — | 412 → **410** 条（DFM 3 条不变） | 不完整（叠层缺介质参数） |
| RA6E2（回归） | — | — | 0 → **0** | 完整 |
| X86-PC（回归） | — | — | 480 → **480**（DFM 5 条不变） | 完整 |

### 2.1 ISO CAN F072 修复前的 12 条误报（全部消除）

- `impedance_50ohm` ×5：`RXD` / `TXD` / `RX_A` / `TX_A` 被 `rf_regex` 的 `^RX|^TX` 命中，按 50Ω microstrip 算得 Z0≈138Ω → 5 条 CRITICAL；
- `ground_return_continuity` ×4、`impedance_discontinuity` ×2：同上，对这几个数字网络套用了射频回流/换层过孔规则；
- `dfm_basic` ×1：`GND_ISO` 焊盘 2 被报"到板边净距 0.25 mm"（实际该焊盘为 1.2827×2.80924 mm 长条矩形，靠板边方向是短边，真实净距 **1.02 mm**）。

### 2.2 与项目自带验收数据的交叉核对

`iso-can-f072` 仓库自带 `docs/verification/pcb-native.json`（项目作者独立导出）：

| 指标 | 项目自带验收 | 本工具 `parse` 结果 | 一致 |
| --- | --- | --- | --- |
| 器件数 | 54 | 54 | ✓ |
| 焊盘数 | 194 | 194 | ✓ |
| 走线段数 | 323 | 323 | ✓ |
| 过孔数 | 45 | 45 | ✓ |
| DRC / 网表 | `drcPass=true`、`schematicPadNetMatch=true` | 修正后 risk 0 条 | ✓ |

同时该工程的 DFM 实际值都能通过默认阈值：过孔钻孔 0.30 mm（45 个）、最小线宽 6.3 mil、PTH 焊盘最小孔径 0.36 mm、板边净距全部 ≥ 0.30 mm。

## 3. 本轮发现并修复的问题

| # | 缺陷 | 真实工程中的表现 | 修复 |
| --- | --- | --- | --- |
| 1 | 默认 `rf_regex` 把通用数字网络当射频网络 | 原正则含 `^TX|^RX`，`RXD/TXD/RX_A/TX_A/CAN_TX/CAN_RX/LED_RX/LED_TX` 等 UART/CAN/LED 网络全部命中。ISO CAN 板上 12 条风险中 11 条由此产生（含 8 条 CRITICAL），H610 上 `RXD/TXD` 也各命中 1 条 | `config/rules.yaml` 的 `rf_regex` 收窄为高置信前缀 `^RF|RF_|^ANT|^GSM|^DCS|^PCS|^PA_|^LNA|^SMA|^CMW|^DUT`。若板卡确实以 `TX/RX` 命名射频网络，用板级 profile 声明 `rf` 或自定义 `rf_regex` |
| 2 | DFM 焊盘到板边净距把"最大边长的一半"当半径 | 对长条/矩形焊盘严重高估沿边方向尺寸：ISO CAN 的 `GND_ISO` 焊盘真实净距 1.02 mm 被算成 0.25 mm（HIGH） | `dfm_basic` 改为按焊盘 `width/height` 与 `rotation` 计算 X/Y 两个方向的真实半宽（椭圆/圆形退化为原逻辑），再分别与四条板边求净距 |

单元测试补充（`tests/test_dfm_extended.py`）：
- `test_default_rf_regex_ignores_uart_and_can_nets`：UART/CAN/LED 网络不再判为射频，`GSM_TX/RF_IN/ANT1` 仍识别；
- `test_dfm_pad_edge_uses_true_extent_for_elongated_and_rotated_pads`：长条焊盘不误报、旋转 90° 后按实际延伸方向判定。

## 4. 边界案例：图形铜箔艺术板

REI-00 的铜箔是 26 个 `IMAGE` 图元（位图式铜箔/阻焊/丝印），不是走线/焊盘/铺铜对象：

- `parse` 正常完成：板框 65.0×95.0 mm（与工程规格一致，说明含 `ARC` 圆角的折线轮廓解析正确）、层数 260、2 铜层、叠层 1.6 mm；快照如实给出 `nets=0 / pads=0 / lines=0 / pours=0 / vias=0`、1 个图形器件。
- `risk` 不把它当作"0 风险"：`data_complete=false`、`core_rules_executed=false`，明确列出 `MISSING_NETS`、`MISSING_PADS`、`MISSING_GROUND_NET` 三个缺口。
- 说明与边界：图形/位图铜箔（`IMAGE`）不在本工具提取范围；此类艺术板、纯图形铜箔的板边/间距 DFM 需在 EDA 原生 DRC 或专用 DFM 工具复核。若需要，可在后续版本把 `IMAGE` 按层记录为"不可评估的铜箔图形"补充进数据缺口说明。

## 5. 观察与未解决项

1. **偶发冷启动/索引阻塞**：ISO CAN 首次 `parse` 在提取步骤等待 300 s 超时，重跑后 40 s 成功；REI-00 首次 `risk --html` 240 s 超时，随后 `risk` 15 s、再次 `--html` 在 1 分钟内完成。两次均无法复现固定规律（细分探测显示各 API 调用均为 1–14 s），暂按"EDA 偶发冷启动阻塞，重跑即可"记录。操作建议：首次分析新工程如超时，重试一次。
2. **`test_port_isolation` 在通用主板的噪声**（第二轮遗留）：H610 407 条、X86-PC 475 条，来自把全部 `J` 前缀焊盘当作测试端口；本轮未改动该规则的端口语义。
3. **`report` 大板体积**：H610/X86-PC HTML 报告为 11–12 MB，JSON 1.6–2.0 MB（内嵌铺铜多边形）；功能正常。

## 6. 复现命令

```powershell
$env:PYTHONPATH = "src"
# 普通数字板（严格格式校验可通过）
python -X utf8 -m rf_fixture_agent --root . parse --project "<iso-can>/ISO-CAN-F072-R1.eprj3" --output parsed.json
python -X utf8 -m rf_fixture_agent --root . risk --project "<iso-can>/ISO-CAN-F072-R1.eprj3" --output risk.json --html report.html --no-llm
# 图形铜箔艺术板
python -X utf8 -m rf_fixture_agent --root . parse --project "<rei>/REI-00-Phase1.eprj3" --output rei_parsed.json
python -X utf8 -m rf_fixture_agent --root . risk --project "<rei>/REI-00-Phase1.eprj3" --output rei_risk.json --no-llm
# 单元测试
python -X utf8 -m pytest -q
```

## 7. 归档产物

- `docs/real-project-validation/round3/validation_summary.json`：ISO CAN 快照/自查对照/修复前后风险、REI 边界结果、第二轮回第结果
- `docs/real-project-validation/round3/iso_can_report.html`：ISO CAN F072 修复后的风险报告（0 发现、数据完整）
