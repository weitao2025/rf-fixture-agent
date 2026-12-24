# 输入契约与数据完整性

## 1. 规范输入

本 Agent 的规范工程输入是嘉立创 EDA Pro 的 `.eprj3` 工程目录。Agent 通过 `lceda-pro` CLI 打开工程并提取：

- 网络（net）；
- 走线、圆弧、折线（track）；
- 焊盘、测试点（pad）；
- 覆铜（pour）；
- 元件（component）；
- 图层与叠层（layer / stackup）；
- 板框轮廓（board outline）；
- 坐标与 DRC 摘要。

`.eprj3` 是网络、坐标和叠层的唯一真源，避免“Gerber 与 EDA 工程版本不一致”导致的错误改版。

## 2. 配置输入

| 文件 | 必须 | 作用 |
| --- | --- | --- |
| `config/board_profile.yaml` | 推荐/射频评估必须 | 网络角色、基频、电流、端口、测试点定义 |
| `config/rules.yaml` | 是 | 射频指标约束：50Ω 目标与容差、隔离间距、谐波阶次、DFM 阈值等 |
| `config/app.yaml` | 是 | CLI、安全上下限、工作目录和报告设置 |

如果网络名不符合默认正则（例如 `GSM_TX`、`PA_OUT` 之外的私有命名），必须在 `board_profile.yaml` 中显式声明 `role` / `roles` 与频率，否则 RF 相关规则不会命中。这是“无数据不猜测”的硬约束，不是模型漏检。

## 3. 可选辅助输入

以下输入用于与 `.eprj3` 快照做一致性校验，不参与写工程：

- **BOM CSV**：位号 `designator`/`位号`、封装 `footprint`/`封装`、值 `value`/`值`、数量 `quantity`/`数量`；
- **点位 CSV**：`name`/`点位`、`net`/`网络`、`x_mm/y_mm` 或 `x_mil/y_mil`（必须显式标注单位），可选 `diameter_mm`/直径；
- **Gerber 目录**：识别 `.gbr`、`.gtl`、`.gbl`、`.gts`、`.gbs`、`.gto`、`.gbo`、`.gko`、`.drl`、`.xln` 等文件，读取单位声明、坐标格式和 SHA-256 清单。

```powershell
$env:PYTHONPATH = "src"

# 先解析工程
python -m rf_fixture_agent --root . parse `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --output sample\out\gsm_harmonic_fixture_parsed.json

# 再校验 BOM / 点位 / Gerber
python -m rf_fixture_agent --root . validate-inputs `
  --snapshot sample\out\gsm_harmonic_fixture_parsed.json `
  --bom path\to\bom.csv `
  --points path\to\test_points.csv `
  --gerber-dir path\to\gerber `
  --output runs\input_validation.json
```

说明：

- BOM 与快照元件位号的差异是 **warning**（BOM 可能包含未装配件），不是硬错误；
- 点位网络不存在、点位超出板框、点位与已有焊盘网络不一致、Gerber 单位无法识别或目录为空，是 **error**；
- Gerber 只做文件清单与头部格式校验，不做图形布尔运算；复杂 Gerber 几何仍应由 CAM 工具复核。

## 4. 数据完整性门禁

`RiskAssessor` 在评估前计算 `snapshot_data_gaps(snapshot)`。出现以下情况时：

- 缺图层、网络、焊盘/走线/圆弧/折线；
- 缺板框轮廓；
- 缺可用叠层（少于两个铜层，或没有厚度/介电常数）；

`summary.data_complete=false`、`summary.data_gap_count>0`、`summary.data_gaps` 列出具体缺失项，且 `core_rules_executed=false`。HTML 报告显示“数据完整性警告”，不会把空数据展示为“0 风险合格”。

动作执行前另有两道硬门禁：

1. 缺板框轮廓：`PrecheckError` / `ParameterValidationError`，禁止任何自动改版；
2. 缺可用叠层：禁止 `change_trace_width`，因为无法估算阻抗目标是否合理。

## 5. 不支持/不承诺

- 不把 Gerber 作为改版写回格式；所有写回均通过 `.eprj3` + EDA CLI；
- 不做完整 Gerber 图形解析、BOM 采购替代料推理、3D 结构或热仿真；
- 不把缺少的数据用默认值静默补齐：缺叠层时只输出数据缺口，不假定 `εr=4.5` 给出“合格”结论。
