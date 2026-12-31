from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..eda.cli import LcedaCli
from ..errors import ProjectValidationError, SaveVerificationError
from ..utils.files import copy_project, hash_tree, new_run_id, read_json, resolve_project_file, write_json


SOURCE_SUFFIXES = {".epcb2", ".esch2", ".epan2"}
# Only PCB documents take part in snapshot extraction and revision.  Schematic
# and panel schema drift from older EDA versions is recorded as a warning so
# real-world projects still load; a broken PCB source remains a hard failure.
PCB_SUFFIXES = {".epcb2"}


@dataclass
class RunWorkspace:
    run_id: str
    run_dir: Path
    source_entry: Path
    source_root: Path
    source_hash_before: dict[str, Any]
    work_entry: Path
    work_root: Path
    work_hash_before: dict[str, Any]

    def path(self, *parts: str) -> Path:
        target = self.run_dir.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        return target


# PCB validation codes that indicate schema/reference-intelligence gaps from
# third-party writers (agent-generated boards) or editor version drift.  They
# never block a read-only analysis; write paths keep strict validation.
_READONLY_TOLERABLE_PCB_CODES = {
    "SCHEMA_REQUIRED",
    "REF_DANGLING",
    "COMPANION_MISSING",
    "REF_UNVERIFIABLE",
}


def _document_editor_version(path: Path) -> str | None:
    """EasyEDA version recorded in a document's DOCHEAD, if present."""

    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            head = handle.read(4096)
    except OSError:
        return None
    match = re.search(r'"editVersion"\s*:\s*"(\d+\.\d+\.\d+)', head)
    return match.group(1) if match else None


def _current_editor_version(cli: LcedaCli) -> str | None:
    """Normalised editor version reported by the installed CLI, if available."""

    try:
        info = cli.doctor_info()
    except Exception:
        return None
    match = re.match(r"(\d+\.\d+\.\d+)", str((info or {}).get("bridgeVersion") or ""))
    return match.group(1) if match else None


def validate_project_sources(
    entry_file: str | Path,
    cli: LcedaCli,
    *,
    max_problems: int = 200,
    allow_legacy_pcb: bool = False,
) -> list[dict[str, Any]]:
    """Run ``format validate`` on every source document in a folder project."""

    entry = resolve_project_file(entry_file)
    results: list[dict[str, Any]] = []
    for path in sorted(entry.parent.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        strict = cli.validate_file(path, lenient=False, max_problems=max_problems)
        strict_value = strict.get("value") or {}
        summary = strict_value.get("summary") or {}
        errors = int(summary.get("error") or 0)
        record = {
            "file": str(path),
            "strict": {
                "ok": bool(strict_value.get("ok")),
                "summary": summary,
                "problems": (strict_value.get("problems") or [])[:20],
            },
            "lenient_used": False,
        }
        if errors:
            lenient = cli.validate_file(path, lenient=True, max_problems=max_problems)
            lenient_value = lenient.get("value") or {}
            lenient_summary = lenient_value.get("summary") or {}
            record["lenient_used"] = True
            record["lenient"] = {
                "ok": bool(lenient_value.get("ok")),
                "summary": lenient_summary,
                "problems": (lenient_value.get("problems") or [])[:20],
            }
            if int(lenient_summary.get("error") or 0) > 0 or not lenient_value.get("ok", False):
                if path.suffix.lower() in PCB_SUFFIXES:
                    doc_version = _document_editor_version(path)
                    current_version = (
                        _current_editor_version(cli) if allow_legacy_pcb else None
                    )
                    version_mismatch = (
                        allow_legacy_pcb
                        and doc_version is not None
                        and (current_version is None or doc_version != current_version)
                    )
                    strict_codes = {str(code) for code in (summary.get("byCode") or {})}
                    schema_gap = (
                        allow_legacy_pcb
                        and bool(strict_codes)
                        and strict_codes <= _READONLY_TOLERABLE_PCB_CODES
                    )
                    if version_mismatch or schema_gap:
                        record["tolerated"] = True
                        record["tolerated_errors"] = int(lenient_summary.get("error") or 0)
                        record["strict_error_codes"] = sorted(strict_codes)
                        if version_mismatch:
                            record["document_editor_version"] = doc_version
                            record["current_editor_version"] = current_version
                            record["tolerated_reason"] = (
                                f"PCB 文档由 EasyEDA {doc_version} 保存，当前 CLI 为 "
                                f"{current_version or '未知版本'}，跨版本 schema/引用差异只读容忍并记录告警；"
                                "写入类命令仍会严格拦截"
                            )
                        else:
                            record["tolerated_reason"] = (
                                "PCB 文档由第三方工具生成（缺少 "
                                + ", ".join(sorted(strict_codes))
                                + " 类字段/引用），只读分析容忍并记录告警；"
                                "写入类命令仍会严格拦截"
                            )
                        results.append(record)
                        continue
                    raise ProjectValidationError(
                        f"工程源文件格式校验失败: {path}",
                        details=record,
                    )
                record["tolerated"] = True
                record["tolerated_errors"] = int(lenient_summary.get("error") or 0)
                record["tolerated_reason"] = (
                    "非 PCB 文档（不参与本工具的 PCB 读取与改版），"
                    "其格式兼容性问题记录为告警，不阻断 PCB 分析"
                )
                results.append(record)
                continue
            record["legacy_compatibility"] = True
        results.append(record)
    if not results:
        raise ProjectValidationError(
            f"工程中未找到可校验的 PCB/原理图/面板源文件: {entry.parent}"
        )
    return results


def create_run_workspace(source_entry: str | Path, work_root: str | Path) -> RunWorkspace:
    entry = resolve_project_file(source_entry)
    root = entry.parent
    source_hash = hash_tree(root)
    run_id = new_run_id()
    resolved_work_root = Path(work_root).resolve()
    if resolved_work_root.exists() and not resolved_work_root.is_dir():
        raise ProjectValidationError(
            "工作目录路径不是文件夹",
            details={"work_root": str(resolved_work_root)},
        )
    try:
        resolved_work_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ProjectValidationError(
            "无法创建工作目录",
            details={"work_root": str(resolved_work_root), "error": str(exc)},
        ) from exc
    run_dir = resolved_work_root / run_id
    for sub in ("00_input", "01_before", "02_plan", "03_after", "04_report", "work"):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)
    write_json(run_dir / "00_input" / "source_hash.json", source_hash)
    work_entry = copy_project(entry, run_dir / "work", suffix="_rev")
    work_hash = hash_tree(work_entry.parent)
    return RunWorkspace(
        run_id=run_id,
        run_dir=run_dir,
        source_entry=entry,
        source_root=root,
        source_hash_before=source_hash,
        work_entry=work_entry,
        work_root=work_entry.parent,
        work_hash_before=work_hash,
    )


def assert_source_unchanged(workspace: RunWorkspace) -> dict[str, Any]:
    current = hash_tree(workspace.source_root)
    if current["sha256"] != workspace.source_hash_before["sha256"]:
        raise SaveVerificationError(
            "原始工程在运行期间发生变化，已中止发布",
            details={
                "before": workspace.source_hash_before["sha256"],
                "after": current["sha256"],
                "source": str(workspace.source_root),
            },
        )
    return current


def verify_work_copy_changed(workspace: RunWorkspace) -> dict[str, Any]:
    current = hash_tree(workspace.work_root)
    if current["sha256"] == workspace.work_hash_before["sha256"]:
        raise SaveVerificationError(
            "保存后工作副本哈希未变化，CLI save 未真正落盘",
            details={
                "before": workspace.work_hash_before["sha256"],
                "after": current["sha256"],
                "work": str(workspace.work_root),
            },
        )
    write_json(workspace.path("03_after", "work_hash_after.json"), current)
    return current


def load_manifest(workspace: RunWorkspace) -> dict[str, Any]:
    return read_json(workspace.run_dir / "run_manifest.json", default={}) or {}
