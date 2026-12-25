# Agent 容易幻觉、误判的场景与规避策略

## 1. 设计原则

本 Agent 采用“**固定规则为主、LLM 辅助为辅、数据门禁优先**”的三层结构：

1. **数据层**：缺图层、缺网络、缺焊盘、缺走线、缺板框、缺可用叠层时，输出 `data_gaps`，不把空数据解释为“0 风险”。
2. **规则层**：11 条固定规则基于真实 `DesignSnapshot` 和显式阈值计算，可离线复现。
3. **AI 层**：LLM 只能引用真实图元 ID，坐标由本地反查，未知 ID/类别/等级被丢弃；LLM 不生成 EDA 执行动作。

## 2. 重点风险场景与规避策略

| 场景 | 可能表现 | 规避策略 | 当前实现 |
| --- | --- | --- | --- |
| LLM 编造图元 ID 或坐标 | 输出不存在的 `primitive_id`、错误坐标 | 本地 `build_primitive_index` 校验；未知 ID 丢弃；坐标由图元 ID 反查，不信任模型自报 | `llm_reasoner._risk_from_item` + `evidence_for_primitives` |
| 网络角色/频率缺失或误配 | 把电源当 RF、把 RF 当普通网络；谐波阶次推错 | `board_profile.yaml` 显式配置优先；缺频率输出 `INFO` 数据缺口，不做谐波推理 | `net_roles` / `frequency_mhz` |
| 缺少叠层 | 50Ω 阻抗被默认 4.5 介电常数“算”出来 | `stackup_is_usable()` 硬门禁；缺叠层输出 `MISSING_STACKUP`，禁止修改线宽 | `assess/data_quality.py`、`ActionPlanner` |
| 缺少板框 | 测试点/端口移动无法做边界校验 | `MISSING_BOARD_OUTLINE`；`ActionPlanner` 拒绝任何自动改版 | `ActionPlanner.build` |
| 空快照或解析失败 | 报告显示“0 风险合格” | `data_complete=false`、`data_gaps`、HTML 数据完整性警告；`report` 拒绝空快照 | `has_minimum_pcb_data` |
| 覆铜 `outline` 被误当实际 `fill` | 把整板 outline 当作真实铜面，导致回流/间距误判 | 优先使用 `getCopperRegion()` 的真实 fills；无 fills 时用 outline 并降低置信度/标注 `real_fill=false` | `pour_polygons` |
| 同一测试点被多条规则重复命中 | 同一焊盘出现多条近似风险，评分虚高 | 规则内去重；报告以 `primitive_ids`/坐标关联；冲突检测单独列出规则矛盾 | `RuleEngine._dedupe` |
| 阻抗目标与 DFM/间距冲突 | 阻抗建议加宽，但加宽会违反铜间距/工艺上限 | 输出 `rule_conflicts`，不自动取舍；执行层拒绝危险加宽 | `assess/conflicts.py` |
| Gerber 清单被误认为完整 Gerber 几何 | 以为已经解析了所有 Gerber 图形 | 文档明确 Gerber 只做文件清单/单位头校验；工程真源是 `.eprj3` | `docs/input-contract.md` |
| LLM 给出看似合理但不可执行的建议 | “优化地平面”但没有具体图元/动作 | LLM 只输出 advisory；执行动作必须由固定意图解析和 `ActionPlanner` 生成，只接受四类动作 | `intent` + `actions/planner.py` |
| 规则阈值不适配真实板厂/探针 | 误报或漏报 | 所有阈值在 `config/rules.yaml` / `config/app.yaml` 显式可调；报告带规则版本；建议用真实板校准 | 配置文件 |
| 同网端口被误判为隔离风险 | 两个 GND/同网测试点被当成“端口串扰” | `port_isolation` 跳过同网端口；仅比较不同网络端口 | `rules/port_isolation.py` |
| 悬浮测试点被当成零支线 | 未连接同网走线的测试点被低估风险 | `probe_interference` 将 `connected=false` 按最大支线风险处理 | `rules/probe.py` |
| 底层完整 GND 被误判为端口地断裂 | 顶层端口 + 底层地平面被误报 CRITICAL | 相邻参考平面按 0.75 权重计入覆盖；仍保留 `reference_layers` 证据 | `rules/rf_port_ground.py` |
| 圆弧/斜线几何近似误差 | 弧段按弦近似，复杂曲线可能漏检 | 使用 `arc_chord_tolerance_mm`；报告中注明几何近似；如需更高置信度，仿真复核属后续落地验证 | `domain/geometry.py` |
| 热焊盘/阻焊开窗/探针压力等制造细节缺失 | 误以为规则已覆盖全部可制造性 | 明确列为已知限制；建议用板厂 DFM 和探针厂商规格复核 | 文档与免责声明 |

## 3. 容易误报的场景

1. **完整参考平面被误判为“无地”**：本工具要求参考层上存在真实 GND 铜几何；如果 EDA API 未暴露 fills，可能低估覆盖。应检查 `real_fill` 和 `confidence`。
2. **同网端口/同网测试点**：不应按端口隔离规则处理；已在 `port_isolation` 中跳过同网。
3. **测试点密度高但功能必要**：高密度测试点可能触发探针/隔离冲突；需要人工确认测试夹具和探针规格，不应直接删除测试点。
4. **大面积 GND 铜皮靠近 RF 线**：可能是刻意共面波导/屏蔽结构，不一定违规；报告给出风险线索，需工程师判断。
5. **高频/毫米波板**：一阶微带公式和 `lambda/20` 支线判据不适用，已超出本工具适用频段；需另做全波仿真，属后续落地验证。

## 4. 容易漏检的缺陷

1. **内层局部参考面断裂**：如果 EDA 快照未暴露内层真实 fills，规则只能用 outline/近似，可能漏检。
2. **连接器 launch、过孔 stub、焊盘反焊盘**：规则不建立 3D 模型，无法精确计算寄生。
3. **腔体、屏蔽罩、吸波材料**：这些结构不在 `.eprj3` 几何内，规则无法评估。
4. **热焊盘、阻焊开窗、钢网厚度**：需要制造数据，规则只做基础 DFM。
5. **探针压力、行程、寿命、夹具刚度**：属于机械/测试程序范畴，规则只评估几何可测性。
6. **非正交/曲面走线**：圆弧按弦近似，复杂三维几何如需更高置信度，仿真复核属后续落地验证。

## 5. 三层防御如何落地

### 5.1 数据层

- `snapshot_data_gaps()` 输出 `MISSING_LAYERS`、`MISSING_NETS`、`MISSING_PADS`、`MISSING_TRACKS`、`MISSING_BOARD_OUTLINE`、`MISSING_STACKUP`。
- `data_complete=false` 时，报告不得写“合格”。
- `report` 命令拒绝缺少最小 PCB 数据的空快照。

### 5.2 规则层

- 11 条规则全部有固定 `rule_id`、阈值和可解释的 `reason` / `recommendation`。
- 每条 risk 带 `confidence`（A/B/C）、`basis_label="【硬规则】"`、`uncertainty`。
- 规则冲突写入 `summary.rule_conflicts`，不静默合并。

### 5.3 AI 层

- `llm_advisory` 与固定 `findings` 分离；LLM 不得覆盖、删除、修改固定规则结果。
- 只接受允许的 `category`、合法 `severity`、真实 `primitive_ids`；其余丢弃。
- 所有 AI 风险 `basis_label="【AI推理】"`，并带不确定性说明。
- AI 输出不进入 `ActionPlanner`，不能直接触发 EDA 修改。
- LLM 不可用时自动回退固定规则，不阻塞报告。

## 6. 评审时可直接展示的“防幻觉”证据

```powershell
# 1. 伪造 primitive ID 被丢弃的测试
python -X utf8 -m pytest -q tests\test_llm_reasoner.py

# 2. 空快照不会生成“0 风险合格”
python -X utf8 -m pytest -q tests\test_safety_and_report.py::test_empty_snapshot_is_not_reported_as_clean

# 3. 缺板框/缺叠层时禁止自动改版
python -X utf8 -m pytest -q tests\test_safety_and_report.py::test_precheck_rejects_missing_board_outline tests\test_safety_and_report.py::test_validator_rejects_trace_width_change_without_stackup

# 4. 规则冲突不被静默处理
python -X utf8 -m pytest -q tests\test_assessment_enrichment.py
```

## 7. 对外表述模板

> “我们不宣称 AI 能替代工程师，也不宣称规则能替代仿真。我们做的是把真实工程几何、固定规则、数据门禁和 AI 辅助放在同一条可追溯链上：AI 的每条结论都有依据标签和不确定性，坐标必须由本地图元反查，冲突会明确列出而不是被悄悄丢掉。最终签核由工程师完成；仿真和 TDR 实测属于后续落地验证环节，不在当前交付范围。”
