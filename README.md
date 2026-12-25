# 射频测试工装 AI 改版与风险评估 Agent

面向 GSM、谐波、CMW500 等射频测试工装（RF FCT / ATE Fixture）的**外部独立桌面工具套件**，用于受控改版和射频隔离风险筛查。

> 本项目不是嘉立创 EDA 插件，不向 EDA 注入代码。EDA 只作为外部工程读写引擎，通过 `lceda-pro` headless CLI 调用。

> 本工具是**前置设计自查工具**，当前交付范围只包含 `.eprj3` 工程读取、四类受控改版、固定规则风险评估和报告输出；仿真、TDR 实测属于后续落地验证环节，不在当前交付范围，也不是运行前提。

> 本工具不等同 SI/PI 仿真，不能替代 HFSS、ADS、CST、TDR 或实验室实测。

## 1. 项目定位

系统分为两层：

1. **核心层 `rf_fixture_agent`**：Python CLI，入口 `python -m rf_fixture_agent`。
   - 通过 `subprocess` 调用 `lceda-pro` headless 模式；
   - 调用自研 `scripts/extract_snapshot.js`、`scripts/apply_action.js` 桥接脚本读写 `.eprj3`；
   - 加载 PCB 工程，解析网络、焊盘、走线、圆弧、覆铜、过孔、叠层、图层和板框；
   - 严格解析自然语言改版指令并校验参数；
   - 支持四类受控动作：新增测试点、修改走线宽度、增加隔离地铜皮、调整端口周边布局；
   - 每次修改后保存、重新打开工程并回读校验；
   - 生成新版 `.eprj3`、真实变更记录和 HTML 风险报告；
   - 保留纯 CLI 能力，可被脚本或 AI 批量验证流程调用。

2. **GUI 层 `rf_fixture_gui`**：PySide6 桌面界面。
   - 只负责文件选择、自然语言输入、预览、进度、日志和结果展示；
   - 所有 PCB 业务通过子进程调用核心 CLI，不在 GUI 中重复实现解析逻辑；
   - 可通过 PyInstaller 打包为 Windows exe。

## 2. 功能范围

### 支持的改版需求

- 在指定网络/焊盘附近新增测试点，指定方向、偏移、直径和层；
- 修改指定网络、指定层的走线宽度；
- 在两条网络/平行段之间增加隔离地铜皮；
- 调整端口/器件周边布局，并同步简单直线连接。

### 射频风险检查

固定规则引擎包含十一条规则，其中四类工装核心规则：

- `rf_power_parallel_coupling`：RF 与电源走线平行耦合；
- `rf_port_ground_continuity`：射频端口附近地铜连续性；
- `test_point_clearance`：测试点避让与板边距离；
- `rf_high_current_crosstalk`：大电流走线靠近射频线。

扩展规则：

- `harmonic_coupling`：谐波耦合；
- `ground_return_continuity`：地回流连续性；
- `test_port_isolation`：测试端口隔离；
- `probe_interference`：探针干扰；
- `impedance_50ohm`：50Ω 一阶阻抗筛查；
- `impedance_discontinuity`：阻抗不连续筛查（RF 线宽突变、换层过孔缺少地回流）；
- `dfm_basic`：基础 DFM 检查（线宽、测试点、过孔环宽、板边）。

每条风险包含坐标、等级、原因、工程建议、修改代价、依据标签（【硬规则】/【AI推理】）和不确定性说明。规则冲突会显式列出，不自动取舍。

## 3. 仓库结构

```text
project_root/
├─ src/
│  ├─ rf_fixture_agent/          # CLI 核心包
│  │  ├─ cli.py
│  │  ├─ orchestrator.py
│  │  ├─ loader/
│  │  ├─ intent/
│  │  ├─ actions/
│  │  ├─ execution/
│  │  ├─ assess/
│  │  └─ report/
│  └─ rf_fixture_gui/            # PySide6 GUI
│     ├─ main.py
│     ├─ dialogs.py
│     ├─ cli_bridge.py
│     ├─ worker.py
│     ├─ view_models.py
│     ├─ settings.py
│     └─ paths.py
├─ scripts/
│  ├─ extract_snapshot.js        # EDA 快照桥接脚本
│  ├─ apply_action.js            # 改版动作桥接脚本
│  ├─ demo.ps1
│  ├─ demo_execution.ps1
│  ├─ risk_demo.ps1             # 风险评估演示（默认读取 sample/）
│  └─ self_check.ps1
├─ sample/
│  └─ gsm_harmonic_fixture/      # 可复现的 GSM 谐波测试工装板
├─ examples/                     # 独立示例脚本（默认读取 sample/）
│  ├─ load_example.py            # 只读加载并输出结构化 JSON
│  ├─ parse_intent_example.py    # 自然语言指令解析
│  └─ execution_demo.py          # 四类动作执行链演示
├─ config/
│  ├─ app.yaml
│  ├─ board_profile.yaml
│  ├─ rules.yaml
│  └─ llm.yaml.example
├─ docs/
├─ tests/
├─ requirements.txt
├─ .gitignore
├─ LICENSE
├─ run_cli.py
├─ run_gui.py
└─ build.bat
```

## 4. 快速开始

### 4.1 环境

- Windows 10/11
- Python 3.10+
- 嘉立创 EDA Pro 4.1.128 或兼容版本
- `lceda-pro` 已加入 PATH；也可以在 `config/app.yaml` 或 GUI 设置中指定绝对路径

```powershell
git clone https://github.com/weitao2025/rf-fixture-agent.git
cd rf-fixture-agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:PYTHONPATH = "src"
```

> `requirements.txt` 包含核心、GUI 和打包工具依赖。仅运行 CLI 时可以只安装 `PyYAML`、`Jinja2`；完整桌面套件建议全部安装。

### 4.2 检查 EDA CLI

```powershell
python -m rf_fixture_agent --root . doctor
```

通过条件：返回 `connected: true`，并显示 CLI 版本。

### 4.3 启动 GUI

```powershell
python run_gui.py
```

等价方式：

```powershell
python -m rf_fixture_gui
```

GUI 操作：

1. 点击“加载 GSM 谐波示例工程”或浏览 `.eprj3`；
2. 等待工程概览和改版前风险预扫描；
3. 输入自然语言改版需求；
4. 点击“开始 AI 改版评估”；
5. 查看变更清单，打开 HTML 报告或新版 `.eprj3`，导出变更记录或风险 CSV。

## 5. CLI 使用

> CLI 启动时会把 stdout/stderr 重配为 UTF-8，因此管道（`|`、`$(...)`、Python `subprocess`）和 `cmd /c "... > out.json"` 拿到的都是 UTF-8 字节，不会因 cp936 变成乱码。
> 但 PowerShell 5.1 自己的 `>` / `Out-File` 默认再转成 UTF-16LE，这是 PowerShell 的转码行为而不是 CLI 输出问题。需要 UTF-8 文件请用 `| Out-File -Encoding utf8`（带 BOM）或 `| Set-Content -Encoding utf8`；PowerShell 7+ 的 `>` 默认即 UTF-8。

### 5.1 工程解析

```powershell
python -m rf_fixture_agent --root . parse `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --output runs\sample_parsed.json
```

### 5.2 自然语言意图解析

```powershell
python -m rf_fixture_agent --root . intent `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --instruction "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。"
```

可选 `--use-llm`：仅让大模型在真实网络/元件候选中做槽位消歧；模型不能生成坐标、尺寸、线宽或新网络，失败自动回退确定性解析。
只有确定性解析拿不到完整参数且显式开启时才调用模型，正常指令不会产生额外 API 开销。

### 5.3 一次完整改版

```powershell
python -m rf_fixture_agent --root . run `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --instruction "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。"
```

`run` 支持 `--use-llm`（确定性解析失败时才做槽位消歧）与 `--no-llm`（强制全程确定性）；`demo` 固定按确定性路径执行，保证演示可复现。

成功后输出：

```text
status=success
run_id=<run_id>
report_path=<run_dir>/04_report/report.html
modified_project=<run_dir>/work/gsm_harmonic_fixture_rev/gsm_harmonic_fixture.eprj3
```

### 5.4 基线与风险报告

```powershell
python -m rf_fixture_agent --root . risk `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --output runs\sample_risk.json --html runs\sample_risk.html --no-llm
```

### 5.5 风险 CSV 导出

`risk` 可直接附带 `--csv`，也可以从已有风险 JSON 单独导出：

```powershell
python -m rf_fixture_agent --root . risk `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --output runs\sample_risk.json --csv runs\sample_risk.csv --no-llm

python -m rf_fixture_agent --root . export-risk-csv `
  --risks runs\sample_risk.json --output runs\sample_risk.csv
```

CSV 使用 `utf-8-sig`（带 BOM），Excel 直接打开中文不乱码；同时包含固定规则与 LLM 辅助风险，可用 `source` 列筛选。

### 5.6 演示工程

```powershell
python -m rf_fixture_agent --root . build-demo --output sample --overwrite
python -m rf_fixture_agent --root . demo --keep
```

## 6. GUI 设置

设置弹窗支持：

- **lceda-pro 路径**：绝对路径；留空时使用 `config/app.yaml` 或 PATH；
- **桥接 JS 目录**：默认 `scripts/`，必须包含 `extract_snapshot.js` 和 `apply_action.js`；
- **LLM 参数**：启用开关、OpenAI-compatible Base URL、模型名、API Key、超时。

API Key 默认不落盘；如勾选保存，只写入本机设置文件，且通过环境变量传给子进程，不出现在命令行参数中。

## 7. HTML 报告

报告包含：

- SVG 板图与风险坐标；
- 风险等级、规则、网络、图层和原因；
- 工程化优化建议和修改代价；
- 【硬规则】/【AI推理】依据与不确定性；
- 规则冲突（未自动取舍）；
- 变更记录、DRC 前后对比、证据链；
- 工具边界对比、交付范围与“不替代射频仿真”免责声明。

## 8. 打包

```bat
build.bat
```

生成：

```text
dist\RFFixtureAgent\RFFixtureAgent.exe          # 无控制台 GUI
dist\RFFixtureAgent\rf-fixture-agent-cli.exe    # 核心 CLI，GUI 子进程调用
dist\RFFixtureAgent\sample\                     # 演示工程
```

两个 exe 都是自包含的，目标机器不需要安装 Python。GUI 与 CLI 必须放在同一目录，才能保持“GUI 只调用本地 CLI”的架构。

## 9. 测试与复现

```powershell
$env:PYTHONPATH = "src"
python -X utf8 -m pytest -q
```

当前本机验证结果：`189 passed, 2 skipped`；真实 CLI 集成测试 `2 passed`（本机实测 80–86 秒；机器被其它 `lceda-pro` 实例占用时曾达 158 秒，耗时随 `lceda-pro` 启动与 CPU 争用波动）。

详细复现步骤见 [docs/test-reproduce.md](docs/test-reproduce.md)，GUI 使用说明见 [docs/gui.md](docs/gui.md)，开发提交计划见 [docs/development-plan.md](docs/development-plan.md)，视频演示流程见 [docs/video-demo.md](docs/video-demo.md)。

真实 CLI 集成测试：

```powershell
$env:RF_FIXTURE_AGENT_RUN_CLI_TESTS = "1"
python -X utf8 -m pytest -q tests\test_loader.py::test_real_cli_loads_demo_project tests\test_execution.py::test_real_cli_executes_three_actions_with_readback
```

没有 `lceda-pro` 的环境会自动跳过真实 CLI 测试，这不代表代码失败。

以上测试只依赖 `.eprj3`、示例工程和本机 `lceda-pro`，不需要 HFSS/ADS/CST/TDR 等外部软件或仪器。

## 10. 安全与边界

- 原始工程只读；所有修改在 `runs/<run_id>/work/` 副本中进行。
- 修改前执行格式校验、参数校验、板框/叠层/网络预检。
- 修改后关闭并重新打开工程，重新提取快照；变更记录来自真实差分。
- DRC 前后对比，新增违规超过容差则拒绝发布。
- 能力范围限定为射频 FCT 工装探针板的受控改版，不承诺任意复杂 PCB 全自动改版。
- 不包含场求解、S 参数、热分析或器件非线性模型；这些仿真/实测属于后续落地验证环节，不在本工具交付范围，也不要求使用者具备相关软件或仪器。
- 当前验证方式：仅依靠嘉立创 EDA 读取工程、11 条固定规则校验和人工核验改版结果；不依赖外部射频仿真软件或仪器。
- 所有代码、测试用例和演示脚本只依赖 `.eprj3` 工程文件；真实 CLI 测试只额外需要本机 `lceda-pro`。
- 架构为未来接入外部仿真/实测数据保留扩展点（如 `report/generator.py` 接受外部风险 JSON、`RiskFinding.metrics` 可扩展），但当前版本不实现仿真/实测对比模块。

## 11. 依赖与原创说明

本项目代码为赛事期间原创实现；第三方开源依赖及版本见 `requirements.txt`，主要包括：

- PyYAML（MIT License）
- Jinja2（BSD License）
- PySide6（LGPLv3 / commercial）
- PyInstaller（GPLv2 with exception）
- pytest（MIT License）

桥接 JS 使用嘉立创 EDA 公开的 Editor API；不包含从第三方项目复制的完整脚本。使用前请阅读对应依赖的许可证。

## 12. 许可证

本项目采用 [MIT License](LICENSE)。
