# 结构化测试汇总表

> 环境：Windows 10/11，Python 3.12，`lceda-pro` 4.1.128，项目根目录 `<project_root>`。以下结果为本轮验证记录，命令均在项目根目录执行。

## 1. 总体结果

| 测试层级 | 测试文件 / 命令 | 覆盖内容 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| 全量单元测试 | `$env:PYTHONPATH="src"; python -X utf8 -m pytest -q` | 规则、解析、执行、报告、输入契约、安全门禁、自检用例、评审增强、四类动作执行链、CLI 子进程解码与标准输出 UTF-8（管道与文件重定向实测）、阻抗不连续（含坐标定位）、风险 CSV（含 BOM 输入）、LLM 意图消歧（含本地回环 HTTP 真实传输）、AI 流式解读/追问（本地回环 SSE 与错误映射）、`ai-analyze` NDJSON 端到端、GUI AI 面板事件与模型预设、安装器复制/快捷方式/注册表/卸载、真实工程兼容（板框路径/ARC 词法/y 上边语义/旧版格式校验容忍）、DFM 扩展（板边、钻孔、PTH 环宽与槽孔、线宽聚合、矩形/旋转焊盘真实轴向边距）、射频网络正则收窄（排除 UART/CAN 的 TX/RX）、ELLIPSE 焊盘单位修复、VSS 地网、端口/探针范围收敛、无板框跳过板边、profile exclude_roles/默认 profile 隔离、提取超时重试（含 parse）、槽孔 OVAL 单位修复、DFM 1µm 容差/安装孔跳过/过孔环宽聚合、跨版本 PCB 只读宽容、第三方生成文件 schema 容差（写入仍严格）、源工程只读隔离与临时副本元数据回映、GUI 桥接导出、四层 FCT 样例与组合改版 | **295 passed, 4 skipped, 2 xfailed** | pytest 终端输出 |
| A/B/C 虚拟板用例 | `python -X utf8 -m pytest -q tests\test_self_check_cases.py` | A 标准板、B 已知缺陷、C 残缺/冲突输入 | **3 passed** | `tests/test_self_check_cases.py` |
| 评审增强专项 | `python -X utf8 -m pytest -q tests\test_assessment_enrichment.py` | 依据标签、不确定性、修改代价、规则冲突、HTML 渲染 | **9 passed** | `tests/test_assessment_enrichment.py` |
| 输入契约 | `python -X utf8 -m pytest -q tests\test_auxiliary_inputs.py` | BOM CSV、点位 CSV、Gerber 清单、单位/网络/板框校验 | **8 passed** | `tests/test_auxiliary_inputs.py` |
| 真实 CLI 集成 | `$env:RF_FIXTURE_AGENT_RUN_CLI_TESTS="1"; python -X utf8 -m pytest -q tests\test_loader.py::test_real_cli_loads_demo_project tests\test_execution.py::test_real_cli_executes_three_actions_with_readback tests\test_fct_probe_fixture.py::test_real_cli_fct_combined_revision` | 真实打开/读取/修改/保存/回读，含四层 FCT 组合改版 | **3 passed** | 需本机 `lceda-pro` 可用 |
| 真实改版链路 | `python -X utf8 -m rf_fixture_agent --root . run --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 --instruction "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。"` | 真实 `.eprj3` 改版、重开回读、快照差分、DRC、报告 | **status=success**（11 findings，3 changes，1 conflict） | `runs/<run_id>/04_report/report.html`、`run_manifest.json` |
| 输入校验命令 | `python -m rf_fixture_agent --root . validate-inputs --snapshot ... --bom ... --points ... --gerber-dir ...` | BOM/点位/Gerber 与真实快照一致性 | **ok**（示例输入） | `runs/input_demo/result.json` |
| 报告渲染 | pytest 报告用例 + 人工打开 HTML | SVG 板图、风险坐标、依据标签、修改代价、规则冲突、变更记录、免责声明 | **通过** | `runs/*/04_report/report.html` |

### 1.1 当前全量测试输出

```text
295 passed, 4 skipped, 2 xfailed
```

4 项 skipped 为 3 项真实 CLI 集成测试（默认跳过，设置 `RF_FIXTURE_AGENT_RUN_CLI_TESTS=1` 后启用）与 1 项仅在 Python 3.10 下运行的语法兼容检查；2 项 xfailed 为 D-18 ruff/mypy 静态基线（由 `tests/test_l0_static.py` 显式追踪，不阻塞交付）。

## 2. 按检查项映射

| 检查项 | 对应规则 / 测试 | 结果 |
| --- | --- | --- |
| 50Ω 阻抗 | `impedance_50ohm`；`test_impedance_rule_reports_deviation_and_target_width`、`test_impedance_rule_accepts_target_width`、`test_impedance_rule_reports_data_gap_without_stackup` | 通过 |
| 射频隔离 | `test_port_isolation`；`test_port_isolation_ignores_same_net_ports` | 通过 |
| 回流/共地 | `ground_return_continuity`、`rf_port_ground_continuity`；对应规则测试 | 通过 |
| 探针可测性 | `probe_interference`、`test_point_clearance`；对应规则测试 | 通过 |
| 谐波风险 | `harmonic_coupling`；规则引擎与用例 B | 通过 |
| DFM 基础规则 | `dfm_basic`；`test_dfm_basic_detects_undersized_test_point` | 通过 |
| 数据完整性 | `data_gaps` / `data_complete`；空快照与缺叠层/板框测试 | 通过 |
| 执行安全 | `ActionPlanner._check_trace_width_clearance`；缺板框/缺叠层/参数非法测试 | 通过 |
| 规则冲突 | `assess/conflicts.py`；`test_assessment_enrichment.py` | 通过 |
| 报告输出 | `test_html_report_*`、`test_generate_report_*`、真实 run 报告 | 通过 |

## 3. A/B/C 虚拟用例结果

| 用例 | 构造 | 预期 | 实际 |
| --- | --- | --- | --- |
| A 标准合格工装板 | 完整板框、两层叠层、50Ω 微带线、GND 覆铜/缝合地孔、RF 与电源拉开 | `data_complete=true`、核心规则执行、最高风险不高于 LOW/MEDIUM | 通过；残留 LOW 为探针暴露/地孔提示，不是严重缺陷 |
| B 已知射频缺陷板 | RF 与 VBAT 近距离平行、移除 GND 覆铜模拟参考层断裂、15 mil 过小测试点 | 命中 `rf_power_parallel_coupling`、`ground_return_continuity`、`dfm_basic` | 通过；RF/电源耦合为 HIGH/CRITICAL，DFM 命中 TP_SMALL |
| C 输入残缺/参数冲突 | 清空叠层和板框、目标线宽 999 mil | `data_complete=false`、`core_rules_executed=false`、动作校验拒绝 | 通过；缺板框/缺叠层均被门禁拦截 |

## 4. 真实工程链路证据

| 证据 | 路径 | 说明 |
| --- | --- | --- |
| 修改前快照 | `runs/<run_id>/01_before/design_snapshot.json` | 真实网络、走线、焊盘、覆铜、叠层、坐标 |
| 修改前风险 | `runs/<run_id>/01_before/baseline_risks.json` | 固定规则基线 |
| 自然语言意图 | `runs/<run_id>/02_plan/intent.json` | 解析后的动作与参数 |
| 具体动作 | `runs/<run_id>/02_plan/concrete_actions.json` | EDA 可执行动作 |
| 预检 | `runs/<run_id>/02_plan/precheck.json` | 板框/间距/参数校验 |
| 修改后快照 | `runs/<run_id>/03_after/design_snapshot.json` | 保存后重新打开提取 |
| 变更记录 | `runs/<run_id>/03_after/change_log.json` | 真实快照差分 |
| DRC 对比 | `runs/<run_id>/03_after/drc_compare.json` | 前后 DRC |
| 风险评估 | `runs/<run_id>/03_after/risk_assessment.json` | 含 `basis_label`、`uncertainty`、`cost_assessment`、`rule_conflicts` |
| 报告 | `runs/<run_id>/04_report/report.html` | 自包含 HTML |
| 运行清单 | `runs/<run_id>/run_manifest.json` | 哈希、验证、格式校验、规则版本 |

## 5. 当前未覆盖 / 不能声称的部分

| 项目 | 状态 | 说明 |
| --- | --- | --- |
| 全波电磁场仿真 | 未覆盖 | 本工具不是 HFSS/ADS/CST 替代品；仿真属后续落地验证，不在当前交付范围 |
| 完整 CAM/DFM | 未覆盖 | Gerber 只做文件清单/单位头校验；不做拼板/钢网/阻焊开窗分析 |
| 自动布局布线 | 未覆盖 | 只支持四类受控动作，不做复杂自动布线 |
| 真实板厂工艺窗口 | 未验证 | 阈值可配置，正式使用前需按板厂能力校准 |
| 探针机械寿命/压力 | 未覆盖 | 需要探针厂商和夹具实测 |
| 多板/多频段批量回归 | 未覆盖 | 当前演示为 GSM 谐波工装板，其他板需要配置 `board_profile.yaml` |

## 6. 复现命令清单

```powershell
cd <project_root>
$env:PYTHONPATH = "src"

# 全量测试
python -X utf8 -m pytest -q

# 自检 A/B/C
python -X utf8 -m pytest -q tests\test_self_check_cases.py

# 评审增强
python -X utf8 -m pytest -q tests\test_assessment_enrichment.py

# 真实 CLI 集成（本机 lceda-pro 可用时）
$env:RF_FIXTURE_AGENT_RUN_CLI_TESTS = "1"
python -X utf8 -m pytest -q tests\test_loader.py::test_real_cli_loads_demo_project tests\test_execution.py::test_real_cli_executes_three_actions_with_readback

# 真实改版
python -X utf8 -m rf_fixture_agent --root . run `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --instruction "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。"
```

## 7. 结论

当前测试状态：**通过（原型级）**。

- 固定规则、动作执行、安全门禁、数据完整性、报告输出均有自动化测试。
- A/B/C 三个虚拟用例覆盖正常、已知缺陷和残缺输入。
- 真实 CLI 链路在本机 `lceda-pro` 4.1.128 上可跑通。
- 仿真/TDR 实测与真实板厂工艺、探针夹具验证属于后续落地阶段，不在当前交付范围；本仓库测试与演示只依赖 `.eprj3` 和本机 `lceda-pro`。
