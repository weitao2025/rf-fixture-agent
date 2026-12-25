# 分步开发计划与 Commit 描述

本项目按“先核心、后外壳、再打包与文档”的顺序开发。公开仓库为 `https://github.com/weitao2025/rf-fixture-agent`（`main` 分支）。下表 1–11 条与 `main` 已有提交逐一对应，可用 `git log --oneline --reverse` 核对；12–16 条在 `e1390dc` 中合并为一次提交交付，17 条为随后的脚本修复提交，18–21 条为迭代后实测暴露缺陷的修复提交，22–28 条为迭代后的文档同步与编码修正提交，其中 26–28 条把第 11 条规则与风险 CSV 能力补进演示、录屏和复现文档。所有提交都需真实产生，不要伪造日期、作者或历史。

## 1. 提交原则

- 每个 commit 只完成一个可验证目标，提交信息使用 Conventional Commits 前缀。
- 每个 commit 至少包含对应测试或可复现命令；没有测试的基础设施提交除外。
- 不把 `runs/`、`build/`、`dist/`、`.venv*`、日志或 API Key 提交到仓库。
- 示例 `.eprj3` 与桥接 JS 必须与代码同批提交，保证评审可以直接复现。

## 2. 推荐提交序列

| # | Commit 信息 | 主要内容 | 验证 |
| --- | --- | --- | --- |
| 1 | `chore: initialize repository with MIT license and dependencies` | `README.md` 初始化、`LICENSE`、`.gitignore`、`requirements.txt`、目录骨架 | `git status` 无构建产物；README 可读 |
| 2 | `feat(cli): add project loader and snapshot extraction bridge` | `src/rf_fixture_agent/loader/`、`src/rf_fixture_agent/eda/`、`scripts/extract_snapshot.js` | `python -m rf_fixture_agent --root . doctor`、`parse` |
| 3 | `feat(rules): add RF fixture risk rules and data quality gates` | `src/rf_fixture_agent/rules/`、`assess/data_quality.py`、`config/rules.yaml` | `pytest -q tests/test_rules.py` |
| 4 | `feat(intent): add natural-language instruction parsing and validation` | `src/rf_fixture_agent/intent/`、`config/board_profile.yaml` | `intent` 命令与参数追问用例 |
| 5 | `feat(execution): add four controlled revision actions with readback` | `actions/`、`execution/`、`src/rf_fixture_agent/eda/session.py`、`scripts/apply_action.js` | `pytest -q tests/test_execution.py` |
| 6 | `feat(report): add HTML risk report with change log and evidence` | `report/` 模板、风险坐标/等级/建议/免责声明 | `report` 命令生成可打开 HTML |
| 7 | `feat(agent): wire end-to-end CLI pipeline, LLM review and sample fixture` | `orchestrator.py`、`cli.py`、`sample/gsm_harmonic_fixture/` | `build-demo`、`demo`、`analyze`、`run` |
| 8 | `feat(gui): add PySide6 main window, settings dialog and CLI bridge worker` | `src/rf_fixture_gui/main.py`、`dialogs.py`、`cli_bridge.py`、`worker.py`、`view_models.py`、`settings.py`、`paths.py` | `python run_gui.py` 打开主窗口 |
| 9 | `test(core): add unit tests and virtual A/B/C fixture cases` | `tests/`、`docs/self-check.md`、`docs/test-summary.md` | `pytest -q` |
| 10 | `build(packaging): add PyInstaller build script for GUI and CLI bundles` | `build.bat`、`requirements.txt`、PyInstaller 数据文件 | `build.bat` 生成 GUI 与 CLI 两个 exe |
| 11 | `docs: add reproduction guide, video script and limitation notes` | `docs/test-reproduce.md`、`docs/video-demo.md`、`docs/gui.md` | 按文档从空环境复现 |
| 12 | `refactor(intent): expose split_clauses as public helper`（已并入 `e1390dc`） | `src/rf_fixture_agent/intent/nl_parser.py` | `pytest -q tests/test_intent_llm_flow.py` |
| 13 | `feat(rules): add impedance discontinuity screening for RF traces and via returns`（已并入 `e1390dc`） | `rules/impedance_discontinuity.py`、`rules/engine.py`、`assess/cost.py`、`config/rules.yaml`、`docs/rules.md` | `pytest -q tests/test_rules.py` |
| 14 | `fix(logging): decode lceda-pro console output with detected encoding`（已并入 `e1390dc`） | `utils/textio.py`、`eda/cli.py`、`src/rf_fixture_gui/cli_bridge.py` | `pytest -q tests/test_textio.py tests/test_gui_cli_bridge.py` |
| 15 | `feat(report): export risk assessment as UTF-8 BOM CSV`（已并入 `e1390dc`） | `report/csv_export.py`、`cli.py`、`src/rf_fixture_gui/main.py` | `risk --csv` 后 `Format-Hex` 首字节为 `EF BB BF` |
| 16 | `feat(intent): add bounded LLM slot disambiguation with deterministic fallback`（已并入 `e1390dc`） | `intent/llm_resolver.py`、`orchestrator.py`、`cli.py` | `pytest -q tests/test_llm_resolver.py tests/test_intent_llm_flow.py` |
| 17 | `fix(scripts): align risk_demo assertion with 11 registered rules`（`1ce6873`） | `scripts/risk_demo.ps1` | `powershell -ExecutionPolicy Bypass -File scripts\risk_demo.ps1` |
| 18 | `fix(execution): split output-copy content match from publish target`（`a1118b0`） | `execution/`、`utils/files.py`、输出校验测试 | `pytest -q` |
| 19 | `fix(loader): open throwaway copy so read-only commands never rewrite the source project`（`64903bb`） | `loader/`、`eda/`、`tests/test_loader.py` | `pytest -q tests\test_loader.py` |
| 20 | `fix(report): keep analyzed snapshot metadata on the user project`（`ba7b9a8`） | `eda/extractor.py`、`cli.py`、`report/` | `pytest -q` |
| 21 | `fix(cli): force UTF-8 on stdout so piped JSON stops mojibake`（`587ecf4`） | `utils/textio.py`、`cli.py`、`tests/test_textio.py` | `pytest -q tests\test_textio.py` |
| 22 | `docs: backfill the four post-iteration defect fixes in plan and self-check`（`967549f`） | `docs/development-plan.md`、`docs/self-check.md` | 文档条目与 `git log` 对得上 |
| 23 | `fix(docs): correct redirection encoding claim and cover file redirection`（`d516284`） | `README.md`、`docs/self-check.md`、`docs/test-summary.md`、`docs/video-demo-script.md`、`tests/test_textio.py` | `pytest -q tests/test_textio.py` |
| 24 | `docs: sync architecture test baseline to 189 passed`（`f630f6b`） | `docs/architecture.md` | `pytest -q` 输出与文档一致 |
| 25 | `docs: note that real CLI test time varies with lceda-pro CPU contention`（`a4819ba`） | `README.md` | 纯文档，无代码改动 |
| 26 | `docs: sync demo flow with 11 rules and risk CSV export`（`9ba4e89`） | `docs/demo.md` | `risk --csv` 与 `export-risk-csv` 可直接照抄执行 |
| 27 | `docs: add risk CSV step to video demo script`（`1f2b7ca`） | `docs/video-demo-script.md` | 录屏脚本含 `--csv` 参数与产物清单 |
| 28 | `docs: add risk CSV verification to reproduction guide`（`93ccc01`） | `docs/test-reproduce.md` | CSV 首三字节 `EF BB BF`、16 列 |

## 3. 提交前检查

```powershell
$env:PYTHONPATH = "src"
python -X utf8 -m pytest -q
python -m compileall -q src run_gui.py
```

如果修改了桥接 JS，额外执行：

```powershell
$env:RF_FIXTURE_AGENT_RUN_CLI_TESTS = "1"
python -X utf8 -m pytest -q tests\test_loader.py::test_real_cli_loads_demo_project tests\test_execution.py::test_real_cli_executes_three_actions_with_readback
```

## 4. 远程仓库初始化（已完成，仅作历史记录）

仓库 `https://github.com/weitao2025/rf-fixture-agent` 已初始化，**不要重复执行本段命令**。首个提交的真实信息为 `chore: initialize repository with MIT license and dependencies`，可用 `git log --oneline --reverse | Select-Object -First 1` 核对。

表中条目与提交并非一一对应：1–11 条各对应一次提交，12–16 条合并为 `e1390dc` 一次提交，17 条为 `1ce6873`；18 条 `a1118b0`、19 条 `64903bb`、20 条 `ba7b9a8`、21 条 `587ecf4` 为迭代后实测暴露缺陷的修复提交；22 条 `967549f`、23 条 `d516284`、24 条 `f630f6b`、25 条 `a4819ba`、26 条 `9ba4e89`、27 条 `1f2b7ca`、28 条 `93ccc01` 为迭代后的文档同步与编码修正提交，另含 `52af4ed`、`d940f29` 两次早期文档同步。以 `git rev-list --count HEAD` 的实际数量为准。

后续按上表逐项提交，保证每条提交都能在本地重放并通过对应验证命令。
