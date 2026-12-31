# 交付说明（v0.2.0）

本文面向交付验收与最终用户，说明如何安装、配置 AI 实时分析、验证交付物，以及已知边界。

## 1. 交付物清单

| 交付物 | 路径 | 说明 |
| --- | --- | --- |
| 便携版目录 | `dist/RFFixtureAgent/` | 解压即用：GUI `RFFixtureAgent.exe` + 核心 CLI `rf-fixture-agent-cli.exe` + 配置/桥接脚本/示例工程/图标 |
| Windows 安装程序 | `dist/installer/RFFixtureAgent-Setup-0.2.0.exe` | 自包含安装向导：按用户安装、开始菜单/桌面快捷方式、卸载项与 `uninstall.exe` |
| 源代码 | 仓库根目录 | `src/`、`scripts/`、`config/`、`tests/`、`packaging/` |

便携版与安装包内容一致；GUI 与 CLI 必须保持在同一目录（GUI 只通过子进程调用 CLI）。

## 2. 运行环境

- Windows 10 / 11 x64
- 嘉立创 EDA Pro 4.1.128 或兼容版本，且 `lceda-pro` 在 PATH 中（或在设置/`config/app.yaml` 指定绝对路径）
- 大模型服务（三选一）：
  - 云端 OpenAI 兼容 API：DeepSeek / 通义千问（DashScope 兼容模式）/ OpenAI 等；
  - 本地 OpenAI 兼容服务：Ollama（默认 `http://127.0.0.1:11434/v1`，无需 API Key）；
  - 任意自建 OpenAI 兼容网关。
- 目标机器无需安装 Python（两个 exe 均为自包含）。

## 3. 安装与启动

### 3.1 安装程序

双击 `RFFixtureAgent-Setup-0.2.0.exe`，按向导选择安装目录（默认
`%LOCALAPPDATA%\Programs\RFFixtureAgent`，当前用户安装，不需要管理员权限），可勾选“创建桌面快捷方式”和“安装完成后启动应用”。安装完成后可在开始菜单或桌面启动。

静默安装与卸载（适合批量部署）：

```powershell
RFFixtureAgent-Setup-0.2.0.exe --silent [--dir D:\Apps\RFFixtureAgent] [--no-desktop] [--log install.json]
& "$env:LOCALAPPDATA\Programs\RFFixtureAgent\uninstall.exe" --uninstall --silent [--remove-user-data]
```

安装程序会把自身复制为 `<安装目录>\uninstall.exe`，并在
`HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\RFFixtureAgent` 注册卸载项，可在 Windows“应用和功能”中卸载。卸载默认保留
`%LOCALAPPDATA%\RFFixtureAgent` 下的用户设置与运行记录，勾选“同时删除用户设置与历史运行记录”或追加 `--remove-user-data` 才会清理。

### 3.2 便携版

直接把 `dist/RFFixtureAgent/` 整个目录拷贝到目标机器，双击 `RFFixtureAgent.exe` 即可。

首次启动会把 `config/`、`scripts/`、`js/`、`sample/` 复制到
`%LOCALAPPDATA%\RFFixtureAgent\runtime\` 作为可写运行目录；GUI 设置保存在
`%LOCALAPPDATA%\RFFixtureAgent\gui_settings.json`。

### 3.3 CLI 验证

```powershell
dist\RFFixtureAgent\rf-fixture-agent-cli.exe --help
dist\RFFixtureAgent\rf-fixture-agent-cli.exe doctor
```

`doctor` 返回 `connected: true` 表示 EDA 桥接正常。

## 4. 配置 AI 模型

1. 打开 GUI → “设置” → “AI 大模型（实时风险解读）” → 勾选启用。
2. 在“模型服务预设”中选择服务商，自动填入 Base URL 与模型名，也可手工修改：

| 预设 | Base URL | 默认模型 | API Key |
| --- | --- | --- | --- |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` | 需要 |
| 通义千问（DashScope 兼容模式） | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` | 需要 |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` | 需要 |
| Ollama（本地） | `http://127.0.0.1:11434/v1` | `qwen2.5:7b` | 不需要 |
| 自定义（OpenAI 兼容） | 自行填写 | 自行填写 | 默认需要 |

3. 点击“测试模型连接”，成功会显示模型、Base URL、延迟与简短回复；失败会显示友好错误（401/404/超时等）。
4. API Key 默认不落盘；如勾选“将 API Key 保存到本机设置文件”，只写入本机用户设置文件。
   无论是否保存，API Key 都通过环境变量 `OPENAI_API_KEY` 传给 CLI 子进程，不出现在命令行参数中。

环境变量覆盖（CLI/自动化场景）：

| 变量 | 作用 |
| --- | --- |
| `RF_FIXTURE_AGENT_LLM_ENABLED` | `1` 启用，`0` 关闭 |
| `RF_FIXTURE_AGENT_LLM_BASE_URL` | 模型服务 Base URL |
| `RF_FIXTURE_AGENT_LLM_MODEL` | 模型名称 |
| `RF_FIXTURE_AGENT_LLM_TIMEOUT_S` | 请求超时（秒） |
| `OPENAI_API_KEY` | API Key（本地 Ollama 可留空） |

## 5. AI 实时分析

### 5.1 GUI 操作

1. 选择 `.eprj3` 工程并等待工程预览完成。
2. 切换到“3. 工程预览与改版前风险预扫描”中的“AI 实时分析”页签。
3. 点击“开始 AI 实时分析”：
   - 阶段进度条依次显示：加载工程 → 读取快照（只读副本） → 11 条固定规则筛查 → AI 实时解读；
   - 模型输出以流式方式逐字/逐段出现在文本框，无需等待整段生成完成；
   - 顶部显示模型、固定规则发现数量与最高等级。
4. 在追问输入框输入问题并点击“发送追问”，会结合本次 AI 解读上下文继续回答。
5. 运行中可点击“停止”，会终止 CLI 子进程并保留已输出内容。

### 5.2 设计约束（不会因为接入 AI 而改变）

- 固定规则引擎始终是主评估，AI 只做辅助解读，不修改/覆盖/删除规则结果；
- AI 只能引用几何摘要中真实存在的网络、坐标与图元 ID，提示词明确禁止编造；
- 报告与界面保留“不等同 SI/PI 仿真、不替代 HFSS/ADS/CST 或实测”的免责声明；
- 分析原始工程时使用只读临时副本，不修改用户工程；
- 大模型失败/超时/未配置时不影响固定规则结果，界面给出明确错误提示。

### 5.3 CLI（NDJSON 流）

```powershell
# 测试模型连接
python -m rf_fixture_agent --root . ai-check

# 流式 AI 解读（每行一个 JSON 事件）
python -m rf_fixture_agent --root . ai-analyze --project sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3

# 追问（--question-file 为 UTF-8 文件，避免 Windows 命令行中文码页问题）
python -m rf_fixture_agent --root . ai-analyze --project ... --question-file question.txt --previous-file previous.txt
```

事件类型：`stage`（阶段/进度）、`meta`（模型与规则摘要）、`delta`（流式文本块）、`done`（最终文本与耗时）、`error`（错误码与提示）。

## 6. 重建与打包

```powershell
# 一次构建便携版 + 安装程序（推荐）
cmd /c build.bat
```

`build.bat` 依次完成：环境检查 → 生成图标（如缺失）→ 构建 `rf-fixture-agent-cli.exe` → 构建
`RFFixtureAgent.exe` → 复制文档/配置/示例 → 用 `packaging/installer_app.py` 构建自包含安装程序
`dist\installer\RFFixtureAgent-Setup-0.2.0.exe`。安装程序通过 `--add-data` 内嵌整个便携包，不依赖 Inno Setup / NSIS。

应用图标由 `python scripts/make_icon.py` 生成到 `assets/app.ico`；版本资源位于
`packaging/version_cli.txt`、`version_gui.txt`、`version_setup.txt`（版本号同时写在
`pyproject.toml` 与 `__init__.py`，升级时需同步修改 `build.bat` 的 `APP_VERSION`）。

## 7. 验收清单

- [ ] `pytest -q` 通过（单元测试 + 本轮新增 AI 流式/GUI 测试）。
- [ ] 便携版 `RFFixtureAgent.exe` 双击可启动，界面含“AI 实时分析”页签。
- [ ] `rf-fixture-agent-cli.exe --help` 含 `ai-analyze`、`ai-check`、`demo-fct`；在任意目录执行 `doctor` 正常。
- [ ] 设置中选择预设并“测试模型连接”成功；未配置模型时“开始 AI 实时分析”给出清晰提示。
- [ ] 选择示例工程，AI 实时分析可流式输出并支持追问与停止。
- [ ] 安装程序可完成安装、创建快捷方式、卸载。

## 8. 已知限制

- 当前仅支持四类受控改版动作；AI 实时分析只做解读与追问，不自动执行改版。
- 不包含场求解、S 参数、热分析；仿真与 TDR 实测属于后续落地验证环节。
- 丝印、阻焊开窗、禁布区与探针压力等制造细节需人工核验。
- 静态检查基线（ruff/mypy）仍有历史债务，不影响本版本功能交付。
- 安装程序与两个 exe 未做代码签名，首次运行可能触发 Windows SmartScreen 提示；如需对外分发，建议使用正式代码签名证书。
- 安装程序为当前用户安装（HKCU），不写系统级目录，也不请求管理员权限。
