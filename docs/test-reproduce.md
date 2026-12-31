# 测试复现文档

## 1. 环境要求

- Windows 10/11
- Python 3.10+
- 嘉立创 EDA Pro 4.1.128 或兼容版本，`lceda-pro` 在 PATH 中
- 安装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## 2. 快速健康检查

```powershell
cd <project_root>
$env:PYTHONPATH = "src"
python -m rf_fixture_agent --root . doctor
```

通过条件：返回 `connected: true`，且版本与 CLI 端一致或明确显示兼容。

## 3. 单元测试与虚拟用例

```powershell
$env:PYTHONPATH = "src"
python -X utf8 -m pytest -q
```

要求：

- 核心规则、意图解析、执行器、安全防护、报告测试全部通过；
- `tests/test_self_check_cases.py` 的 A/B/C 三个虚拟工装用例通过；
- 不依赖真实 EDA CLI 的测试必须可在离线环境运行。

GUI 封装层专项测试：

```powershell
python -X utf8 -m pytest -q tests\test_gui_cli_bridge.py
```

## 4. 样例工程复现

样例位于：

```text
sample/gsm_harmonic_fixture/gsm_harmonic_fixture.eprj3
```

### 4.1 重新构建演示工程

```powershell
python -m rf_fixture_agent --root . build-demo --output sample --overwrite
```

### 4.2 基线分析与风险预扫描

```powershell
python -m rf_fixture_agent --root . analyze --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3
```

预期产物：

- `runs/<run_id>/01_before/design_snapshot.json`：真实工程快照；
- `runs/<run_id>/01_before/risk_assessment.json`：基线风险；
- `runs/<run_id>/04_report/report.html`：基线 HTML 报告。

### 4.3 四步自然语言改版

```powershell
python -m rf_fixture_agent --root . demo --keep
```

等价的手工单步示例：

```powershell
python -m rf_fixture_agent --root . run `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --instruction "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。"
```

每一步都应检查：

- `run_manifest.json` 的 `verification.status=pass`；
- `drc_compare.status=pass`，且 `after_total <= before_total + tolerance`；
- `03_after/change_log.json` 是真实前后快照差分，不是脚本返回值；
- 原始 `sample/` 工程目录哈希不变。

### 4.4 风险 CSV 导出验证

```powershell
python -m rf_fixture_agent --root . risk `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --output runs\sample_risk.json --csv runs\sample_risk.csv --no-llm

python -m rf_fixture_agent --root . export-risk-csv `
  --risks runs\sample_risk.json --output runs\sample_risk_from_json.csv
```

通过条件：

- 两个 CSV 的 `rows` 与 `risk_list` 条数一致；
- 文件首三字节为 `EF BB BF`（`utf-8-sig`），Excel 直接打开中文不乱码；
- 列头为 16 列，包含 `rule_id`、`severity`、`coordinates_mil`、`recommendation`；
- `export-risk-csv` 不读取工程，只依赖已有风险 JSON。

### 4.5 四层 FCT 射频探针工装样例

样例位于：

```text
sample/fct_rf_probe_fixture_4l/fct_rf_probe_fixture_4l.eprj3
```

重新构建并执行组合改版：

```powershell
python -m rf_fixture_agent --root . build-fct-demo --output sample --overwrite
python -m rf_fixture_agent --root . demo-fct
```

`demo-fct` 用一条组合指令一次完成四类动作：RF_TX 线宽 8→14 mil、新增 TP4、增加
`ISO_RF_TX_VBAT` 隔离地铜皮、J1 向板内平移 2 mm。

通过条件：

- `parse` 读出 4 个铜层，L1 微带参考 L2 GND，PP1 厚度 0.20 mm、εr 4.2；
- `risk --no-llm` 至少命中 `impedance_50ohm`、`ground_return_continuity`、
  `test_point_clearance`、`probe_interference`、`harmonic_coupling`；
- 组合指令四个动作均为 `ready`；
- `run_manifest.json` 的 `verification.status=pass`、`drc_compare.status=pass`；
- `change_log.json` 含四类变更：`change_trace_width`、`add_test_point`、
  `add_isolation_copper`、`adjust_port_layout`；
- 原始工程哈希在修改前后一致；
- 丝印 `SILK_RF_TX` 和禁布区 `KEEPOUT_RF` 不出现在自动规则结果中（人工核验项）。

## 5. GUI 复现

```powershell
$env:PYTHONPATH = "src"
python run_gui.py
```

操作顺序：

1. 点击“加载 GSM 谐波示例工程”；
2. 等待工程概览和风险预扫描完成；
3. 在需求框输入改版指令；
4. 点击“开始 AI 改版评估”；
5. 查看变更清单，并点击“打开 HTML 风险报告”“打开新版 .eprj3”“导出变更记录”。

无显示器 CI 可做离屏冒烟：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:PYTHONPATH = "src"
python -X utf8 -c "from PySide6.QtWidgets import QApplication; from rf_fixture_gui.main import MainWindow; app=QApplication([]); w=MainWindow(); print(w.windowTitle()); w.close()"
```

## 6. 真实 CLI 集成测试

```powershell
$env:PYTHONPATH = "src"
$env:RF_FIXTURE_AGENT_RUN_CLI_TESTS = "1"
python -X utf8 -m pytest -q tests\test_loader.py::test_real_cli_loads_demo_project tests\test_execution.py::test_real_cli_executes_three_actions_with_readback
python -X utf8 -m pytest -q tests\test_fct_probe_fixture.py::test_real_cli_fct_combined_revision
```

该测试会真实打开 `sample` 工程并调用 `lceda-pro`；没有 EDA CLI 时会跳过，不代表代码失败。

## 7. 打包复现

```bat
build.bat
```

检查：

- `dist\RFFixtureAgent\RFFixtureAgent.exe`
- `dist\RFFixtureAgent\rf-fixture-agent-cli.exe`
- `dist\RFFixtureAgent\sample\`

在干净 Windows 机器上（无 Python）运行 GUI，选择样例工程并完成一次改版，确认日志、报告和输出 `.eprj3` 可打开。

## 8. 常见失败排查

| 现象 | 处理 |
| --- | --- |
| `CLI_UNAVAILABLE` | 设置面板指定 `lceda-pro.exe`，或加入 PATH |
| `JS_DIR_INVALID` | 确认目录内有 `extract_snapshot.js` 与 `apply_action.js` |
| `PROJECT_INVALID` | 在嘉立创 EDA 中确认工程可打开，检查 `.eprj3` 入口与 PCB 源文件 |
| `PRECHECK_FAILED` | 查看日志中的板框、网络、间距或层约束；不要强行绕过 |
| `CLI_TIMEOUT` | 检查 EDA 是否卡住、工程是否被占用、提高设置中的超时 |
| 报告打开空白 | 确认 `report.html` 与 `04_report` 同目录，浏览器允许本地文件 |
