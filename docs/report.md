# HTML 可视化报告模块

## 1. 目标

输入三份真实工程数据：

1. `design_snapshot.json`（或 `parse/load` 输出的工程 JSON）；
2. 风险列表（`risk` 命令输出、`risk_assessment.json` 或风险数组）；
3. 变更记录（`change_log.json`、`change_records` 数组或快照 diff）。

输出一个自包含 HTML 文件，包含：

- 板框、走线、焊盘、GND 覆铜、测试点、过孔；
- 风险圆环编号标记，位置映射到板框坐标；
- 风险等级颜色、坐标、原因、工程建议；
- 每条结论的 `【硬规则】/【AI推理】` 依据标签和不确定性说明；
- 每条改版建议的修改代价（加工、探针、其他射频通道）；
- “规则冲突（未自动取舍）”独立表格；
- “本工具 vs 通用 EDA DFM vs 射频仿真工具”边界表；
- LLM 辅助风险独立展示（若有）；
- 变更记录表；
- DRC、哈希、CLI 会话等证据；
- 数据完整性警告（缺失图层、网络、图元、板框或叠层时，明确提示“不能据此判定 0 风险合格”）；
- 交付范围声明：本工具为前置设计自查，仿真/TDR 实测属后续落地验证，不在当前交付范围；
- 固定免责声明。

风险坐标统一在报告内部使用 **mil**；输入若为 `x_mm/y_mm` 或 `unit: mm`，生成器会自动换算为 mil。

`report` 命令拒绝为缺少最小 PCB 数据（图层、网络、焊盘/走线/覆铜几何）的空快照生成“0 风险”报告，避免把解析失败误呈现为合格结论。`summary.data_complete` 和 `summary.data_gaps` 也会随风险评估结果一起输出。

## 2. 命令

```powershell
$env:PYTHONPATH = "src"

python -m rf_fixture_agent --root . report `
  --snapshot runs\<run_id>\03_after\design_snapshot.json `
  --risks runs\<run_id>\03_after\risk_assessment.json `
  --changes runs\<run_id>\03_after\change_log.json `
  --output runs\<run_id>\04_report\report.html
```

也可以直接使用 `parse` 的结构化 JSON 作为快照：

```powershell
python -m rf_fixture_agent --root . report `
  --snapshot sample\out\gsm_harmonic_fixture_parsed.json `
  --risks runs\risk_demo.json `
  --changes runs\20261223-102409-aed739df\03_after\change_log.json `
  --output runs\external_report_demo.html
```

## 3. Python API

```python
from rf_fixture_agent.report.generator import generate_report

result = generate_report(
    snapshot_path="runs/demo/03_after/design_snapshot.json",
    risks_path="runs/demo/03_after/risk_assessment.json",
    changes_path="runs/demo/03_after/change_log.json",
    output_path="runs/demo/04_report/report.html",
)
print(result["output"], result["finding_count"], result["change_count"])
```

## 4. 风险 JSON 兼容格式

### 4.1 `risk` 命令输出

```json
{
  "summary": {
    "basis_counts": {"fixed_rule": 10, "llm_reasoning": 2},
    "rule_conflicts": [],
    "rule_conflict_count": 0
  },
  "findings": [],
  "risk_list": [],
  "llm_advisory": null
}
```

每条 `findings` / `risk_list` 条目均包含：

- `basis_label`：`【硬规则】` 或 `【AI推理】`；
- `uncertainty`：该结论的不确定性说明；
- `cost_assessment`：`cost_level`、`manufacturing`、`probe`、`other_rf_channels`、`summary`；
- `confidence`：`A/B/C`。

`summary.rule_conflicts` 每条包含 `code`、`severity`、`rule_ids`、`message`、`details`、`resolution_policy`、`auto_resolved=false`。详细规则见 [rule-basis-and-conflicts.md](rule-basis-and-conflicts.md)，逐规则修改代价见 [remediation-cost.md](remediation-cost.md)。

### 4.2 纯风险数组

```json
[
  {
    "rule_id": "rf_power_parallel_coupling",
    "severity": "HIGH",
    "score": 72.4,
    "coordinates": [{"x": 1700.0, "y": 1100.0, "unit": "mil"}],
    "reason": "RF 与电源平行距离不足",
    "recommendation": "拉开间距并增加 GND 屏蔽"
  }
]
```

纯数组中的条目也可以使用：

- `x_mm` / `y_mm`；
- `coordinates[].unit = "mm"`；
- `category` 代替 `rule_id`；
- `explanation` 代替 `reason`。

## 5. 变更 JSON 兼容格式

优先读取 `change_log.json` 的 `change_records`：

```json
{
  "change_records": [
    {
      "op": "change_trace_width",
      "primitive_type": "LINE",
      "primitive_id": "l_gsm",
      "before": {"width": 12},
      "after": {"width": 20}
    }
  ]
}
```

也接受 `changes` 数组、裸记录数组，或包含 `added`/`modified`/`removed` 的快照 diff。

## 6. 板图坐标映射

报告从快照的真实 `board_outline` 计算 bbox，然后：

- PCB 坐标 X 向右；
- PCB 坐标 Y 向上，SVG 渲染时翻转；
- 风险坐标按 `mil → 像素` 线性映射；
- 每个风险圆环带 `data-x`、`data-y`、`rule_id`、`severity`，并在风险表中显示原始 mil 坐标；
- 鼠标悬停圆环高亮对应风险表行；
- 点击圆环滚动到对应风险表行；
- 顶层/底层复选框联动隐藏对应层图元和风险标记。

## 7. 测试

```powershell
$env:PYTHONPATH = "src"
python -X utf8 -m pytest -q
```

报告相关测试覆盖：

- 风险列表、变更记录、真实快照三输入生成 HTML；
- `risk_list`/`findings` 两种输入；
- mm→mil 坐标换算；
- `parse/load` loader JSON 快照兼容；
- SVG 板图、风险坐标、变更记录、免责声明。
