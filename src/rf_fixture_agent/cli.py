from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from .assess.ai_stream import DISCLAIMER as AI_DISCLAIMER
from .assess.ai_stream import check_model, review_events
from .assess.risk_assessor import RiskAssessor
from .config import load_configs
from .demo.fixture_builder import (
    build_fct_project,
    build_project,
    ensure_demo_project,
    ensure_fct_demo_project,
)
from .eda.cli import LcedaCli
from .eda.extractor import remap_snapshot_source
from .eda.session import LcedaSession
from .errors import ParameterValidationError, RfAgentError
from .execution import ExecutionOptions, RevisionExecutor
from .intent import NaturalLanguageParser
from .intent.llm_resolver import resolve_intent_hints
from .loader import LoadOptions, ProjectLoader, validate_auxiliary_inputs
from .orchestrator import RfFixtureAgent
from .report.builder import write_report
from .report.csv_export import write_risk_csv
from .report.generator import generate_report, load_snapshot_file
from .utils.files import copy_project, write_json
from .utils.textio import configure_standard_streams


def _default_root() -> Path:
    """Locate the directory containing ``config/app.yaml``.

    PyInstaller ``--onefile`` extracts bundled data into ``sys._MEIPASS``.
    The frozen CLI must therefore check that directory before falling back to
    the source-tree path or the current working directory.  Without this the
    CLI reports CONFIG_ERROR when launched from any non-project folder.
    """

    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(str(meipass)))
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent)
    candidates.append(Path(__file__).resolve().parents[2])
    candidates.append(Path.cwd())
    for candidate in candidates:
        if (candidate / "config" / "app.yaml").is_file():
            return candidate
    return Path.cwd()


def _print(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _agent(args: argparse.Namespace) -> RfFixtureAgent:
    root = Path(args.root).resolve() if args.root else _default_root()
    config = load_configs(root)
    project = getattr(args, "project", None)
    if project:
        config = config.for_project(project)
    return RfFixtureAgent(config)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rf-agent",
        description="射频测试工装板 AI 改版与隔离风险评估 Agent（外部独立工作流）",
    )
    parser.add_argument("--root", help="项目根目录（包含 config/ 与 js/）")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="检查嘉立创 EDA CLI 桥接状态")

    parse = sub.add_parser(
        "parse",
        aliases=["load"],
        help="加载并解析 .eprj3，输出结构化 JSON（不生成报告）",
    )
    parse.add_argument("--project", required=True, help=".eprj3 入口文件或其所在目录")
    parse.add_argument("--output", default=None, help="输出 JSON 文件；省略时输出到 stdout")
    parse.add_argument(
        "--no-format-validation",
        action="store_true",
        help="跳过 format validate（不推荐，仅用于已确认安全的离线排查）",
    )
    parse.add_argument("--with-drc", action="store_true", help="同时读取 DRC 结果（较慢）")
    parse.add_argument("--indent", type=int, default=2, help="JSON 缩进空格数，默认 2")

    intent = sub.add_parser(
        "intent",
        help="仅解析自然语言改版指令，输出结构化动作参数与追问（不修改工程）",
    )
    intent.add_argument("--instruction", default=None, help="自然语言改版指令")
    intent.add_argument(
        "--instruction-file",
        default=None,
        help="UTF-8 指令文件；与 --instruction 二选一，推荐 GUI/自动化使用",
    )
    intent.add_argument(
        "--project",
        default=None,
        help="可选：真实 .eprj3 入口文件或目录；传入后使用真实快照校验网络/元件",
    )
    intent.add_argument("--output", default=None, help="把结构化解析结果写入 UTF-8 JSON 文件")
    intent.add_argument(
        "--use-llm",
        action="store_true",
        help="调用已配置的 LLM 在真实候选网络/元件中做槽位消歧（仅辅助，失败自动回退）",
    )
    intent.add_argument("--indent", type=int, default=2, help="JSON 缩进空格数，默认 2")

    analyze = sub.add_parser("analyze", help="读取真实 .eprj3 并生成基线风险报告")
    analyze.add_argument("--project", required=True, help=".eprj3 入口文件或其所在目录")

    risk = sub.add_parser(
        "risk",
        aliases=["assess"],
        help="读取真实 .eprj3，输出射频专项风险列表（固定规则 + 可选 LLM 几何推理）",
    )
    risk.add_argument("--project", required=True, help=".eprj3 入口文件或其所在目录")
    risk.add_argument("--output", default=None, help="风险 JSON 输出路径；省略时输出到 stdout")
    risk.add_argument("--html", default=None, help="可选：同时生成可视化 HTML 报告")
    risk.add_argument(
        "--csv",
        default=None,
        help="可选：同时导出风险结果 CSV（UTF-8 BOM，Excel 可直接打开）",
    )
    risk.add_argument("--no-llm", action="store_true", help="仅运行固定规则引擎，跳过 LLM 几何推理")
    risk.add_argument("--with-drc", action="store_true", help="同时读取 DRC（较慢；风险评估本身不依赖 DRC）")
    risk.add_argument("--indent", type=int, default=2, help="JSON 缩进空格数，默认 2")

    report = sub.add_parser(
        "report",
        help="从快照 JSON、风险列表、变更记录生成独立 HTML 报告",
    )
    report.add_argument("--snapshot", required=True, help="design_snapshot.json 或 parse/load 输出的 JSON")
    report.add_argument("--risks", required=True, help="风险列表 JSON：risk 输出、risk_list 数组或 risk_assessment.json")
    report.add_argument("--changes", default=None, help="变更记录 JSON：change_log.json 或 change_records 数组")
    report.add_argument("--output", required=True, help="HTML 输出路径")
    report.add_argument("--title", default=None, help="报告标题")
    report.add_argument("--project-name", default=None, help="报告中的项目名称")

    export_csv = sub.add_parser(
        "export-risk-csv",
        aliases=["export-csv"],
        help="把风险 JSON 导出为 Excel 可直接打开的 UTF-8 CSV（不读取工程）",
    )
    export_csv.add_argument(
        "--risks",
        required=True,
        help="risk 输出、risk_assessment.json 或 risk_list 数组",
    )
    export_csv.add_argument("--output", required=True, help="CSV 输出路径")

    ai_analyze = sub.add_parser(
        "ai-analyze",
        help="流式 AI 风险解读：只读加载工程，运行固定规则筛查，并以 NDJSON 流实时输出 AI 解读",
    )
    ai_analyze.add_argument("--project", required=True, help=".eprj3 入口文件或目录")
    ai_analyze.add_argument("--question", default=None, help="可选：向 AI 追问的问题")
    ai_analyze.add_argument(
        "--question-file",
        default=None,
        help="UTF-8 问题文件；与 --question 二选一，推荐 GUI/自动化使用",
    )
    ai_analyze.add_argument(
        "--previous-file",
        default=None,
        help="可选：上一轮 AI 解读文本（UTF-8），用于追问上下文",
    )
    ai_analyze.add_argument(
        "--with-drc",
        action="store_true",
        help="同时读取 DRC（较慢；AI 解读本身不依赖 DRC）",
    )

    ai_check = sub.add_parser(
        "ai-check",
        help="检查大模型配置并发起一次最小请求，验证 Base URL、模型与 API Key",
    )

    inputs = sub.add_parser(
        "validate-inputs",
        help="校验 BOM/点位/Gerber 辅助输入与 .eprj3 解析快照的一致性（只读）",
    )
    inputs.add_argument("--snapshot", required=True, help="parse/load 输出的快照 JSON")
    inputs.add_argument("--bom", default=None, help="BOM CSV（designator/位号、footprint/封装等）")
    inputs.add_argument("--points", default=None, help="点位 CSV（name/net/x_mm/y_mm 或 x_mil/y_mil）")
    inputs.add_argument("--gerber-dir", default=None, help="Gerber/钻孔文件目录")
    inputs.add_argument("--output", default=None, help="校验结果 JSON 输出路径；省略时输出到 stdout")
    inputs.add_argument("--indent", type=int, default=2, help="JSON 缩进空格数，默认 2")

    run = sub.add_parser("run", help="执行一次自然语言改版并生成新工程与报告")
    run.add_argument("--project", required=True, help="源 .eprj3 入口文件或目录")
    run.add_argument("--instruction", default=None, help="自然语言改版指令")
    run.add_argument(
        "--instruction-file",
        default=None,
        help="UTF-8 指令文件；与 --instruction 二选一，推荐 GUI/自动化使用",
    )
    run.add_argument("--dry-run", action="store_true", help="只解析和预检，不写工程")
    run_llm = run.add_mutually_exclusive_group()
    run_llm.add_argument(
        "--use-llm",
        action="store_true",
        help="确定性解析失败时，允许 LLM 在真实候选网络/元件中辅助消歧",
    )
    run_llm.add_argument(
        "--no-llm",
        action="store_true",
        help="强制关闭 LLM 意图消歧，保持全流程确定性",
    )

    apply_cmd = sub.add_parser(
        "apply",
        aliases=["execute"],
        help="执行结构化改版动作，逐动作保存并用 CLI 回读校验，输出新的 .eprj3",
    )
    apply_cmd.add_argument("--project", required=True, help="源 .eprj3 入口文件或目录")
    apply_cmd.add_argument(
        "--plan",
        required=True,
        help="结构化动作 JSON：intent 命令输出或动作数组；传 - 时从 stdin 读取",
    )
    apply_cmd.add_argument("--output-dir", default=None, help="输出父目录；省略时保留在 run 工作目录")
    apply_cmd.add_argument("--work-root", default=None, help="运行目录，默认读取 config/app.yaml 的 paths.work_root")
    apply_cmd.add_argument("--max-actions", type=int, default=8, help="单次最多动作数，默认 8")
    apply_cmd.add_argument("--no-drc", action="store_true", help="跳过 DRC 前后对比（不推荐）")
    apply_cmd.add_argument("--overwrite-output", action="store_true", help="允许覆盖同名输出目录")

    demo = sub.add_parser("demo", help="构建 GSM 谐波工装演示工程并执行完整四动作演示")
    demo.add_argument("--examples-root", default=None, help="演示工程目录，默认 sample/")
    demo.add_argument("--run-root", default=None, help="运行输出目录，默认 runs/")
    demo.add_argument("--keep", action="store_true", help="复用已有演示工程")

    build = sub.add_parser("build-demo", help="只生成 GSM 谐波工装演示 .eprj3")
    build.add_argument("--output", default=None, help="输出目录，默认 sample/")
    build.add_argument("--overwrite", action="store_true")

    build_fct = sub.add_parser(
        "build-fct-demo",
        help="只生成四层 FCT 射频探针工装样例 .eprj3",
    )
    build_fct.add_argument("--output", default=None, help="输出目录，默认 sample/")
    build_fct.add_argument("--overwrite", action="store_true")

    demo_fct = sub.add_parser(
        "demo-fct",
        help="构建四层 FCT 射频工装样例并执行文档中的组合自然语言改版",
    )
    demo_fct.add_argument("--examples-root", default=None, help="演示工程目录，默认 sample/")
    demo_fct.add_argument("--run-root", default=None, help="运行输出目录，默认 runs/")
    demo_fct.add_argument("--keep", action="store_true", help="复用已有演示工程")
    return parser


def main(argv: list[str] | None = None) -> int:
    # Encoding first: ``--help`` and every JSON payload go through stdout, and
    # GBK bytes break any UTF-8 consumer even when the text itself is correct.
    configure_standard_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            agent = _agent(args)
            _print({"status": "ok", **agent.doctor()})
            return 0
        if args.command == "build-demo":
            root = Path(args.output).resolve() if args.output else _default_root() / "sample"
            entry = build_project(root, overwrite=args.overwrite)
            _print({"status": "ok", "project": str(entry)})
            return 0
        if args.command == "build-fct-demo":
            root = Path(args.output).resolve() if args.output else _default_root() / "sample"
            entry = build_fct_project(root, overwrite=args.overwrite)
            _print({"status": "ok", "project": str(entry)})
            return 0
        if args.command in {"parse", "load"}:
            return _run_parse(args)
        if args.command == "intent":
            return _run_intent(args)
        if args.command == "analyze":
            agent = _agent(args)
            result = agent.analyze(args.project)
            _print(result.to_dict())
            return 0 if result.status == "success" else 2
        if args.command in {"risk", "assess"}:
            return _run_risk(args)
        if args.command in {"export-risk-csv", "export-csv"}:
            return _run_export_risk_csv(args)
        if args.command == "ai-analyze":
            return _run_ai_analyze(args)
        if args.command == "ai-check":
            return _run_ai_check(args)
        if args.command == "report":
            return _run_report(args)
        if args.command == "validate-inputs":
            return _run_validate_inputs(args)
        if args.command == "run":
            agent = _agent(args)
            use_llm = True if args.use_llm else (False if args.no_llm else None)
            result = agent.revise(
                args.project,
                _instruction_from_args(args),
                dry_run=args.dry_run,
                use_llm=use_llm,
            )
            _print(result.to_dict())
            return 0 if result.status in {"success", "dry_run"} else 2
        if args.command in {"apply", "execute"}:
            return _run_apply(args)
        if args.command == "demo":
            return _run_demo(args)
        if args.command == "demo-fct":
            return _run_demo_fct(args)
        raise SystemExit(f"未知命令: {args.command}")
    except RfAgentError as exc:
        _print({"status": "error", "error": exc.to_dict()})
        return 2
    except (FileNotFoundError, ValueError) as exc:
        _print(
            {
                "status": "error",
                "error": {
                    "code": "INPUT_INVALID",
                    "message": str(exc),
                    "details": {},
                },
            }
        )
        return 2


def _run_parse(args: argparse.Namespace) -> int:
    # Resolve and structurally inspect the project before constructing the
    # CLI so a missing/corrupt path always produces PROJECT_NOT_FOUND or
    # PROJECT_INVALID instead of a misleading CLI_UNAVAILABLE error.
    entry = ProjectLoader.resolve_entry(args.project)
    ProjectLoader.inspect_entry(entry)
    root = Path(args.root).resolve() if args.root else _default_root()
    config = load_configs(root)
    eda = config.app.eda
    cli = LcedaCli(
        str(eda.get("executable", "lceda-pro")),
        open_timeout_ms=int(eda.get("open_timeout_ms", 120000)),
        invoke_timeout_ms=int(eda.get("invoke_timeout_ms", 120000)),
        default_headless=bool(eda.get("headless", True)),
    )
    loader = ProjectLoader(cli, config.js_dir)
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
        _print(
            {
                "status": "ok",
                "output": str(output_path),
                "project_file": payload["meta"]["project_file"],
                "counts": payload["counts"],
                "warnings": payload["warnings"],
            }
        )
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=max(0, int(args.indent))))
    return 0


def _instruction_from_args(args: argparse.Namespace) -> str:
    """Read a UTF-8 instruction, avoiding Windows argv code-page loss.

    ``--instruction`` remains convenient for short commands in a terminal.
    GUI and batch callers should use ``--instruction-file`` because Chinese
    text passed through a Windows child-process command line can be rewritten
    by the active code page on some Python/Windows combinations.
    """

    instruction_file = getattr(args, "instruction_file", None)
    instruction = getattr(args, "instruction", None)
    if instruction_file and instruction:
        raise ParameterValidationError(
            "--instruction 与 --instruction-file 只能二选一",
            details={"instruction_file": instruction_file},
        )
    if instruction_file:
        path = Path(instruction_file).expanduser().resolve()
        if not path.is_file():
            raise ParameterValidationError(
                "指令文件不存在",
                details={"instruction_file": str(path)},
            )
        try:
            text = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as exc:
            raise ParameterValidationError(
                "无法读取 UTF-8 指令文件",
                details={"instruction_file": str(path), "error": str(exc)},
            ) from exc
        if not text:
            raise ParameterValidationError(
                "指令文件为空",
                details={"instruction_file": str(path)},
            )
        return text
    if instruction:
        return instruction
    raise ParameterValidationError(
        "缺少自然语言改版指令",
        details={"hint": "使用 --instruction 或 --instruction-file"},
    )


def _run_intent(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else _default_root()
    config = load_configs(root)
    snapshot = None
    project_file = None
    if args.project:
        entry = ProjectLoader.resolve_entry(args.project)
        ProjectLoader.inspect_entry(entry)
        config = config.for_project(entry)
        agent = RfFixtureAgent(config)
        # Never open the user's source project for an inspection command:
        # some EDA builds update entry metadata on open.  Use a throwaway copy
        # so the original folder stays byte-for-byte unchanged.
        with tempfile.TemporaryDirectory(prefix="rf-intent-") as tmp:
            work_entry = copy_project(entry, tmp)
            with LcedaSession(agent.cli, work_entry) as session:
                snapshot = agent.extractor.extract(session, work_entry, include_drc=False)
        snapshot = remap_snapshot_source(snapshot, entry)
        project_file = str(entry)
    instruction = _instruction_from_args(args)
    parser = NaturalLanguageParser()
    result = parser.parse(
        instruction,
        snapshot=snapshot,
        board_profile=config.board_profile,
        rules=config.rules,
    )
    llm_resolution: dict[str, Any] = {
        "enabled": False,
        "hints": {},
        "note": "未请求 LLM 消歧，使用确定性解析",
    }
    # 与 run 主流程一致：确定性解析能给出完整动作时不调用模型；只有需要
    # 澄清且显式 --use-llm 时，才在真实候选值内做一次槽位消歧并重试。
    if getattr(args, "use_llm", False) and result.status != "ok":
        llm_resolution = resolve_intent_hints(
            instruction,
            snapshot,
            config.board_profile,
            config.llm,
        )
        hints = dict(llm_resolution.get("hints") or {})
        if hints:
            result = parser.parse(
                instruction,
                snapshot=snapshot,
                board_profile=config.board_profile,
                rules=config.rules,
                hints=hints,
            )
    result.llm_hints = dict(llm_resolution)
    payload = result.to_dict()
    payload["project_file"] = project_file
    if args.output:
        output_path = Path(args.output).expanduser().resolve()
        write_json(output_path, payload)
        _print(
            {
                "status": result.status,
                "output": str(output_path),
                "action_count": len(result.actions),
                "questions": [question.to_dict() for question in result.questions],
            }
        )
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=max(0, int(args.indent))))
    return 0 if result.status in {"ok", "needs_clarification"} else 2


def _run_risk(args: argparse.Namespace) -> int:
    entry = ProjectLoader.resolve_entry(args.project)
    ProjectLoader.inspect_entry(entry)
    root = Path(args.root).resolve() if args.root else _default_root()
    config = load_configs(root).for_project(entry)
    agent = RfFixtureAgent(config)
    # Read a throwaway copy so the source .eprj3 and its metadata stay untouched.
    with tempfile.TemporaryDirectory(prefix="rf-risk-") as tmp:
        work_entry = copy_project(entry, tmp)
        with LcedaSession(agent.cli, work_entry) as session:
            snapshot = agent.extractor.extract(session, work_entry, include_drc=bool(args.with_drc))
    snapshot = remap_snapshot_source(snapshot, entry)
    assessment = RiskAssessor(config).assess(
        snapshot,
        use_llm=False if args.no_llm else None,
    )
    payload = assessment.to_dict()
    payload.update(
        {
            "project_file": str(entry),
            "snapshot_counts": snapshot.counts(),
            "drc_total": (snapshot.drc or {}).get("totalCount"),
        }
    )
    if args.html:
        report_path = Path(args.html).expanduser().resolve()
        manifest = {
            "run_id": "risk-cli",
            "mode": "risk",
            "status": "success",
            "rule_version": agent._rule_version(),
            "rule_errors": assessment.summary.get("rule_errors", []),
            "snapshot_counts": snapshot.counts(),
            "drc_total": payload["drc_total"],
            "disclaimer": config.rules.get("disclaimer"),
        }
        write_report(
            report_path,
            title=config.app.report.get("title", "射频测试工装板 AI 改版与隔离风险评估报告"),
            project_name=str((snapshot.project or {}).get("friendlyName") or entry.stem),
            project_file=str(entry),
            before=snapshot,
            after=snapshot,
            assessment=payload,
            diff={"change_records": []},
            manifest=manifest,
            generated_at=assessment.generated_at,
            rules=config.rules,
        )
        payload["report_path"] = str(report_path)
    if args.csv:
        csv_info = write_risk_csv(args.csv, payload, project_file=str(entry))
        payload["csv_path"] = csv_info["output"]
    if args.output:
        output_path = Path(args.output).expanduser().resolve()
        write_json(output_path, payload)
        _print(
            {
                "status": "ok",
                "output": str(output_path),
                "report_path": payload.get("report_path"),
                "csv_path": payload.get("csv_path"),
                "findings": len(payload.get("findings") or []),
                "llm_risks": assessment.summary.get("llm_risk_count", 0),
                "highest_severity": assessment.summary.get("highest_severity"),
                "rule_conflicts": assessment.summary.get("rule_conflict_count", 0),
            }
        )
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=max(0, int(args.indent))))
    return 0


def _emit_ndjson(event: dict[str, Any]) -> None:
    print(json.dumps(event, ensure_ascii=False), flush=True)


def _question_from_args(args: argparse.Namespace) -> str | None:
    question_file = getattr(args, "question_file", None)
    question = getattr(args, "question", None)
    if question_file and question:
        raise ParameterValidationError(
            "--question 与 --question-file 只能二选一",
            details={"question_file": question_file},
        )
    if question_file:
        path = Path(question_file).expanduser().resolve()
        if not path.is_file():
            raise ParameterValidationError("问题文件不存在", details={"question_file": str(path)})
        try:
            text = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as exc:
            raise ParameterValidationError(
                "无法读取 UTF-8 问题文件",
                details={"question_file": str(path), "error": str(exc)},
            ) from exc
        if not text:
            raise ParameterValidationError("问题文件为空", details={"question_file": str(path)})
        return text
    if question and str(question).strip():
        return str(question).strip()
    return None


def _run_ai_check(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else _default_root()
    config = load_configs(root)
    result = check_model(config.llm)
    _print(result)
    return 0 if result.get("ok") else 2


def _run_ai_analyze(args: argparse.Namespace) -> int:
    """Stream fixed-rule results plus an AI interpretation as NDJSON lines."""

    started = time.monotonic()
    try:
        _emit_ndjson(
            {
                "event": "stage",
                "stage": "load_project",
                "message": "校验并加载工程",
                "progress": 8,
            }
        )
        entry = ProjectLoader.resolve_entry(args.project)
        ProjectLoader.inspect_entry(entry)
        root = Path(args.root).resolve() if args.root else _default_root()
        config = load_configs(root).for_project(entry)
        question = _question_from_args(args)
        previous = ""
        if getattr(args, "previous_file", None):
            previous_path = Path(args.previous_file).expanduser().resolve()
            if previous_path.is_file():
                try:
                    previous = previous_path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    previous = ""
        agent = RfFixtureAgent(config)

        _emit_ndjson(
            {
                "event": "stage",
                "stage": "extract_snapshot",
                "message": "读取工程快照（只读副本）",
                "progress": 20,
            }
        )
        # Never open the user's source project for analysis: use a throwaway copy
        # so the original folder stays byte-for-byte unchanged.
        with tempfile.TemporaryDirectory(prefix="rf-ai-") as tmp:
            work_entry = copy_project(entry, tmp)
            with LcedaSession(agent.cli, work_entry) as session:
                snapshot = agent.extractor.extract(
                    session,
                    work_entry,
                    include_drc=bool(getattr(args, "with_drc", False)),
                )
        snapshot = remap_snapshot_source(snapshot, entry)

        _emit_ndjson(
            {
                "event": "stage",
                "stage": "rule_scan",
                "message": "运行 11 条固定规则筛查",
                "progress": 50,
            }
        )
        evaluation = agent.risk_assessor.evaluate_rules(snapshot)
        assessment = agent.risk_assessor.assess(
            snapshot,
            use_llm=False,
            evaluation=evaluation,
        )
        summary = dict(assessment.summary)
        findings = list(evaluation.get("findings") or [])
        summary_payload = {
            "findings": len(findings),
            "highest_severity": summary.get("highest_severity"),
            "highest_score": summary.get("highest_score"),
            "rule_count": summary.get("rule_count"),
            "rule_conflict_count": summary.get("rule_conflict_count", 0),
            "data_complete": summary.get("data_complete"),
            "basis_counts": summary.get("basis_counts"),
        }

        _emit_ndjson(
            {
                "event": "stage",
                "stage": "ai_review",
                "message": "AI 正在实时解读（流式输出）",
                "progress": 70,
            }
        )
        final_text = ""
        final_model = str(config.llm.get("model") or "")
        for event in review_events(
            snapshot,
            findings,
            summary,
            config,
            question=question,
            previous_answer=previous or None,
        ):
            kind = event.get("event")
            if kind == "error":
                _emit_ndjson(event)
                return 2
            if kind == "meta":
                final_model = str(event.get("model") or final_model)
                _emit_ndjson({**event, **summary_payload})
                continue
            if kind == "done":
                final_text = str(event.get("text") or "")
                final_model = str(event.get("model") or final_model)
                continue
            _emit_ndjson(event)

        _emit_ndjson(
            {
                "event": "done",
                "status": "ok",
                "text": final_text,
                "model": final_model,
                "elapsed_s": round(time.monotonic() - started, 3),
                "summary": summary_payload,
                "disclaimer": AI_DISCLAIMER,
            }
        )
        return 0
    except RfAgentError as exc:
        _emit_ndjson({"event": "error", **exc.to_dict()})
        return 2
    except Exception as exc:  # keep the NDJSON contract even on unexpected errors
        _emit_ndjson(
            {
                "event": "error",
                "code": "UNEXPECTED_ERROR",
                "message": f"{type(exc).__name__}: {exc}",
                "details": {},
            }
        )
        return 2


def _run_export_risk_csv(args: argparse.Namespace) -> int:
    risks_path = Path(args.risks).expanduser().resolve()
    if not risks_path.is_file():
        raise ParameterValidationError(
            "风险 JSON 文件不存在",
            details={"risks": str(risks_path)},
        )
    try:
        # ``utf-8-sig`` accepts both BOM and BOM-less UTF-8.  Risk JSON written
        # by PowerShell ``Set-Content -Encoding UTF8`` or Notepad carries a BOM,
        # and plain ``utf-8`` would reject it with a confusing parse error.
        payload = json.loads(risks_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ParameterValidationError(
            "风险 JSON 文件无法解析",
            details={"risks": str(risks_path), "error": str(exc)},
        ) from exc
    # Reuse the project path recorded by the ``risk`` command when present;
    # the risk JSON itself is an input artifact, not a PCB project.
    project_file = ""
    if isinstance(payload, dict):
        project_file = str(payload.get("project_file") or "")
    result = write_risk_csv(args.output, payload, project_file=project_file)
    _print(result)
    return 0


def _run_report(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else _default_root()
    config = load_configs(root)
    result = generate_report(
        snapshot_path=args.snapshot,
        risks_path=args.risks,
        changes_path=args.changes,
        output_path=args.output,
        title=args.title,
        project_name=args.project_name,
        rules=config.rules,
        rule_version="report-cli",
    )
    _print(result)
    return 0


def _run_validate_inputs(args: argparse.Namespace) -> int:
    snapshot = load_snapshot_file(args.snapshot)
    result = validate_auxiliary_inputs(
        snapshot,
        bom_path=args.bom,
        points_path=args.points,
        gerber_dir=args.gerber_dir,
    )
    if args.output:
        output_path = Path(args.output).expanduser().resolve()
        write_json(output_path, result)
        _print({"status": result["status"], "output": str(output_path), "errors": len(result["errors"]), "warnings": len(result["warnings"])})
    else:
        print(json.dumps(result, ensure_ascii=False, indent=max(0, int(args.indent))))
    return 0 if result["status"] == "ok" else 2


def _run_apply(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else _default_root()
    config = load_configs(root).for_project(args.project)
    try:
        raw = sys.stdin.read() if args.plan == "-" else Path(args.plan).expanduser().read_text(encoding="utf-8")
        payload = json.loads(raw)
    except FileNotFoundError as exc:
        raise ParameterValidationError(
            "计划文件不存在",
            details={"plan": args.plan},
        ) from exc
    except json.JSONDecodeError as exc:
        raise ParameterValidationError(
            "计划文件不是合法 JSON",
            details={"plan": args.plan, "error": str(exc)},
        ) from exc
    executor = RevisionExecutor(config)
    result = executor.execute(
        args.project,
        payload,
        options=ExecutionOptions(
            work_root=args.work_root,
            output_dir=args.output_dir,
            include_drc=not args.no_drc,
            max_actions=max(1, int(args.max_actions)),
            overwrite_output=bool(args.overwrite_output),
        ),
    )
    _print(result.to_dict())
    return 0 if result.ok else 2


def _run_demo(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else _default_root()
    config = load_configs(root)
    examples_root = Path(args.examples_root).resolve() if args.examples_root else config.examples_root
    run_root = Path(args.run_root).resolve() if args.run_root else config.work_root
    entry = ensure_demo_project(examples_root, overwrite=not args.keep)
    agent = RfFixtureAgent(config)
    outputs: list[dict[str, Any]] = []
    steps = [
        "在 J1 的 GSM_TX 网络附近、连接器右侧 4 mm 处新增一个直径 2 mm 的测试点，放到顶层。",
        "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。",
        "在 GSM_TX 和 VBAT 平行段之间增加一块宽度 3 mm 的 GND 隔离铜皮，放在顶层，优先级 5。",
        "将 J1 向板内平移 2 mm，保持现有简单直线连接。",
    ]
    current = entry
    for index, instruction in enumerate(steps, start=1):
        # 演示必须可离线复现：即使本机启用了 LLM，也不进入消歧路径。
        result = agent.revise(current, instruction, use_llm=False)
        outputs.append({"step": index, "instruction": instruction, "result": result.to_dict()})
        if result.status != "success" or not result.modified_project:
            _print({"status": "demo_failed", "steps": outputs})
            return 2
        current = Path(result.modified_project)
    _print({"status": "success", "steps": outputs, "final_project": str(current)})
    return 0


FCT_DEMO_INSTRUCTION = (
    "把 RF_TX 顶层走线宽度从 8 mil 改成 14 mil；"
    "在 TP1 右侧 2 mm 处新增一个直径 1.5 mm 的 RF_TX 测试点，放到顶层；"
    "在 RF_TX 和 VBAT 的平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5；"
    "将 J1 向板内平移 2 mm，保持现有简单直线连接。"
)


def _run_demo_fct(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else _default_root()
    base_config = load_configs(root)
    examples_root = (
        Path(args.examples_root).resolve() if args.examples_root else base_config.examples_root
    )
    run_root = Path(args.run_root).resolve() if args.run_root else base_config.work_root
    entry = ensure_fct_demo_project(examples_root, overwrite=not args.keep)
    config = base_config.for_project(entry)
    config.app.paths["work_root"] = str(run_root)
    agent = RfFixtureAgent(config)
    result = agent.revise(entry, FCT_DEMO_INSTRUCTION, use_llm=False)
    _print(
        {
            "status": "success" if result.status == "success" else "demo_failed",
            "instruction": FCT_DEMO_INSTRUCTION,
            "result": result.to_dict(),
        }
    )
    return 0 if result.status == "success" else 2


if __name__ == "__main__":
    raise SystemExit(main())
