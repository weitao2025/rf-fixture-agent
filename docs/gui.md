# 桌面 GUI 使用说明

## 1. 定位

本项目是**外部独立桌面应用套件**，不是嘉立创 EDA 插件。系统分为两层：

1. `rf_fixture_agent`：纯 Python CLI 核心，负责 `.eprj3` 加载、自然语言意图解析、四类受控改版、回读校验、射频规则评估和 HTML 报告。
2. `rf_fixture_gui`：PySide6 外壳，负责文件选择、需求输入、预览、运行进度、日志和结果展示。

GUI **不解析 PCB、不实现规则、不直接操作 EDA**。所有工程操作都以子进程方式调用 CLI，EDA 只作为外部工程读写引擎。

## 2. 目录结构

```text
project_root/
├─ src/
│  ├─ rf_fixture_agent/          # CLI 核心包
│  │  ├─ cli.py
│  │  ├─ orchestrator.py
│  │  ├─ loader/                 # .eprj3 加载与快照
│  │  ├─ intent/                 # 自然语言意图解析
│  │  ├─ actions/                # 四类动作规划
│  │  ├─ execution/              # 逐动作执行与回读校验
│  │  ├─ assess/                 # 射频规则与 LLM 辅助
│  │  └─ report/                 # HTML 报告
│  └─ rf_fixture_gui/            # PySide6 GUI
│     ├─ main.py                 # 主窗口
│     ├─ dialogs.py              # 设置面板
│     ├─ cli_bridge.py           # CLI 子进程封装
│     ├─ worker.py               # QThread 后台任务
│     ├─ view_models.py          # 表格/摘要视图数据
│     ├─ settings.py             # GUI 设置持久化
│     └─ paths.py                # 打包/开发路径
├─ scripts/
│  ├─ extract_snapshot.js        # CLI 调用的 EDA 快照桥接脚本
│  ├─ apply_action.js            # CLI 调用的改版动作桥接脚本
│  ├─ demo.ps1
│  ├─ demo_execution.ps1
│  └─ self_check.ps1
├─ js/                           # 兼容旧目录，保留同名桥接脚本
├─ config/
├─ sample/
├─ tests/
├─ docs/gui.md                   # 本文件
├─ requirements.txt              # CLI 依赖
├─ requirements-gui.txt          # GUI/打包依赖
├─ run_gui.py                    # 开发期 GUI 入口
└─ build.bat                     # PyInstaller 打包脚本
```

`scripts/` 是当前默认桥接脚本目录；`js/` 保留同名脚本用于兼容旧版本。设置面板可以指向其他包含同名脚本的目录，通过 `RF_FIXTURE_AGENT_JS_DIR` 环境变量传给 CLI。

## 3. 安装与启动

要求：Windows 10/11、Python 3.10+、嘉立创 EDA Pro CLI（`lceda-pro`）可用。

```powershell
cd <project_root>
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-gui.txt

$env:PYTHONPATH = "src"
python run_gui.py
```

等价入口：

```powershell
python -m rf_fixture_gui
```

首次使用建议先在命令行确认 CLI：

```powershell
$env:PYTHONPATH = "src"
python -m rf_fixture_agent --root . doctor
```

## 4. 界面操作流程

1. **工程选择区**：点击“浏览 .eprj3”选择工程，或点击“加载 GSM 谐波示例工程”。
2. **工程预览**：GUI 会自动调用 `parse` 读取叠层、网络和图元统计，再调用 `risk --no-llm` 做改版前风险预扫描。风险表按严重程度排序，显示风险坐标、规则、原因和工程建议。
3. **AI 实时分析**：切换到“AI 实时分析”页签，点击“开始 AI 实时分析”。GUI 通过 `ai-analyze` 子进程逐行读取 NDJSON 事件，实时更新阶段进度（加载工程 → 读取快照 → 固定规则筛查 → AI 解读）并流式追加模型输出；可在追问框输入问题，或点击“停止”取消。未启用模型时会提示先到设置中配置。
4. **需求输入区**：输入自然语言指令，例如：
   - `在 J1 的 GSM_TX 网络附近、连接器右侧 4 mm 处新增一个直径 2 mm 的测试点，放到顶层。`
   - `把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。`
   - `在 GSM_TX 和 VBAT 平行段之间增加一块宽度 3 mm 的 GND 隔离铜皮，放在顶层，优先级 5。`
   - `将 J1 向板内平移 2 mm，保持现有简单直线连接。`
5. **运行控制**：点击“开始 AI 改版评估”。界面会实时显示 CLI 标准输出和错误输出，进度条显示阶段状态；可勾选“仅预检”验证参数而不写工程。
6. **结果展示**：
   - 变更清单：显示变更位置、变更内容、是否合规（基于 CLI 回读校验和 DRC 对比）。
   - “打开 HTML 风险报告”：打开本次运行生成的 `report.html`。
   - “打开新版 .eprj3”：打开输出工程副本。
   - “导出变更记录”：将 `change_log.json` 另存为指定路径。
   - “导出风险 CSV”：通过 CLI `export-risk-csv` 把当前风险结果导出为 UTF-8 BOM CSV，Excel 直接打开中文不乱码。

## 5. 设置面板

点击右上角“设置”可配置：

- **lceda-pro 路径**：可执行文件的绝对路径；留空时由 CLI 使用 `config/app.yaml` 或系统 PATH。
- **桥接 JS 目录**：必须包含 `extract_snapshot.js` 和 `apply_action.js`；默认是项目 `scripts/`（兼容 `js/`）。
- **模型服务预设**：DeepSeek / 通义千问（DashScope 兼容模式）/ OpenAI / Ollama 本地 / 自定义（OpenAI 兼容）。选择预设会自动填入 Base URL 与模型名，可再手工修改。
- **测试模型连接**：调用 `ai-check` 发起一次最小请求，显示模型、Base URL、延迟与回复；失败显示 401/404/超时等友好错误。
- **大模型参数**：启用/关闭、Base URL、模型名、API Key、请求超时；本地 Ollama 无需 API Key。
- **API Key 保存**：默认不落盘；勾选后保存到本机设置文件，仍会以环境变量方式传给子进程，不出现在命令行参数中。

设置文件位置（开发和打包版本都使用当前用户的本地目录）：

```text
%LOCALAPPDATA%\RFFixtureAgent\gui_settings.json
```

## 6. CLI 封装与错误映射

`rf_fixture_gui/cli_bridge.py` 的关键函数：

| 函数 | CLI 命令 | 用途 |
| --- | --- | --- |
| `doctor()` | `python -m rf_fixture_agent ... doctor` | 检查 EDA CLI 桥接 |
| `parse_project()` | `... parse --project ... --output ...` | 读取工程快照 |
| `risk_scan()` | `... risk --project ... --output ...` | 改版前风险预扫描 |
| `run_revision()` | `... run --project ... --instruction ...` | 执行自然语言改版 |
| `ai_analyze()` | `... ai-analyze --project ... [--question-file ...] [--previous-file ...]` | 流式 AI 风险解读/追问（NDJSON 逐行事件） |
| `run_ndjson()` | 通用 NDJSON 子进程读取 | 逐行解析 JSON 事件并回调 UI，非 JSON 行按日志输出 |
| `ai_check()` | `... ai-check` | 测试模型配置与连接 |

GUI 捕获标准输出并以 `QThread` 信号回传；CLI 返回的 `status/error.code/error.message` 会显示在日志和弹窗中。

GUI 实际执行改版时使用 UTF-8 `--instruction-file` 传递自然语言文本，避免 Windows 子进程命令行代码页导致中文指令变成问号。

常见错误：

| 错误码/场景 | 界面提示 |
| --- | --- |
| `CLI_UNAVAILABLE` / `CLI_PATH_INVALID` | 检查 lceda-pro 路径、PATH 和设置面板 |
| `JS_DIR_INVALID` | 检查桥接 JS 目录及两个脚本是否存在 |
| `PROJECT_NOT_FOUND` / `PROJECT_INVALID` | 检查 .eprj3 路径、工程完整性、读取权限 |
| `PARAM_INVALID` / `PRECHECK_FAILED` | 指令参数不完整或危险，查看日志与追问 |
| `CLI_TIMEOUT` | 检查 EDA 是否卡住、工程是否被其他进程占用 |
| `CLI_COMPONENT_MISSING` | 打包目录缺少 `rf-fixture-agent-cli.exe` |

## 7. 打包为 Windows 独立 exe

```bat
build.bat
```

脚本会创建 `.venv-gui`、安装依赖，然后生成：

```text
dist\RFFixtureAgent\RFFixtureAgent.exe          # GUI（无控制台窗口）
dist\RFFixtureAgent\rf-fixture-agent-cli.exe    # 核心 CLI（GUI 子进程调用）
dist\RFFixtureAgent\README.md
dist\RFFixtureAgent\gui-usage.md
dist\RFFixtureAgent\sample\
```

GUI 是独立 exe，但为了保持“GUI 只调用 CLI 核心”的架构，发布目录同时携带 CLI exe；两个 exe 都是自包含的，不需要用户安装 Python。若只发布 GUI 单文件，必须确保 `rf-fixture-agent-cli.exe` 与其同目录，否则 GUI 会提示 `CLI_COMPONENT_MISSING`。

## 8. 测试

```powershell
$env:PYTHONPATH = "src"
python -X utf8 -m pytest -q tests\test_gui_cli_bridge.py
```

无显示器环境可做离屏冒烟测试：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:PYTHONPATH = "src"
python -X utf8 -c "from PySide6.QtWidgets import QApplication; from rf_fixture_gui.main import MainWindow; app=QApplication([]); window=MainWindow(); print(window.windowTitle()); window.close()"
```

## 9. 边界

GUI 只是外壳，不会绕过核心 CLI 的安全门禁。所有修改都在 `runs/<run_id>/work/` 副本中进行；原始 `.eprj3` 不被修改。规则评估是前置设计自查，不能替代 HFSS/ADS/CST 仿真或实验室实测；仿真/实测属于后续落地验证，不属于当前交付范围，也不是运行前提。
