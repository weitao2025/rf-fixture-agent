from __future__ import annotations

from collections import Counter
from typing import Any

from ..domain.models import AssessmentResult, DesignSnapshot, RiskFinding
from ..rules.engine import RuleEngine
from .conflicts import detect_rule_conflicts
from .cost import estimate_change_cost
from .data_quality import snapshot_data_gaps
from .llm_reasoner import reason_about_geometry
from .scorer import build_assessment


CORE_RULE_IDS = (
    "rf_power_parallel_coupling",
    "rf_port_ground_continuity",
    "test_point_clearance",
    "rf_high_current_crosstalk",
)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def finding_from_dict(item: dict[str, Any]) -> RiskFinding:
    return RiskFinding(
        rule_id=str(item.get("rule_id")),
        severity=str(item.get("severity")),
        score=_safe_float(item.get("score", 0)),
        coordinates=list(item.get("coordinates") or []),
        primitive_ids=list(item.get("primitive_ids") or []),
        nets=list(item.get("nets") or []),
        layer_ids=[
            int(value)
            for value in (item.get("layer_ids") or [])
            if isinstance(value, (int, float, str)) and str(value).strip().lstrip("-").isdigit()
        ],
        metrics=dict(item.get("metrics") or {}),
        reason=str(item.get("reason", "")),
        recommendation=str(item.get("recommendation", "")),
        confidence=str(item.get("confidence", "B")),
        basis_label=str(item.get("basis_label") or "【硬规则】"),
        uncertainty=str(
            item.get("uncertainty")
            or "固定规则阈值判定，结果可离线复现；需工程师复核物理准确性。"
        ),
        cost_assessment=dict(item.get("cost_assessment") or {}),
    )


class RiskAssessor:
    """Unified RF risk assessment entry point.

    Fixed rules are always evaluated first and remain authoritative.  The LLM
    receives a compact geometry digest and may only add clearly-labelled
    advisory risks that cite real EDA primitive IDs.
    """

    def __init__(self, config: Any):
        self.config = config
        self.engine = RuleEngine(config)

    def evaluate_rules(self, snapshot: DesignSnapshot) -> dict[str, Any]:
        result = self.engine.evaluate(snapshot)
        for item in result.get("findings", []):
            if not isinstance(item, dict):
                continue
            item.setdefault("basis_label", "【硬规则】")
            item.setdefault(
                "uncertainty",
                "固定规则阈值判定，结果可离线复现；需工程师复核物理准确性。",
            )
            if not item.get("cost_assessment"):
                item["cost_assessment"] = estimate_change_cost(item, snapshot, self.config)
        return result

    def assess(
        self,
        snapshot: DesignSnapshot,
        *,
        use_llm: bool | None = None,
        evaluation: dict[str, Any] | None = None,
    ) -> AssessmentResult:
        rule_result = evaluation if evaluation is not None else self.evaluate_rules(snapshot)
        findings = [finding_from_dict(item) for item in rule_result.get("findings", [])]
        for finding in findings:
            if not finding.cost_assessment:
                finding.cost_assessment = estimate_change_cost(finding, snapshot, self.config)
        assessment = build_assessment(findings, self.config.rules)
        data_gaps = snapshot_data_gaps(snapshot)
        registered_rule_ids = [rule_id for rule_id, _ in self.engine.rules]
        rule_error_ids = {
            str(item.get("rule_id"))
            for item in (rule_result.get("rule_errors") or [])
            if isinstance(item, dict)
        }
        core_status = {
            rule_id: {
                "registered": rule_id in registered_rule_ids,
                "executed": rule_id in registered_rule_ids and rule_id not in rule_error_ids,
                "finding_count": sum(1 for finding in findings if finding.rule_id == rule_id),
            }
            for rule_id in CORE_RULE_IDS
        }
        rule_conflicts = detect_rule_conflicts(findings, snapshot, self.config)
        assessment.summary.update(
            {
                "rule_count": len(registered_rule_ids),
                "registered_rule_ids": registered_rule_ids,
                "core_rule_ids": list(CORE_RULE_IDS),
                "core_rule_status": core_status,
                "core_rules_executed": all(item["executed"] for item in core_status.values())
                and not data_gaps,
                "rule_errors": list(rule_result.get("rule_errors") or []),
                "data_complete": not data_gaps,
                "data_gap_count": len(data_gaps),
                "data_gaps": data_gaps,
                "rule_conflicts": rule_conflicts,
                "rule_conflict_count": len(rule_conflicts),
            }
        )

        llm_advisory = None
        if use_llm is not False:
            llm_advisory = reason_about_geometry(
                snapshot,
                list(rule_result.get("findings") or []),
                assessment.summary,
                self.config,
            )
        assessment.llm_advisory = llm_advisory
        llm_risks = list((llm_advisory or {}).get("risks") or [])
        llm_severity = Counter(str(item.get("severity") or "INFO") for item in llm_risks if isinstance(item, dict))
        assessment.summary["llm_advisory_enabled"] = bool((llm_advisory or {}).get("enabled"))
        assessment.summary["llm_risk_count"] = len(llm_risks)
        assessment.summary["llm_highest_severity"] = next(
            (level for level in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO") if llm_severity.get(level)),
            "NONE",
        )
        assessment.summary["risk_list_total"] = len(findings) + len(llm_risks)
        assessment.summary["llm_error"] = (llm_advisory or {}).get("error")
        assessment.summary["basis_counts"] = {
            "fixed_rule": len(findings),
            "llm_reasoning": len(llm_risks),
        }
        return assessment
