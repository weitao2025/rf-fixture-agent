# 内部自检结果（修复后）

本文件记录修复后的可重复自检结果，对应用例实现于 `tests/test_self_check_cases.py`。

## 1. 目标、输入、输出与检查项复述

- **目标**：对 GSM/谐波/CMW500 射频测试工装板做外部独立 AI 改版与隔离风险评估，读取真实 `.eprj3`，执行四类受控改版，输出可追溯的风险清单、工程化建议和 HTML 修改报告。
- **输入**：`.eprj3` 工程（网络、走线、焊盘、覆铜、元件、图层、叠层、板框、坐标、DRC）；`config/board_profile.yaml`（网络角色、频率、电流、端口、测试点）；`config/rules.yaml`（50Ω、隔离间距、谐波、DFM 等射频指标约束）；可选 BOM/点位/Gerber 辅助校验输入。
- **输出**：固定规则风险清单（`risk_list` / `findings`）、数据完整性状态、工程化改版建议、风险坐标、可视化 HTML 报告、真实快照差分变更记录、改版后的 `.eprj3`。
- **检查项**：50Ω 阻抗、射频隔离、回流/共地连续性、探针可测性、谐波风险、DFM 基础规则、板框与叠层数据完整性、动作安全边界。

## 2. 自动推演用例

### 用例 A：标准合格工装板

构造完整板框、完整两层叠层（FR4 1.4986 mm、εr=4.5）、50Ω 微带线（109.05 mil）、远离电源/RF 的布置、完整 GND 覆铜和缝合地孔。

结果：

- `summary.data_complete = true`
- `summary.core_rules_executed = true`
- `summary.rule_errors = []`
- 最高等级为 `LOW`（无 `HIGH` / `CRITICAL`）
- 残余 LOW 提示来自“测试点探针固有暴露面积”和“地孔密度建议”，符合筛查定位，不是严重缺陷。

### 用例 B：已知射频缺陷板

构造：RF 与 VBAT 近距离平行、移除 GND 覆铜形成参考层断裂、加入 15 mil 过小测试点。

结果：

- `rf_power_parallel_coupling` 命中且为 `HIGH` / `CRITICAL`
- `ground_return_continuity` 命中（回流覆盖率不足）
- `dfm_basic` 命中 `TP_SMALL`（测试点直径过小）
- 探针/端口规则按真实几何继续给出辅助风险

### 用例 C：输入残缺、参数冲突

构造：清空叠层和板框，同时提交目标线宽 999 mil 的非法动作。

结果：

- `summary.data_complete = false`
- `summary.core_rules_executed = false`
- `summary.data_gaps` 至少包含 `MISSING_BOARD_OUTLINE`、`MISSING_STACKUP`
- 动作校验抛出 `ParameterValidationError`，不会生成改版文件
- 缺少板框时 `PrecheckError` 拒绝所有自动动作；缺少叠层时拒绝 `change_trace_width`

## 3. 自检结论

**结论：通过（原型级工程筛查）；残余项属于工具边界，不再是功能性缺陷**

### 3.1 问题清单、严重等级与修复优先级

| ID | 问题 | 严重等级 | 修复优先级 | 状态 / 修改方向 |
| --- | --- | --- | --- | --- |
| SC-01 | 缺少 50Ω 阻抗检查，无法发现 RF 线宽偏离目标 | 高 | P0 | 已修复：新增 `impedance_50ohm`，按真实叠层估算并按同一阶模型反算目标线宽 |
| SC-02 | 缺少基础 DFM 检查，小测试点、细线、过孔环宽可能漏检 | 高 | P0 | 已修复：新增 `dfm_basic`，覆盖线宽/测试点/过孔环宽/板边 |
| SC-03 | 空快照或解析失败可生成“0 风险合格”报告 | 严重 | P0 | 已修复：`data_gaps`/`data_complete` + HTML 警告 + `report` 拒绝空快照 |
| SC-04 | 缺板框、缺叠层时仍可能自动改版 | 严重 | P0 | 已修复：`PrecheckError` / `ParameterValidationError` 硬门禁 |
| SC-05 | 阻抗加宽与异网间距约束冲突时没有裁决逻辑 | 严重 | P0 | 已修复：`ActionPlanner` 宽度-间距门禁，硬约束优先 |
| SC-06 | 底层完整 GND 参考平面被误判为端口地断裂/CRITICAL | 高 | P1 | 已修复：相邻参考平面按 0.75 权重计入 |
| SC-07 | 悬空测试点被当作零支线，探针风险漏检 | 高 | P1 | 已修复：按最大支线风险处理并输出 `connected=false` |
| SC-08 | 同网络端口被误判为共用回流/端口隔离风险 | 中 | P2 | 已修复：同网端口跳过隔离规则 |
| SC-09 | BOM/点位/Gerber 输入缺少一致性校验 | 中 | P2 | 已修复：新增 `validate-inputs`，校验单位、网络、板框和文件清单 |
| SC-10 | 规则数量、测试基线、验收文档不同步 | 低 | P3 | 已修复：README、rules、architecture、demo、video 文档同步为 11 条规则；新增测试后基线同步为 195 passed |
| SC-11 | `apply` 逐动作执行链缺少 `adjust_port_layout`，四类动作能力不一致 | 高 | P1 | 已修复：执行白名单、PAD/COMPONENT 专项回读、联动走线端点和 COMPONENT 差分白名单已补齐 |
| SC-12 | 输出校验字段 `same_as_work_copy` 与两个相同哈希互相矛盾 | 中 | P2 | 已修复：拆为 `content_matches_work_copy` 与 `published_to_output_dir`，语义不再重叠 |
| SC-13 | `lceda-pro open` 把源 `.eprj3` 的 CRLF 改写成 LF，只读命令也会改动用户工程 | 严重 | P0 | 已修复：`LoadOptions.isolate_source=True` 默认复制到临时目录再打开，元数据记录 `source_unchanged` |
| SC-14 | 隔离生效后报告仍引用已删除的临时路径与副本哈希 | 高 | P1 | 已修复：`remap_snapshot_source()` 回映真实工程，另存 `copy_project_hash` / `copy_project_root` |
| SC-15 | 中文 Windows 管道下 CLI 的 JSON 按 cp936 写出，UTF-8 读取方看到乱码 | 高 | P1 | 已修复：`configure_standard_streams()` 在 `main()` 最前重配 stdout/stderr 为 UTF-8，并有真实管道回归测试 |

已修复：

- 50Ω 阻抗规则缺失 → 新增 `impedance_50ohm`，基于真实叠层做一阶估算并反算目标线宽；缺叠层输出 `INFO/C` 数据缺口，不再静默假定。
- DFM 基础规则缺失 → 新增 `dfm_basic`，覆盖线宽、测试点直径、过孔环宽、板边距离。
- 底层完整 GND 被判端口地断裂 → 相邻参考平面按 0.75 权重计入，避免误报 CRITICAL。
- 悬空测试点被当成零支线 → `probe_interference` 按最大支线风险处理，并在 `metrics.connected=false` 标记。
- 同网络端口被误判共用回流 → `test_port_isolation` 跳过同网端口。
- 空数据报告“0 风险合格” → 增加 `data_gaps`、`data_complete`、HTML 数据完整性警告，`report` 拒绝空快照。
- 缺板框/缺叠层仍可改版 → 增加硬门禁。
- 阻抗加宽撞上间距约束 → `ActionPlanner` 拒绝会造成新间距违规的线宽修改，硬约束优先。
- `apply` 只支持三类动作 → 已补齐 `adjust_port_layout` 的逐动作保存、PAD/COMPONENT 回读、联动 LINE 端点校验和 COMPONENT 差分许可。

残余风险：

- 阻抗/谐波均为几何与一阶公式筛查，不是 HFSS/ADS/CST 场求解或 TDR 实测。
- Gerber 只做文件清单/单位头校验，不做完整图形解析。
- BOM/点位是辅助校验输入，`.eprj3` 仍是唯一工程真源；BOM 位号差异按 warning 处理，因为 BOM 可能包含未装配件。
- 规则阈值需要在真实板厂工艺、叠层和探针规格上标定后再用于正式签核。

## 4. 比赛评审视角

优势：

- 真实 `.eprj3` 闭环：读取 → 改版 → 保存 → 重开回读 → 差分 → 风险报告，证据链完整。
- 固定规则可离线复现，LLM 只做辅助且标注免责声明，适合答辩演示。
- 数据完整性和动作安全门禁明确，能把“不能算”的情况暴露出来，而不是伪造合格。

答辩短板：

- 当前交付不含场求解器/实测数据，这是明确的范围选择；50Ω 与谐波结论只作为前置自查，评委若追问精度，应说明仿真/实测属于后续落地验证，不在本次交付范围。
- 演示工程本身包含故意缺陷，若现场只展示“风险很多”而缺少修改前后对比，会被认为演示脚本化。
- `apply` 执行链已支持四类动作；`adjust_port_layout` 仅同步单个简单直线端点，多分支/圆弧连接会拒绝，答辩时需说明该安全子集边界。
- BOM/点位/Gerber 的输入契约是辅助校验，不是完整制造数据链；若评委按“全流程 CAM”预期提问，需要明确 `.eprj3` 为规范输入。

建议答辩策略：

1. 先展示真实工程哈希、CLI 版本、快照坐标和风险圆环，证明不是静态结果。
2. 再展示固定规则报告与 LLM 辅助报告分离，强调“LLM 不覆盖固定规则”。
3. 最后展示改版前后差分、回读快照和 DRC 对比，并明确残余风险与人工复核边界。

## 5. 本次验证证据

```powershell
# A/B/C 虚拟用例
python -X utf8 -m pytest -q tests\test_self_check_cases.py
# 3 passed

# 全量单元测试
python -X utf8 -m pytest -q
# 195 passed, 3 skipped

# 真实 CLI 集成（本机 lceda-pro 4.1.128）
$env:RF_FIXTURE_AGENT_RUN_CLI_TESTS = "1"
python -X utf8 -m pytest -q tests\test_loader.py::test_real_cli_loads_demo_project tests\test_execution.py::test_real_cli_executes_three_actions_with_readback tests\test_fct_probe_fixture.py::test_real_cli_fct_combined_revision
# 3 passed

# 真实改版链路
python -X utf8 -m rf_fixture_agent --root . run --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 --instruction "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。"
# status=success；示例：runs/20261223-145110-4f097bde/04_report/report.html
```

## 6. 评审增强项覆盖情况

本轮在原有自检基础上补齐了六项评审增强，均有代码、报告或文档落点：

| 增强项 | 实现位置 | 验证 |
| --- | --- | --- |
| 每条结论标注【硬规则/AI推理】并写明不确定性 | `RiskFinding.basis_label/uncertainty`、`AssessmentResult.to_dict()`、HTML 风险表 | `tests/test_assessment_enrichment.py` |
| 规则冲突明确列出、不私自取舍 | `assess/conflicts.py`、`summary.rule_conflicts`、HTML“规则冲突（未自动取舍）” | 冲突专项测试 |
| 每条改版建议附带加工/探针/其他射频通道代价 | `assess/cost.py`、`RiskFinding.cost_assessment`、HTML 修改代价列 | 代价专项测试 |
| 本工具 vs 通用 EDA DFM vs HFSS/ADS/CST 边界 | [comparison.md](comparison.md)、HTML 工具边界表 | 文档 + HTML |
| 易幻觉/误判场景与规避策略 | [hallucination-misjudgement.md](hallucination-misjudgement.md) | 文档 + LLM ID 校验测试 |
| 精简答辩要点、高频问题与稳妥回答 | [defense-qa.md](defense-qa.md) | 文档 |
| 结构化测试汇总表 | [test-summary.md](test-summary.md) | 文档 |
