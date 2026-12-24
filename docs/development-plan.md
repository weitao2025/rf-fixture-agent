# 分步开发计划与 Commit 描述

本项目按“先核心、后外壳、再打包与文档”的顺序开发。当前工作区不是旧项目 Git 仓库；建议在新的公开仓库中按下面顺序真实提交，不要伪造日期、作者或历史。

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
| 7 | `feat(agent): wire end-to-end CLI pipeline and sample fixture` | `orchestrator.py`、`cli.py`、`sample/gsm_harmonic_fixture/` | `build-demo`、`demo`、`analyze`、`run` |
| 8 | `test(core): add unit tests and virtual A/B/C fixture cases` | `tests/`、`docs/self-check.md`、`docs/test-summary.md` | `pytest -q` |
| 9 | `feat(gui): add PySide6 main window and CLI bridge worker` | `src/rf_fixture_gui/main.py`、`cli_bridge.py`、`worker.py` | `python run_gui.py` 打开主窗口 |
| 10 | `feat(gui): add settings, error dialogs and result actions` | `dialogs.py`、`view_models.py`、`settings.py`、`paths.py` | 设置保存、CLI 错误弹窗、打开报告/工程 |
| 11 | `build(packaging): add PyInstaller build script and Windows bundle` | `build.bat`、`requirements.txt`、PyInstaller 数据文件 | `build.bat` 生成 GUI 与 CLI 两个 exe |
| 12 | `docs: add reproduction guide, video script and limitation notes` | `docs/test-reproduce.md`、`docs/video-demo.md`、`docs/gui.md` | 按文档从空环境复现 |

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

## 4. 远程仓库初始化参考

```powershell
git init
git add README.md LICENSE .gitignore requirements.txt src scripts sample docs tests build.bat run_gui.py
git commit -m "chore: initialize repository with project documentation"
git branch -M main
git remote add origin <your-public-repository-url>
git push -u origin main
```

后续按上表逐项提交，保证每条提交都能在本地重放并通过对应验证命令。
