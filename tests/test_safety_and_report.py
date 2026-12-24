from __future__ import annotations

import json
from pathlib import Path

import pytest

from rf_fixture_agent.actions.planner import ActionPlanner
from rf_fixture_agent.assess.risk_assessor import RiskAssessor
from rf_fixture_agent.assess.data_quality import snapshot_data_gaps
from rf_fixture_agent.domain.models import DesignSnapshot
from rf_fixture_agent.domain.models import ActionSpec, ChangePlan
from rf_fixture_agent.eda.snapshot_diff import diff_snapshots, structural_guard
from rf_fixture_agent.errors import ParameterValidationError, PrecheckError, ReadbackMismatchError
from rf_fixture_agent.intent.validator import validate_plan
from rf_fixture_agent.report.builder import build_html
from rf_fixture_agent.report.generator import generate_report
from rf_fixture_agent.safety.precheck import precheck_actions
from rf_fixture_agent.safety.verification import verify_diff


def test_diff_detects_line_resegmentation(snapshot: DesignSnapshot):
    before = snapshot
    after = DesignSnapshot.from_dict(before.to_dict())
    old = before.lines[0]
    after.lines = [
        {**old, "id": "l_gsm_a", "x2": 1700.0},
        {**old, "id": "l_gsm_b", "x1": 1700.0},
        *before.lines[1:],
    ]
    diff = diff_snapshots(before, after)
    assert len(diff["removed"]) == 1
    assert len(diff["added"]) == 2
    result = verify_diff(before, after, diff)
    assert result["status"] == "pass"
    assert "l_gsm" in result["accepted_line_resegmentation"]


def test_diff_allows_width_change(snapshot: DesignSnapshot):
    before = snapshot
    after = DesignSnapshot.from_dict(before.to_dict())
    after.lines = [dict(line) for line in before.lines]
    after.lines[0]["width"] = 20
    diff = diff_snapshots(before, after)
    result = verify_diff(before, after, diff)
    assert result["status"] == "pass"
    assert diff["modified"][0]["changes"]["width"]["after"] == 20


def test_diff_rejects_non_line_removal(snapshot: DesignSnapshot):
    before = snapshot
    after = DesignSnapshot.from_dict(before.to_dict())
    after.pads = [pad for pad in before.pads if pad["id"] != "GND1"]
    diff = diff_snapshots(before, after)
    with pytest.raises(ReadbackMismatchError):
        verify_diff(before, after, diff)


def test_structural_guard_detects_net_set_change(snapshot: DesignSnapshot):
    before = snapshot
    after = DesignSnapshot.from_dict(before.to_dict())
    after.nets = before.nets[:-1]
    diff = diff_snapshots(before, after)
    warnings = structural_guard(before, after, diff)
    assert any("网络集合" in warning for warning in warnings)


def test_precheck_rejects_outside_board(snapshot: DesignSnapshot):
    actions = [{"op": "add_test_point", "params": {"x": -1, "y": 10}}]
    with pytest.raises(PrecheckError):
        precheck_actions(actions, snapshot)


def test_precheck_accepts_inside_board(snapshot: DesignSnapshot):
    actions = [{"op": "add_test_point", "params": {"x": 100, "y": 100}}]
    result = precheck_actions(actions, snapshot)
    assert result["status"] == "pass"
    assert result["count"] == 1


def test_precheck_rejects_missing_board_outline(snapshot: DesignSnapshot):
    snapshot.board_outline = []
    actions = [{"op": "add_test_point", "params": {"x": 100, "y": 100}}]
    with pytest.raises(PrecheckError) as error:
        precheck_actions(actions, snapshot)
    assert error.value.details["reason"] == "MISSING_BOARD_OUTLINE"


def test_validator_rejects_missing_board_outline(snapshot: DesignSnapshot, config):
    snapshot.board_outline = []
    plan = ChangePlan(
        instruction="bad",
        actions=[ActionSpec("change_trace_width", {"net": "GSM_TX", "target_width_mil": 20})],
    )
    with pytest.raises(ParameterValidationError) as error:
        validate_plan(plan, snapshot, config)
    assert error.value.details["reason"] == "MISSING_BOARD_OUTLINE"


def test_validator_rejects_trace_width_change_without_stackup(snapshot: DesignSnapshot, config):
    snapshot.stackup = {}
    plan = ChangePlan(
        instruction="bad",
        actions=[ActionSpec("change_trace_width", {"net": "GSM_TX", "target_width_mil": 20})],
    )
    with pytest.raises(ParameterValidationError) as error:
        validate_plan(plan, snapshot, config)
    assert error.value.details["reason"] == "MISSING_STACKUP"


def test_planner_ignores_locked_line_that_does_not_match_expected_width(snapshot: DesignSnapshot, config):
    snapshot.lines = [
        {
            "id": "l_gsm",
            "net": "GSM_TX",
            "layer": 1,
            "x1": 200,
            "y1": 1250,
            "x2": 3200,
            "y2": 1250,
            "width": 12,
            "locked": False,
        },
        {
            "id": "l_gsm_locked",
            "net": "GSM_TX",
            "layer": 1,
            "x1": 200,
            "y1": 2200,
            "x2": 3200,
            "y2": 2200,
            "width": 50,
            "locked": True,
        },
    ]
    plan = ChangePlan(
        instruction="只修改 12 mil 的 GSM_TX 走线",
        actions=[
            ActionSpec(
                "change_trace_width",
                {"net": "GSM_TX", "layer": 1, "expected_width_mil": 12, "target_width_mil": 20},
            )
        ],
    )
    actions = ActionPlanner(config, config.board_profile).build(plan, snapshot)
    assert actions[0]["params"]["primitives"] == [
        {"id": "l_gsm", "type": "LINE", "before_width": 12.0}
    ]


def test_planner_accounts_for_test_pad_radius_at_board_edge(snapshot: DesignSnapshot, config):
    snapshot.pads = []
    snapshot.lines = []
    plan = ChangePlan(
        instruction="靠近板边放置测试点",
        actions=[
            ActionSpec(
                "add_test_point",
                {"net": "GSM_TX", "layer": 1, "x_mm": 0.8, "y_mm": 2.0, "diameter_mm": 2.0},
            )
        ],
    )
    with pytest.raises(PrecheckError):
        ActionPlanner(config, config.board_profile).build(plan, snapshot)


def test_empty_snapshot_is_not_reported_as_clean(config):
    assessment = RiskAssessor(config).assess(DesignSnapshot(), use_llm=False)
    summary = assessment.to_dict()["summary"]
    assert summary["data_complete"] is False
    assert summary["core_rules_executed"] is False
    assert summary["data_gap_count"] > 0


def test_missing_ground_geometry_is_reported_as_data_gap(snapshot: DesignSnapshot):
    snapshot.pours = []
    snapshot.pads = [pad for pad in snapshot.pads if pad.get("net") != "GND"]
    snapshot.lines = [line for line in snapshot.lines if line.get("net") != "GND"]
    gaps = snapshot_data_gaps(snapshot)
    assert any(item["code"] == "MISSING_GROUND_GEOMETRY" for item in gaps)


def test_html_report_shows_data_gap_warning(snapshot: DesignSnapshot):
    snapshot.stackup = {}
    html = build_html(
        title="数据完整性测试",
        project_name="unit_fixture",
        project_file="unit.eprj3",
        before=snapshot,
        after=snapshot,
        assessment={"summary": {}, "findings": [], "llm_advisory": None},
        diff={"change_records": []},
        manifest={"rule_version": "test-rules"},
        generated_at="2026-01-01T00:00:00+00:00",
        rules={"disclaimer": "仅辅助评估，不能替代射频仿真或实验室测量。"},
    )
    assert "数据完整性警告" in html
    assert "MISSING_STACKUP" in html
    assert "不代表该工程无风险" in html


def test_html_report_contains_risk_and_disclaimer(snapshot: DesignSnapshot, config):
    finding = {
        "rule_id": "harmonic_coupling",
        "severity": "HIGH",
        "score": 73.8,
        "coordinates": [{"x": 1239.37, "y": 1200.0, "unit": "mil"}],
        "primitive_ids": ["l_gsm", "l_pa"],
        "nets": ["GSM_TX", "PA_OUT"],
        "layer_ids": [1],
        "metrics": {"parallel_length_mm": 20.32},
        "reason": "测试风险原因",
        "recommendation": "增加间距",
        "confidence": "B",
    }
    html = build_html(
        title="射频测试报告",
        project_name="unit_fixture",
        project_file="unit.eprj3",
        before=snapshot,
        after=snapshot,
        assessment={
            "summary": {
                "total": 1,
                "highest_severity": "HIGH",
                "highest_score": 73.8,
                "severity_counts": {"HIGH": 1},
                "rule_counts": {"harmonic_coupling": 1},
            },
            "findings": [finding],
            "llm_advisory": None,
        },
        diff={
            "change_records": [
                {
                    "op": "change_trace_width",
                    "primitive_type": "LINE",
                    "primitive_id": "l_gsm",
                    "before": {"net": "GSM_TX", "layer": 1, "x1": 200, "y1": 1250, "x2": 3200, "y2": 1250, "width": 12},
                    "after": {"net": "GSM_TX", "layer": 1, "x1": 200, "y1": 1250, "x2": 3200, "y2": 1250, "width": 20},
                }
            ]
        },
        manifest={"rule_version": "test-rules"},
        generated_at="2026-01-01T00:00:00+00:00",
        rules={"disclaimer": "仅辅助评估，不能替代射频仿真或实验室测量。"},
    )
    assert "仅辅助评估，不能替代射频仿真或实验室测量" in html
    assert "本评估为辅助参考，不等同 SI/PI 仿真。" in html
    assert "harmonic_coupling" in html
    assert "1239.37" in html
    assert "change_trace_width" in html
    assert "width: 12" in html or "12.00 mil" in html
    assert "<svg" in html
    assert "LLM 增强未启用" in html


def test_html_report_renders_llm_geometry_risks(snapshot: DesignSnapshot):
    html = build_html(
        title="射频测试报告",
        project_name="unit_fixture",
        project_file="unit.eprj3",
        before=snapshot,
        after=snapshot,
        assessment={
            "summary": {
                "total": 0,
                "highest_severity": "NONE",
                "highest_score": 0,
                "severity_counts": {},
                "rule_counts": {},
            },
            "findings": [],
            "llm_advisory": {
                "enabled": True,
                "risks": [
                    {
                        "rule_id": "rf_power_parallel_coupling",
                        "severity": "HIGH",
                        "score": 70.0,
                        "coordinates": [{"x": 1000.0, "y": 1200.0, "unit": "mil"}],
                        "primitive_ids": ["l_gsm", "l_vbat"],
                        "nets": ["GSM_TX", "VBAT"],
                        "layer_ids": [1],
                        "metrics": {"source": "llm_geometry_reasoning"},
                        "reason": "LLM 几何推理说明",
                        "recommendation": "增加地屏蔽",
                        "confidence": "B",
                    }
                ],
                "notes": ["待复核"],
                "disclaimer": "本评估为辅助参考，不等同 SI/PI 仿真。",
            },
        },
        diff={"change_records": []},
        manifest={"rule_version": "test-rules"},
        generated_at="2026-01-01T00:00:00+00:00",
        rules={"disclaimer": "仅辅助评估，不能替代射频仿真或实验室测量。"},
    )
    assert "LLM 几何推理说明" in html
    assert "rf_power_parallel_coupling" in html
    assert "l_gsm, l_vbat" in html
    assert "本评估为辅助参考，不等同 SI/PI 仿真。" in html


def test_generate_report_accepts_external_risk_list_and_change_records(tmp_path: Path, snapshot: DesignSnapshot):
    snapshot_path = tmp_path / "design_snapshot.json"
    snapshot_path.write_text(json.dumps(snapshot.to_dict(), ensure_ascii=False), encoding="utf-8")
    risks_path = tmp_path / "risks.json"
    risks_path.write_text(
        json.dumps(
            {
                "findings": [
                    {
                        "rule_id": "rf_power_parallel_coupling",
                        "severity": "HIGH",
                        "score": 72.0,
                        "coordinates": [{"x": 1700.0, "y": 1100.0, "unit": "mil"}],
                        "nets": ["PA_OUT", "VBAT"],
                        "layer_ids": [1],
                        "reason": "外部风险列表原因",
                        "recommendation": "外部风险列表建议",
                    }
                ],
                "risk_list": [],
                "summary": {
                    "total": 1,
                    "highest_severity": "HIGH",
                    "highest_score": 72.0,
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    changes_path = tmp_path / "changes.json"
    changes_path.write_text(
        json.dumps(
            {
                "change_records": [
                    {
                        "op": "change_trace_width",
                        "primitive_type": "LINE",
                        "primitive_id": "l_gsm",
                        "before": {"net": "GSM_TX", "layer": 1, "x1": 200, "y1": 1250, "x2": 3200, "y2": 1250, "width": 12},
                        "after": {"net": "GSM_TX", "layer": 1, "x1": 200, "y1": 1250, "x2": 3200, "y2": 1250, "width": 20},
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    output_path = tmp_path / "report.html"
    result = generate_report(
        snapshot_path=snapshot_path,
        risks_path=risks_path,
        changes_path=changes_path,
        output_path=output_path,
        title="外部报告测试",
        rules={"disclaimer": "本评估为辅助参考，不等同 SI/PI 仿真。"},
    )
    assert result["status"] == "ok"
    assert result["finding_count"] == 1
    assert result["change_count"] == 1
    html = output_path.read_text(encoding="utf-8")
    assert "外部风险列表原因" in html
    assert "change_trace_width" in html
    assert "1700.0, 1100.0" in html
    assert "<svg" in html
    assert "本评估为辅助参考，不等同 SI/PI 仿真。" in html


def test_generate_report_accepts_loader_json_and_mm_coordinates(tmp_path: Path):
    loader = {
        "schema": "rf-fixture-agent/project-loader",
        "schema_version": "1.0.0",
        "meta": {"project_hash": "loader-hash"},
        "project": {"name": "loader_fixture"},
        "pcb": {"name": "PCB1"},
        "layers": [{"id": 1, "name": "Top", "type": "TOP", "kind": "copper"}],
        "pads": [
            {
                "id": "TP1",
                "number": "TP1",
                "net": "GSM_TX",
                "layer": 1,
                "x_mil": 1000.0,
                "y_mil": 1200.0,
                "width_mil": 60.0,
                "height_mil": 60.0,
                "pad_type": "TEST",
            }
        ],
        "tracks": {
            "lines": [
                {
                    "id": "l1",
                    "net": "GSM_TX",
                    "layer": 1,
                    "x1_mil": 0.0,
                    "y1_mil": 1200.0,
                    "x2_mil": 2000.0,
                    "y2_mil": 1200.0,
                    "width_mil": 12.0,
                }
            ],
            "arcs": [],
            "polylines": [],
        },
        "pours": [],
        "vias": [],
        "drc": {"totalCount": 0},
        "board": {
            "outline_polygons": [
                {
                    "points_mil": [
                        {"x_mil": 0.0, "y_mil": 0.0},
                        {"x_mil": 3000.0, "y_mil": 0.0},
                        {"x_mil": 3000.0, "y_mil": 2000.0},
                        {"x_mil": 0.0, "y_mil": 2000.0},
                    ]
                }
            ]
        },
    }
    snapshot_path = tmp_path / "parsed.json"
    snapshot_path.write_text(json.dumps(loader, ensure_ascii=False), encoding="utf-8")
    risks_path = tmp_path / "risks.json"
    risks_path.write_text(
        json.dumps(
            [
                {
                    "rule_id": "test_point_clearance",
                    "severity": "MEDIUM",
                    "score": 50,
                    "coordinates": [{"x_mm": 25.4, "y_mm": 30.48}],
                    "reason": "mm 坐标转换测试",
                    "recommendation": "保持避让",
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    output_path = tmp_path / "loader_report.html"
    result = generate_report(
        snapshot_path=snapshot_path,
        risks_path=risks_path,
        changes_path=None,
        output_path=output_path,
        rules={"disclaimer": "本评估为辅助参考，不等同 SI/PI 仿真。"},
    )
    assert result["finding_count"] == 1
    html = output_path.read_text(encoding="utf-8")
    assert "1000.0, 1200.0" in html
    assert "mm 坐标转换测试" in html


def test_generate_report_rejects_empty_snapshot(tmp_path: Path):
    snapshot_path = tmp_path / "empty_snapshot.json"
    snapshot_path.write_text(
        json.dumps(DesignSnapshot().to_dict(), ensure_ascii=False),
        encoding="utf-8",
    )
    risks_path = tmp_path / "risks.json"
    risks_path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="最小 PCB 数据"):
        generate_report(
            snapshot_path=snapshot_path,
            risks_path=risks_path,
            changes_path=None,
            output_path=tmp_path / "empty_report.html",
        )
