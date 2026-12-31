# 比赛视频演示脚本

## 1. 录制目标

面向嘉立创 OSHWHub AI 驱动硬件开发热身赛 AI Agent 赛道，用一条 8–12 分钟视频证明：

1. Agent 通过嘉立创 EDA CLI 读取真实 `.eprj3` 工程，不是静态演示；
2. 自然语言指令能驱动四类工装改版；
3. 改版前后有真实快照差分、回读、格式校验和 DRC 对比；
4. 射频风险评估能输出坐标、等级、原因和建议；
5. HTML 报告能把风险位置映射到真实板图；
6. 原始工程不被修改，失败动作不会保存。

> 录制时不要展示 `config/llm.yaml` 中的 API Key、系统环境变量或任何个人账号信息。

## 2. 录制准备

先在 PowerShell 中执行：

```powershell
cd <project_root>
$env:PYTHONPATH = "src"
python -X utf8 -m rf_fixture_agent --root . doctor
python -X utf8 -m rf_fixture_agent --root . build-demo --overwrite
```

预期：

- `doctor` 返回 `connected: true`、`versionMatch: true`；
- `build-demo` 返回演示工程路径；
- 终端编码为 UTF-8，文件树中能看到 `sample/gsm_harmonic_fixture/`。

全流程只依赖 `.eprj3` 与本机 `lceda-pro`，不需要 HFSS/ADS/CST 或 TDR 仪器。

建议录屏布局：

- 左侧终端：执行命令；
- 右侧编辑器：展示 `config/rules.yaml`、`docs/report.md` 或生成的 JSON；
- 浏览器：最后打开 `report.html`，用鼠标演示风险圆环和风险表联动。

## 3. 分镜与执行顺序

### 场景 1：环境与 CLI 桥接（0:00–0:40）

**画面**：终端。

**指令**：

```powershell
python -X utf8 -m rf_fixture_agent --root . doctor
```

**预期现象**：

- 输出 `connected: true`；
- `bridgeVersion` 为 `4.1.128` 或当前安装版本；
- 说明 Agent 是外部独立工作流，不是 EDA 插件。

**旁白要点**：

> 这里不是静态截图，Agent 正在通过嘉立创 EDA Pro CLI 建立真实会话。

### 场景 2：基线风险列表与 HTML 报告（0:40–2:00）

**指令**：

```powershell
python -X utf8 -m rf_fixture_agent --root . risk `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --output runs\video\01_baseline_risk.json `
  --html runs\video\01_baseline_risk.html `
  --csv runs\video\01_baseline_risk.csv `
  --no-llm
```

**预期现象**：

- 终端返回 `status: ok`；
- `findings` 为非零（GSM 演示板通常为十余条固定规则风险，包含谐波、地回流与 50Ω 阻抗告警）；
- `summary.rule_count = 11`；
- `summary.core_rules_executed = true`；
- `summary.data_complete = true`；
- JSON 中每条 `risk_list` 都有 `coordinates`、`severity`、`reason`、`recommendation`、`basis_label`、`uncertainty`、`cost_assessment`；
- `summary.rule_conflicts` 单独列出规则冲突，不静默取舍；
- 生成 `runs/video/01_baseline_risk.html`；
- 生成 `runs/video/01_baseline_risk.csv`：16 列、`utf-8-sig` 编码，Excel 直接打开中文不乱码，便于测试工程师筛选与归档。

**画面切换**：打开 HTML，指出板图上的编号圆环与右侧风险表行对应。

**旁白要点**：

> 风险坐标不是预设的，是规则引擎根据真实网络、走线、焊盘、覆铜和过孔计算出来的。

### 场景 3：自然语言解析预检（2:00–2:40）

**指令**：

```powershell
python -X utf8 -m rf_fixture_agent --root . intent `
  --instruction "在 J1 的 GSM_TX 网络附近、连接器右侧 4 mm 处新增一个直径 2 mm 的测试点，放到顶层。"
```

**预期现象**：

- `status: ok`；
- 解析出 `add_test_point`；
- 网络 `GSM_TX`、锚点 `J1`、方向 `right`、偏移 `4 mm`、直径 `2 mm`、层 `TOP`；
- 不写入工程。

**旁白要点**：

> 意图解析和工程执行分离，先做参数提取与合法性校验，避免自然语言直接生成不可控的 EDA 操作。

### 场景 4：改版一，增加测试点（2:40–4:20）

**指令**：

```powershell
python -X utf8 -m rf_fixture_agent --root . run `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --instruction "在 J1 的 GSM_TX 网络附近、连接器右侧 4 mm 处新增一个直径 2 mm 的测试点，放到顶层。"
```

**预期现象**：

- `status: success`；
- 输出 `modified_project` 和 `report_path`；
- `03_after/change_log.json` 出现 `add_test_point` 的 PAD 记录；
- 回读快照中新增测试点 `padType=TEST`；
- 新报告中的板图出现黄色测试点和探针相关风险。

**画面操作**：

打开新的 `report_path`，定位新增测试点坐标。

### 场景 5：改版二，修改走线宽度（4:20–5:40）

**指令**（把 `<步骤4输出>` 替换为上一步返回的 `modified_project` 完整 `.eprj3` 路径）：

```powershell
python -X utf8 -m rf_fixture_agent --root . run `
  --project "<步骤4输出>" `
  --instruction "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。"
```

**预期现象**：

- `status: success`；
- `change_log.json` 中出现 LINE 的 `width` 变化，或 EDA 自动重分段后的等价记录；
- 回读快照中 `GSM_TX` 顶层目标走线宽度为 `20 mil`；
- 报告重新计算 RF/电源平行与谐波耦合风险。

**旁白要点**：

> 线宽修改由 EDA 实际保存，并重新打开工程回读；如果 EDA 自动拆分线段，报告会记录重分段证据。

### 场景 6：改版三，增加隔离地铜皮（5:40–7:00）

**指令**（把 `<步骤5输出>` 替换为上一步返回的 `modified_project` 完整 `.eprj3` 路径）：

```powershell
python -X utf8 -m rf_fixture_agent --root . run `
  --project "<步骤5输出>" `
  --instruction "在 GSM_TX 和 VBAT 平行段之间增加一块宽度 3 mm 的 GND 隔离铜皮，放在顶层，优先级 5。"
```

**预期现象**：

- `status: success`；
- `change_log.json` 出现 `add_isolation_copper` 的 POUR 记录；
- 报告板图出现新的 GND 覆铜区域；
- 报告重新计算 RF 与电源隔离风险；
- DRC 对比不新增违规。

### 场景 7：改版四，调整端口周边布局（7:00–8:10）

**指令**（把 `<步骤6输出>` 替换为上一步返回的 `modified_project` 完整 `.eprj3` 路径）：

```powershell
python -X utf8 -m rf_fixture_agent --root . run `
  --project "<步骤6输出>" `
  --instruction "将 J1 向板内平移 2 mm，保持现有简单直线连接。"
```

**预期现象**：

- `status: success`；
- change log 显示 `adjust_port_layout`；
- PAD/J1 的坐标变为平移后的真实读数；
- 与 J1 相连的简单 LINE 端点同步移动；
- 报告重新计算端口隔离和探针干扰风险。

### 场景 8：独立报告生成，输入风险列表和变更记录（8:10–9:20）

**指令**（用最终 run 目录替换 `<final_run>`）：

```powershell
python -X utf8 -m rf_fixture_agent --root . report `
  --snapshot runs\<final_run>\03_after\design_snapshot.json `
  --risks runs\<final_run>\03_after\risk_assessment.json `
  --changes runs\<final_run>\03_after\change_log.json `
  --output runs\video\08_final_report.html
```

**预期现象**：

- 返回 `status: ok`；
- `finding_count` 与最终风险评估数量一致；
- `change_count` 与最终 `change_log.json` 记录数一致；
- `08_final_report.html` 是自包含单文件，可离线打开；
- 报告中同时有风险圆环、坐标表、等级、原因、建议、变更记录、证据和免责声明。

**画面操作**：

1. 鼠标悬停风险圆环，显示对应表行高亮；
2. 点击圆环，页面滚动到对应风险行；
3. 切换顶层/底层复选框，展示图层过滤；
4. 打开变更记录，指出动作、图元类型、图元 ID、修改前后。

### 场景 9：LLM 辅助路线开关（9:20–10:10）

**画面**：编辑器打开 `config/llm.yaml.example`。

**展示内容**：

```yaml
enabled: true
base_url: "https://api.openai.com/v1"
model: "gpt-4.1-mini"
api_key_env: "OPENAI_API_KEY"
```

**旁白要点**：

> 默认关闭，固定规则引擎完整可复现。启用后 LLM 只拿到真实几何摘要和规则命中摘要，输出风险等级与解释；未知图元 ID 会被丢弃，坐标由本地反查，固定规则结果不被覆盖。

如现场有可用 API，可额外运行：

```powershell
python -X utf8 -m rf_fixture_agent --root . risk `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --output runs\video\09_llm_risk.json
```

预期报告出现“LLM 几何推理辅助评估”区块，并固定显示：

> 本评估为辅助参考，不等同 SI/PI 仿真。

如果没有 API，直接展示默认关闭状态和模板中的免责声明即可，不要伪造 LLM 结果。

### 场景 10：失败保护与验收（10:10–11:00）

**指令**（把 `<最终工程>` 替换为上一步返回的 `modified_project` 完整 `.eprj3` 路径）：

```powershell
python -X utf8 -m rf_fixture_agent --root . run `
  --project "<最终工程>" `
  --instruction "将 J1 向板框外平移 10 mm，保持现有连接。"
```

**预期现象**：

- `status: failed`；
- 错误码为 `PRECHECK_FAILED` 或参数校验错误；
- 不保存新的工程；
- 原始演示工程目录哈希保持前后一致。

**收尾指令**：

```powershell
python -X utf8 -m pytest -q
```

预期：`273 passed, 4 skipped, 2 xfailed`（当前单元测试基线；真实 CLI 集成测试默认跳过）。

**旁白要点**：

> 这就是我们的安全边界：先校验、再修改；先回读、再发布；失败不落盘，原始工程始终只读。

## 4. 最终交付画面

建议视频最后停留 5 秒，展示以下文件：

```text
runs/video/01_baseline_risk.json
runs/video/01_baseline_risk.html
runs/video/01_baseline_risk.csv
runs/video/08_final_report.html
runs/<final_run>/03_after/change_log.json
runs/<final_run>/03_after/risk_assessment.json
```

并在画面角落注明：

```text
本评估为辅助参考，不等同 SI/PI 仿真。
仅辅助评估，不能替代射频仿真或实验室测量。
本工具为前置设计自查；仿真与 TDR 实测属后续落地验证，不在当前交付范围。
```

## 5. 时间不够时的 3 分钟快速版

如果比赛平台限制视频时长，用以下顺序：

1. `doctor` 展示 CLI 连接；
2. `risk --html` 展示真实风险列表 + 板图；
3. `run` 执行“增加测试点”；
4. `report` 用外部风险列表 + 变更记录重新生成最终报告；
5. 打开最终 HTML，演示风险圆环与变更记录；
6. 一句说明固定规则稳定、LLM 为可选辅助、原始工程只读。

快速版不要删掉风险坐标与变更记录展示，这两项是本项目与普通聊天式 Agent 的核心区别。

## 6. 录屏检查清单

- [ ] 所有命令均从 `<project_root>` 开始；
- [ ] `PYTHONPATH` 已设置为 `src`；
- [ ] 终端中没有 API Key、账号、个人路径隐私；
- [ ] 真实 `.eprj3` 路径和真实生成报告可见；
- [ ] 风险圆环与风险表联动可见；
- [ ] 变更记录包含动作、图元类型、图元 ID、前后差异；
- [ ] 报告/结论处出现“本评估为辅助参考，不等同 SI/PI 仿真。”；
- [ ] 失败保护场景展示原始工程哈希不变；
- [ ] 最终 `pytest -q` 结果与视频旁白一致。
