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
   - 可通过 PyInstaller 打包为 Windows exe；提供“AI 实时分析”页签与模型预设设置。

3. **AI 实时分析**：`ai-analyze` / `ai-check` 命令 + GUI“AI 实时分析”页签。
   - 调用 OpenAI 兼容大模型（内置 DeepSeek、通义千问、OpenAI、Ollama 本地预设），以 NDJSON/SSE 流式输出；
   - 固定规则引擎仍是主评估，AI 只做风险解读与追问，不修改规则结论、不编造图元坐标；
   - 分析只读取工程临时副本，不修改用户工程。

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
- `dfm_basic`：基础 DFM 检查（线宽上下限、测试点直径、焊盘/走线/圆弧/过孔到板边净距、过孔环宽与钻孔孔径、PTH 通孔焊盘环宽（含槽孔与 NPTH 排除））。

每条风险包含坐标、等级、原因、工程建议、修改代价、依据标签（【硬规则】/【AI推理】）和不确定性说明。规则冲突会显式列出，不自动取舍。

### AI 实时分析

- GUI“AI 实时分析”页签：阶段进度（加载工程 → 读取快照 → 固定规则筛查 → AI 解读）+ 流式输出风险解读与工程建议；
- 支持追问（结合上一轮解读上下文）与随时停止；
- 设置中可切换模型服务预设（DeepSeek / 通义千问 / OpenAI / Ollama 本地 / 自定义）并“测试模型连接”；本地 Ollama 无需 API Key。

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
│  ├─ demo_fct.ps1             # 四层 FCT 组合改版演示
│  ├─ demo_execution.ps1
│  ├─ risk_demo.ps1             # 风险评估演示（默认读取 sample/）
│  └─ self_check.ps1
├─ sample/
│  ├─ gsm_harmonic_fixture/      # 可复现的 2 层 GSM 谐波测试工装板
│  └─ fct_rf_probe_fixture_4l/   # 可复现的 4 层 FCT 射频探针工装板
├─ examples/                     # 独立示例脚本（默认读取 sample/）
│  ├─ load_example.py            # 只读加载并输出结构化 JSON
│  ├─ parse_intent_example.py    # 自然语言指令解析
│  └─ execution_demo.py          # 四类动作执行链演示
├─ config/
│  ├─ app.yaml
│  ├─ board_profile.yaml
│  ├─ board_profiles/            # 按工程名匹配的板级 profile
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
3. 打开“设置”，选择模型预设（DeepSeek / 通义千问 / OpenAI / Ollama 本地）并点击“测试模型连接”；
4. 切换到“AI 实时分析”页签，点击“开始 AI 实时分析”，流式查看 AI 风险解读，可在下方输入追问或点击“停止”；
5. 输入自然语言改版需求，点击“开始 AI 改版评估”；
6. 查看变更清单，打开 HTML 报告或新版 `.eprj3`，导出变更记录或风险 CSV。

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

四层 FCT 射频探针工装样例（推荐用于比赛验收）：

```powershell
python -m rf_fixture_agent --root . build-fct-demo --output sample --overwrite
python -m rf_fixture_agent --root . demo-fct
```

也可以直接运行 `scripts/demo_fct.ps1`（会依次执行单元测试、doctor、样例构建和组合改版）。

`demo-fct` 会构建 `sample/fct_rf_probe_fixture_4l/fct_rf_probe_fixture_4l.eprj3`，并用一条组合指令一次完成：RF_TX 线宽 8→14 mil、新增 TP4 测试点、增加 `ISO_RF_TX_VBAT` 隔离地铜皮、J1 向板内平移 2 mm。工程名匹配 `config/board_profiles/fct_rf_probe_fixture_4l.yaml` 时，CLI 自动选择该板级 profile，不影响默认的 2 层 GSM 样例。

组合指令原文：

```text
把 RF_TX 顶层走线宽度从 8 mil 改成 14 mil；
在 TP1 右侧 2 mm 处新增一个直径 1.5 mm 的 RF_TX 测试点，放到顶层；
在 RF_TX 和 VBAT 的平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5；
将 J1 向板内平移 2 mm，保持现有简单直线连接。
```

说明：`ISO_RF_TX_VBAT` 的请求优先级为 5；嘉立创 EDA 会按同层现有覆铜数量重排优先级，本样例实际生效值为 2（置底），报告同时保留请求值与实际值，不伪造 EDA 行为。

### 5.7 AI 实时分析与模型测试

```powershell
# 测试模型连接（读取环境变量或 config/llm.yaml）
python -m rf_fixture_agent --root . ai-check

# 流式 AI 风险解读，每行一个 JSON 事件
python -m rf_fixture_agent --root . ai-analyze `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3

# 追问（中文问题建议用 UTF-8 文件，避免 Windows 命令行码页问题）
python -m rf_fixture_agent --root . ai-analyze `
  --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3 `
  --question-file question.txt --previous-file previous.txt
```

事件类型：`stage`（阶段与进度）、`meta`（模型与规则摘要）、`delta`（流式文本）、`done`（最终文本与耗时）、`error`（错误码与提示）。

启用方式：GUI 设置中启用并配置模型；或设置 `RF_FIXTURE_AGENT_LLM_ENABLED=1`、`RF_FIXTURE_AGENT_LLM_BASE_URL`、`RF_FIXTURE_AGENT_LLM_MODEL`、`OPENAI_API_KEY`（本地 Ollama 可不填 Key）。详细配置与交付说明见 [docs/delivery.md](docs/delivery.md)。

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

脚本会清理旧产物、生成图标（如缺失）、按 `packaging/version_*.txt` 写入版本信息，并产出：

```text
dist\RFFixtureAgent\RFFixtureAgent.exe          # 无控制台 GUI
dist\RFFixtureAgent\rf-fixture-agent-cli.exe    # 核心 CLI，GUI 子进程调用
dist\RFFixtureAgent\sample\                     # 演示工程
dist\RFFixtureAgent\config\                     # 含 llm_presets.json 模型预设
```

两个 exe 都是自包含的，目标机器不需要安装 Python。GUI 与 CLI 必须放在同一目录，才能保持“GUI 只调用本地 CLI”的架构。

安装程序由同一次 `build.bat` 自动构建（使用 `packaging/installer_app.py`，不依赖 Inno Setup / NSIS）：

```text
dist\installer\RFFixtureAgent-Setup-0.2.0.exe
```

安装程序按当前用户安装到 `%LOCALAPPDATA%\Programs\RFFixtureAgent`，创建开始菜单与可选桌面快捷方式，注册卸载项并复制 `uninstall.exe`；支持 `--silent` 静默安装与 `--uninstall --silent` 静默卸载。完整交付说明见 [docs/delivery.md](docs/delivery.md)。

## 9. 测试与复现

```powershell
$env:PYTHONPATH = "src"
python -X utf8 -m pytest -q
```

当前本机验证结果：`295 passed, 4 skipped, 2 xfailed`（4 项 skipped 为 3 项真实 CLI 集成测试 + 1 项仅 Python 3.10 下执行的语法兼容检查；2 项 xfailed 为 D-18 静态检查基线，由 `tests/test_l0_static.py` 显式追踪）；真实 CLI 集成测试 `3 passed`（含四层 FCT 组合改版，本机实测约 26 秒；耗时随 `lceda-pro` 启动与 CPU 争用波动）。新增覆盖：AI 流式客户端（本地回环 HTTP/SSE 与错误映射）、`ai-analyze` NDJSON 端到端、GUI AI 面板事件与预设联动、安装器核心逻辑（复制/快捷方式/注册表/卸载）、真实工程兼容（板框路径命令字符、`ARC` 词法、矩形路径 y 上边语义、旧版文档格式校验容忍、回流规则文案）、DFM 扩展（走线/过孔/焊盘板边净距、过孔钻孔、PTH 环宽与槽孔方向、隔离覆铜上边语义、矩形/旋转焊盘真实轴向边距）、射频网络命名正则（不再把 UART/CAN 的 TX/RX 当射频网）、ELLIPSE 焊盘 mm/mil 混用修复、VSS 地网、端口仅认 RF 网络 J 焊盘与连接器（排除 SMA 二极管封装）、探针仅评估 RF/声明测试点、无板框不合成板边、profile exclude_roles、默认 profile 隔离、EDA 超时自动重试（含 `parse`/加载器）、槽孔 OVAL 焊盘单位修复、DFM 1 µm 容差与无网络安装孔跳过、过孔环宽聚合、跨版本 PCB 只读宽容、第三方生成文件只读 schema 容差。

详细复现步骤见 [docs/test-reproduce.md](docs/test-reproduce.md)，GUI 使用说明见 [docs/gui.md](docs/gui.md)，开发提交计划见 [docs/development-plan.md](docs/development-plan.md)，视频演示流程见 [docs/video-demo.md](docs/video-demo.md)。

四层 FCT 射频探针工装样例的完整需求规格（叠层、网络、坐标、预埋风险、自然语言指令和复现命令）见 [docs/sample-project-requirements.md](docs/sample-project-requirements.md)；该样例以 `.eprj3` 为唯一工程真源，不依赖 HFSS/ADS/TDR。

真实 CLI 集成测试：

```powershell
$env:RF_FIXTURE_AGENT_RUN_CLI_TESTS = "1"
python -X utf8 -m pytest -q tests\test_loader.py::test_real_cli_loads_demo_project tests\test_execution.py::test_real_cli_executes_three_actions_with_readback
python -X utf8 -m pytest -q tests\test_fct_probe_fixture.py::test_real_cli_fct_combined_revision
```

没有 `lceda-pro` 的环境会自动跳过真实 CLI 测试，这不代表代码失败。

以上测试只依赖 `.eprj3`、示例工程和本机 `lceda-pro`，不需要 HFSS/ADS/CST/TDR 等外部软件或仪器。

## 9.1 真实开源工程验证

用 Apache-2.0 开源项目 [`Enter-tainer/gps_tracker`](https://github.com/Enter-tainer/gps_tracker)（4 层 nRF52840 GPS 追踪器，EasyEDA Pro 4.1.105 保存）做了端到端实测：`parse`（262 层 / 4 铜层 / 26 网络 / 35 器件 / 148 焊盘 / 376 段走线 / 72 过孔）、`risk`、`analyze`、`run`（真实改版 GPS_TX 10→9 mil：4 条走线、回读 pass、DRC 0→0、原工程哈希不变）与 GUI 预览全部通过。验证中发现并修复了两个真实兼容性问题：板框折线路径含 `"L"` 命令字符导致坐标错位（曾产生 144 条虚假 DFM CRITICAL）、旧版 EDA 保存的原理图 schema 漂移阻断加载（现仅对 PCB 文档做硬校验，非 PCB 文档问题记录为容忍告警）；同时修正了回流过孔规则的一处误导文案。完整记录、截图与报告见 [docs/real-project-validation.md](docs/real-project-validation.md)。

### 9.2 多工程 DFM 专项验证（第二轮）

又选取了 Apache-2.0 仓库 [`easyeda/easyeda-viewer`](https://github.com/easyeda/easyeda-viewer) 的 3 个真实板工程（官方 `samples`）：RA6E2（2 层 53.34×22.86 mm 开发板）、H610 电脑主板（6 层 179.95×224.87 mm，1046 网络 / 6529 焊盘 / 32427 段走线 / 6646 过孔）、X86-PC 主板（4 层 179.95×224.87 mm，1103 网络 / 6521 焊盘 / 37303 段走线 / 4542 过孔），以及 EasyEDA 官方 4 层 96.52×49.53 mm 示例板。结果与修复见 [docs/real-project-validation-round2.md](docs/real-project-validation-round2.md)，摘要：

- 修复矩形路径 `R` 的 y 语义（y 是上边、矩形向 y−h 延伸）：RA6E2 板框/铺铜此前整体下移两倍板高，产生 174 条虚假 DFM CRITICAL，修复后真实 `risk` 为 0 条；
- 修复含 `ARC` 命令的折线路径词法解析：X86-PC 板框曾被算成 398×404 mm（实为 179.95×224.87 mm），相关离板误报归零；
- 大工程健壮性：PCB 索引等待由固定 30 s 改为 120 s 预算（H610 约 34 s 才完成索引）、快照超过 CLI 8 MB 返回上限时改走编辑器文件 API 落盘（H610 快照 50 MB、X86-PC 29 MB）、`test_port_isolation` 由 O(P²·N) 优化为网络索引 + 空间网格 + 网络对缓存（H610 从 >60 s 超时降到 2.4 s）；
- 补齐漏掉的 DFM 检查：走线/圆弧/过孔到板边净距（原先只查焊盘）、最小过孔钻孔（默认 0.20 mm）、PTH 通孔焊盘环宽（默认 0.10 mm，支持槽孔方向判定并排除 NPTH 安装孔）；线宽/孔类发现按宽度或类别聚合，避免高密度板刷屏；
- 修正 `add_isolation_copper` 的 y 坐标偏移（原先按底边生成，实际铜皮整体下偏一个铜皮宽度）并同步校验器与测试。
- 实测 DFM 结果：RA6E2 0 条；H610 3 条聚合发现（1177 条 3.5 mil 细线、11 个槽孔/通孔焊盘环宽不足（最差 −0.622 mm）、16 个 0.15 mm 微孔钻孔）；X86-PC 与官方 4 层板结果见验证文档；板边净距在上述四块板上均满足 0.30 mm 默认阈值。

### 9.3 通用数字板与图形铜箔边界（第三轮）

选取 MIT 许可的真实完整硬件项目 [`lizhixiaowangzi-ops/iso-can-f072`](https://github.com/lizhixiaowangzi-ops/iso-can-f072)（STM32F072 USB 转隔离 CAN 模块，2 层 59.945×29.0 mm），以及 [`daiz95526-lang/rei-00-pcb-art`](https://github.com/daiz95526-lang/rei-00-pcb-art) 的 REI-00 艺术板（65×95 mm，铜箔为 `IMAGE` 图形图元），详见 [docs/real-project-validation-round3.md](docs/real-project-validation-round3.md)。要点：

- ISO CAN F072：`parse` 得到 54 器件 / 194 焊盘 / 323 走线 / 45 过孔，与项目自带 `docs/verification/pcb-native.json` 的独立清点完全一致；`risk` 修复前 12 条（9 CRITICAL）全部是误报，修复后 **0 条**、数据完整；
- 修复两个真实误报来源：① 默认 `rf_regex` 去掉 `^TX|^RX`（UART/CAN/LED 的 `RXD/TXD/RX_A/TX_A` 等不再被当射频网；H610 风险数由 412 降为 410，DFM 3 条不变）；② `dfm_basic` 焊盘到板边净距改为按 `width/height` 与旋转计算真实轴向延伸（长条焊盘不再把 1.02 mm 真实净距算成 0.25 mm）；
- REI-00 艺术板：板框 65.0×95.0 mm 正确；因铜箔是位图图元，快照如实给出 0 网络/0 焊盘并标记 `MISSING_NETS`/`MISSING_PADS`/`MISSING_GROUND_NET`（`data_complete=false`），不会误报"无风险"。

### 9.4 开源完整产品板与 CBB 复用模块（第四轮）

用 [`MisingSnow/open-pcb-projects`](https://github.com/MisingSnow/open-pcb-projects) 的三块完整开源板（CyberCard NFC、ESP32-S3 扩展底板、HNU NFC 艺术卡）和 [`darwinstudio/lceda-pro-modules`](https://github.com/darwinstudio/lceda-pro-modules) 的 11 个 CBB 复用模块继续验证，详见 [docs/real-project-validation-round4.md](docs/real-project-validation-round4.md)。要点：

- 三块板的解析板框与 README/工程验收记录完全一致（88.9×50.8、98.5×74.0、85.6×54.0 mm；HNU 的 28 焊盘 / 9 网络 / 2 个 0.30 mm 钻孔 / 0.274 mm 环宽与项目自带 Gerbonara 回读一致）；修复后 `risk` 均为 **0 条、数据完整**；
- 修复 8 类真实问题：① EDA 对 ELLIPSE 焊盘宽度返回 mm、高度返回 mil（ESP32-S3 曾误报 85 个通孔环宽负值 CRITICAL）；② 地网增加 `VSS`（CyberCard 不再被标成缺地网）；③ 通用板 `J*` 焊盘仅 RF 网络才算端口；④ `SMA` 封装需排除 DO-214 二极管（H610 最终仅剩 3 条真实 DFM）；⑤ 探针规则仅评估 RF 网络或 profile 声明的测试点；⑥ 无板框工程不再拿焊盘外框当板边（11 个 CBB 模块从数十条虚假 CRITICAL 归零，并如实报 `MISSING_BOARD_OUTLINE`）；⑦ 板级 profile 支持 `exclude_roles`（HNU 的 NFC 线圈 `ANT` 可排除 rf，带 profile 为 0 条）；⑧ 默认 GSM 夹具 profile 不再套用到无关工程；
- 健壮性：EDA 偶发卡顿时只读分析自动换新会话重试一次，关闭失败时 `session abort` 兜底；H610 在 300 s 超时后重试成功并输出 3 条真实 DFM。

### 9.5 大型多层板、AI 开源板与跨版本工程（第五轮）

用 EthBridge（GPL-3.0，4 层，PCB 为 EasyEDA 3.2.184 保存）、OpenEMG V1.0B（MIT，4 层肌电板）、easyboard ×2（Apache-2.0，AI 生成板）、USB-Hub-2.0、Volti、Proxmark3 SI3（6 层、16,718 段走线、951 过孔，PCB 为 4.1.123 保存）继续验证，详见 [docs/real-project-validation-round5.md](docs/real-project-validation-round5.md)。要点：

- 修复 6 类问题：① 槽孔 **OVAL 焊盘**同样存在 mm/mil 单位错位（USB-Hub 8 个、OpenEMG 4 个假环宽 CRITICAL），单位修复推广到所有带孔焊盘并要求还原后长宽比 ≤ 10:1；② 无网络安装孔（EthBridge 4 个、X86-PC 9 个）不再套用环宽规则；③ DFM 阈值比较加 1 µm 容差（EthBridge 9 条 0.2997–0.3 mm 板边线不再误报）；④ 过孔环宽改为整板聚合（Proxmark3 709→36 条）；⑤ 只读 `parse/analyze` 对与当前 CLI 编辑器版本不一致的 PCB 文档容忍并记录告警（EthBridge 3.2.184、Proxmark3 4.1.123），版本一致仍严格拦截；⑥ `parse` 也加入 EDA 超时重试；
- 修复后：EthBridge 2→0 条、USB-Hub 8 环宽→0 条、OpenEMG 11→10 条（余 10 条为真实规则输出：`RF1` IPEX 天线 6 mil≈73.3 Ω、8 条测试点避让、1 条地回流）、easyboard ×2 与 Volti 0 条；回归 X86-PC 5→4 条、H610 仍 3 条（均为真实 DFM）。

### 9.6 真实产品板、核心板与第三方生成文件（第六轮）

用 ESP32-S31 掌机（CERN-OHL-P-2.0）、NUCLEO-G474RE 双通道 DAQ 扩展板、ESP32 音乐播放机、DupontZero ESP32/STM32 核心板、agent-eda-flow 四组改版样板、CircuitPulse 六个案例共 15 个新工程继续验证，详见 [docs/real-project-validation-round6.md](docs/real-project-validation-round6.md)。要点：

- 真实硬件板零误报：NUCLEO DAQ（14 网络/81 焊盘/133 过孔）与 ESP32 音乐播放机（51 网络/274 焊盘/1017 走线）均为 **0 条、数据完整**；
- 修复 1 类不一致：只读 `parse` 对第三方工具生成的 PCB（缺 `SCHEMA_REQUIRED` 字段、`REF_DANGLING` 引用）硬失败而 `risk` 能通过 → 只读路径对白名单错误码容忍并记录告警，其他错误码与写入路径仍严格；
- 开放问题 1 个：第三方生成工程的焊盘 `relativeAngle` 不被运行时消费（EDA 保存的工程正常），影响板边净距数值精度（−0.58 vs −0.28 mm）而非越界判定；
- 行为证实正确：空 PCB 存根如实报 5 个数据缺口、仅原理图工程清晰报 `missing_pcb_index`、故意故障板 vs 修复板的地回流发现 2 CRITICAL vs 1 MEDIUM 区分明确。

## 10. 安全与边界

- 原始工程只读；所有修改在 `runs/<run_id>/work/` 副本中进行。
- 修改前执行格式校验、参数校验、板框/叠层/网络预检。
- 修改后关闭并重新打开工程，重新提取快照；变更记录来自真实差分。
- DRC 前后对比，新增违规超过容差则拒绝发布。
- 能力范围限定为射频 FCT 工装探针板的受控改版，不承诺任意复杂 PCB 全自动改版。
- 不包含场求解、S 参数、热分析或器件非线性模型；这些仿真/实测属于后续落地验证环节，不在本工具交付范围，也不要求使用者具备相关软件或仪器。
- 当前验证方式：仅依靠嘉立创 EDA 读取工程、11 条固定规则校验和人工核验改版结果；不依赖外部射频仿真软件或仪器。
- 丝印、阻焊开窗、禁布区与探针压力等制造细节为人工核验项，不在 11 条固定规则的自动检测范围内；工具不会输出“已自动检测丝印”的结论。
- AI 实时分析只读取工程临时副本，不修改用户工程；模型未配置、失败或超时不影响固定规则结果，界面给出明确错误提示。
- AI 提示词只提供真实几何摘要与固定规则结果，明确禁止编造对象或坐标；AI 结论标注【AI推理】，固定规则始终是主评估。
- API Key 仅通过环境变量传给 CLI 子进程，不出现在命令行参数中；默认不落盘，用户显式勾选后才写入本机设置文件。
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
