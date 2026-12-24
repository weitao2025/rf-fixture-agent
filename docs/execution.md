# 改版执行模块（execution）

## 1. 目标与边界

本模块接收上游自然语言解析或人工编排得到的**结构化动作**，调用嘉立创 EDA Pro CLI 修改 `.eprj3` 工程，并在**每一次修改保存后**关闭会话、重新打开工程、重新提取真实快照，证明修改确实生效且工程未损坏。

模块支持四类执行动作：

| `op` | 含义 | 主要参数 |
| --- | --- | --- |
| `add_test_point` | 新增测试焊盘 | `net`、`layer`、`x_mm`/`y_mm` 或 `anchor`+`direction`+`offset_mm`、`diameter_mm`、`pad_number`、`connect` |
| `change_trace_width` | 修改走线线宽 | `net`、`layer`、`expected_width_mil`、`target_width_mil` |
| `add_isolation_copper` | 添加隔离地铜皮 | `net_a`、`net_b`、`ground_net`、`width_mm`、`layer`、`priority`、`add_vias` |
| `adjust_port_layout` | 调整端口/测试焊盘或器件位置 | `target`、`direction`+`offset_mm` 或 `dx_mm`/`dy_mm`、`rotation_deg` |

模块不做自动布局、自动布线和阻抗综合；`adjust_port_layout` 只移动明确指定的焊盘/器件，并只同步单段简单直线连接。

## 2. 模块文件

| 文件 | 职责 |
| --- | --- |
| `execution/models.py` | `ExecutionOptions`、`ActionExecutionRecord`、`ExecutionResult` |
| `execution/executor.py` | 动作归一化、工作副本、逐动作执行、保存、回读、输出发布 |
| `execution/verifier.py` | 针对四类动作的真实快照专项核验（含 COMPONENT 回读） |
| `js/apply_action.js` | 通过 EDA JS API 执行动作；自带打开 PCB 文档、等待就绪、`pcb_Document.save()` |

## 3. 输入格式

`coerce_actions()` 接受以下形式，并统一转换为 `list[ActionSpec]`：

1. `NaturalLanguageParser` 返回的 `ParseResult`（仅 `status="ok"`）；
2. `ChangePlan`；
3. 单个 `ActionSpec` / `ParsedAction`；
4. `intent` 命令输出的 JSON 对象；
5. 动作 dict 数组。

`intent` 输出示例（节选）：

```json
{
  "status": "ok",
  "instruction": "在主集端口右侧 4 mm 增加直径 2 mm 的耦合测试点，放到顶层",
  "actions": [
    {
      "action_type": "add_test_point",
      "target_net": "GSM_TX",
      "target_component": "J1",
      "target_coordinates": {"direction": "right", "offset_mm": 4.0},
      "parameters": {"diameter_mm": 2.0, "layer": 1, "pad_type": "TEST"},
      "status": "ready",
      "missing_fields": []
    }
  ]
}
```

也接受低层 `op/params` 形式：

```json
{
  "instruction": "把 GSM_TX 顶层走线从 12 mil 加宽到 0.7 mm",
  "actions": [
    {
      "op": "change_trace_width",
      "params": {
        "net": "GSM_TX",
        "layer": 1,
        "expected_width_mil": 12.0,
        "target_width_mil": 27.559055
      }
    }
  ]
}
```

`status="needs_clarification"`、`status="rejected"` 或动作 `status!="ready"` 会被拒绝，不会进入执行层。JSON 中的 `null` 参数会被丢弃，使动作规划器使用显式默认值。

## 4. 执行流水线

```text
输入动作
  -> coerce_actions 归一化 / 动作类型白名单
  -> create_run_workspace 复制完整工程到 runs/<run_id>/work/<project>_rev
  -> validate_project_sources（format validate）
  -> 打开工作副本，提取 baseline snapshot
  -> 对每个动作：
       1. validate_plan + ActionPlanner 生成具体 EDA 动作
       2. precheck_actions 数值/板框预检
       3. 新开 CLI 会话，apply_action.js 创建/修改图元并 save()
       4. 对比工作副本目录哈希，确认磁盘发生真实变化
       5. 关闭会话、重新打开、extract_snapshot 回读
       6. diff_snapshots + verify_diff + verify_action_effect
       7. 再次 format validate
  -> 最终快照差分 + DRC 前后对比 + format validate
  -> 原工程哈希校验
  -> 发布输出副本（可选）
  -> 对输出副本做哈希一致性和 format validate 复验
  -> run_manifest.json
```

每个动作都使用独立 CLI 会话。`apply_action.js` 开头会显式打开 PCB 文档并等待就绪，避免全新会话中 `pcb_PrimitivePad.create` 返回 null。

## 5. 逐动作回读校验

校验数据来自**保存后重新提取的真实快照**，不信任 JS 返回值：

| 动作 | 通过条件 |
| --- | --- |
| `add_test_point` | 新快照出现新 PAD，网络、图层、坐标、直径与规划一致 |
| `change_trace_width` | 目标网络/图层存在目标宽度走线，且旧宽度不残留 |
| `add_isolation_copper` | 新快照出现新 POUR，网络、图层、矩形边界与规划一致 |
| `adjust_port_layout` | 目标 PAD/COMPONENT 的坐标、旋转与规划一致；联动 LINE 端点同步正确 |

覆铜优先级说明：EDA 会把同层铺铜优先级规范化为连续顺序，创建时传 `5` 可能回读为 `2`。执行模块记录 `priority_requested`、`priority_effective` 和 `priority_warning=priority_adjusted_by_editor`，只要网络/图层/边界正确即通过。

线宽修改可能触发 EDA 自动重分段。`verify_diff` 允许同一网络/同层的总长度在 ±10% 内变化，并记录被接受的删除图元 ID；其它无关图元删除、器件数量变化、网络集合变化、板框变化都会失败。

## 6. 运行目录

```text
runs/<run_id>/
├─ 00_input/
│  ├─ source_hash.json
│  ├─ input_actions.json
│  └─ format_validation.json
├─ 01_before/
│  └─ design_snapshot.json
├─ 02_plan/
│  ├─ action_0_concrete.json
│  ├─ action_0_precheck.json
│  ├─ action_1_concrete.json
│  └─ ...
├─ 03_after/
│  ├─ action_0_snapshot.json
│  ├─ action_0_diff.json
│  ├─ action_0_verification.json
│  ├─ action_0_format_validation.json
│  ├─ action_1_*.json
│  ├─ change_log.json
│  ├─ drc_compare.json
│  ├─ design_snapshot.json
│  └─ output_validation.json
├─ work/
│  └─ <project>_rev/          # 逐动作保存的真实工作副本
└─ run_manifest.json
```

指定 `--output-dir` 时，最终工作副本会复制到 `<output-dir>/<project>_rev/`；若同名目录已存在，默认追加 `_2`、`_3`，只有显式 `--overwrite-output` 才覆盖。

## 7. CLI 使用

```powershell
$env:PYTHONPATH = "src"

# 1) 自然语言 -> 结构化计划（真实工程校验，只读）
python -m rf_fixture_agent --root . intent `
  --project examples\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --instruction "在主集端口右侧 4 mm 增加直径 2 mm 的耦合测试点，放到顶层；在 GSM_TX 和 VBAT 平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5；把 GSM_TX 顶层走线从 12 mil 加宽到 0.7 mm" `
  --output runs\plan_demo.json

# 2) 执行结构化计划（逐动作保存 + 回读）
python -m rf_fixture_agent --root . apply `
  --project examples\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --plan runs\plan_demo.json `
  --output-dir examples\out

# 别名
python -m rf_fixture_agent --root . execute --project ... --plan ...
```

`apply` 成功返回码为 0，失败返回 2；失败时仍写入 `run_manifest.json` 和 `run_error.json`，但不会发布 `output_project`。

## 8. Python API

```python
from rf_fixture_agent.config import load_configs
from rf_fixture_agent.execution import ExecutionOptions, RevisionExecutor
from rf_fixture_agent.intent import NaturalLanguageParser

config = load_configs(".")
parsed = NaturalLanguageParser().parse(
    "把 GSM_TX 顶层走线从 12 mil 加宽到 0.7 mm",
    board_profile=config.board_profile,
    rules=config.rules,
)
if not parsed.ok:
    raise RuntimeError(parsed.questions)

result = RevisionExecutor(config).execute(
    "examples/gsm_harmonic_fixture/gsm_harmonic_fixture.eprj3",
    parsed,
    options=ExecutionOptions(output_dir="examples/out"),
)
print(result.to_dict())
```

完整示例脚本：`examples/execution_demo.py`。

## 9. 失败与安全语义

- 原始工程只读：所有修改只发生在 `runs/<run_id>/work/` 副本；结束前校验原始目录哈希。
- 动作失败时不发布输出；工作副本保留用于排查。
- 每次 `save()` 后都必须通过“目录哈希变化 + 新会话快照专项核验 + format validate”三重检查。
- DRC 总数不得比基线增加超过配置容差，否则整个执行失败。
- 输出副本必须与工作副本哈希完全一致，并通过独立 `format validate` 后才写入 `output_validation.json`。
- 校验失败涉及的关键错误码：`PARAM_INVALID`、`PRECHECK_FAILED`、`ACTION_FAILED`、`SAVE_NOT_PERSISTED`、`READBACK_MISMATCH`、`DRC_REGRESSION`。

## 10. 测试

```powershell
$env:PYTHONPATH = "src"
python -m pytest -q tests/test_execution.py
python -m pytest -q
```

单元测试覆盖：`ParseResult`/`ChangePlan`/intent JSON/dict 输入归一化、未补全动作拒绝、四类动作回读通过/失败、逐动作执行、输出发布、回读失败不发布。真实 CLI 三动作集成测试仍保留，新增 `adjust_port_layout` 的模拟执行与专项回读测试。
