from __future__ import annotations

import math

import pytest

from rf_fixture_agent.rules import (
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
from rf_fixture_agent.rules.port_isolation import RULE_ID as PORT_ISOLATION_RULE_ID
from tests.conftest import make_snapshot


MIL_PER_MM = 39.37007874015748


def _line(
    line_id: str,
    net: str,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    width: float,
    layer: int = 1,
) -> dict:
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


def _pad(
    pad_id: str,
    net: str,
    x: float,
    y: float,
    width: float = 60,
    pad_type: str = "NORMAL",
    layer: int = 1,
) -> dict:
    return {
        "id": pad_id,
        "number": pad_id,
        "net": net,
        "layer": layer,
        "x": x,
        "y": y,
        "width": width,
        "height": width,
        "rotation": 0,
        "pad_type": pad_type,
        "parent_component_id": None,
    }


def _via(via_id: str, net: str, x: float, y: float) -> dict:
    return {
        "id": via_id,
        "net": net,
        "x": x,
        "y": y,
        "diameter": 24,
        "hole_diameter": 12,
    }


def _pour(pour_id: str, net: str, layer: int, x: float, y: float, w: float, h: float) -> dict:
    return {
        "id": pour_id,
        "net": net,
        "layer": layer,
        "name": pour_id,
        "priority": 0,
        # EasyEDA rectangle paths use y as the top edge: keep this helper's
        # (x, y, w, h) = lower-left convention by converting to the top edge.
        "outline": ["R", x, y + h, w, h, 0, 0],
        "fills": [{"filled": True, "path": ["R", x, y + h, w, h, 0, 0]}],
    }


def _case_rf_power_parallel(kind: str) -> tuple:
    snapshot = make_snapshot()
    snapshot.pads = []
    snapshot.nets = [{"name": "GND"}, {"name": "GSM_TX"}, {"name": "VCC"}]
    if kind == "positive":
        y = 1260.0
    elif kind == "negative":
        y = 1250.0 + 4.0 * MIL_PER_MM
    else:
        y = 1250.0 + (3.0 + 0.5 * (12.0 + 40.0) * 0.0254) * MIL_PER_MM
    snapshot.lines = [
        _line("rf", "GSM_TX", 200, 1250, 3000, 1250, 12),
        _line("pwr", "VCC", 200, y, 3000, y, 40),
    ]
    expected = {
        "rule_id": "rf_power_parallel_coupling",
        "finding": kind != "negative",
        "edge_gap_mm": 3.0 if kind == "boundary" else None,
    }
    return snapshot, expected


def _case_rf_high_current(kind: str) -> tuple:
    snapshot = make_snapshot()
    snapshot.pads = []
    snapshot.nets = [{"name": "GND"}, {"name": "GSM_TX"}, {"name": "VBAT"}]
    if kind == "positive":
        snapshot.lines = [
            _line("rf", "GSM_TX", 200, 1250, 3000, 1250, 12),
            _line("vbat", "VBAT", 1100, 800, 1100, 1200, 50),
        ]
        expected = {"rule_id": "rf_high_current_crosstalk", "finding": True, "orientation": "non_parallel"}
    elif kind == "negative":
        snapshot.lines = [
            _line("rf", "GSM_TX", 200, 1250, 3000, 1250, 12),
            _line("vbat", "VBAT", 1100, 200, 1100, 600, 50),
        ]
        expected = {"rule_id": "rf_high_current_crosstalk", "finding": False}
    else:
        y = 1250.0 - (2.0 + 0.5 * (12.0 + 50.0) * 0.0254) * MIL_PER_MM
        snapshot.lines = [
            _line("rf", "GSM_TX", 200, 1250, 3000, 1250, 12),
            _line("vbat", "VBAT", 200, y, 3000, y, 50),
        ]
        expected = {
            "rule_id": "rf_high_current_crosstalk",
            "finding": False,
            "minimum_edge_gap_mm": 2.0,
        }
    return snapshot, expected


def _case_test_point_clearance(kind: str) -> tuple:
    snapshot = make_snapshot()
    snapshot.lines = []
    snapshot.vias = []
    snapshot.pours = []
    if kind == "positive":
        snapshot.pads = [_pad("TP1", "GSM_TX", 1000, 1000, 60, "TEST"), _pad("GNDX", "GND", 1040, 1000, 60)]
        expected = {"rule_id": "test_point_clearance", "finding": True, "min_copper_clearance_mm": 0.0}
    elif kind == "negative":
        snapshot.pads = [_pad("TP1", "GSM_TX", 2000, 1250, 60, "TEST")]
        expected = {"rule_id": "test_point_clearance", "finding": False}
    else:
        x = 1000.0 + (0.5 + 1.524) * MIL_PER_MM
        snapshot.pads = [_pad("TP1", "GSM_TX", 1000, 1000, 60, "TEST"), _pad("GNDX", "GND", x, 1000, 60)]
        expected = {"rule_id": "test_point_clearance", "finding": False, "min_copper_clearance_mm": 0.5}
    return snapshot, expected


def _case_harmonic_coupling(kind: str) -> tuple:
    snapshot = make_snapshot()
    snapshot.pads = []
    snapshot.pours = [_pour("gnd", "GND", 1, 20, 20, 3960, 2460)]
    if kind == "positive":
        y = 1250.0 + 0.5 * MIL_PER_MM
        expected = {"rule_id": "harmonic_coupling", "finding": True}
    elif kind == "negative":
        y = 1250.0 + 10.0 * MIL_PER_MM
        expected = {"rule_id": "harmonic_coupling", "finding": False}
    else:
        y = 1250.0 + (3.0 + 0.5 * (12.0 + 12.0) * 0.0254) * MIL_PER_MM
        expected = {"rule_id": "harmonic_coupling", "finding": True, "edge_gap_mm": 3.0}
    snapshot.lines = [
        _line("rf_a", "GSM_TX", 200, 1250, 3200, 1250, 12),
        _line("rf_b", "PA_OUT", 200, y, 3200, y, 12),
    ]
    return snapshot, expected


def _case_ground_return_continuity(kind: str) -> tuple:
    snapshot = make_snapshot()
    snapshot.pads = []
    snapshot.lines = [_line("rf", "GSM_TX", 200, 1250, 3200, 1250, 12)]
    if kind == "positive":
        snapshot.pours = [_pour("gnd_partial", "GND", 1, 20, 20, 1000, 2460)]
        snapshot.vias = []
        expected = {"rule_id": "ground_return_continuity", "finding": True}
    elif kind == "negative":
        snapshot.pours = [_pour("gnd_full", "GND", 1, 20, 20, 3960, 2460)]
        snapshot.vias = [_via(f"v{i}", "GND", 200 + i * 150, 1250) for i in range(20)]
        expected = {"rule_id": "ground_return_continuity", "finding": False, "coverage_ratio": 1.0}
    else:
        snapshot.pours = [_pour("gnd_full", "GND", 1, 20, 20, 3960, 2460)]
        snapshot.vias = [_via(f"v{i}", "GND", 200 + i * 190, 1250) for i in range(16)]
        expected = {"rule_id": "ground_return_continuity", "finding": False, "coverage_ratio": 1.0}
    return snapshot, expected


def _case_port_isolation(kind: str) -> tuple:
    snapshot = make_snapshot()
    snapshot.lines = []
    snapshot.components = []
    snapshot.pours = []
    if kind == "positive":
        x = 1050.0
        expected = {"rule_id": PORT_ISOLATION_RULE_ID, "finding": True}
    elif kind == "negative":
        x = 2000.0
        expected = {"rule_id": PORT_ISOLATION_RULE_ID, "finding": False}
    else:
        x = 1000.0 + (10.0 + 2.54) * MIL_PER_MM
        expected = {"rule_id": PORT_ISOLATION_RULE_ID, "finding": False, "edge_distance_mm": 10.0}
    snapshot.pads = [
        _pad("J1", "GSM_TX", 1000, 1000, 100),
        _pad("J2", "HARM_MEAS", x, 1000, 100),
    ]
    return snapshot, expected


def _case_probe_interference(kind: str) -> tuple:
    snapshot = make_snapshot()
    snapshot.pours = [_pour("gnd", "GND", 1, 20, 20, 3960, 2460)]
    if kind == "positive":
        snapshot.pads = [_pad("TP1", "GSM_TX", 1000, 1000, 60, "TEST")]
        snapshot.lines = [_line("rf", "GSM_TX", 200, 1000, 3000, 1000, 12)]
        expected = {"rule_id": "probe_interference", "finding": True, "connected": True, "stub_length_mm": 0.0}
    elif kind == "negative":
        snapshot.pads = [_pad("TP_SMALL", "VBAT", 1000, 1000, 10, "TEST")]
        snapshot.lines = [_line("vbat", "VBAT", 200, 1000, 3000, 1000, 12)]
        expected = {"rule_id": "probe_interference", "finding": False}
    else:
        snapshot.pads = [_pad("TP1", "GSM_TX", 1000, 1000, 60, "TEST")]
        snapshot.lines = [_line("rf", "GSM_TX", 200, 1000 + 6.0 * MIL_PER_MM, 3000, 1000 + 6.0 * MIL_PER_MM, 12)]
        expected = {"rule_id": "probe_interference", "finding": True, "stub_length_mm": 6.0}
    return snapshot, expected


def _four_layer_stack() -> dict:
    return {
        "unit": "mm",
        "layers": [
            {"layerId": 1, "layerType": "TOP", "kind": "copper", "thickness_mm": 0.035, "permittivity": 0.0, "zIndex": 1000},
            {"layerId": 361, "layerType": "SUBSTRATE", "kind": "dielectric", "thickness_mm": 0.20, "permittivity": 4.2, "zIndex": 1001},
            {"layerId": 2, "layerType": "INNER", "kind": "copper", "thickness_mm": 0.035, "permittivity": 0.0, "zIndex": 1002},
            {"layerId": 362, "layerType": "SUBSTRATE", "kind": "dielectric", "thickness_mm": 1.06, "permittivity": 4.2, "zIndex": 1003},
            {"layerId": 3, "layerType": "INNER", "kind": "copper", "thickness_mm": 0.035, "permittivity": 0.0, "zIndex": 1004},
            {"layerId": 363, "layerType": "SUBSTRATE", "kind": "dielectric", "thickness_mm": 0.20, "permittivity": 4.2, "zIndex": 1005},
            {"layerId": 4, "layerType": "BOTTOM", "kind": "copper", "thickness_mm": 0.035, "permittivity": 0.0, "zIndex": 1006},
        ],
    }


def _case_impedance(kind: str) -> tuple:
    snapshot = make_snapshot()
    snapshot.stackup = _four_layer_stack()
    snapshot.layers = [
        {"id": 1, "name": "L1", "kind": "copper"},
        {"id": 2, "name": "L2", "kind": "copper"},
        {"id": 3, "name": "L3", "kind": "copper"},
        {"id": 4, "name": "L4", "kind": "copper"},
    ]
    snapshot.pads = []
    snapshot.pours = [_pour("gnd_l2", "GND", 2, 20, 20, 3960, 2460)]
    width = 8.0 if kind == "positive" else 14.0
    snapshot.lines = [_line("rf", "GSM_TX", 200, 1250, 2200, 1250, width)]
    expected = {
        "rule_id": "impedance_50ohm",
        "finding": kind == "positive",
        "width_mil": width,
        "target_width_mil": 13.92 if kind != "negative" else None,
    }
    return snapshot, expected


def _case_impedance_discontinuity(kind: str) -> tuple:
    snapshot = make_snapshot()
    snapshot.pads = []
    snapshot.vias = []
    snapshot.pours = []
    if kind == "positive":
        widths = (40.0, 12.0)
        expected = {"rule_id": "impedance_discontinuity", "finding": True, "width_step_ratio": 40 / 12}
    elif kind == "negative":
        widths = (12.0, 12.0)
        expected = {"rule_id": "impedance_discontinuity", "finding": False}
    else:
        widths = (18.0, 12.0)
        expected = {"rule_id": "impedance_discontinuity", "finding": True, "width_step_ratio": 1.5}
    snapshot.lines = [
        _line("rf_wide", "GSM_TX", 200, 1250, 1200, 1250, widths[0]),
        _line("rf_narrow", "GSM_TX", 1200, 1250, 2200, 1250, widths[1]),
    ]
    return snapshot, expected


def _case_dfm_basic(kind: str) -> tuple:
    snapshot = make_snapshot()
    snapshot.lines = []
    snapshot.vias = []
    if kind == "positive":
        snapshot.pads = [_pad("TP_SMALL", "GSM_TX", 1000, 1000, 15, "TEST")]
        expected = {"rule_id": "dfm_basic", "finding": True, "primitive_ids": ["TP_SMALL"]}
    elif kind == "negative":
        snapshot.pads = [_pad("TP_OK", "GSM_TX", 1000, 1000, 30, "TEST")]
        expected = {"rule_id": "dfm_basic", "finding": False}
    else:
        snapshot.pads = []
        snapshot.lines = [_line("edge_width", "GSM_TX", 200, 1250, 3000, 1250, 4.0)]
        expected = {"rule_id": "dfm_basic", "finding": False, "width_mil": 4.0}
    return snapshot, expected


def _case_rf_port_ground(kind: str) -> tuple:
    snapshot = make_snapshot()
    snapshot.lines = []
    snapshot.pads = [
        _pad("J1", "GSM_TX", 1000, 1000, 100),
        _pad("J2", "HARM_MEAS", 2000, 1000, 100),
    ]
    if kind == "positive":
        snapshot.pours = []
        snapshot.vias = []
        expected = {"rule_id": "rf_port_ground_continuity", "finding": True}
    elif kind == "negative":
        snapshot.pours = [_pour("gnd", "GND", 1, 20, 20, 3960, 2460)]
        snapshot.vias = [
            _via("g1", "GND", 1000, 1000),
            _via("g2", "GND", 1040, 1000),
            _via("g3", "GND", 2000, 1000),
            _via("g4", "GND", 2040, 1000),
        ]
        expected = {"rule_id": "rf_port_ground_continuity", "finding": False}
    else:
        snapshot.pours = [_pour("gnd", "GND", 1, 20, 20, 3960, 2460)]
        snapshot.vias = [
            _via("g1", "GND", 1000, 1000),
            _via("g2", "GND", 2000, 1000),
        ]
        expected = {"rule_id": "rf_port_ground_continuity", "finding": False}
    return snapshot, expected


def _assert_case(findings: list, expected: dict) -> None:
    if not expected["finding"]:
        assert findings == []
        return
    matching = [item for item in findings if item.rule_id == expected["rule_id"]]
    assert matching, f"missing finding for {expected['rule_id']}"
    finding = matching[0]
    for key, value in expected.items():
        if key in {"rule_id", "finding"}:
            continue
        if key == "primitive_ids":
            assert finding.primitive_ids == value
        elif key in {"orientation", "connected"}:
            assert finding.metrics.get(key) == value
        elif isinstance(value, float):
            assert finding.metrics.get(key) == pytest.approx(value, abs=1e-3)


@pytest.mark.parametrize("kind", ["positive", "negative", "boundary"])
def test_rf_power_parallel_matrix(config, kind):
    snapshot, expected = _case_rf_power_parallel(kind)
    _assert_case(rf_power_parallel.evaluate(snapshot, config), expected)


@pytest.mark.parametrize("kind", ["positive", "negative", "boundary"])
def test_rf_high_current_matrix(config, kind):
    snapshot, expected = _case_rf_high_current(kind)
    _assert_case(rf_high_current.evaluate(snapshot, config), expected)


@pytest.mark.parametrize("kind", ["positive", "negative", "boundary"])
def test_test_point_clearance_matrix(config, kind):
    snapshot, expected = _case_test_point_clearance(kind)
    _assert_case(test_point_clearance.evaluate(snapshot, config), expected)


@pytest.mark.parametrize("kind", ["positive", "negative", "boundary"])
def test_harmonic_coupling_matrix(config, kind):
    snapshot, expected = _case_harmonic_coupling(kind)
    _assert_case(harmonic.evaluate(snapshot, config), expected)


@pytest.mark.parametrize("kind", ["positive", "negative", "boundary"])
def test_ground_return_continuity_matrix(config, kind):
    snapshot, expected = _case_ground_return_continuity(kind)
    _assert_case(ground_return.evaluate(snapshot, config), expected)


@pytest.mark.parametrize("kind", ["positive", "negative", "boundary"])
def test_port_isolation_matrix(config, kind):
    snapshot, expected = _case_port_isolation(kind)
    _assert_case(port_isolation.evaluate(snapshot, config), expected)


@pytest.mark.parametrize("kind", ["positive", "negative", "boundary"])
def test_probe_interference_matrix(config, kind):
    snapshot, expected = _case_probe_interference(kind)
    _assert_case(probe.evaluate(snapshot, config), expected)


@pytest.mark.parametrize("kind", ["positive", "negative", "boundary"])
def test_impedance_matrix(config, kind):
    snapshot, expected = _case_impedance(kind)
    _assert_case(impedance.evaluate(snapshot, config), expected)


@pytest.mark.parametrize("kind", ["positive", "negative", "boundary"])
def test_impedance_discontinuity_matrix(config, kind):
    snapshot, expected = _case_impedance_discontinuity(kind)
    _assert_case(impedance_discontinuity.evaluate(snapshot, config), expected)


@pytest.mark.parametrize("kind", ["positive", "negative", "boundary"])
def test_dfm_basic_matrix(config, kind):
    snapshot, expected = _case_dfm_basic(kind)
    _assert_case(dfm_basic.evaluate(snapshot, config), expected)


@pytest.mark.parametrize("kind", ["positive", "negative", "boundary"])
def test_rf_port_ground_matrix(config, kind):
    snapshot, expected = _case_rf_port_ground(kind)
    _assert_case(rf_port_ground.evaluate(snapshot, config), expected)


def test_impedance_known_stackup_targets_14mil_and_flags_8mil(config):
    """Known 4-layer FR4 stack: target 14 mil is 50 ohm, 8 mil is defective."""

    snapshot = make_snapshot()
    snapshot.stackup = _four_layer_stack()
    snapshot.layers = [
        {"id": 1, "name": "L1", "kind": "copper"},
        {"id": 2, "name": "L2", "kind": "copper"},
        {"id": 3, "name": "L3", "kind": "copper"},
        {"id": 4, "name": "L4", "kind": "copper"},
    ]
    snapshot.pads = []
    snapshot.pours = [_pour("gnd_l2", "GND", 2, 20, 20, 3960, 2460)]
    snapshot.lines = [_line("rf", "GSM_TX", 200, 1250, 2200, 1250, 14.0)]

    assert impedance.evaluate(snapshot, config) == []

    snapshot.lines[0]["width"] = 8.0
    findings = impedance.evaluate(snapshot, config)
    assert len(findings) == 1
    metrics = findings[0].metrics
    assert metrics["estimated_ohm"] == pytest.approx(65.15, abs=0.5)
    assert metrics["target_width_mil"] == pytest.approx(13.92, abs=0.25)
    assert metrics["data_gap"] is False


def test_impedance_unit_conversion_is_exact():
    assert 1000 * 0.0254 == pytest.approx(25.4)
    assert 25.4 / 0.0254 == pytest.approx(1000.0)
    assert math.isclose(1.0 / 0.0254, 39.37007874015748, rel_tol=1e-12)
