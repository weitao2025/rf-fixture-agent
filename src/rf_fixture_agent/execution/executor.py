from __future__ import annotations

import hashlib
import json
import shutil
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..actions.planner import ActionPlanner
from ..config import ConfigBundle
from ..domain.models import ActionSpec, ChangePlan, DesignSnapshot
from ..eda.cli import LcedaCli
from ..eda.extractor import SnapshotExtractor
from ..eda.session import LcedaSession
from ..eda.snapshot_diff import diff_snapshots
from ..errors import (
    ActionExecutionError,
    IntentError,
    ParameterValidationError,
    ProjectValidationError,
    RfAgentError,
    SaveVerificationError,
)
from ..intent.nl_models import ParseResult, ParsedAction
from ..intent.validator import validate_plan
from ..loader.project_loader import ProjectLoader
from ..safety.precheck import precheck_actions
from ..safety.project_guard import (
    assert_source_unchanged,
    create_run_workspace,
    validate_project_sources,
)
from ..safety.verification import compare_drc, verify_diff
from ..utils.files import ensure_relative_inside, hash_tree, write_json
from .models import ActionExecutionRecord, ExecutionOptions, ExecutionResult
from .verifier import verify_action_effect


SUPPORTED_EXECUTION_OPS = {
    "add_test_point",
    "change_trace_width",
    "add_isolation_copper",
    "adjust_port_layout",
}

_BASE_ALLOWED_DIFF_TYPES = {"PAD", "LINE", "POUR", "VIA"}


def _allowed_diff_types(ops: list[str] | tuple[str, ...]) -> set[str]:
    """Return permitted primitive types for the actions in a run.

    A component move is only legitimate for ``adjust_port_layout``.  Keeping
    it out of the default whitelist prevents an unrelated action from hiding a
    component-level structural change in the readback diff.
    """

    allowed = set(_BASE_ALLOWED_DIFF_TYPES)
    if any(str(op) == "adjust_port_layout" for op in ops):
        allowed.add("COMPONENT")
    return allowed


def _parsed_action_from_dict(data: dict[str, Any]) -> ParsedAction:
    return ParsedAction(
        action_type=str(data.get("action_type") or ""),
        target_net=data.get("target_net"),
        target_component=data.get("target_component"),
        target_coordinates=data.get("target_coordinates"),
        parameters=dict(data.get("parameters") or {}),
        source_text=str(data.get("source_text") or ""),
        status=str(data.get("status") or "ready"),
        missing_fields=list(data.get("missing_fields") or []),
    )


def _without_none(params: dict[str, Any]) -> dict[str, Any]:
    """Drop JSON ``null`` values so planner defaults remain effective."""

    return {key: value for key, value in params.items() if value is not None}


def _clean_spec(spec: ActionSpec) -> ActionSpec:
    return ActionSpec(spec.op, _without_none(dict(spec.params or {})))


def _action_spec_from_dict(data: dict[str, Any]) -> ActionSpec:
    if "op" in data:
        params = data.get("params")
        if not isinstance(params, dict):
            raise ParameterValidationError("动作 params 必须是对象", details={"action": data})
        return _clean_spec(ActionSpec(str(data["op"]), params))
    if "action_type" in data:
        parsed = _parsed_action_from_dict(data)
        if parsed.status != "ready":
            raise IntentError(
                "结构化动作尚未补全，不能执行",
                details={"action": data, "missing_fields": parsed.missing_fields},
            )
        return _clean_spec(parsed.to_action_spec())
    raise ParameterValidationError("动作缺少 op 或 action_type", details={"action": data})


def coerce_actions(value: Any) -> tuple[list[ActionSpec], str]:
    """Normalize supported structured-action representations.

    Accepted forms:

    - ``ParseResult`` from :class:`NaturalLanguageParser`;
    - ``ChangePlan``;
    - a list of ``ActionSpec`` / ``ParsedAction`` / dicts;
    - the JSON dict emitted by the CLI ``intent`` command.
    """

    if isinstance(value, ParseResult):
        if value.status != "ok":
            raise IntentError(
                "自然语言解析结果尚未完整，不能执行改版",
                details={"status": value.status, "questions": [q.to_dict() for q in value.questions]},
            )
        plan = value.to_change_plan()
        return [_clean_spec(spec) for spec in plan.actions], value.instruction
    if isinstance(value, ChangePlan):
        return [_clean_spec(spec) for spec in value.actions], value.instruction
    if isinstance(value, ParsedAction):
        return [_clean_spec(value.to_action_spec())], value.source_text
    if isinstance(value, ActionSpec):
        return [_clean_spec(value)], ""
    if isinstance(value, dict):
        if value.get("status") in {"needs_clarification", "rejected"}:
            raise IntentError(
                "自然语言解析结果尚未完整，不能执行改版",
                details={"status": value.get("status"), "questions": value.get("questions") or []},
            )
        instruction = str(value.get("instruction") or "")
        if "actions" in value:
            actions_value = value.get("actions")
            if not isinstance(actions_value, list):
                raise ParameterValidationError("actions 必须是数组", details={"value": value})
            return [_action_spec_from_dict(item) for item in actions_value], instruction
        return [_action_spec_from_dict(value)], instruction
    if isinstance(value, (list, tuple)):
        actions: list[ActionSpec] = []
        for item in value:
            if isinstance(item, ActionSpec):
                actions.append(_clean_spec(item))
            elif isinstance(item, ParsedAction):
                actions.append(_clean_spec(item.to_action_spec()))
            elif isinstance(item, dict):
                actions.append(_action_spec_from_dict(item))
            else:
                raise ParameterValidationError(
                    "动作列表元素必须是 ActionSpec、ParsedAction 或 dict",
                    details={"type": type(item).__name__},
                )
        return actions, ""
    raise ParameterValidationError(
        "不支持的结构化动作输入类型",
        details={"type": type(value).__name__},
    )


class RevisionExecutor:
    """Apply structured actions one by one and prove each save by CLI readback."""

    def __init__(
        self,
        config: ConfigBundle,
        *,
        cli: LcedaCli | None = None,
        js_dir: str | Path | None = None,
        planner: ActionPlanner | None = None,
        extractor: SnapshotExtractor | None = None,
        session_factory: Any | None = None,
    ):
        self.config = config
        eda = config.app.eda
        self.cli = cli or LcedaCli(
            str(eda.get("executable", "lceda-pro")),
            open_timeout_ms=int(eda.get("open_timeout_ms", 120000)),
            invoke_timeout_ms=int(eda.get("invoke_timeout_ms", 120000)),
            default_headless=bool(eda.get("headless", True)),
        )
        self.js_dir = Path(js_dir).resolve() if js_dir is not None else config.js_dir
        self.planner = planner or ActionPlanner(config, config.board_profile)
        self.extractor = extractor or SnapshotExtractor(self.cli, self.js_dir)
        self.session_factory = session_factory or LcedaSession

    def execute(
        self,
        project: str | Path,
        actions: Any,
        *,
        options: ExecutionOptions | None = None,
    ) -> ExecutionResult:
        options = options or ExecutionOptions()
        entry = ProjectLoader.resolve_entry(project)
        ProjectLoader.inspect_entry(entry)
        specs, instruction = coerce_actions(actions)
        if not specs:
            raise ParameterValidationError("执行动作列表为空")
        if len(specs) > options.max_actions:
            raise ParameterValidationError(
                f"单次最多执行 {options.max_actions} 个动作",
                details={"count": len(specs)},
            )
        unsupported = [spec.op for spec in specs if spec.op not in SUPPORTED_EXECUTION_OPS]
        if unsupported:
            raise ParameterValidationError(
                "执行模块只支持新增测试焊盘、修改走线线宽、添加隔离地铜皮、调整端口周边布局",
                details={"unsupported": unsupported, "supported": sorted(SUPPORTED_EXECUTION_OPS)},
            )

        output_parent = self._resolve_output_parent(entry, options)
        workspace = create_run_workspace(entry, options.work_root or self.config.work_root)
        run_dir = workspace.run_dir
        records: list[ActionExecutionRecord] = []
        try:
            write_json(
                run_dir / "00_input" / "input_actions.json",
                {
                    "instruction": instruction,
                    "actions": [spec.to_dict() for spec in specs],
                },
            )
            source_validation = validate_project_sources(workspace.work_entry, self.cli)
            write_json(run_dir / "00_input" / "format_validation.json", source_validation)
            before = self._extract_snapshot(workspace.work_entry, include_drc=options.include_drc)
            write_json(run_dir / "01_before" / "design_snapshot.json", before.to_dict())

            current = before
            for index, spec in enumerate(specs):
                try:
                    record, current = self._execute_one(
                        index,
                        spec,
                        workspace.work_entry,
                        current,
                        options,
                        run_dir=run_dir,
                    )
                except Exception as exc:
                    error = self._error_payload(exc)
                    write_json(run_dir / "02_plan" / f"action_{index}_error.json", error)
                    records.append(
                        ActionExecutionRecord(
                            index=index,
                            action_type=spec.op,
                            concrete_action={},
                            status="failed",
                            error=error,
                        )
                    )
                    raise
                records.append(record)

            final_diff = diff_snapshots(before, current)
            write_json(run_dir / "03_after" / "change_log.json", final_diff)
            final_verification = verify_diff(
                before,
                current,
                final_diff,
                allowed_primitive_types=_allowed_diff_types([spec.op for spec in specs]),
            )
            final_format = validate_project_sources(workspace.work_entry, self.cli)
            write_json(run_dir / "03_after" / "format_validation.json", final_format)
            final_drc = (
                compare_drc(before, current, self.config)
                if options.include_drc
                else {"status": "skipped", "reason": "include_drc=false"}
            )
            if options.include_drc:
                write_json(run_dir / "03_after" / "drc_compare.json", final_drc)
            write_json(run_dir / "03_after" / "design_snapshot.json", current.to_dict())

            assert_source_unchanged(workspace)
            output_project = self._publish_output(workspace, output_parent, options)
            output_validation = self._verify_output_copy(workspace, output_project)
            write_json(run_dir / "03_after" / "output_validation.json", output_validation)
            verification = {
                "status": "pass",
                "per_action": [record.verification for record in records],
                "final_diff": final_verification,
                "final_format_validation": final_format,
                "drc_compare": final_drc,
                "output_validation": output_validation,
            }
            manifest = {
                "status": "success",
                "mode": "apply_actions",
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "run_id": workspace.run_id,
                "source_project": str(workspace.source_entry),
                "output_project": str(output_project),
                "instruction": instruction,
                "action_count": len(records),
                "actions": [record.to_dict() for record in records],
                "verification": verification,
                "source_hash": workspace.source_hash_before["sha256"],
                "work_hash": hash_tree(workspace.work_root)["sha256"],
            }
            write_json(run_dir / "run_manifest.json", manifest)
            return ExecutionResult(
                status="success",
                run_id=workspace.run_id,
                run_dir=str(run_dir),
                source_project=str(workspace.source_entry),
                output_project=str(output_project),
                actions=records,
                verification=verification,
            )
        except Exception as exc:
            error = self._error_payload(exc)
            write_json(run_dir / "run_error.json", error)
            manifest = {
                "status": "failed",
                "mode": "apply_actions",
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "run_id": workspace.run_id,
                "source_project": str(workspace.source_entry),
                "instruction": instruction,
                "actions": [record.to_dict() for record in records],
                "error": error,
            }
            write_json(run_dir / "run_manifest.json", manifest)
            return ExecutionResult(
                status="failed",
                run_id=workspace.run_id,
                run_dir=str(run_dir),
                source_project=str(workspace.source_entry),
                actions=records,
                error=error,
            )

    def _execute_one(
        self,
        index: int,
        spec: ActionSpec,
        entry: Path,
        before: DesignSnapshot,
        options: ExecutionOptions,
        *,
        run_dir: Path,
    ) -> tuple[ActionExecutionRecord, DesignSnapshot]:
        plan = ChangePlan(instruction="", actions=[spec])
        validate_plan(plan, before, self.config)
        concrete = self.planner.build(plan, before)[0]
        precheck = precheck_actions([concrete], before)
        write_json(run_dir / "02_plan" / f"action_{index}_concrete.json", concrete)
        write_json(run_dir / "02_plan" / f"action_{index}_precheck.json", precheck)

        before_hash = hash_tree(entry.parent)["sha256"]
        response = self._apply_one(entry, concrete, options)
        after_hash = hash_tree(entry.parent)["sha256"]
        if before_hash == after_hash:
            raise SaveVerificationError(
                "动作保存后工作副本哈希未变化",
                details={"action_index": index, "op": spec.op},
            )

        after = self._extract_snapshot(entry, include_drc=options.include_drc)
        write_json(run_dir / "03_after" / f"action_{index}_snapshot.json", after.to_dict())
        diff = diff_snapshots(before, after)
        write_json(run_dir / "03_after" / f"action_{index}_diff.json", diff)
        verify_diff(
            before,
            after,
            diff,
            allowed_primitive_types=_allowed_diff_types([spec.op]),
        )
        verification = verify_action_effect(concrete, before, after, diff)
        verification["readback"] = {
            "method": "fresh_cli_session_snapshot",
            "snapshot_digest": self._design_digest(after),
            "work_tree_hash_before": before_hash,
            "work_tree_hash_after": after_hash,
            "format_status": "pass",
        }
        write_json(run_dir / "03_after" / f"action_{index}_verification.json", verification)
        format_validation = validate_project_sources(entry, self.cli)
        write_json(run_dir / "03_after" / f"action_{index}_format_validation.json", format_validation)
        return (
            ActionExecutionRecord(
                index=index,
                action_type=spec.op,
                concrete_action=concrete,
                status="success",
                before_hash=before_hash,
                after_hash=after_hash,
                response=response,
                verification={
                    **verification,
                    "format_validation": format_validation,
                },
            ),
            after,
        )

    def _apply_one(self, entry: Path, concrete: dict[str, Any], options: ExecutionOptions) -> dict[str, Any]:
        timeout = options.invoke_timeout_s
        if timeout is None:
            timeout = max(float(self.config.app.eda.get("invoke_timeout_ms", 120000)) / 1000.0, 180.0)
        with self.session_factory(self.cli, entry) as session:
            response = session.invoke(
                code_file=self.js_dir / "apply_action.js",
                args={"actions": [concrete]},
                timeout_s=timeout,
            )
        value = response.get("value") or {}
        if not value.get("ok", False):
            raise ActionExecutionError(
                "EDA 动作返回失败",
                details={"response": response, "action": concrete},
            )
        if value.get("saved") is False:
            raise SaveVerificationError(
                "EDA 动作执行完成但 pcb_Document.save() 未保存",
                details={"response": response, "action": concrete},
            )
        return response

    def _extract_snapshot(self, entry: Path, *, include_drc: bool) -> DesignSnapshot:
        with self.session_factory(self.cli, entry) as session:
            return self.extractor.extract(session, entry, include_drc=include_drc)

    @staticmethod
    def _design_digest(snapshot: DesignSnapshot) -> str:
        payload = snapshot.to_dict()
        payload.pop("extraction_meta", None)
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    @staticmethod
    def _resolve_output_parent(entry: Path, options: ExecutionOptions) -> Path | None:
        if options.output_dir is None:
            return None
        output_parent = Path(options.output_dir).expanduser().resolve()
        source_root = entry.parent.resolve()
        if output_parent == source_root:
            raise ProjectValidationError("输出目录不能覆盖原始工程目录")
        try:
            output_parent.relative_to(source_root)
        except ValueError:
            pass
        else:
            raise ProjectValidationError(
                "输出目录不能位于原始工程目录内部",
                details={"source_root": str(source_root), "output_dir": str(output_parent)},
            )
        if output_parent.exists() and not output_parent.is_dir():
            raise ProjectValidationError(
                "输出路径已存在且不是目录",
                details={"output_dir": str(output_parent)},
            )
        return output_parent

    def _publish_output(
        self,
        workspace: Any,
        output_parent: Path | None,
        options: ExecutionOptions,
    ) -> Path:
        if output_parent is None:
            return workspace.work_entry
        output_parent.mkdir(parents=True, exist_ok=True)
        base_name = workspace.work_entry.parent.name
        output_root = output_parent / base_name
        if output_root.exists() and not options.overwrite_output:
            suffix = 2
            while (output_parent / f"{base_name}_{suffix}").exists():
                suffix += 1
            output_root = output_parent / f"{base_name}_{suffix}"
        if output_root.exists():
            ensure_relative_inside(output_parent, output_root)
            shutil.rmtree(output_root)
        shutil.copytree(workspace.work_entry.parent, output_root)
        return output_root / workspace.work_entry.name

    def _verify_output_copy(self, workspace: Any, output_project: Path) -> dict[str, Any]:
        work_hash = hash_tree(workspace.work_root)["sha256"]
        if output_project == workspace.work_entry:
            return {
                "status": "pass",
                "content_matches_work_copy": True,
                "published_to_output_dir": False,
                "output_project": str(output_project),
                "work_hash": work_hash,
            }
        output_root = output_project.parent
        output_hash = hash_tree(output_root)["sha256"]
        if output_hash != work_hash:
            self._cleanup_created_output(output_root)
            raise SaveVerificationError(
                "发布后的输出工程与工作副本哈希不一致",
                details={
                    "work_hash": work_hash,
                    "output_hash": output_hash,
                    "output_project": str(output_project),
                },
            )
        try:
            format_validation = validate_project_sources(output_project, self.cli)
        except Exception:
            self._cleanup_created_output(output_root)
            raise
        return {
            "status": "pass",
            "content_matches_work_copy": True,
            "published_to_output_dir": True,
            "output_project": str(output_project),
            "work_hash": work_hash,
            "output_hash": output_hash,
            "format_validation": format_validation,
        }

    @staticmethod
    def _cleanup_created_output(output_root: Path) -> None:
        """Remove only the output directory created by this run."""

        parent = output_root.parent.resolve()
        ensure_relative_inside(parent, output_root)
        if output_root.exists() and output_root.is_dir():
            shutil.rmtree(output_root)

    @staticmethod
    def _error_payload(exc: Exception) -> dict[str, Any]:
        if isinstance(exc, RfAgentError):
            return exc.to_dict()
        return {
            "code": "UNEXPECTED_ERROR",
            "message": f"{type(exc).__name__}: {exc}",
            "details": {"traceback": traceback.format_exc()[-4000:]},
        }
