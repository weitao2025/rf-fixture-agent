from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Callable

from ..eda.cli import LcedaCli
from ..eda.extractor import SnapshotExtractor
from ..eda.session import LcedaSession
from ..domain.models import DesignSnapshot
from ..errors import (
    CliCommandError,
    CliUnavailableError,
    ProjectInvalidError,
    ProjectLoadError,
    ProjectNotFoundError,
    ProjectOpenError,
    ProjectValidationError,
    RfAgentError,
)
from ..safety.project_guard import validate_project_sources
from ..utils.files import copy_project, hash_tree
from .models import LoadOptions, LoadedProject
from .normalizer import normalize_snapshot


def default_js_dir() -> Path:
    configured = os.environ.get("RF_FIXTURE_AGENT_JS_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    project_root = Path(__file__).resolve().parents[3]
    script_dir = project_root / "scripts"
    if (script_dir / "extract_snapshot.js").is_file():
        return script_dir
    return project_root / "js"


def _project_name_from_entry(entry: Path, entry_data: dict[str, Any]) -> str:
    name = entry_data.get("name")
    if isinstance(name, str) and name.strip():
        return name.strip().lstrip("/")
    return entry.stem


class ProjectLoader:
    """Load an ``.eprj3`` project through the JLCEDA Pro CLI bridge.

    Pipeline:

    1. Resolve the folder entry (``*.eprj3`` JSON manifest) and reject missing
       or structurally broken projects with stable error codes.
    2. Run ``lceda-pro format validate`` on every PCB/schematic/panel source
       file.  Older compatible files fall back to ``--lenient`` and record
       that fact in the output metadata.
    3. Open a headless editor session and execute ``js/extract_snapshot.js``
       using the public Editor API (``pcb_PrimitivePad.getAll()``,
       ``pcb_PrimitiveLine.getAll()``, ``pcb_PrimitivePour.getAll()``,
       ``pcb_PrimitiveComponent.getAll()``, ``pcb_Net.getAllNets()``,
       ``pcb_Layer.getAllLayers()`` and ``pcb_Layer.getStackup()``).
    4. Normalise the raw mil-unit payload into explicit ``*_mil`` and
       ``*_mm`` fields while preserving layer names and stack-up metadata.

    The class does not write to the project directory.  Every session is
    destroyed in ``LcedaSession.__exit__`` even when extraction fails.
    """

    def __init__(
        self,
        cli: LcedaCli,
        js_dir: str | Path | None = None,
        *,
        extractor: SnapshotExtractor | None = None,
        session_factory: Callable[..., Any] | None = None,
    ):
        self.cli = cli
        self.js_dir = Path(js_dir).resolve() if js_dir is not None else default_js_dir()
        self.extractor = extractor or SnapshotExtractor(cli, self.js_dir)
        self.session_factory = session_factory or LcedaSession

    def load(self, project: str | Path, options: LoadOptions | None = None) -> LoadedProject:
        options = options or LoadOptions()
        entry = self.resolve_entry(project)
        entry_data = self.inspect_entry(entry)
        format_validation: list[dict[str, Any]] | None = None
        if options.validate_format:
            format_validation = self._validate_sources(entry, options)

        source_hash = hash_tree(entry.parent)
        try:
            snapshot = self._open_snapshot(entry, options)
        except CliUnavailableError:
            raise
        except ProjectOpenError as exc:
            self._raise_open_error(entry, exc)
        except CliCommandError as exc:
            raise ProjectOpenError(
                "工程无法通过嘉立创 EDA CLI 打开，可能已损坏或与当前 CLI 版本不兼容",
                details={
                    "project": str(entry),
                    "cause": exc.to_dict(),
                    "hint": "请先在嘉立创 EDA Pro 中确认工程可正常打开，并运行 doctor 检查 CLI 版本。",
                },
            ) from exc
        except RfAgentError:
            raise
        except Exception as exc:
            raise ProjectLoadError(
                "工程解析过程中发生未预期错误",
                details={
                    "project": str(entry),
                    "error": f"{type(exc).__name__}: {exc}",
                },
            ) from exc

        if not any((snapshot.pcb, snapshot.layers, snapshot.pads, snapshot.lines, snapshot.nets, snapshot.pours)):
            raise ProjectInvalidError(
                "工程可以打开，但没有解析到任何 PCB 图元（图层/网络/焊盘/走线/铜皮均为空）",
                details={
                    "project": str(entry),
                    "hint": "请确认工程内存在 PCB 文档，且 PCB 数据未损坏。",
                },
            )

        payload = normalize_snapshot(
            snapshot,
            project_file=str(entry),
            format_validation=format_validation,
            include_drc=options.include_drc,
            extra_meta={
                "project_name": _project_name_from_entry(entry, entry_data),
                "project_root": str(entry.parent),
                "project_file": str(entry),
                "project_hash": source_hash["sha256"],
                "source_opened_via_copy": options.isolate_source,
                "source_unchanged": hash_tree(entry.parent)["sha256"] == source_hash["sha256"],
                "entry_validation": {
                    "format": entry_data.get("format"),
                    "pcb_count": entry_data.get("pcb_count"),
                    "pcb_sources": sorted(
                        str(path.relative_to(entry.parent)).replace("\\", "/")
                        for path in (entry.parent / "pcb").glob("*.epcb2")
                    )
                    if (entry.parent / "pcb").is_dir()
                    else [],
                },
                "loader_options": {
                    "validate_format": options.validate_format,
                    "include_drc": options.include_drc,
                    "max_validation_problems": options.max_validation_problems,
                    "isolate_source": options.isolate_source,
                },
                **(options.metadata or {}),
            },
        )
        return LoadedProject(data=payload)

    def _open_snapshot(self, entry: Path, options: LoadOptions) -> DesignSnapshot:
        """Open the project in the CLI and extract one snapshot.

        ``lceda-pro open`` normalises the ``.eprj3`` entry on disk (CRLF to LF),
        so opening the user's real project would silently rewrite it.  The
        default path therefore opens a throwaway copy and leaves the source
        byte-identical.  ``lceda-pro`` occasionally stalls on open/invoke; a
        fresh session on the same project succeeds, so one timeout retry keeps
        read-only parsing reliable.
        """

        last_error: CliCommandError | None = None
        for attempt in range(2):
            try:
                return self._open_snapshot_once(entry, options)
            except CliCommandError as exc:
                last_error = exc
                timed_out = "timeout_s" in (exc.details or {})
                if attempt == 1 or not timed_out:
                    raise
        assert last_error is not None
        raise last_error

    def _open_snapshot_once(self, entry: Path, options: LoadOptions) -> DesignSnapshot:
        if not options.isolate_source:
            with self.session_factory(self.cli, entry) as session:
                return self.extractor.extract(session, entry, include_drc=options.include_drc)
        with tempfile.TemporaryDirectory(prefix="rf-loader-") as tmp:
            work_entry = copy_project(entry, tmp)
            with self.session_factory(self.cli, work_entry) as session:
                return self.extractor.extract(
                    session,
                    work_entry,
                    include_drc=options.include_drc,
                )

    @staticmethod
    def resolve_entry(project: str | Path) -> Path:
        """Resolve an entry file or its containing folder with clear errors."""

        if project is None or not str(project).strip():
            raise ProjectNotFoundError("工程路径为空")
        candidate = Path(project).expanduser()
        if not candidate.exists():
            raise ProjectNotFoundError(
                f"工程路径不存在: {candidate}",
                details={
                    "path": str(candidate),
                    "hint": "请传入 .eprj3 入口文件或其所在目录。",
                },
            )
        if candidate.is_dir():
            entries = sorted(candidate.glob("*.eprj3"))
            if not entries:
                raise ProjectInvalidError(
                    f"目录中未找到 .eprj3 工程入口: {candidate}",
                    details={"path": str(candidate), "hint": "请选择包含 .eprj3 入口文件的工程目录。"},
                )
            if len(entries) > 1:
                raise ProjectInvalidError(
                    f"目录中存在多个 .eprj3 入口文件，请明确指定: {candidate}",
                    details={"path": str(candidate), "candidates": [str(path) for path in entries]},
                )
            entry = entries[0]
        elif candidate.is_file():
            if candidate.suffix.lower() != ".eprj3":
                raise ProjectInvalidError(
                    f"工程入口必须是 .eprj3 文件: {candidate}",
                    details={"path": str(candidate)},
                )
            entry = candidate
        else:
            raise ProjectNotFoundError(
                f"工程路径不是普通文件或目录: {candidate}",
                details={"path": str(candidate)},
            )
        return entry.resolve()

    @staticmethod
    def inspect_entry(entry: str | Path) -> dict[str, Any]:
        """Read and structurally validate the ``.eprj3`` JSON entry file."""

        entry_path = Path(entry).resolve()
        try:
            text = entry_path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ProjectInvalidError(
                "工程入口文件不是有效的 UTF-8 文本，可能已损坏",
                details={"file": str(entry_path), "reason": "invalid_utf8", "error": str(exc)},
            ) from exc
        except OSError as exc:
            raise ProjectInvalidError(
                f"无法读取工程入口文件: {entry_path}",
                details={"file": str(entry_path), "reason": "read_error", "error": str(exc)},
            ) from exc
        if not text.strip():
            raise ProjectInvalidError(
                "工程入口文件为空，可能已损坏",
                details={"file": str(entry_path), "reason": "empty_file"},
            )
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProjectInvalidError(
                f"工程入口 JSON 语法错误: {entry_path}",
                details={
                    "file": str(entry_path),
                    "reason": "invalid_json",
                    "line": exc.lineno,
                    "column": exc.colno,
                    "position": exc.pos,
                    "error": exc.msg,
                },
            ) from exc
        if not isinstance(data, dict):
            raise ProjectInvalidError(
                "工程入口 JSON 顶层必须为对象",
                details={"file": str(entry_path), "reason": "invalid_root_type", "type": type(data).__name__},
            )
        if "format" in data and data.get("format") != "folder":
            raise ProjectInvalidError(
                f"不支持的 .eprj3 工程格式: {data.get('format')!r}",
                details={"file": str(entry_path), "reason": "unsupported_format", "format": data.get("format")},
            )
        profile = data.get("profile")
        if not isinstance(profile, dict):
            raise ProjectInvalidError(
                "工程入口缺少 profile 对象，工程可能已损坏",
                details={"file": str(entry_path), "reason": "missing_profile"},
            )
        pcbs = profile.get("pcbs")
        if not isinstance(pcbs, dict) or not pcbs:
            raise ProjectInvalidError(
                "工程入口未登记任何 PCB（profile.pcbs 为空），无法解析焊盘和走线",
                details={"file": str(entry_path), "reason": "missing_pcb_index"},
            )
        pcb_dir = entry_path.parent / "pcb"
        if not pcb_dir.is_dir():
            raise ProjectInvalidError(
                f"工程缺少 pcb 目录: {pcb_dir}",
                details={"file": str(entry_path), "reason": "missing_pcb_directory"},
            )
        pcb_sources = sorted(pcb_dir.glob("*.epcb2"))
        if not pcb_sources:
            raise ProjectInvalidError(
                f"工程 pcb 目录中没有 .epcb2 源文件: {pcb_dir}",
                details={"file": str(entry_path), "reason": "missing_pcb_source"},
            )
        return data

    def _validate_sources(self, entry: Path, options: LoadOptions) -> list[dict[str, Any]]:
        try:
            return validate_project_sources(
                entry,
                self.cli,
                max_problems=options.max_validation_problems,
                allow_legacy_pcb=True,
            )
        except CliUnavailableError:
            raise
        except CliCommandError:
            raise
        except ProjectValidationError as exc:
            raise ProjectInvalidError(
                "工程源文件格式校验失败，工程可能已损坏",
                details={
                    "project": str(entry),
                    "cause": exc.to_dict(),
                    "hint": "可尝试在嘉立创 EDA Pro 中打开工程并另存，或检查 pcb/*.epcb2 是否完整。",
                },
            ) from exc

    @staticmethod
    def _raise_open_error(entry: Path, exc: ProjectOpenError) -> None:
        details = dict(exc.details or {})
        try:
            serialised = json.dumps(details, ensure_ascii=False)[:2000]
        except (TypeError, ValueError):
            serialised = repr(details)[:2000]
        if any(token in serialised for token in ("NO_PCB", "PCB_NOT_FOUND", "PCB_DOCUMENT_NOT_READY")):
            raise ProjectInvalidError(
                "工程中没有可打开的 PCB 文档，无法解析焊盘和走线",
                details={"project": str(entry), "cause": exc.to_dict()},
            ) from exc
        raise ProjectOpenError(
            f"工程已打开，但无法提取 PCB 数据: {exc.message}",
            details={"project": str(entry), "cause": exc.to_dict()},
        ) from exc


def load_project(
    project: str | Path,
    *,
    cli: LcedaCli | None = None,
    js_dir: str | Path | None = None,
    options: LoadOptions | None = None,
    executable: str = "lceda-pro",
    open_timeout_ms: int = 120000,
    invoke_timeout_ms: int = 120000,
) -> dict[str, Any]:
    """Convenience API: load a project and return a plain JSON-ready dict."""

    entry = ProjectLoader.resolve_entry(project)
    ProjectLoader.inspect_entry(entry)
    if cli is None:
        cli = LcedaCli(
            executable,
            open_timeout_ms=open_timeout_ms,
            invoke_timeout_ms=invoke_timeout_ms,
        )
    return ProjectLoader(cli, js_dir).load(entry, options).to_dict()
