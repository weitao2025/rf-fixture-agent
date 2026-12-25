# GSM 谐波测试工装板演示与测试流程

## 1. 演示目标

使用真实 `.eprj3` 工程，通过自然语言完成四类改版动作，展示：

- `lceda-pro` 对工程的真实读取；
- 修改前后真实快照差分和变更记录；
- 射频专项风险坐标、等级和工程化建议；
- 保存后重新打开、格式校验、DRC 前后对比；
- 失败时原始工程不被修改。

全流程只依赖 `.eprj3` 与本机 `lceda-pro`，不依赖外部射频仿真软件或仪器。

演示工程：

```text
sample/gsm_harmonic_fixture/gsm_harmonic_fixture.eprj3
```

工程包含 `GSM_TX`、`PA_OUT`、`HARM_MEAS`、`VBAT`、`GND` 网络，J1/J2 端口，TP1/TP2 测试点，顶层/底层 GND 覆铜，以及刻意设置的 RF/大电流平行段。

## 2. 前置检查

```powershell
cd <project_root>
$env:PYTHONPATH = "src"
python -m rf_fixture_agent --root . doctor
lceda-pro format validate --file "sample\gsm_harmonic_fixture\pcb\PCB1.epcb2" --max-problems 20
```

通过条件：

- CLI 返回 `connected: true`、版本匹配；
- 演示 PCB 的严格格式校验无 error（允许 `REF_UNVERIFIABLE` 信息）；
- 演示工程能被 `lceda-pro open --path ... --headless true` 打开。

## 3. 一键演示

```powershell
powershell -ExecutionPolicy Bypass -File scripts\demo.ps1
```

脚本会依次执行 `doctor`、`build-demo`、`demo`，并在最后打印 `report_path` 和 `final_project`。

手工执行等价命令：

```powershell
python -m rf_fixture_agent --root . build-demo --overwrite
python -m rf_fixture_agent --root . demo --keep
```

## 4. 分步演示

### 步骤 0：基线分析

```powershell
python -m rf_fixture_agent --root . analyze --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3
```

观察：

- `01_before/design_snapshot.json` 中的网络、焊盘、走线、覆铜和 DRC 数据；
- `01_before/baseline_risks.json` 中的十一条规则风险命中；
- 基线报告里的真实工程哈希、CLI 版本和风险坐标。

### 步骤 0.1：只输出风险列表

```powershell
python -m rf_fixture_agent --root . risk `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --output runs\risk_demo.json --csv runs\risk_demo.csv --no-llm
```

期望：

- `risk_list` 中每项包含 `coordinates`、`severity`、`reason`、`recommendation`、`basis_label`、`uncertainty`、`cost_assessment`；
- `summary.rule_conflicts` 列出规则冲突（无冲突时为空数组），不静默取舍；
- `summary.core_rules_executed=true`，且四条核心规则均出现在 `core_rule_status`；
- `summary.data_complete=true` 且 `summary.data_gap_count=0`（完整演示工程）；
- `llm_advisory` 为 `null`（`--no-llm`），可用于固定规则离线复现。

`--csv` 会同时写出 `runs\risk_demo.csv`：16 列（`rule_id`、`severity`、`coordinates_mil`、`recommendation` 等），编码为 `utf-8-sig`，Excel 直接打开中文不乱码；也可对已有风险 JSON 单独导出：

```powershell
python -m rf_fixture_agent --root . export-risk-csv `
  --risks runs\risk_demo.json --output runs\risk_demo.csv
```

如需同时生成 HTML：

```powershell
python -m rf_fixture_agent --root . risk `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --html runs\risk_demo.html
```

### 步骤 0.5：自然语言解析预检

```powershell
python -m rf_fixture_agent --root . intent `
  --instruction "在主集端口旁边增加耦合测试点，增加隔离地铜皮，射频走线加宽到 0.7 mm"
```

预期：

- `status=needs_clarification`；
- 识别出 `add_test_point`、`add_isolation_copper`、`change_trace_width` 三个动作；
- “主集端口”通过 `board_profile.yaml` 别名解析为 `J1 / GSM_TX`；
- “射频走线”因存在 `GSM_TX`、`PA_OUT`、`HARM_MEAS` 三条 RF 网络，返回候选追问，不自行选择；
- 测试点偏移、方向、直径、图层，隔离铜皮两条网络、宽度、图层均以 `questions` 返回；
- 该命令只解析、不改工程。

### 步骤 1：增加测试点

```powershell
python -m rf_fixture_agent --root . run `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --instruction "在 J1 的 GSM_TX 网络附近、连接器右侧 4 mm 处新增一个直径 2 mm 的测试点，放到顶层。"
```

预期：

- 解析出网络 `GSM_TX`、锚点 `J1`、方向 `right`、偏移 `4 mm`、直径 `2 mm`、层 `TOP`；
- `pcb_PrimitivePad.create` 真实创建测试焊盘；
- 回读焊盘 ID、网络、层、坐标和 `padType=TEST`；
- change log 中 PAD 的 `before` 为 `null`，`after` 为实际读数；
- 报告重新计算探针干扰风险。

### 步骤 2：修改走线宽度

```powershell
python -m rf_fixture_agent --root . run `
  --project <步骤1输出>.eprj3 `
  --instruction "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。"
```

预期：

- 目标网络/层内所有原 12 mil 走线最终读回 20 mil；
- EDA 因焊盘交点自动拆分线段时，差分允许同网络/同层重分段，并记录被接受的旧图元 ID；
- 网络名、层、起终点不被修改；
- DRC 不增加违规；
- 报告重新计算谐波耦合和 RF/大电流串扰。

### 步骤 3：增加隔离地铜皮

```powershell
python -m rf_fixture_agent --root . run `
  --project <步骤2输出>.eprj3 `
  --instruction "在 GSM_TX 和 VBAT 平行段之间增加一块宽度 3 mm 的 GND 隔离铜皮，放在顶层，优先级 5。"
```

预期：

- `pcb_PrimitivePour.create` 创建 GND 覆铜；
- `rebuildCopperRegionsByLayer` 重建铜面；
- 覆铜网络为 `GND`，未与 `GSM_TX`/`VBAT` 短路；
- 报告风险清单和板图出现新的覆铜区域；
- DRC 与基线比较不新增违规。

### 步骤 4：调整端口周边布局

```powershell
python -m rf_fixture_agent --root . run `
  --project <步骤3输出>.eprj3 `
  --instruction "将 J1 向板内平移 2 mm，保持现有简单直线连接。"
```

预期：

- J1 焊盘坐标真实移动约 `2 mm`（EDA 网格取整后允许 0.5 mil 误差）；
- 与 J1 相连的单条直线端点同步移动；
- 报告重新计算端口隔离和探针干扰；
- change log 显示 PAD 和 LINE 的实际前后坐标。

## 5. 失败保护演示

在任意工作副本上执行高风险动作：

```powershell
python -m rf_fixture_agent --root . run `
  --project <步骤4输出>.eprj3 `
  --instruction "将 J1 向板框外平移 10 mm，保持现有连接。"
```

预期：

- 预检在 `precheck_actions` 阶段拒绝；
- 不打开修改会话、不保存；
- 原始工程目录哈希不变；
- 返回 `PRECHECK_FAILED`（或参数校验错误），并保留 run 目录中的错误证据。

## 6. 人工验收清单

- [ ] `doctor` 的 CLI 桥接为 connected。
- [ ] `analyze` 能从真实工程读出至少一个 PCB，且网络/焊盘/走线/覆铜数量非零。
- [ ] 四步改版均成功，且每一步 `run_manifest.json` 的 `verification.status=pass`。
- [ ] `drc_compare.status=pass`，`after_total <= before_total + tolerance`。
- [ ] 最终工程重新打开成功，`format_validate` 通过（或记录旧格式兼容证据）。
- [ ] `report.html` 可离线打开，包含风险坐标、等级、原因、建议、SVG、变更记录和免责声明。
- [ ] `risk` 命令的 `risk_list` 每条均包含坐标、等级、原因、建议；LLM 输出含“本评估为辅助参考，不等同 SI/PI 仿真。”
- [ ] 原始演示工程哈希与改版前一致。
- [ ] `pytest -q` 通过。

## 7. 产物定位

每次 `run` 在 `runs/<run_id>/` 下生成：

- `01_before/design_snapshot.json`：改版前真实快照；
- `02_plan/concrete_actions.json`：翻译后的 EDA 动作；
- `03_after/change_log.json`：真实差分变更记录；
- `03_after/risk_findings.json`：十一条规则结果；
- `03_after/risk_assessment.json`：固定规则 + 可选 LLM 辅助的统一风险列表；
- `03_after/drc_compare.json`：DRC 前后对比；
- `04_report/report.html`：可视化报告；
- `work/<project>_rev/`：修改后的 `.eprj3` 工程。

## 8. 执行模块演示（apply / 逐动作回读）

用于验收“每次修改后调用 CLI 回读确认”的独立流程：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\demo_execution.ps1
```

等价手工命令：

```powershell
$env:PYTHONPATH = "src"

python -m rf_fixture_agent --root . intent `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --instruction "在主集端口右侧 4 mm 增加直径 2 mm 的耦合测试点，放到顶层；在 GSM_TX 和 VBAT 平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5；把 GSM_TX 顶层走线从 12 mil 加宽到 0.7 mm" `
  --output runs\execution_plan.json

python -m rf_fixture_agent --root . apply `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --plan runs\execution_plan.json `
  --output-dir sample\out
```

预期证据：

- `02_plan/action_0_concrete.json` … `action_2_concrete.json`：三个具体动作；
- `03_after/action_i_snapshot.json`：每个动作保存后由**新 CLI 会话**重新提取的真实快照；
- `03_after/action_i_verification.json`：`status=pass`，`readback.method=fresh_cli_session_snapshot`；
- `03_after/action_i_format_validation.json`：每个动作后的格式校验；
- `03_after/output_validation.json`：输出副本哈希与工作副本一致，并通过独立格式校验；
- `run_manifest.json`：`status=success`，`drc_compare.status=pass`，原始工程 `source_hash` 与运行后一致；
- 输出工程可再次用 `parse` 打开，应能看到新增 `TP3`、`ISO_GSM_TX_VBAT` 覆铜和 0.7 mm 的 `GSM_TX` 顶层走线。
