"""Run the structured-action execution module on the bundled GSM fixture.

Usage:

    $env:PYTHONPATH = "src"
    python examples/execution_demo.py --output-dir sample/out

The script parses one natural-language instruction with the deterministic
parser, then hands the resulting ``ParseResult`` directly to
``RevisionExecutor``.  Every action is saved and read back from a fresh CLI
session before the next action starts.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rf_fixture_agent.config import load_configs
from rf_fixture_agent.execution import ExecutionOptions, RevisionExecutor
from rf_fixture_agent.intent import NaturalLanguageParser


DEFAULT_INSTRUCTION = (
    "在主集端口右侧 4 mm 增加直径 2 mm 的耦合测试点，放到顶层；"
    "在 GSM_TX 和 VBAT 平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5；"
    "把 GSM_TX 顶层走线从 12 mil 加宽到 0.7 mm"
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project",
        default="sample/gsm_harmonic_fixture/gsm_harmonic_fixture.eprj3",
        help="源 .eprj3 入口文件",
    )
    parser.add_argument("--instruction", default=DEFAULT_INSTRUCTION)
    parser.add_argument("--output-dir", default="sample/out")
    parser.add_argument("--root", default=None, help="项目根目录（包含 config/ 与 js/）")
    args = parser.parse_args()

    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[1]
    config = load_configs(root)
    parsed = NaturalLanguageParser().parse(
        args.instruction,
        board_profile=config.board_profile,
        rules=config.rules,
    )
    if not parsed.ok:
        print(json.dumps(parsed.to_dict(), ensure_ascii=False, indent=2))
        return 2

    result = RevisionExecutor(config).execute(
        Path(args.project),
        parsed,
        options=ExecutionOptions(output_dir=args.output_dir),
    )
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    return 0 if result.ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
