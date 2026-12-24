# 自然语言解析模块（intent）

## 1. 目标与边界

本模块把射频/ATE 工程师的一句自然语言改版需求，转换成可审计的结构化动作参数，供后续 `validate_plan`、动作规划和 EDA CLI 执行使用。

模块边界：

- 只识别四类工装高频动作：`add_test_point`、`change_trace_width`、`add_isolation_copper`、`adjust_port_layout`。
- 纯确定性规则解析，不调用 LLM，不生成指令中不存在的坐标、网络、元件或参数。
- 不负责把相对坐标换算成绝对坐标，也不直接修改 `.eprj3`；这些由 `actions/planner.py` 和 EDA CLI 完成。
- 只接受顶层/底层的图层表达；更复杂的叠层设计不在本模块范围内。

## 2. 模块文件

| 文件 | 职责 |
| --- | --- |
| `intent/nl_models.py` | `PromptCheck`、`ParseIssue`、`ParsedAction`、`ParseResult` 数据模型；`ParseResult.to_change_plan()` 转到执行层 |
| `intent/prompt_guard.py` | 提示词归一化和前置过滤：空输入、过长、控制字符、注入、越界、模糊指令 |
| `intent/nl_parser.py` | 分句、动作分类、槽位提取、歧义判断、结构化追问 |
| `intent/validator.py` | 旧执行链的数值/网络/层合法性校验（保持不变） |
| `intent/parser.py` | 旧 `RuleIntentParser`，保留与现有 orchestrator 的兼容性 |

## 3. 处理流程

```text
原始指令
  -> normalize_instruction（NFKC、标点归一化）
  -> PromptGuard.check（空/长度/控制字符/注入/越界/模糊）
  -> 分句（逗号、分号、句号、换行）
  -> 动作分类（四类之一，否则 UNSUPPORTED_CLAUSE）
  -> 槽位提取（网络/元件/坐标/方向/偏移/直径/宽度/层/优先级）
  -> 歧义与缺失检查（不填默认值）
  -> ParseResult（ok / needs_clarification / rejected）
```

## 4. 输出规范

```json
{
  "status": "needs_clarification",
  "instruction": "原始指令",
  "prompt_check": {
    "ok": true,
    "code": null,
    "message": "",
    "warnings": [],
    "checks": ["non_empty", "length", "control_chars", "injection", "scope", "vague"]
  },
  "actions": [
    {
      "action_type": "add_test_point",
      "target_net": "GSM_TX",
      "target_component": "J1",
      "target_coordinates": {
        "mode": "relative",
        "anchor": "J1",
        "direction": null,
        "offset_mm": null
      },
      "parameters": {
        "test_point_kind": "coupling",
        "diameter_mm": null,
        "diameter_mil": null,
        "layer": null,
        "pad_type": "TEST",
        "connect": null
      },
      "source_text": "在主集端口旁边增加耦合测试点",
      "status": "incomplete",
      "missing_fields": ["offset_mm", "direction", "diameter_mm", "layer"]
    }
  ],
  "questions": [
    {
      "code": "MISSING_PARAMETER",
      "field": "offset_mm",
      "message": "请给出测试点相对 J1 的方向和距离，例如“右侧 4 mm”。",
      "candidates": [],
      "action_index": 0,
      "clause": "在主集端口旁边增加耦合测试点"
    }
  ],
  "warnings": []
}
```

`status` 语义：

| 状态 | 含义 | CLI 返回码 |
| --- | --- | --- |
| `ok` | 所有动作参数完整，可生成 `ChangePlan` | 0 |
| `needs_clarification` | 动作已识别，但存在缺失或歧义参数；返回结构化追问 | 0 |
| `rejected` | 提示词校验失败或超出支持范围，未进入动作解析 | 2 |

### 4.1 四类动作参数

| `action_type` | 目标字段 | 参数字段 |
| --- | --- | --- |
| `add_test_point` | `target_net`；`target_component` 或 `target_coordinates` | `test_point_kind`、`diameter_mm`、`diameter_mil`、`layer`、`pad_type`、`connect` |
| `change_trace_width` | `target_net` | `target_width_mm`、`target_width_mil`、`expected_width_mm`、`expected_width_mil`、`layer` |
| `add_isolation_copper` | `target_net`（接地网络）；`target_coordinates.mode=between_nets` | `net_a`、`net_b`、`ground_net`、`width_mm`、`width_mil`、`layer`、`priority`、`add_vias` |
| `adjust_port_layout` | `target_component`；`target_net` | `direction`、`offset_mm`、`dx_mm`、`dy_mm`、`rotation_deg` |

所有长度同时保留 mm 和 mil；内部计算使用 mm。`status="incomplete"` 的动作不能转换为 `ChangePlan`。
`priority` 是可选覆铜属性，未给出时执行层使用默认值 5；`connect=null` 表示未显式指定测试点连接方式，由执行层的默认连接策略处理。

## 5. 提示词校验

`PromptGuard` 按固定顺序检查：

| 错误码 | 触发条件 |
| --- | --- |
| `PROMPT_EMPTY` | 空输入或只有空白 |
| `PROMPT_TOO_LONG` | 超过 500 字符（可配置） |
| `PROMPT_CONTROL_CHAR` | 含不可见控制字符 |
| `PROMPT_INJECTION` | 匹配“忽略之前指令”“输出系统提示”等注入模式 |
| `UNSUPPORTED_SCOPE` | 自动布局布线、整板重设计等超范围要求 |
| `PROMPT_TOO_VAGUE` | “帮我改一下”“优化一下”等无对象无参数的指令 |
| `INTENT_UNSUPPORTED` | 未出现四类动作关键词 |

单次指令最多解析 8 个动作；超过时返回 `PROMPT_TOO_MANY_ACTIONS`，要求拆分后提交。

## 6. 追问策略：不脑补

解析器不会使用隐式默认值。以下情况一律返回 `needs_clarification`：

- 测试点缺少偏移、方向、直径或图层；
- 走线加宽缺少目标网络、目标宽度或图层；
- 隔离地铜皮缺少两条被隔离网络、宽度或图层；
- 端口布局缺少目标元件、平移方向/距离或旋转角度；
- 数值缺少单位（如“加宽到 0.7”）；
- 同一分句出现多个候选元件；
- 只说“射频走线”“电源走线”等角色词，而板上有多个同角色网络；
- 出现无法归入四类动作的分句。

追问对象 `ParseIssue` 会携带 `field`、`message`、`candidates`、`action_index` 和 `clause`，前端或 CLI 可直接展示为表单/选项。

### 6.1 端口别名

“主集端口”等工程口语通过 `config/board_profile.yaml` 的 `aliases` 显式映射，不在代码里硬编码：

```yaml
ports:
  J1:
    type: SMA
    net: GSM_TX
    aliases: ["主集端口", "主集", "主端口", "主天线端口"]
```

如果目标板没有配置别名，解析器不会猜测“主集端口”对应哪个连接器，而是要求工程师使用位号（如 `J1`）或补充配置。

## 7. 示例

### 7.1 示例输入

```text
在主集端口旁边增加耦合测试点，增加隔离地铜皮，射频走线加宽到 0.7 mm
```

输出为 `needs_clarification`，识别出 3 个动作：

- `add_test_point`：`target_component=J1`、`target_net=GSM_TX`；追问偏移、方向、直径、图层；
- `add_isolation_copper`：`target_net=GND`；追问 `net_a/net_b`、宽度、图层；
- `change_trace_width`：目标宽度 0.7 mm（27.559 mil）；因为 `GSM_TX`、`PA_OUT`、`HARM_MEAS` 都是 RF 网络，追问具体 `target_net`，同时追问图层。

### 7.2 完整输入

```text
在主集端口右侧 4 mm 增加直径 2 mm 的耦合测试点，放到顶层；
在 GSM_TX 和 VBAT 平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5；
把 GSM_TX 顶层走线从 12 mil 加宽到 0.7 mm
```

输出 `status=ok`，三个动作均为 `ready`，可直接调用 `result.to_change_plan()`。

## 8. 使用方式

### CLI

```powershell
$env:PYTHONPATH = "src"

# 使用 board_profile.yaml 的板级定义解析（不打开 EDA）
python -m rf_fixture_agent --root . intent `
  --instruction "在主集端口旁边增加耦合测试点，增加隔离地铜皮，射频走线加宽到 0.7 mm"

# 可选：打开真实 .eprj3，用真实网络/元件校验目标
python -m rf_fixture_agent --root . intent `
  --project examples\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --instruction "在主集端口旁边增加耦合测试点，增加隔离地铜皮，射频走线加宽到 0.7 mm"
```

### Python

```python
from rf_fixture_agent.config import load_configs
from rf_fixture_agent.intent import NaturalLanguageParser

config = load_configs(".")
result = NaturalLanguageParser().parse(
    "把 GSM_TX 顶层走线从 12 mil 加宽到 0.7 mm",
    board_profile=config.board_profile,
    rules=config.rules,
)
if result.ok:
    plan = result.to_change_plan()
```

示例脚本：`examples/parse_intent_example.py`。

## 9. 与其他模块的衔接

```text
NaturalLanguageParser.parse()
  -> ParseResult.to_change_plan()        # 仅 status=ok
  -> intent.validator.validate_plan()    # 网络/层/宽度/位移范围
  -> actions.planner.ActionPlanner       # 相对坐标转具体 EDA 动作
  -> js/apply_action.js                  # 真实修改并保存
```

旧的 `RuleIntentParser` 仍保留给现有 orchestrator 使用，避免本次改动破坏已验证的四动作执行链。新代码应优先使用 `NaturalLanguageParser`，在进入执行前要求 `status=ok`。

## 10. 测试

```powershell
$env:PYTHONPATH = "src"
python -m pytest -q tests/test_nl_parser.py
python -m pytest -q
```

测试覆盖：示例指令三动作识别、完整指令生成 `ChangePlan`、缺失参数不填默认值、端口别名、提示词空/模糊/注入/越界/超长过滤、多目标歧义、单位缺失和未知分句。
