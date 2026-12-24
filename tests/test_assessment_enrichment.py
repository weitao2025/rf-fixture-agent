from __future__ import annotations

from rf_fixture_agent.assess.conflicts import detect_rule_conflicts
from rf_fixture_agent.assess.cost import estimate_change_cost
from rf_fixture_agent.assess.risk_assessor import RiskAssessor
from rf_fixture_agent.domain.models import AssessmentResult, RiskFinding
from rf_fixture_agent.report.builder import build_html
from tests.conftest import make_snapshot


def _finding(
    rule_id: str,
    *,
    primitive_ids: list[str] | None = None,
    nets: list[str] | None = None,
    metrics: dict | None = None,
    coordinates: list[dict] | None = None,
    score: float = 70.0,
    severity: str = "HIGH",
) -> RiskFinding:
    return RiskFinding(
        rule_id=rule_id,
        severity=severity,
        score=score,
        coordinates=coordinates or [{"x": 1000.0, "y": 1200.0, "unit": "mil"}],
        primitive_ids=primitive_ids or ["l_gsm"],
        nets=nets or ["GSM_TX"],
        layer_ids=[1],
        metrics=metrics or {},
        reason="测试原因",
        recommendation="测试建议",
        confidence="B",
    )


def test_fixed_findings_have_basis_uncertainty_and_cost(snapshot, config):
    payload = RiskAssessor(config).assess(snapshot, use_llm=False).to_dict()
    assert payload["findings"]
    assert payload["summary"]["basis_counts"]["fixed_rule"] == len(payload["findings"])
    for item in payload["findings"]:
        assert item["basis_label"] == "【硬规则】"
        assert item["uncertainty"]
        cost = item["cost_assessment"]
        assert {"cost_level", "manufacturing", "probe", "other_rf_channels", "summary"} <= set(cost)


def test_llm_risk_defaults_are_labelled_and_unverified():
    result = AssessmentResult(
        findings=[],
        generated_at="2026-01-01T00:00:00+00:00",
        llm_advisory={
            "enabled": True,
            "risks": [
                {
                    "rule_id": "rf_power_parallel_coupling",
                    "severity": "HIGH",
                    "confidence": "B",
                    "reason": "LLM 辅助推理",
                    "recommendation": "人工复核",
                }
            ],
        },
    )
    item = result.to_dict()["risk_list"][0]
    assert item["basis_label"] == "【AI推理】"
    assert "未进行电磁场求解" in item["uncertainty"]
    assert item["cost_assessment"]["cost_level"] == "UNVERIFIED"
    assert item["cost_assessment"]["manufacturing"]


def test_cost_estimation_covers_three_required_dimensions(snapshot, config):
    for rule_id in (
        "impedance_50ohm",
        "harmonic_coupling",
        "rf_power_parallel_coupling",
        "rf_port_ground_continuity",
        "test_point_clearance",
        "rf_high_current_crosstalk",
        "test_port_isolation",
        "probe_interference",
        "dfm_basic",
    ):
        cost = estimate_change_cost(_finding(rule_id), snapshot, config)
        assert cost["cost_level"] in {"LOW", "MEDIUM", "HIGH"}
        assert cost["manufacturing"]
        assert cost["probe"]
        assert cost["other_rf_channels"]
        assert cost["summary"]


def test_impedance_target_above_safety_limit_is_reported_as_conflict(snapshot, config):
    finding = _finding(
        "impedance_50ohm",
        primitive_ids=["l_gsm"],
        metrics={"target_width_mil": 999.0},
    )
    conflicts = detect_rule_conflicts([finding], snapshot, config)
    assert any(item["code"] == "IMPEDANCE_TARGET_EXCEEDS_MAX_WIDTH" for item in conflicts)
    conflict = next(item for item in conflicts if item["code"] == "IMPEDANCE_TARGET_EXCEEDS_MAX_WIDTH")
    assert conflict["auto_resolved"] is False
    assert "不自动" in conflict["resolution_policy"]
    assert "impedance_50ohm" in conflict["rule_ids"]


def test_impedance_widening_vs_clearance_is_reported_without_auto_choice(snapshot, config):
    finding = _finding(
        "impedance_50ohm",
        primitive_ids=["l_pa"],
        nets=["PA_OUT"],
        score=75.0,
        metrics={"target_width_mil": 109.05},
    )
    conflicts = detect_rule_conflicts([finding], snapshot, config)
    assert any(item["code"] == "IMPEDANCE_WIDTH_VS_CLEARANCE" for item in conflicts)
    conflict = next(item for item in conflicts if item["code"] == "IMPEDANCE_WIDTH_VS_CLEARANCE")
    assert conflict["details"]["blocking_primitives"]
    assert conflict["basis_label"] == "【硬规则】"
    assert "安全硬约束优先" in conflict["resolution_policy"]


def test_dfm_and_probe_pad_objectives_are_listed_as_tradeoff(config):
    dfm = _finding(
        "dfm_basic",
        primitive_ids=["TP_SMALL"],
        metrics={"pad_diameter_mm": 0.381, "minimum_mm": 0.5},
        score=80.0,
    )
    probe = _finding(
        "probe_interference",
        primitive_ids=["TP_SMALL"],
        metrics={"pad_diameter_mm": 0.381},
        score=42.0,
        severity="MEDIUM",
    )
    conflicts = detect_rule_conflicts([dfm, probe], make_snapshot(), config)
    assert any(item["code"] == "DFM_PAD_MIN_VS_PROBE_EXPOSURE" for item in conflicts)


def test_port_isolation_and_probe_density_conflict(config):
    port = _finding(
        "test_port_isolation",
        primitive_ids=["J1"],
        nets=["GSM_TX", "HARM_MEAS"],
        coordinates=[{"x": 1000.0, "y": 1000.0, "unit": "mil"}],
        score=65.0,
    )
    probe = _finding(
        "probe_interference",
        primitive_ids=["TP1"],
        coordinates=[{"x": 1100.0, "y": 1000.0, "unit": "mil"}],
        score=35.0,
        severity="LOW",
    )
    conflicts = detect_rule_conflicts([port, probe], make_snapshot(), config)
    assert any(item["code"] == "PORT_ISOLATION_VS_PROBE_ACCESS" for item in conflicts)


def test_html_report_renders_basis_cost_and_rule_conflicts(snapshot, config):
    assessment = RiskAssessor(config).assess(snapshot, use_llm=False).to_dict()
    html = build_html(
        title="射频测试报告",
        project_name="unit_fixture",
        project_file="unit.eprj3",
        before=snapshot,
        after=snapshot,
        assessment=assessment,
        diff={"change_records": []},
        manifest={"rule_version": "test-rules"},
        generated_at="2026-01-01T00:00:00+00:00",
        rules=config.rules,
    )
    assert "【硬规则】" in html
    assert "修改代价" in html
    assert "规则冲突（未自动取舍）" in html
    assert "IMPEDANCE_WIDTH_VS_CLEARANCE" in html
    assert "工具边界" in html
    assert "不能替代射频仿真" in html


def test_external_report_preserves_basis_and_cost(snapshot):
    finding = _finding(
        "harmonic_coupling",
        metrics={"parallel_length_mm": 20.0},
    ).to_dict()
    finding["basis_label"] = "【硬规则】"
    finding["uncertainty"] = "外部输入的不确定性说明"
    finding["cost_assessment"] = {
        "cost_level": "MEDIUM",
        "manufacturing": "外部加工说明",
        "probe": "外部探针说明",
        "other_rf_channels": "外部通道说明",
        "summary": "外部代价摘要",
    }
    html = build_html(
        title="外部报告",
        project_name="unit_fixture",
        project_file="unit.eprj3",
        before=snapshot,
        after=snapshot,
        assessment={"summary": {"total": 1, "highest_severity": "HIGH", "highest_score": 70}, "findings": [finding], "llm_advisory": None},
        diff={"change_records": []},
        manifest={"rule_version": "external"},
        generated_at="2026-01-01T00:00:00+00:00",
        rules={"disclaimer": "测试免责声明"},
    )
    assert "外部输入的不确定性说明" in html
    assert "外部加工说明" in html
    assert "外部代价摘要" in html
