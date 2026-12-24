from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from ..domain.models import AssessmentResult, RiskFinding
from ..rules.base import severity_from_score


def summarize(findings: list[RiskFinding], rules: dict[str, Any]) -> dict[str, Any]:
    severities = Counter(severity_from_score(finding.score, rules) for finding in findings)
    by_rule = Counter(finding.rule_id for finding in findings)
    return {
        "total": len(findings),
        "severity_counts": {level: severities.get(level, 0) for level in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")},
        "rule_counts": dict(sorted(by_rule.items())),
        "highest_severity": next((level for level in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO") if severities.get(level)), "NONE"),
        "highest_score": max((finding.score for finding in findings), default=0.0),
    }


def build_assessment(findings: list[RiskFinding], rules: dict[str, Any], *, llm_advisory: dict[str, Any] | None = None) -> AssessmentResult:
    return AssessmentResult(
        findings=findings,
        generated_at=datetime.now(timezone.utc).isoformat(),
        summary=summarize(findings, rules),
        llm_advisory=llm_advisory,
    )
