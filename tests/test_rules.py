from __future__ import annotations

from collections import Counter
from dataclasses import replace

import pytest

from rf_fixture_agent.domain.models import DesignSnapshot
from rf_fixture_agent.assess.risk_assessor import CORE_RULE_IDS, RiskAssessor
from rf_fixture_agent.rules import (
    dfm_basic,
    impedance,
    impedance_discontinuity,
    port_isolation,
    probe,
    rf_high_current,
    rf_port_ground,
    rf_power_parallel,
    test_point_clearance,
)
from rf_fixture_agent.rules.engine import RuleEngine
from tests.conftest import make_snapshot


def test_rule_engine_registers_eleven_rf_rules(snapshot: DesignSnapshot, config):
    result = RuleEngine(config).evaluate(snapshot)
    assert result["rule_errors"] == []
    rule_ids = Counter(item["rule_id"] for item in result["findings"])
    registered = {rule_id for rule_id, _ in RuleEngine(config).rules}
    assert result["rule_count"] == 11
    assert set(rule_ids) <= registered
    assert set(CORE_RULE_IDS) <= registered
    assert {
        "harmonic_coupling",
        "rf_high_current_crosstalk",
        "ground_return_continuity",
        "test_port_isolation",
        "probe_interference",
        "impedance_50ohm",
        "impedance_discontinuity",
        "dfm_basic",
    } <= registered
    assert all(item["coordinates"] for item in result["findings"])
    assert all(item["reason"] for item in result["findings"])
    assert all(item["recommendation"] for item in result["findings"])
    assert max(item["score"] for item in result["findings"]) >= 60


def test_rule_engine_is_deterministic(snapshot: DesignSnapshot, config):
    first = RuleEngine(config).evaluate(snapshot)
    second = RuleEngine(config).evaluate(snapshot)
    assert first == second


def test_rule_engine_reports_data_gap_without_ground(snapshot: DesignSnapshot, config):
    snapshot.pours = []
    snapshot.pads = [pad for pad in snapshot.pads if pad.get("net") != "GND"]
    result = RuleEngine(config).evaluate(snapshot)
    ground = [item for item in result["findings"] if item["rule_id"] == "ground_return_continuity"]
    assert ground
    assert ground[0]["confidence"] == "C"


def test_rule_engine_names_are_stable(snapshot: DesignSnapshot, config):
    result = RuleEngine(config).evaluate(snapshot)
    ids = [item["rule_id"] for item in result["findings"]]
    assert ids and all(isinstance(rule_id, str) and rule_id for rule_id in ids)


def _line(line_id: str, net: str, x1: float, y1: float, x2: float, y2: float, width: float, layer: int = 1) -> dict:
    return {
        "id": line_id,
        "net": net,
        "layer": layer,
        "x1": x1,
        "y1": y1,
        "x2": x2,
        "y2": y2,
        "width": width,
    }


def _pad(pad_id: str, net: str, x: float, y: float, width: float = 60, pad_type: str = "NORMAL") -> dict:
    return {
        "id": pad_id,
        "number": pad_id,
        "net": net,
        "layer": 1,
        "x": x,
        "y": y,
        "width": width,
        "height": width,
        "rotation": 0,
        "pad_type": pad_type,
        "parent_component_id": None,
    }


def test_rf_power_parallel_rule_detects_close_parallel_trace(config):
    snapshot = make_snapshot()
    snapshot.lines = [
        _line("rf1", "GSM_TX", 200, 1250, 3000, 1250, 12),
        _line("pwr1", "VCC", 200, 1300, 3000, 1300, 40),
    ]
    snapshot.nets = [{"name": "GND"}, {"name": "GSM_TX"}, {"name": "VCC"}]
    snapshot.pads = []
    findings = rf_power_parallel.evaluate(snapshot, config)
    assert findings
    finding = findings[0]
    assert finding.rule_id == "rf_power_parallel_coupling"
    assert finding.coordinates and finding.coordinates[0]["unit"] == "mil"
    assert finding.severity in {"MEDIUM", "HIGH", "CRITICAL"}
    assert finding.reason and finding.recommendation
    assert "GSM_TX" in finding.nets and "VCC" in finding.nets


def test_rf_port_ground_rule_reports_missing_ground_data(config):
    snapshot = make_snapshot()
    snapshot.pours = []
    snapshot.pads = [pad for pad in snapshot.pads if pad.get("net") != "GND"]
    snapshot.lines = [line for line in snapshot.lines if line.get("net") != "GND"]
    snapshot.vias = []
    findings = rf_port_ground.evaluate(snapshot, config)
    assert findings
    assert all(item.severity == "HIGH" for item in findings)
    assert all(item.confidence == "C" for item in findings)
    assert all(item.coordinates for item in findings)
    assert all("GND" in item.reason for item in findings)


def test_rf_port_ground_rule_accepts_continuous_ground(config, snapshot):
    findings = rf_port_ground.evaluate(snapshot, config)
    assert findings == []


def test_rf_port_ground_rule_detects_ground_only_on_other_layer(config):
    snapshot = make_snapshot()
    snapshot.pours = [pour for pour in snapshot.pours if int(pour.get("layer") or 0) != 1]
    snapshot.pads = [pad for pad in snapshot.pads if pad.get("net") != "GND"]
    snapshot.lines = [line for line in snapshot.lines if line.get("net") != "GND"]
    snapshot.vias = []
    findings = rf_port_ground.evaluate(snapshot, config)
    assert findings
    assert any(item.rule_id == "rf_port_ground_continuity" for item in findings)
    assert all(item.coordinates for item in findings)


def test_test_point_clearance_rule_detects_nearby_foreign_copper(config):
    snapshot = make_snapshot()
    snapshot.pads = [
        _pad("TP1", "GSM_TX", 1000, 1000, 60, "TEST"),
        _pad("GNDX", "GND", 1040, 1000, 60),
    ]
    snapshot.lines = []
    snapshot.vias = []
    findings = test_point_clearance.evaluate(snapshot, config)
    assert findings
    finding = findings[0]
    assert finding.rule_id == "test_point_clearance"
    assert finding.coordinates
    assert finding.reason and finding.recommendation
    assert finding.metrics["min_copper_clearance_mm"] is not None


def test_test_point_clearance_rule_detects_close_test_pads(config):
    snapshot = make_snapshot()
    snapshot.pads = [
        _pad("TP1", "GSM_TX", 1000, 1000, 60, "TEST"),
        _pad("TP2", "HARM_MEAS", 1080, 1000, 60, "TEST"),
    ]
    snapshot.lines = []
    snapshot.vias = []
    findings = test_point_clearance.evaluate(snapshot, config)
    assert findings
    assert any(item.metrics["nearest_test_point_spacing_mm"] is not None for item in findings)


def test_test_point_clearance_rule_accepts_far_test_point(config):
    snapshot = make_snapshot()
    snapshot.pads = [_pad("TP1", "GSM_TX", 2000, 1250, 60, "TEST")]
    snapshot.lines = []
    snapshot.vias = []
    findings = test_point_clearance.evaluate(snapshot, config)
    assert findings == []


def test_high_current_rule_detects_non_parallel_proximity(config):
    snapshot = make_snapshot()
    snapshot.lines = [
        _line("rf1", "GSM_TX", 1000, 1250, 3000, 1250, 12),
        _line("vbat1", "VBAT", 1100, 800, 1100, 1200, 50),
    ]
    snapshot.pads = []
    findings = rf_high_current.evaluate(snapshot, config)
    assert findings
    finding = findings[0]
    assert finding.metrics["orientation"] == "non_parallel"
    assert finding.metrics["minimum_edge_gap_mm"] <= 2.0
    assert finding.reason and finding.recommendation


def test_risk_assessor_returns_risk_list_with_required_fields(snapshot, config):
    assessment = RiskAssessor(config).assess(snapshot, use_llm=False)
    payload = assessment.to_dict()
    assert payload["summary"]["rule_count"] == 11
    assert payload["summary"]["core_rules_executed"] is True
    assert payload["summary"]["data_complete"] is True
    assert payload["summary"]["data_gap_count"] == 0
    assert payload["risk_list"]
    for item in payload["risk_list"]:
        assert item["coordinates"]
        assert item["severity"] in {"INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"}
        assert item["reason"]
        assert item["recommendation"]


def test_impedance_rule_reports_deviation_and_target_width(snapshot, config):
    findings = impedance.evaluate(snapshot, config)
    assert findings
    finding = findings[0]
    assert finding.rule_id == "impedance_50ohm"
    assert finding.metrics["data_gap"] is False
    assert finding.metrics["estimated_ohm"] > 0
    assert finding.metrics["target_width_mil"] is not None
    assert "50.0 Ω" in finding.reason
    assert "场求解器" in finding.recommendation


def test_impedance_rule_accepts_target_width(snapshot, config):
    first = impedance.evaluate(snapshot, config)[0]
    target_mil = float(first.metrics["target_width_mil"])
    for line in snapshot.lines:
        if line["net"] in {"GSM_TX", "PA_OUT", "HARM_MEAS"}:
            line["width"] = target_mil
    findings = impedance.evaluate(snapshot, config)
    assert findings == []


def test_impedance_rule_reports_data_gap_without_stackup(snapshot, config):
    snapshot.stackup = {}
    findings = impedance.evaluate(snapshot, config)
    assert len(findings) == 1
    finding = findings[0]
    assert finding.rule_id == "impedance_50ohm"
    assert finding.severity == "INFO"
    assert finding.confidence == "C"
    assert finding.metrics["data_gap"] is True
    assert "叠层" in finding.reason


def _via(via_id: str, net: str, x: float, y: float) -> dict:
    return {
        "id": via_id,
        "net": net,
        "x": x,
        "y": y,
        "diameter": 24,
        "hole_diameter": 12,
    }


def test_impedance_discontinuity_detects_width_step(config):
    snapshot = make_snapshot()
    snapshot.lines = [
        _line("rf_wide", "GSM_TX", 200, 1250, 1200, 1250, 40),
        _line("rf_narrow", "GSM_TX", 1200, 1250, 2200, 1250, 12),
    ]
    snapshot.pads = []
    snapshot.vias = []
    findings = impedance_discontinuity.evaluate(snapshot, config)
    steps = [item for item in findings if item.metrics.get("kind") == "width_step"]
    assert len(steps) == 1
    step = steps[0]
    assert step.rule_id == "impedance_discontinuity"
    assert step.metrics["width_step_ratio"] == pytest.approx(40 / 12, rel=1e-3)
    assert step.coordinates[0]["unit"] == "mil"
    assert "线宽突变" in step.reason
    assert "场求解器" in step.recommendation or "HFSS" in step.recommendation


def test_impedance_discontinuity_ignores_uniform_width(snapshot, config):
    findings = impedance_discontinuity.evaluate(snapshot, config)
    assert [item for item in findings if item.metrics.get("kind") == "width_step"] == []


def test_impedance_discontinuity_marker_uses_shared_endpoint(config):
    snapshot = make_snapshot()
    snapshot.lines = [
        _line("rf_wide", "GSM_TX", 200, 1250, 1200, 1250, 40),
        # EDA 允许任意走线方向：窄线从远端起画，连接点仍应是 (1200, 1250)。
        _line("rf_narrow", "GSM_TX", 2200, 1250, 1200, 1250, 12),
    ]
    snapshot.pads = []
    snapshot.vias = []
    findings = impedance_discontinuity.evaluate(snapshot, config)
    steps = [item for item in findings if item.metrics.get("kind") == "width_step"]
    assert len(steps) == 1
    coordinate = steps[0].coordinates[0]
    assert coordinate["x"] == pytest.approx(1200.0, abs=0.01)
    assert coordinate["y"] == pytest.approx(1250.0, abs=0.01)


def test_impedance_discontinuity_flags_rf_via_without_ground_return(config):
    snapshot = make_snapshot()
    snapshot.vias = [_via("rf_via", "GSM_TX", 2000, 1250)]
    findings = impedance_discontinuity.evaluate(snapshot, config)
    returns = [item for item in findings if item.metrics.get("kind") == "return_via"]
    assert len(returns) == 1
    assert returns[0].metrics["nearest_ground_via_mm"] is None
    assert returns[0].confidence == "C"
    assert "GND" in returns[0].reason


def test_impedance_discontinuity_accepts_nearby_ground_via(config):
    snapshot = make_snapshot()
    snapshot.vias = [
        _via("rf_via", "GSM_TX", 2000, 1250),
        _via("gnd_via", "GND", 2050, 1250),
    ]
    findings = impedance_discontinuity.evaluate(snapshot, config)
    assert [item for item in findings if item.metrics.get("kind") == "return_via"] == []


def test_impedance_discontinuity_missing_inner_plane_reason_is_accurate(config):
    """A nearby GND via must not be reported as 'exceeding' the distance limit."""

    snapshot = make_snapshot()
    snapshot.layers = list(snapshot.layers) + [
        {"id": 15, "name": "Inner1", "type": "PLANE", "kind": "copper"},
        {"id": 16, "name": "Inner2", "type": "PLANE", "kind": "copper"},
    ]
    snapshot.stackup = {
        "layers": [
            {"layerId": 1, "layerType": "TOP", "kind": "copper", "thickness": 1.4, "permittivity": 0.0, "zIndex": 1000},
            {"layerId": 361, "layerType": "SUBSTRATE", "kind": "dielectric", "thickness": 8.0, "permittivity": 4.4, "zIndex": 1001},
            {"layerId": 15, "layerType": "PLANE", "kind": "copper", "thickness": 0.6, "permittivity": 0.0, "zIndex": 1002},
            {"layerId": 362, "layerType": "SUBSTRATE", "kind": "dielectric", "thickness": 40.0, "permittivity": 4.4, "zIndex": 1003},
            {"layerId": 16, "layerType": "PLANE", "kind": "copper", "thickness": 0.6, "permittivity": 0.0, "zIndex": 1004},
            {"layerId": 363, "layerType": "SUBSTRATE", "kind": "dielectric", "thickness": 8.0, "permittivity": 4.4, "zIndex": 1005},
            {"layerId": 2, "layerType": "BOTTOM", "kind": "copper", "thickness": 1.4, "permittivity": 0.0, "zIndex": 9000},
        ]
    }
    snapshot.vias = [
        _via("rf_via", "GSM_TX", 2000, 1250),
        _via("gnd_via", "GND", 2050, 1250),
    ]
    findings = impedance_discontinuity.evaluate(snapshot, config)
    returns = [item for item in findings if item.metrics.get("kind") == "return_via"]
    assert len(returns) == 1
    assert returns[0].metrics["inner_layers_without_ground"] == [15, 16]
    assert "已满足" in returns[0].reason
    assert "超过" not in returns[0].reason
    assert "缺少可识别的地铜几何" in returns[0].reason


def test_impedance_discontinuity_can_be_disabled(config):
    snapshot = make_snapshot()
    snapshot.lines = [
        _line("rf_wide", "GSM_TX", 200, 1250, 1200, 1250, 40),
        _line("rf_narrow", "GSM_TX", 1200, 1250, 2200, 1250, 12),
    ]
    disabled = replace(
        config,
        rules={
            **config.rules,
            "impedance_discontinuity": {
                **(config.rules.get("impedance_discontinuity") or {}),
                "enabled": False,
            },
        },
    )
    assert impedance_discontinuity.evaluate(snapshot, disabled) == []


def test_rf_port_ground_accepts_bottom_reference_plane(snapshot, config):
    snapshot.pours = [pour for pour in snapshot.pours if int(pour.get("layer") or 0) != 1]
    snapshot.pads = [pad for pad in snapshot.pads if pad.get("net") != "GND"]
    snapshot.lines = [line for line in snapshot.lines if line.get("net") != "GND"]
    snapshot.vias = []
    findings = rf_port_ground.evaluate(snapshot, config)
    assert findings
    assert all(item.severity != "CRITICAL" for item in findings)
    assert all(item.metrics["reference_plane_coverage_ratio"] > 0.5 for item in findings)
    assert all(item.metrics["reference_layers"] == [2] for item in findings)


def test_dfm_basic_detects_undersized_test_point(config):
    snapshot = make_snapshot()
    snapshot.pads = [_pad("TP_SMALL", "GSM_TX", 1000, 1000, 15, "TEST")]
    snapshot.lines = []
    snapshot.vias = []
    findings = dfm_basic.evaluate(snapshot, config)
    assert findings
    assert any(item.rule_id == "dfm_basic" and item.primitive_ids == ["TP_SMALL"] for item in findings)


def test_probe_rule_detects_floating_test_point(snapshot, config):
    snapshot.pads = [_pad("TP_FLOAT", "GSM_TX", 1000, 1000, 60, "TEST")]
    snapshot.lines = []
    findings = probe.evaluate(snapshot, config)
    assert findings
    finding = findings[0]
    assert finding.rule_id == "probe_interference"
    assert finding.metrics["connected"] is False
    assert "未连接" in finding.reason


def test_probe_rule_uses_net_specific_frequency(config):
    snapshot = make_snapshot()
    snapshot.pads = [_pad("TP_HARM", "HARM_MEAS", 1000, 1000, 60, "TEST")]
    snapshot.lines = []
    frequency_config = replace(
        config,
        board_profile={
            **config.board_profile,
            "nets": {
                **config.board_profile.get("nets", {}),
                "HARM_MEAS": {"role": "rf", "frequency_mhz": 1800.0},
            },
        },
    )
    findings = probe.evaluate(snapshot, frequency_config)
    assert findings
    assert findings[0].metrics["frequency_mhz"] == 1800.0


def test_port_isolation_ignores_same_net_ports(config):
    snapshot = make_snapshot()
    snapshot.pads = [
        _pad("J1", "GSM_TX", 1000, 1000, 100),
        _pad("J2", "GSM_TX", 1050, 1000, 100),
    ]
    snapshot.lines = []
    snapshot.components = []
    assert port_isolation.evaluate(snapshot, config) == []
