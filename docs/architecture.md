# 射频测试工装板 AI 改版与隔离风险评估 Agent

## 1. 文档状态

- 状态：**已实现并通过本地 CLI 实测**
- 赛事：嘉立创 OSHWHub AI 驱动硬件开发热身赛，AI Agent 赛道
- 目标用户：射频工程师、ATE 测试工程师
- 形态：外部独立 Agent，通过 `lceda-pro` CLI 读写 `.eprj3`，不是 EDA 内部插件
- 演示板：`sample/gsm_harmonic_fixture/gsm_harmonic_fixture.eprj3`（2 层 GSM 谐波测试工装板）
  与 `sample/fct_rf_probe_fixture_4l/fct_rf_probe_fixture_4l.eprj3`（4 层 FCT 射频探针工装板）

## 2. 设计目标与不变量

1. **真实工程闭环**：所有网络、焊盘、走线、覆铜、图层、坐标和 DRC 数据都从 `lceda-pro` 对真实 `.eprj3` 的读取结果产生，不使用静态演示 JSON 冒充工程运算。
2. **原始工程只读**：每次改版复制完整工程目录到 `runs/<run_id>/work/`，所有写入只发生在副本。
3. **失败不落盘**：动作脚本只有在全部动作成功后才调用 `pcb_Document.save()`；动作失败时不保存，原磁盘工程和原始工程保持不变。
4. **回读验证**：保存后关闭会话，重新打开生成的工程并重新提取快照；变更记录由修改前后真实快照差分产生。
5. **规则优先**：固定规则引擎是主评估路径，可离线运行、可复现；LLM 是可选的辅助解释器。
6. **范围受控**：只支持增加测试点、修改走线宽度、增加隔离地铜皮、调整端口周边布局四类动作，不做自动布局布线。
7. **交付范围与免责声明**：本工具定位为前置设计自查工具，所有报告固定显示“本评估为辅助参考，不等同 SI/PI 仿真。”，并保留“仅辅助评估，不能替代射频仿真或实验室测量”的工程说明；仿真与 TDR 实测属于后续落地验证环节，不属于当前交付范围，也不是运行前提。

## 3. 总体流程

```text
用户输入：.eprj3 路径 + 自然语言指令
        |
        v
[1] 工程校验与基线
    format validate -> copy project -> open headless -> extract snapshot
        |
        v
[2] 意图解析与参数校验
    intent 命令：PromptGuard -> NaturalLanguageParser -> ParseResult
    run 兼容链：RuleIntentParser -> ChangePlan -> validate_plan -> precheck_actions
        |
        v
[3] 动作翻译与工程改版
    ActionPlanner -> concrete actions -> JS bridge -> save
    其中 apply 执行链按动作逐个 save，并在每个动作后进入 [4]
        |
        v
[4] 回读与安全门禁
    close -> reopen -> extract after -> snapshot diff -> format validate -> DRC compare
        |
        v
[5] 射频专项评估
    RiskAssessor -> RuleEngine: 11 条固定规则（4 条核心 + 7 条扩展）
    -> 可选 LLM 几何推理（仅辅助，失败回退固定规则）
        |
        v
[6] 交付
    report.html + change_log.json + risk_findings.json + run_manifest.json + modified .eprj3
```

## 4. 模块划分

| 模块 | 职责 | 关键输出 |
| --- | --- | --- |
| `src/rf_fixture_agent/cli.py` | 命令行入口：`doctor`、`parse/load`、`intent`、`validate-inputs`、`build-demo`、`build-fct-demo`、`analyze`、`risk/assess`、`report`、`export-risk-csv`、`ai-check`、`ai-analyze`、`run`、`apply/execute`、`demo`、`demo-fct` | CLI JSON / NDJSON 输出 |
| `orchestrator.py` | 编排完整流程、运行目录、失败处理、报告生成 | `RunResult`、`run_manifest.json` |
| `eda/cli.py` | 封装 `lceda-pro` 子进程、JSON 解析、超时和错误映射 | CLI envelope |
| `utils/textio.py` | 子进程字节输出编码探测：UTF-8 / GBK / UTF-16；CLI stdio 重配为 UTF-8，修复日志中文乱码 | 解码文本与编码名 |
| `eda/session.py` | 打开/关闭 headless 会话，确保会话销毁 | `LcedaSession` |
| `eda/extractor.py` | 调用 `extract_snapshot.js`，补充工程哈希和 CLI 元数据 | `DesignSnapshot` |
| `loader/` | 独立工程加载与解析：路径/入口校验、`format validate`、真实快照提取、mil/mm 与图层归一化 | 结构化 JSON（`schema_version=1.0.0`） |
| `loader/auxiliary.py` | BOM/点位/Gerber 辅助输入校验：单位、网络、板框一致性 | `validate-inputs` 结果 |
| `eda/snapshot_diff.py` | 前后快照差分，生成真实变更记录和结构告警 | `change_log.json` |
| `intent/prompt_guard.py` | 提示词归一化与过滤：空、超长、控制字符、注入、越界、模糊 | `PromptCheck` |
| `intent/llm_resolver.py` | 可选 LLM 槽位消歧：只允许从真实网络/元件候选中选择，不生成数值或新对象；`run`/`intent` 仅在确定性解析失败且显式开启时调用 | `llm_hints` |
| `intent/nl_parser.py` | 严格自然语言解析：分句、四类动作分类、槽位提取、歧义追问 | `ParseResult` |
| `intent/nl_models.py` | 解析结果模型，`status=ok` 时可转执行层 `ChangePlan` | `ParsedAction`、`ParseIssue` |
| `intent/parser.py` | 旧规则式解析器，保留与既有 orchestrator 执行链的兼容性 | `ChangePlan` |
| `intent/validator.py` | 网络/层/宽度/位移/旋转/直径合法性校验 | 结构化参数错误 |
| `actions/planner.py` | 把 Intent 翻译成四类可执行 EDA 动作 | concrete actions |
| `execution/executor.py` | 结构化动作归一化、工作副本、逐动作执行/保存/回读、输出发布 | `ExecutionResult`、逐动作证据 |
| `execution/verifier.py` | 四类动作的真实快照专项核验（PAD/LINE/POUR/COMPONENT） | `action_i_verification.json` |
| `execution/models.py` | 执行选项、动作执行记录、执行结果数据模型 | `ExecutionOptions`、`ActionExecutionRecord` |
| `safety/project_guard.py` | 工程复制、哈希、格式校验、原工程不变性检查 | hash/validation 证据 |
| `safety/precheck.py` | 动作执行前的数值与板框边界门禁 | `precheck.json` |
| `safety/verification.py` | 回读差分、线宽重分段校验、DRC 回归门禁 | `verification`/`drc_compare` |
| `rules/` | 十一条固定射频风险规则（RF/电源平行、端口地铜、测试点避让、大电流近 RF、谐波、地回流、端口隔离、探针、50Ω 阻抗、阻抗不连续、基础 DFM） | `RiskFinding[]` |
| `assess/data_quality.py` | 快照数据完整性检查：图层/网络/图元/板框/叠层缺失时输出 `data_gaps`，防止空数据被误判为 0 风险 | `data_gaps` |
| `assess/cost.py` | 按规则类型估算修改代价：加工、探针、其他射频通道影响 | `cost_assessment` |
| `assess/conflicts.py` | 检测阻抗/间距、DFM/探针、端口隔离/探针密度等规则冲突，不自动取舍 | `summary.rule_conflicts` |
| `assess/scorer.py` | 评分、等级和汇总 | `AssessmentResult` |
| `assess/risk_assessor.py` | 统一风险评估入口：固定规则优先，可选合并 LLM 辅助风险 | `AssessmentResult`、`risk_list` |
| `assess/geometry_digest.py` | 将真实快照压缩为 LLM 可用的几何摘要，并建立图元 ID 到坐标的索引 | `geometry_digest` |
| `assess/llm_reasoner.py` | 可选 LLM 几何推理：严格 JSON、图元 ID 校验、本地坐标反查、失败回退 | `llm_advisory.risks` |
| `assess/ai_stream.py` | OpenAI 兼容 SSE 流式客户端：风险解读/追问提示词、NDJSON 事件、模型连接测试；本地 Ollama 可无 Key | `ai-analyze` 事件流、`ai-check` 结果 |
| `packaging/installer_app.py` | 自包含安装/卸载向导：复制便携包、开始菜单/桌面快捷方式、HKCU 卸载注册项、`uninstall.exe`、静默模式 | `RFFixtureAgent-Setup-*.exe` |
| `config/llm_presets.json` | GUI 模型服务预设（DeepSeek / 通义千问 / OpenAI / Ollama / 自定义） | 设置面板预设 |
| `assess/llm_reviewer.py` | 旧版规则命中解释接口（保留兼容），默认关闭 | `llm_advisory.json` |
| `report/builder.py` | 自包含 HTML 报告和真实几何 SVG，接受风险列表、变更记录和前后快照 | `report.html` |
| `report/svg.py` | 板框、走线、焊盘、覆铜、过孔、风险圆环坐标映射与图层联动 | `board_svg` |
| `report/generator.py` | 外部报告生成：快照 JSON + 风险列表 JSON + 变更记录 JSON → HTML | `generate_report()` |
| `report/csv_export.py` | 风险结果 CSV 导出：固定规则 + LLM 辅助风险，UTF-8 BOM 兼容 Excel | `export-risk-csv` |
| `demo/fixture_builder.py` | 生成可被 CLI 打开、读取的 2 层 GSM 与 4 层 FCT 演示工程 | `.eprj3` 演示板 |
| `js/extract_snapshot.js` | 通过 EDA JS API 读取 PCB、网络、焊盘、走线、覆铜、DRC | snapshot 原始数据 |
| `js/apply_action.js` | 通过 EDA JS API 执行四类动作并逐项回读 | action result |

## 5. 四类动作的实现边界

| 动作 | EDA API | 安全边界 |
| --- | --- | --- |
| 增加测试点 | `pcb_PrimitivePad.create`；必要时创建短连接线 | 仅顶层/底层测试焊盘；直径 0.5–3.0 mm；板框内；避开异网铜和焊盘 |
| 修改走线宽度 | `pcb_PrimitiveLine.modify(..., { lineWidth })` | 只改指定网络/层；锁定走线拒绝；目标宽度受工艺上下限约束；不改变路径 |
| 增加隔离地铜皮 | `pcb_PrimitivePour.create` + `rebuildCopperRegionsByLayer` | 只放在指定层；目标网络必须已存在；矩形/多边形的板框和间距预检；可选地过孔 |
| 调整端口周边布局 | `pcb_PrimitiveComponent.modify` / `pcb_PrimitivePad.modify` | 最大平移 10 mm；90° 整数倍旋转；每个焊盘最多一条简单直线连接可同步端点；多分支/圆弧时拒绝并给人工建议 |

### 5.1 线宽重分段的处理

EDA 4.1.128 在修改一条与焊盘相交的走线宽度时会自动拆分为多个图元，并可能重新编号相邻线段。实现上不使用固定的旧 ID 循环，而是按 `net + layer + before_width` 重新查询并持续收敛，直到目标层网络上不再存在旧宽度；回读校验按同一网络/层的总长度判断重分段是否在 10% 误差内。

### 5.2 两种执行链

| 执行链 | 命令 | 保存策略 | 适用场景 |
| --- | --- | --- | --- |
| `run` 兼容链 | `run` / `demo` | 一次会话执行全部动作，全部成功后保存一次 | 既有四动作演示，保持向后兼容 |
| `apply` 执行链 | `apply` / `execute` | 每个动作独立会话执行并保存，随后重新打开工程回读 | 需要逐动作证据、防止单个动作损坏工程 |

`apply` 执行链支持 `add_test_point`、`change_trace_width`、`add_isolation_copper`、`adjust_port_layout` 四类动作。`apply` 的每个动作都会产生 `action_i_snapshot.json`、`action_i_diff.json`、`action_i_verification.json`、`action_i_format_validation.json`，详见 [execution.md](execution.md)。

### 5.3 覆铜优先级回读

EDA 会把同层铺铜优先级规范化为连续顺序。`pcb_PrimitivePour.create` 传入优先级 `5`，实际回读可能为 `2`。执行模块不将这种规范化差异判为失败，而是记录 `priority_requested`、`priority_effective`、`priority_warning=priority_adjusted_by_editor`；网络、图层、矩形边界仍是硬性校验。

## 6. 数据结构

### 6.1 DesignSnapshot

来自 `extract_snapshot.js`，核心字段：

```json
{
  "project": {},
  "pcb": {},
  "layers": [],
  "stackup": {},
  "components": [],
  "pads": [],
  "nets": [],
  "lines": [],
  "arcs": [],
  "polylines": [],
  "pours": [],
  "poured": [],
  "vias": [],
  "board_outline": [],
  "drc": {},
  "extraction_meta": {}
}
```

`extraction_meta` 包含 CLI 版本、工程哈希、文件数量、提取时间、session ID 和实体计数。

### 6.2 ChangeRecord

由修改前后真实快照差分产生，不从动作脚本返回值推断：

```json
{
  "op": "change_trace_width",
  "primitive_type": "LINE",
  "primitive_id": "真实图元 ID",
  "before": {},
  "after": {},
  "evidence": {"source": "snapshot_diff", "kind": "modified"}
}
```

### 6.3 RiskFinding

```json
{
  "rule_id": "harmonic_coupling",
  "severity": "HIGH",
  "score": 73.8,
  "coordinates": [{"x": 1239.37, "y": 1200.0, "unit": "mil"}],
  "primitive_ids": ["..."],
  "nets": ["GSM_TX", "PA_OUT"],
  "layer_ids": [1],
  "metrics": {},
  "reason": "规则命中原因",
  "recommendation": "工程化优化建议",
  "confidence": "B",
  "basis_label": "【硬规则】",
  "uncertainty": "固定规则基于真实工程快照与显式阈值计算，可离线复现；物理准确性仍受一阶公式与几何近似限制。",
  "cost_assessment": {
    "cost_level": "MEDIUM",
    "manufacturing": "加工影响",
    "probe": "探针影响",
    "other_rf_channels": "其他射频通道影响",
    "summary": "一句话结论"
  }
}
```

`RiskAssessor.assess(...).to_dict()` 除 `findings` 外还输出 `risk_list`：

- 固定规则风险：`source=fixed_rule`、`basis_label="【硬规则】"`；
- LLM 辅助风险：`source=llm_geometry_reasoning`、`basis_label="【AI推理】"`，同时保留 `llm_advisory.risks`。

每条风险均包含 `coordinates`、`severity`、`reason`、`recommendation`、`basis_label`、`uncertainty`、`cost_assessment`。`summary` 还输出 `basis_counts`、`rule_conflicts`、`rule_conflict_count`。LLM 风险坐标只能由输入图元 ID 在本地反查，不能使用模型自报坐标。

### 6.4 Loader JSON（`rf_fixture_agent.loader`）

`parse`/`load` 命令输出独立 schema，顶层包含：

```json
{
  "schema": "rf-fixture-agent/project-loader",
  "schema_version": "1.0.0",
  "meta": {},
  "project": {},
  "pcb": {},
  "board": {},
  "layers": [],
  "stackup": {},
  "nets": [],
  "components": [],
  "pads": [],
  "tracks": {"lines": [], "arcs": [], "polylines": [], "counts": {}},
  "pours": [],
  "vias": [],
  "drc": {},
  "counts": {},
  "warnings": []
}
```

所有坐标/线宽同时输出 `*_mil` 与 `*_mm`；图层包含 `kind`/`is_copper`/`active`，
并关联叠层厚度、介电常数和损耗角。字段和错误码详见 [loader.md](loader.md)。

## 7. 安全门禁

### 7.1 修改前

1. 对 `.epcb2`、`.esch2`、`.epan2` 逐个执行 `format validate`。
2. 原始工程 `copy_project` 到独立工作目录并记录哈希。
3. 打开工作副本，提取 baseline snapshot 和 DRC。
4. 校验网络存在性、图层合法性、宽度/直径/位移范围、板框边界和异网间距。

### 7.2 修改中

1. 不开启 EDA command group：4.1.128 的 group 接口对线宽修改存在保存不落盘问题。
2. `run` 兼容链只有全部动作成功后调用一次 `pcb_Document.save()`；任一动作抛错时不保存。
3. `apply` 执行链每个动作单独调用 `apply_action.js` 并保存；保存后必须重新打开工程回读通过，才进入下一个动作。
4. `apply_action.js` 会在执行前显式打开 PCB 文档并等待就绪，支持全新 CLI 会话直接执行。

### 7.3 修改后

1. 关闭会话，重新打开生成工程，重新提取 after snapshot。
2. 比较工程目录哈希，确认磁盘确实发生变化。
3. 生成快照差分；允许线宽修改导致的同网络/同层重分段，拒绝无关图元删除、器件数量/网络集合/板框变化。
4. `format validate` 再检查；如输入是旧版字段兼容数据，记录 `legacy_compatibility` 证据。
5. DRC 数量不得比 baseline 增加超过配置容差。
6. 最后校验原始工程目录哈希未变化。
7. 指定 `--output-dir` 时，输出副本哈希必须与工作副本一致，并通过独立 `format validate`。

## 8. 错误码

| 错误码 | 含义 |
| --- | --- |
| `CLI_UNAVAILABLE` | 找不到或无法启动 `lceda-pro` |
| `CLI_COMMAND_FAILED` | CLI 返回业务失败或超时 |
| `PROJECT_NOT_FOUND` | 工程路径不存在 |
| `PROJECT_INVALID` | `.eprj3` 入口或源文件损坏/结构不完整 |
| `PROJECT_VALIDATION_FAILED` | 工程格式或路径校验失败 |
| `PROJECT_OPEN_FAILED` | 工程无法打开或快照提取失败 |
| `PROJECT_LOAD_FAILED` | 工程加载解析阶段的未预期错误 |
| `INTENT_UNSUPPORTED` | 无法识别自然语言意图 |
| `PARAM_INVALID` | 参数超出范围或网络/层不存在 |
| `PRECHECK_FAILED` | 板框、间距、数值等预检失败 |
| `ACTION_FAILED` | EDA 修改动作失败 |
| `SAVE_NOT_PERSISTED` | 保存后工作副本哈希未变化 |
| `READBACK_MISMATCH` | 回读差分出现非预期结构变化 |
| `DRC_REGRESSION` | 改版后新增 DRC 违规 |

## 9. 测试矩阵

- `pytest -q`：295 项通过、4 项跳过、2 项 xfail（D-18 静态基线）；覆盖单位、意图、校验、十一条规则、阻抗不连续、间距/阻抗冲突门禁、数据完整性门禁、BOM/点位/Gerber 输入校验、A/B/C 自检用例、结论依据/修改代价/规则冲突、LLM 几何推理与意图消歧（含本地回环 HTTP 真实传输）、AI 流式解读/追问与 `ai-analyze` NDJSON（含本地模拟 SSE 服务）、GUI 实时面板事件与模型预设、安装器核心逻辑（复制/快捷方式/注册表/卸载）、真实工程兼容（板框路径/ARC 词法/矩形 y 上边语义、旧版格式校验容忍）、DFM 扩展（板边净距、钻孔、PTH 环宽与槽孔、线宽聚合、矩形/旋转焊盘真实轴向边距）、射频网络正则收窄（不再把 UART/CAN 的 TX/RX 当射频网）、ELLIPSE 焊盘 mm/mil 修复、VSS 地网与端口/探针范围收敛、无板框板边跳过、profile exclude_roles 与默认 profile 隔离、提取超时重试（含 ProjectLoader.parse）、槽孔 OVAL 单位修复、DFM 1µm 容差与安装孔跳过、过孔环宽聚合、跨版本 PCB 只读宽容、第三方生成文件只读 schema 容差、CLI 子进程解码与标准输出 UTF-8（管道与文件重定向）、风险 CSV 与 GUI 桥接导出、差分、安全门禁、HTML 报告、工程加载解析（含源工程只读隔离与临时副本元数据回映）和执行模块。
- 以上测试只依赖 `.eprj3`、示例工程与本机 `lceda-pro`；不依赖 HFSS/ADS/CST/TDR 等外部软件或仪器。
- `python -m rf_fixture_agent doctor`：CLI 桥接可用性。
- `python -m rf_fixture_agent analyze --project ...`：真实基线读取和报告生成。
- `python -m rf_fixture_agent demo --keep`：GSM 谐波工装板四步连续改版。
- `python -m rf_fixture_agent intent ... --output plan.json` + `apply --plan plan.json`：三动作逐动作保存与回读。
- 失败路径：将 J1 向板框外平移 10 mm，应在预检阶段拒绝，且原始工程哈希不变。

## 10. 已知约束

- 依赖嘉立创 EDA Pro 4.1.128 的 `lceda-pro` CLI bridge；不同版本 API 需要重新跑 `doctor` 和探针。
- `format validate` 严格/宽松模式并存：旧工程可能只有 `--lenient` 通过；报告和 manifest 保留证据。
- 线宽修改可能由 EDA 自动拆分线段，属于允许的重分段，但报告会记录图元 ID 变化。
- 当前动作范围只覆盖四类工装高频修改，不做自动布局、自动布线或阻抗综合。
- 规则评分是工程自查评分，不是 S 参数、场求解或实验室测量结果；仿真与 TDR 实测属于后续落地验证环节，不属于当前交付范围。
- 当前版本不开发仿真/实测对比模块，也不要求使用者具备商业仿真软件或 TDR 仪器；验证方式为嘉立创 EDA 读取工程、固定规则校验和人工核验改版结果。
