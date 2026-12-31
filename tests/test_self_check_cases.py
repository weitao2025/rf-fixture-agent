from __future__ import annotations

import pytest

from rf_fixture_agent.assess.risk_assessor import RiskAssessor
from rf_fixture_agent.domain.models import ActionSpec, ChangePlan
from rf_fixture_agent.errors import ParameterValidationError
from rf_fixture_agent.intent.validator import validate_plan
from tests.conftest import make_snapshot


def test_case_a_standard_board_has_complete_data_and_no_critical_risk(config):
    snapshot = make_snapshot()
    # Keep one 50Ω RF run and move the power run away from it; this removes
    # intentional parallel coupling while still exercising every rule family.
    snapshot.lines = [
        {"id": "l_gsm", "net": "GSM_TX", "layer": 1, "x1": 200, "y1": 1250, "x2": 3200, "y2": 1250, "width": 109.05},
        {"id": "l_vbat", "net": "VBAT", "layer": 1, "x1": 400, "y1": 2000, "x2": 3000, "y2": 2000, "width": 50},
    ]
    # Move J2 away from J1 to avoid port-to-port crowding.
    for pad in snapshot.pads:
        if pad["id"] == "J2":
            pad["y"] = 2250
        if pad["id"] == "TP1":
            # A small but DFM-compliant RF test pad keeps probe exposure low.
            pad["width"] = 20
            pad["height"] = 20
    snapshot.vias = [
        # 12 mil (0.305 mm) drill keeps this reference board on standard fab rules;
        # 10 mil (0.254 mm) is now flagged by the DFM drill check.
        {"id": "v_gnd_1", "net": "GND", "x": 1000, "y": 1250, "diameter": 24, "hole_diameter": 12},
        {"id": "v_gnd_2", "net": "GND", "x": 2000, "y": 1250, "diameter": 24, "hole_diameter": 12},
        {"id": "v_gnd_3", "net": "GND", "x": 3000, "y": 1250, "diameter": 24, "hole_diameter": 12},
    ]
    assessment = RiskAssessor(config).assess(snapshot, use_llm=False).to_dict()
    summary = assessment["summary"]

    assert summary["data_complete"] is True
    assert summary["core_rules_executed"] is True
    assert summary["rule_errors"] == []
    assert summary["highest_severity"] in {"NONE", "INFO", "LOW", "MEDIUM"}


def test_case_b_known_defects_are_detected(config):
    snapshot = make_snapshot()
    snapshot.lines = [
        {"id": "l_gsm", "net": "GSM_TX", "layer": 1, "x1": 200, "y1": 1250, "x2": 3200, "y2": 1250, "width": 12},
        {"id": "l_vbat", "net": "VBAT", "layer": 1, "x1": 400, "y1": 1270, "x2": 3000, "y2": 1270, "width": 50},
    ]
    # Remove the GND pours and GND copper near the RF path to emulate a broken
    # reference plane; keep only a distant GND pad so the rule has some data.
    snapshot.pours = []
    snapshot.pads = [
        {"id": "TP_SMALL", "number": "TP_SMALL", "net": "GSM_TX", "layer": 1, "x": 1000, "y": 1000, "width": 15, "height": 15, "rotation": 0, "pad_type": "TEST", "parent_component_id": None},
        {"id": "GND_FAR", "number": "GND_FAR", "net": "GND", "layer": 1, "x": 3900, "y": 2400, "width": 60, "height": 60, "rotation": 0, "pad_type": "NORMAL", "parent_component_id": None},
    ]
    snapshot.vias = []
    assessment = RiskAssessor(config).assess(snapshot, use_llm=False).to_dict()
    rule_ids = {item["rule_id"] for item in assessment["findings"]}

    assert {"rf_power_parallel_coupling", "ground_return_continuity", "dfm_basic"} <= rule_ids
    assert any(item["rule_id"] == "rf_power_parallel_coupling" and item["severity"] in {"HIGH", "CRITICAL"} for item in assessment["findings"])
    assert any(item["rule_id"] == "dfm_basic" and "TP_SMALL" in item["primitive_ids"] for item in assessment["findings"])


def test_case_c_incomplete_input_and_invalid_parameters_are_rejected(config):
    snapshot = make_snapshot()
    snapshot.stackup = {}
    snapshot.board_outline = []
    assessment = RiskAssessor(config).assess(snapshot, use_llm=False).to_dict()
    assert assessment["summary"]["data_complete"] is False
    assert assessment["summary"]["core_rules_executed"] is False
    assert {item["code"] for item in assessment["summary"]["data_gaps"]} >= {"MISSING_BOARD_OUTLINE", "MISSING_STACKUP"}

    plan = ChangePlan(
        instruction="invalid parameter conflict",
        actions=[ActionSpec("change_trace_width", {"net": "GSM_TX", "target_width_mil": 999})],
    )
    with pytest.raises(ParameterValidationError):
        validate_plan(plan, snapshot, config)
