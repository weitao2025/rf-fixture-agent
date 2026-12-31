from __future__ import annotations

import json
import tempfile
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .actions.planner import ActionPlanner
from .assess.risk_assessor import RiskAssessor, finding_from_dict
from .config import ConfigBundle
from .domain.models import DesignSnapshot
from .eda.cli import LcedaCli
from .eda.extractor import SnapshotExtractor, remap_snapshot_source
from .eda.session import LcedaSession
from .eda.snapshot_diff import diff_snapshots
from .errors import IntentError, RfAgentError
from .intent.llm_resolver import resolve_intent_hints
from .intent.parser import RuleIntentParser
from .intent.validator import validate_plan
from .report.builder import write_report
from .safety.precheck import precheck_actions
from .safety.project_guard import (
    assert_source_unchanged,
    create_run_workspace,
    validate_project_sources,
    verify_work_copy_changed,
)
from .safety.verification import compare_drc, reopen_and_extract, verify_diff
from .utils.files import copy_project, hash_tree, new_run_id, resolve_project_file, write_json


@dataclass
class RunResult:
    status: str
    run_id: str
    run_dir: str
    report_path: str | None = None
    modified_project: str | None = None
    summary: dict[str, Any] = field(default_factory=dict)
    error: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "run_id": self.run_id,
            "run_dir": self.run_dir,
            "report_path": self.report_path,
            "modified_project": self.modified_project,
            "summary": self.summary,
            "error": self.error,
        }


class RfFixtureAgent:
    """Top-level pipeline: snapshot -> intent -> mutate -> reopen -> assess -> report."""

    def __init__(self, config: ConfigBundle):
        self.config = config
        eda = config.app.eda
        self.cli = LcedaCli(
            str(eda.get("executable", "lceda-pro")),
            open_timeout_ms=int(eda.get("open_timeout_ms", 120000)),
            invoke_timeout_ms=int(eda.get("invoke_timeout_ms", 120000)),
            default_headless=bool(eda.get("headless", True)),
        )
        self.js_dir = config.js_dir
        self.extractor = SnapshotExtractor(self.cli, self.js_dir)
        self.risk_assessor = RiskAssessor(config)
        self.rule_engine = self.risk_assessor.engine
        self.parser = RuleIntentParser()
        self.planner = ActionPlanner(config, config.board_profile)

    def _new_run_dir(self) -> tuple[str, Path]:
        run_id = new_run_id()
        run_dir = self.config.work_root / run_id
        for sub in ("00_input", "01_before", "02_plan", "03_after", "04_report"):
            (run_dir / sub).mkdir(parents=True, exist_ok=True)
        return run_id, run_dir

    def doctor(self) -> dict[str, Any]:
        return {
            "cli": self.cli.doctor_info(),
            "executable": self.cli.executable_path,
            "project_root": str(self.config.root),
        }

    def analyze(self, project: str | Path) -> RunResult:
        entry = resolve_project_file(project)
        run_id, run_dir = self._new_run_dir()
        source_hash = hash_tree(entry.parent)
        write_json(run_dir / "00_input" / "source_hash.json", source_hash)
        format_validation = validate_project_sources(entry, self.cli)
        write_json(run_dir / "00_input" / "format_validation.json", format_validation)
        # ``lceda-pro open`` rewrites the .eprj3 entry on disk (CRLF -> LF), so
        # a read-only analysis opens a throwaway copy and leaves the user's
        # project byte-for-byte unchanged.
        with tempfile.TemporaryDirectory(prefix="rf-analyze-") as tmp:
            work_entry = copy_project(entry, tmp)
            with LcedaSession(self.cli, work_entry) as session:
                snapshot = self.extractor.extract(session, work_entry, include_drc=True)
        snapshot = remap_snapshot_source(snapshot, entry)
        source_after = hash_tree(entry.parent)
        write_json(run_dir / "01_before" / "design_snapshot.json", snapshot.to_dict())
        evaluation = self.risk_assessor.evaluate_rules(snapshot)
        write_json(run_dir / "01_before" / "baseline_risks.json", evaluation)
        assessment = self.risk_assessor.assess(snapshot, evaluation=evaluation)
        write_json(run_dir / "01_before" / "risk_assessment.json", assessment.to_dict())
        generated_at = datetime.now(timezone.utc).isoformat()
        manifest = {
            "run_id": run_id,
            "mode": "analyze",
            "status": "success",
            "generated_at": generated_at,
            "project_file": str(entry),
            "source_hash": source_hash["sha256"],
            "source_hash_after": source_after["sha256"],
            "source_unchanged": source_after["sha256"] == source_hash["sha256"],
            "rule_version": self._rule_version(),
            "rule_errors": evaluation.get("rule_errors", []),
            "snapshot_counts": snapshot.counts(),
            "drc_total": (snapshot.drc or {}).get("totalCount"),
            "disclaimer": self.config.rules.get("disclaimer"),
        }
        report_path = run_dir / "04_report" / "report.html"
        write_report(
            report_path,
            title=self.config.app.report.get("title", "射频测试工装板 AI 改版与隔离风险评估报告"),
            project_name=str((snapshot.project or {}).get("friendlyName") or entry.stem),
            project_file=str(entry),
            before=snapshot,
            after=snapshot,
            assessment=assessment.to_dict(),
            diff={"change_records": []},
            manifest=manifest,
            generated_at=generated_at,
            rules=self.config.rules,
        )
        manifest["report_path"] = str(report_path)
        write_json(run_dir / "run_manifest.json", manifest)
        return RunResult(
            status="success",
            run_id=run_id,
            run_dir=str(run_dir),
            report_path=str(report_path),
            summary={
                "findings": len(evaluation["findings"]),
                "drc_total": (snapshot.drc or {}).get("totalCount"),
                "highest_severity": assessment.summary.get("highest_severity"),
                "highest_score": assessment.summary.get("highest_score"),
                "rule_conflict_count": assessment.summary.get("rule_conflict_count", 0),
                "basis_counts": assessment.summary.get("basis_counts"),
            },
        )

    def revise(
        self,
        project: str | Path,
        instruction: str,
        *,
        dry_run: bool = False,
        use_llm: bool | None = None,
    ) -> RunResult:
        workspace = create_run_workspace(project, self.config.work_root)
        run_dir = workspace.run_dir
        try:
            format_validation = validate_project_sources(workspace.work_entry, self.cli)
            write_json(run_dir / "00_input" / "format_validation.json", format_validation)
            with LcedaSession(self.cli, workspace.work_entry) as session:
                before = self.extractor.extract(session, workspace.work_entry, include_drc=True)
                write_json(run_dir / "01_before" / "design_snapshot.json", before.to_dict())
                plan, intent_llm = self._plan_with_optional_llm(instruction, before, use_llm)
                validate_plan(plan, before, self.config)
                concrete_actions = self.planner.build(plan, before)
                precheck = precheck_actions(concrete_actions, before)
                write_json(
                    run_dir / "02_plan" / "intent.json",
                    {
                        "instruction": instruction,
                        "actions": [action.to_dict() for action in plan.actions],
                        "llm_hints": intent_llm,
                    },
                )
                write_json(run_dir / "02_plan" / "change_plan.json", plan.to_dict())
                write_json(
                    run_dir / "02_plan" / "concrete_actions.json",
                    {"actions": concrete_actions},
                )
                write_json(run_dir / "02_plan" / "precheck.json", precheck)
                if dry_run:
                    evaluation = self.risk_assessor.evaluate_rules(before)
                    write_json(run_dir / "01_before" / "baseline_risks.json", evaluation)
                    return self._finish_dry_run(
                        workspace=workspace,
                        instruction=instruction,
                        before=before,
                        plan=plan,
                        concrete_actions=concrete_actions,
                        evaluation=evaluation,
                        intent_llm=intent_llm,
                    )
                response = session.invoke(
                    code_file=self.js_dir / "apply_action.js",
                    args={"actions": concrete_actions},
                    timeout_s=max(self.config.app.eda.get("invoke_timeout_ms", 120000) / 1000.0, 180.0),
                )
                write_json(run_dir / "02_plan" / "action_result.json", response)
            # The editor wrote to disk; verify the change and reopen from disk.
            verify_work_copy_changed(workspace)
            after = reopen_and_extract(
                self.cli,
                workspace.work_entry,
                self.js_dir,
                include_drc=True,
            )
            write_json(run_dir / "03_after" / "design_snapshot.json", after.to_dict())
            diff = diff_snapshots(before, after)
            write_json(run_dir / "03_after" / "change_log.json", diff)
            verification = verify_diff(before, after, diff)
            drc_compare = compare_drc(before, after, self.config)
            write_json(run_dir / "03_after" / "drc_compare.json", drc_compare)
            post_validation = validate_project_sources(workspace.work_entry, self.cli)
            write_json(run_dir / "03_after" / "format_validation.json", post_validation)
            after_eval = self.risk_assessor.evaluate_rules(after)
            before_eval = self.risk_assessor.evaluate_rules(before)
            write_json(run_dir / "03_after" / "risk_findings.json", after_eval)
            write_json(run_dir / "01_before" / "baseline_risks.json", before_eval)
            assessment = self.risk_assessor.assess(after, evaluation=after_eval)
            write_json(run_dir / "03_after" / "risk_assessment.json", assessment.to_dict())
            llm_advisory = assessment.llm_advisory
            if llm_advisory is not None:
                write_json(run_dir / "03_after" / "llm_advisory.json", llm_advisory)
            generated_at = datetime.now(timezone.utc).isoformat()
            manifest = {
                "run_id": workspace.run_id,
                "mode": "revise",
                "status": "success",
                "generated_at": generated_at,
                "project_file": str(workspace.source_entry),
                "source_hash_before": workspace.source_hash_before["sha256"],
                "source_hash_after": hash_tree(workspace.source_root)["sha256"],
                "work_project": str(workspace.work_entry),
                "work_hash_before": workspace.work_hash_before["sha256"],
                "work_hash_after": hash_tree(workspace.work_root)["sha256"],
                "instruction": instruction,
                "intent_llm": intent_llm,
                "plan": plan.to_dict(),
                "concrete_actions": concrete_actions,
                "format_validation": format_validation,
                "post_format_validation": post_validation,
                "drc_compare": drc_compare,
                "diff_counts": diff.get("counts", {}),
                "verification": verification,
                "snapshot_counts": {"before": before.counts(), "after": after.counts()},
                "rule_errors": after_eval.get("rule_errors", []),
                "rule_version": self._rule_version(),
                "disclaimer": self.config.rules.get("disclaimer"),
            }
            report_path = run_dir / "04_report" / "report.html"
            write_report(
                report_path,
                title=self.config.app.report.get("title", "射频测试工装板 AI 改版与隔离风险评估报告"),
                project_name=str((after.project or {}).get("friendlyName") or workspace.work_entry.stem),
                project_file=str(workspace.work_entry),
                before=before,
                after=after,
                assessment=assessment.to_dict(),
                diff=diff,
                manifest=manifest,
                generated_at=generated_at,
                rules=self.config.rules,
            )
            manifest["report_path"] = str(report_path)
            write_json(run_dir / "run_manifest.json", manifest)
            assert_source_unchanged(workspace)
            return RunResult(
                status="success",
                run_id=workspace.run_id,
                run_dir=str(run_dir),
                report_path=str(report_path),
                modified_project=str(workspace.work_entry),
                summary={
                    "findings": len(after_eval["findings"]),
                    "change_count": sum(diff.get("counts", {}).values()),
                    "drc_before": (before.drc or {}).get("totalCount"),
                    "drc_after": (after.drc or {}).get("totalCount"),
                    "highest_severity": assessment.summary.get("highest_severity"),
                    "highest_score": assessment.summary.get("highest_score"),
                    "rule_conflict_count": assessment.summary.get("rule_conflict_count", 0),
                    "basis_counts": assessment.summary.get("basis_counts"),
                },
            )
        except Exception as exc:
            error = self._error_payload(exc)
            write_json(run_dir / "run_error.json", error)
            manifest = {
                "run_id": workspace.run_id,
                "mode": "revise",
                "status": "failed",
                "error": error,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "project_file": str(workspace.source_entry),
                "work_project": str(workspace.work_entry),
            }
            write_json(run_dir / "run_manifest.json", manifest)
            return RunResult(
                status="failed",
                run_id=workspace.run_id,
                run_dir=str(run_dir),
                error=error,
            )

    def _finish_dry_run(
        self,
        *,
        workspace: Any,
        instruction: str,
        before: DesignSnapshot,
        plan: Any,
        concrete_actions: list[dict[str, Any]],
        evaluation: dict[str, Any],
        intent_llm: dict[str, Any],
    ) -> RunResult:
        assessment = self.risk_assessor.assess(before, evaluation=evaluation)
        generated_at = datetime.now(timezone.utc).isoformat()
        manifest = {
            "run_id": workspace.run_id,
            "mode": "dry_run",
            "status": "success",
            "generated_at": generated_at,
            "project_file": str(workspace.source_entry),
            "instruction": instruction,
            "intent_llm": intent_llm,
            "plan": plan.to_dict(),
            "concrete_actions": concrete_actions,
            "rule_version": self._rule_version(),
            "disclaimer": self.config.rules.get("disclaimer"),
        }
        report_path = workspace.run_dir / "04_report" / "report.html"
        write_report(
            report_path,
            title=self.config.app.report.get("title", "射频测试工装板 AI 改版与隔离风险评估报告"),
            project_name=str((before.project or {}).get("friendlyName") or workspace.source_entry.stem),
            project_file=str(workspace.source_entry),
            before=before,
            after=before,
            assessment=assessment.to_dict(),
            diff={"change_records": []},
            manifest=manifest,
            generated_at=generated_at,
            rules=self.config.rules,
        )
        manifest["report_path"] = str(report_path)
        write_json(workspace.run_dir / "run_manifest.json", manifest)
        return RunResult(
            status="dry_run",
            run_id=workspace.run_id,
            run_dir=str(workspace.run_dir),
            report_path=str(report_path),
            summary={
                "findings": len(evaluation["findings"]),
                "actions": len(concrete_actions),
                "rule_conflict_count": assessment.summary.get("rule_conflict_count", 0),
                "basis_counts": assessment.summary.get("basis_counts"),
            },
        )

    def _rule_version(self) -> str:
        import hashlib

        path = self.config.root / "config" / "rules.yaml"
        if not path.exists():
            return "rules-v1"
        return hashlib.sha256(path.read_bytes()).hexdigest()[:12]

    def _plan_with_optional_llm(
        self,
        instruction: str,
        snapshot: DesignSnapshot,
        use_llm: bool | None,
    ) -> tuple[Any, dict[str, Any]]:
        """Parse deterministically first and only use the LLM on ambiguity.

        Calling the model for every instruction would waste latency and add a
        nondeterministic dependency to a workflow that is normally exact.  The
        hint path runs only when the deterministic parser cannot resolve a
        required slot; its output is filtered against real snapshot values
        before the strict parser retries.
        """

        try:
            plan = self.parser.parse(instruction, snapshot, self.config.board_profile)
        except IntentError:
            enabled = (
                use_llm
                if use_llm is not None
                else bool(self.config.llm.get("enabled"))
            )
            if not enabled:
                raise
            intent_llm = resolve_intent_hints(
                instruction,
                snapshot,
                self.config.board_profile,
                self.config.llm,
            )
            hints = dict(intent_llm.get("hints") or {})
            if not hints:
                raise
            plan = self.parser.parse(
                instruction,
                snapshot,
                self.config.board_profile,
                hints=hints,
            )
            return plan, intent_llm
        return plan, {
            "enabled": False,
            "hints": {},
            "note": "确定性解析已成功，未调用 LLM",
        }

    @staticmethod
    def _finding_from_dict(item: dict[str, Any]) -> Any:
        return finding_from_dict(item)

    @staticmethod
    def _error_payload(exc: Exception) -> dict[str, Any]:
        if isinstance(exc, RfAgentError):
            return exc.to_dict()
        return {
            "code": "UNEXPECTED_ERROR",
            "message": f"{type(exc).__name__}: {exc}",
            "details": {"traceback": traceback.format_exc()[-4000:]},
        }
