r"""读取示例：加载 GSM 谐波测试工装板并输出结构化 JSON。

运行方式（在项目根目录）：

```powershell
$env:PYTHONPATH = "src"
python examples\load_example.py
python examples\load_example.py --output sample\out\gsm_harmonic_fixture_parsed.json
```

这个示例只读取工程，不修改任何 `.eprj3` 文件。真实解析依赖本机
`lceda-pro` CLI；如果 CLI 不可用，脚本会以 `CLI_UNAVAILABLE` 结束。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rf_fixture_agent.config import load_configs  # noqa: E402
from rf_fixture_agent.eda.cli import LcedaCli  # noqa: E402
from rf_fixture_agent.errors import RfAgentError  # noqa: E402
from rf_fixture_agent.loader import LoadOptions, ProjectLoader  # noqa: E402
from rf_fixture_agent.utils.files import write_json  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="加载并解析嘉立创 EDA .eprj3 工程")
    parser.add_argument(
        "--project",
        default=str(
            ROOT
            / "sample"
            / "gsm_harmonic_fixture"
            / "gsm_harmonic_fixture.eprj3"
        ),
        help=".eprj3 入口文件或所在目录，默认使用 GSM 谐波演示工程",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="结构化 JSON 输出路径；省略时只打印摘要",
    )
    parser.add_argument(
        "--no-format-validation",
        action="store_true",
        help="跳过格式校验（不推荐）",
    )
    parser.add_argument("--with-drc", action="store_true", help="同时读取 DRC")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    entry = ProjectLoader.resolve_entry(args.project)
    ProjectLoader.inspect_entry(entry)
    config = load_configs(ROOT)
    eda = config.app.eda
    cli = LcedaCli(
        str(eda.get("executable", "lceda-pro")),
        open_timeout_ms=int(eda.get("open_timeout_ms", 120000)),
        invoke_timeout_ms=int(eda.get("invoke_timeout_ms", 120000)),
        default_headless=bool(eda.get("headless", True)),
    )
    loader = ProjectLoader(cli, ROOT / "js")
    result = loader.load(
        entry,
        LoadOptions(
            validate_format=not args.no_format_validation,
            include_drc=bool(args.with_drc),
        ),
    )
    payload = result.to_dict()

    if args.output:
        output_path = Path(args.output).expanduser().resolve()
        write_json(output_path, payload)

    summary = {
        "status": "ok",
        "project_file": payload["meta"]["project_file"],
        "project_name": payload["meta"].get("project_name"),
        "pcb": payload["pcb"],
        "counts": payload["counts"],
        "warnings": payload["warnings"],
        "output": str(Path(args.output).expanduser().resolve()) if args.output else None,
        "sample": {
            "first_pad": payload["pads"][0] if payload["pads"] else None,
            "first_track": payload["tracks"]["lines"][0]
            if payload["tracks"]["lines"]
            else None,
            "first_pour": payload["pours"][0] if payload["pours"] else None,
        },
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RfAgentError as exc:
        print(json.dumps({"status": "error", "error": exc.to_dict()}, ensure_ascii=False, indent=2))
        raise SystemExit(2)
