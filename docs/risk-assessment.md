# 射频工装风险评估模块说明

## 1. 模块定位

本模块面向射频、ATE 测试工程师，对嘉立创 EDA CLI 从真实 `.eprj3` 读取的 `DesignSnapshot` 做工程筛查。

评估分两条路线：

1. **基础版固定规则引擎（主路径）**：离线、确定、可复现，不依赖 LLM 或网络。
2. **进阶版 LLM 几何推理（辅助路径）**：把真实工程几何摘要交给 OpenAI-compatible LLM，输出风险等级、解释和工程建议。LLM 不能覆盖固定规则结论。

> 本评估为辅助参考，不等同 SI/PI 仿真。

固定规则和 LLM 输出都不能替代 HFSS、ADS、CST 等 SI/PI 仿真、阻抗/场求解或实验室测量；仿真与实测属于后续落地验证环节，不属于当前交付范围，也不是运行前提。

## 2. 基础版：四条核心固定规则

| 规则 ID | 检查内容 | 默认阈值 | 输出锚点 |
| --- | --- | --- | --- |
| `rf_power_parallel_coupling` | RF 与普通电源网络平行距离、平行长度、电源线宽 | 边距 ≤ 3.0 mm，平行长度 ≥ 2.0 mm | 最严重平行段中点 |
| `rf_port_ground_continuity` | RF 端口周围 3.0 mm 环状 GND 铜覆盖率、最近地距、局部 GND 过孔 | 地距 ≤ 2.0 mm，过孔 ≥ 2 个 | 端口焊盘中心 |
| `test_point_clearance` | 测试点与同层异网焊盘/走线/过孔净距、测试点间距、板边距离 | 净距 ≥ 0.5 mm，间距 ≥ 2.0 mm，板边 ≥ 1.0 mm | 测试点中心 |
| `rf_high_current_crosstalk` | 大电流走线靠近 RF 线（平行或非平行）、线宽/电流、层关系 | 最小边距 ≤ 2.0 mm | 最近点附近线段中点 |

扩展规则包括：`harmonic_coupling`（谐波耦合）、`ground_return_continuity`（地回流连续性）、`test_port_isolation`（测试端口隔离）、`probe_interference`（探针干扰）、`impedance_50ohm`（50Ω 阻抗筛查）、`impedance_discontinuity`（阻抗不连续：线宽突变与换层回流）、`dfm_basic`（基础 DFM）。所有规则的公式和阈值见 [rules.md](rules.md)。

当快照缺失图层、网络、焊盘/走线、板框或可用叠层时，`summary.data_complete=false`，`summary.data_gaps` 列出 `MISSING_*` 项；`core_rules_executed` 同时要求核心规则全部执行且没有数据缺口。缺少数据时不得把“未命中风险”解释为“0 风险合格”。

## 3. 风险列表输出契约

`RiskAssessor.assess(...).to_dict()` 和 `risk` 命令都输出统一 `risk_list`。每条风险至少包含：

```json
{
  "rule_id": "rf_power_parallel_coupling",
  "source": "fixed_rule",
  "severity": "HIGH",
  "score": 72.4,
  "coordinates": [{"x": 1700.0, "y": 1100.0, "unit": "mil"}],
  "nets": ["PA_OUT", "VBAT"],
  "primitive_ids": ["l_pa", "l_vbat"],
  "layer_ids": [1, 1],
  "metrics": {
    "parallel_length_mm": 66.04,
    "edge_gap_mm": 1.753,
    "power_width_mil": 50.0,
    "layer_relation": "same"
  },
  "reason": "射频走线 PA_OUT 与电源走线 VBAT 存在 66.04 mm 平行段，边距仅 1.75 mm……",
  "recommendation": "拉开 RF 与电源平行间距或改为正交跨线；增加连续 GND 屏蔽/回流铜皮。",
  "confidence": "B",
  "basis_label": "【硬规则】",
  "uncertainty": "固定规则基于真实工程快照与显式阈值计算，可离线复现；物理准确性仍受一阶公式与几何近似限制。",
  "cost_assessment": {
    "cost_level": "MEDIUM",
    "manufacturing": "局部重布/补地过孔，需重跑 DRC",
    "probe": "屏蔽铜皮靠近测试点时需保留探针避让区",
    "other_rf_channels": "共享参考面变化需复核其他 RF 通道阻抗",
    "summary": "可通过局部重布或屏蔽解决，中等加工代价"
  }
}
```

字段约定：

- `coordinates`：单位固定为 `mil`，来自真实图元或规则计算；
- `severity`：`INFO / LOW / MEDIUM / HIGH / CRITICAL`；
- `reason`：触发原因；
- `recommendation`：可执行的工程化优化建议；
- `confidence`：`A` 数据完整、`B` 部分数据、`C` 数据不足；
- `basis_label`：`【硬规则】` 或 `【AI推理】`；
- `uncertainty`：结论不确定性说明；
- `cost_assessment`：加工、探针、其他射频通道三维度修改代价；
- `source`：固定规则为 `fixed_rule`，LLM 辅助为 `llm_geometry_reasoning`。

`summary` 另外输出 `basis_counts`、`rule_conflicts`、`rule_conflict_count`。规则冲突的检测与处理策略见 [rule-basis-and-conflicts.md](rule-basis-and-conflicts.md)。

## 4. 进阶版：LLM 几何推理

### 4.1 输入

`assess/geometry_digest.py` 从真实 `DesignSnapshot` 生成紧凑 JSON，主要包括：

- 板框 bbox、铜层列表、实体计数；
- 网络名与角色（RF / power / high_current / ground）；
- 焊盘（ID、网络、层、坐标、尺寸、pad_type）；
- 走线（ID、网络、层、起终点、线宽）；
- 覆铜（ID、网络、层、优先级、是否真实 fill、bbox）；
- 过孔（ID、网络、坐标、直径）；
- DRC 摘要；
- 固定规则 findings 摘要。

列表长度由 `config/llm.yaml` 的 `geometry_max_*` 限制，避免 prompt 过大。超过上限时 `truncated` 记录数量。

### 4.2 输出 schema

LLM 必须返回严格 JSON：

```json
{
  "risks": [
    {
      "category": "rf_power_parallel | rf_port_ground | test_point_clearance | high_current_near_rf | ...",
      "severity": "INFO | LOW | MEDIUM | HIGH | CRITICAL",
      "confidence": "A | B | C",
      "explanation": "中文风险解释",
      "recommendation": "中文工程建议",
      "primitive_ids": ["真实图元 ID"]
    }
  ],
  "notes": ["待人工复核项"]
}
```

### 4.3 防幻觉约束

1. 只接受 `geometry_digest` 中存在的 `primitive_ids`；未知 ID 直接丢弃。
2. 风险坐标由程序从图元 ID 反查（PAD 中心、LINE 中点、POUR bbox 中心、VIA 坐标），不信任 LLM 自报坐标。
3. 只接受允许的 `category` 和合法 `severity`；未知类别直接丢弃。
4. LLM 结果放在 `llm_advisory.risks`，不修改固定规则 `findings`。
5. 缺少 API Key、请求失败、JSON 解析失败或 schema 不合法时，自动回退固定规则，不阻塞报告。

### 4.4 免责声明

所有 LLM 输出和报告固定包含：

> 本评估为辅助参考，不等同 SI/PI 仿真。

### 4.5 配置

复制 `config/llm.yaml.example` 为 `config/llm.yaml`：

```yaml
enabled: true
base_url: "https://api.openai.com/v1"
model: "gpt-4.1-mini"
api_key_env: "OPENAI_API_KEY"
timeout_s: 60
max_geometry_risks: 12
geometry_max_pads: 120
geometry_max_lines: 240
geometry_max_pours: 40
geometry_max_vias: 160
```

API Key 只从环境变量读取，不写入工程文件。

## 5. 命令

```powershell
$env:PYTHONPATH = "src"

# 固定规则离线风险列表
python -m rf_fixture_agent --root . risk `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --output runs\risk_demo.json --no-llm

# 如需同时带 DRC 摘要，增加 --with-drc（较慢，风险评估本身不依赖 DRC）
python -m rf_fixture_agent --root . risk `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --output runs\risk_demo_with_drc.json --no-llm --with-drc

# 允许 LLM 几何推理（需 config/llm.yaml 和 API Key）
python -m rf_fixture_agent --root . risk `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --output runs\risk_demo_llm.json

# 风险列表 + HTML 报告
python -m rf_fixture_agent --root . risk `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --html runs\risk_demo.html
```

`risk`/`assess` 命令始终读取工程副本；源 `.eprj3` 不被修改。

## 6. 验收要点

- `summary.rule_count == 11`；
- `summary.core_rules_executed == true`，且 `core_rule_status` 中四条核心规则均为 `registered=true`、`executed=true`；
- `summary.data_complete == true` 且 `summary.data_gap_count == 0`（针对完整工程）；缺叠层/板框时必须为 `false` 并列出数据缺口；
- `risk_list` 每条含 `coordinates`、`severity`、`reason`、`recommendation`；
- LLM 启用时 `llm_advisory.disclaimer` 精确等于“本评估为辅助参考，不等同 SI/PI 仿真。”；
- 构造伪造 `primitive_ids` 的 LLM 返回时，伪造风险被丢弃；
- 关闭 LLM 或 API Key 缺失时，固定规则仍完整输出。

## 7. 已知限制

- 测试点避让规则不把 EDA 覆铜 outline 当作障碍；覆铜实际 fill、热焊盘和网格参数需在工程侧复核。
- 端口识别依赖 RF 网络、连接器位号/封装或 `board_profile.ports`；无网络的连接器组件需要人工配置映射。
- 规则评分是工程自查评分，不是 S 参数、眼图、热分析或电磁场仿真。
- LLM 几何推理只做辅助排序和解释，不能替代射频仿真或实验室测量。
- 当前版本不接入仿真/实测数据，也不开发仿真对比模块；验证只依赖 `.eprj3`、固定规则和人工核验改版结果。
