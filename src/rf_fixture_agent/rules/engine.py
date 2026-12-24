from __future__ import annotations

from typing import Any, Callable

from ..domain.models import DesignSnapshot, RiskFinding
from . import (
    dfm_basic,
    ground_return,
    harmonic,
    impedance,
    impedance_discontinuity,
    port_isolation,
    probe,
    rf_high_current,
    rf_port_ground,
    rf_power_parallel,
    test_point_clearance,
)


RuleFn = Callable[[DesignSnapshot, Any], list[RiskFinding]]


class RuleEngine:
    """Deterministic, offline-first rule engine."""

    def __init__(self, config: Any):
        self.config = config
        self.rules: list[tuple[str, RuleFn]] = [
            (impedance.RULE_ID, impedance.evaluate),
            (impedance_discontinuity.RULE_ID, impedance_discontinuity.evaluate),
            (harmonic.RULE_ID, harmonic.evaluate),
            (rf_high_current.RULE_ID, rf_high_current.evaluate),
            (ground_return.RULE_ID, ground_return.evaluate),
            (port_isolation.RULE_ID, port_isolation.evaluate),
            (probe.RULE_ID, probe.evaluate),
            (rf_power_parallel.RULE_ID, rf_power_parallel.evaluate),
            (rf_port_ground.RULE_ID, rf_port_ground.evaluate),
            (test_point_clearance.RULE_ID, test_point_clearance.evaluate),
            (dfm_basic.RULE_ID, dfm_basic.evaluate),
        ]

    def evaluate(self, snapshot: DesignSnapshot) -> dict[str, Any]:
        findings: list[RiskFinding] = []
        rule_errors: list[dict[str, Any]] = []
        for rule_id, function in self.rules:
            try:
                findings.extend(function(snapshot, self.config))
            except Exception as exc:  # A rule failure must not hide other rules.
                rule_errors.append({"rule_id": rule_id, "error": f"{type(exc).__name__}: {exc}"})
        deduped = self._dedupe(findings)
        deduped.sort(key=lambda item: item.score, reverse=True)
        return {
            "findings": [finding.to_dict() for finding in deduped],
            "rule_errors": rule_errors,
            "rule_count": len(self.rules),
        }

    @staticmethod
    def _dedupe(findings: list[RiskFinding]) -> list[RiskFinding]:
        result: dict[tuple[str, str, int, int], RiskFinding] = {}
        for finding in findings:
            coordinate = finding.coordinates[0] if finding.coordinates else {"x": 0, "y": 0}
            key = (
                finding.rule_id,
                "|".join(sorted(finding.nets)),
                round(float(coordinate.get("x", 0)) / 50.0),
                round(float(coordinate.get("y", 0)) / 50.0),
            )
            existing = result.get(key)
            if existing is None or finding.score > existing.score:
                result[key] = finding
        return list(result.values())
