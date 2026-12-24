r"""自然语言改版指令解析示例。

运行方式（在项目根目录）：

```powershell
$env:PYTHONPATH = "src"
python examples\parse_intent_example.py
python examples\parse_intent_example.py --instruction "把 GSM_TX 顶层走线加宽到 0.7 mm"
```

默认只读取 `config/board_profile.yaml` 和 `config/rules.yaml` 中的板级定义，
不打开 EDA。传入 ``--project`` 时，会通过 ``lceda-pro`` CLI 读取真实
`.eprj3` 快照，用真实网络和元件校验指令中的目标。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rf_fixture_agent.config import load_configs  # noqa: E402
from rf_fixture_agent.eda.session import LcedaSession  # noqa: E402
from rf_fixture_agent.errors import RfAgentError  # noqa: E402
from rf_fixture_agent.intent import NaturalLanguageParser  # noqa: E402
from rf_fixture_agent.loader import ProjectLoader  # noqa: E402
from rf_fixture_agent.orchestrator import RfFixtureAgent  # noqa: E402
from rf_fixture_agent.utils.files import copy_project  # noqa: E402


DEFAULT_INSTRUCTION = (
    "在主集端口旁边增加耦合测试点，增加隔离地铜皮，射频走线加宽到 0.7 mm"
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="解析射频工装板自然语言改版指令")
    parser.add_argument(
        "--instruction",
        default=DEFAULT_INSTRUCTION,
        help="自然语言改版指令",
    )
    parser.add_argument(
        "--project",
        default=None,
        help="可选：真实 .eprj3 入口文件或目录；传入后使用真实快照校验网络/元件",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_configs(ROOT)

    snapshot = None
    project_file = None
    if args.project:
        entry = ProjectLoader.resolve_entry(args.project)
        ProjectLoader.inspect_entry(entry)
        agent = RfFixtureAgent(config)
        # 只解析指令，不应改写用户工程：lceda-pro 打开时会把 .eprj3 的
        # CRLF 归一化为 LF，因此这里打开一次性副本。
        with tempfile.TemporaryDirectory(prefix="rf-intent-example-") as tmp:
            work_entry = copy_project(entry, tmp)
            with LcedaSession(agent.cli, work_entry) as session:
                snapshot = agent.extractor.extract(session, work_entry, include_drc=False)
        project_file = str(entry)

    result = NaturalLanguageParser().parse(
        args.instruction,
        snapshot=snapshot,
        board_profile=config.board_profile,
        rules=config.rules,
    )
    payload = result.to_dict()
    payload["project_file"] = project_file
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if result.status in {"ok", "needs_clarification"} else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RfAgentError as exc:
        print(json.dumps({"status": "error", "error": exc.to_dict()}, ensure_ascii=False, indent=2))
        raise SystemExit(2)
