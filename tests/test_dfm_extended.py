"""DFM / geometry regression tests added from real-project validation.

Covers:
- EasyEDA rectangle path semantics (y is the top edge)
- flat path token walking (ARC angle is not a coordinate)
- copper-to-edge checks for tracks/arcs/vias
- minimum via drill diameter
- PTH pad annular ring (plated only, slot orientation aware)
- isolation-copper planner uses the rectangle top-edge convention
"""

from __future__ import annotations

from rf_fixture_agent.actions.planner import ActionPlanner
from rf_fixture_agent.domain.geometry import flat_path_points, source_to_polygons
from rf_fixture_agent.execution.verifier import _outline_bbox
from rf_fixture_agent.loader.normalizer import _path_points_mil
from rf_fixture_agent.rules import dfm_basic
from tests.conftest import make_snapshot


def _pad(
    pad_id: str,
    net: str,
    x: float,
    y: float,
    width: float = 60,
    height: float | None = None,
    *,
    hole: float | None = None,
    hole_height: float | None = None,
    hole_type: str = "ROUND",
    plated: bool = True,
) -> dict:
    row = {
        "id": pad_id,
        "number": pad_id,
        "net": net,
        "layer": 12 if hole else 1,
        "x": x,
        "y": y,
        "width": width,
        "height": width if height is None else height,
        "rotation": 0,
        "pad_type": "NORMAL",
        "parent_component_id": None,
        "plated": plated,
    }
    if hole is not None:
        row["hole_type"] = hole_type
        row["hole_diameter"] = hole
        row["hole_height"] = hole if hole_height is None else hole_height
    return row


def test_rect_path_uses_top_edge_semantics():
    # EasyEDA 'R' uses y as the top edge: the rectangle spans y - h .. y.
    polygons = source_to_polygons(["R", 0.0, 100.0, 50.0, 20.0, 0, 0])
    assert len(polygons) == 1
    ys = sorted(point[1] for point in polygons[0])
    assert ys[0] < ys[-1]
    points = _path_points_mil(["R", 0.0, 100.0, 50.0, 20.0, 0, 0])
    assert {point["y"] for point in points} == {80.0, 100.0}
    assert _outline_bbox(["R", 0.0, 100.0, 50.0, 20.0, 0, 0]) == (0.0, 80.0, 50.0, 100.0)


def test_flat_path_parser_handles_arc_tokens():
    # Real X86-PC motherboard outline: ARC tokens carry (angle, endX, endY).
    path = [
        6964.75, -8833.25, "L", 120, -8833.25,
        "ARC", -90, 0, -8713.25, "L", 0, -100,
        "ARC", -90, 120, 20, "L", 6964.75, 20,
        "ARC", -90, 7084.75, -100, "L", 7084.75, -8713.25,
        "ARC", -90, 6964.75, -8833.25,
    ]
    points = flat_path_points(path)
    assert len(points) == 9
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    assert (min(xs), max(xs)) == (0.0, 7084.75)
    assert (min(ys), max(ys)) == (-8833.25, 20.0)


def test_dfm_flags_track_via_and_pad_on_edge_and_small_drill(config):
    snapshot = make_snapshot()
    snapshot.pours = []
    snapshot.lines = [
        {
            "id": "l_edge",
            "net": "GSM_TX",
            "layer": 1,
            "x1": 10,
            "y1": 1250,
            "x2": 2000,
            "y2": 1250,
            "width": 12,
        }
    ]
    snapshot.vias = [
        {
            "id": "v_edge",
            "net": "GND",
            "x": 10,
            "y": 1250,
            "diameter": 24,
            "hole_diameter": 6,
        }
    ]
    snapshot.pads = [
        _pad("P_RING", "GND", 1000, 1250, width=60, hole=54),
    ]
    snapshot.arcs = []
    findings = dfm_basic.evaluate(snapshot, config)
    edge = [finding for finding in findings if finding.metrics.get("by_kind")]
    assert edge, "expected an aggregated copper-to-edge finding"
    assert edge[0].metrics["by_kind"].get("track", 0) >= 1
    assert edge[0].metrics["by_kind"].get("via", 0) >= 1
    drill = [finding for finding in findings if finding.metrics.get("min_drill_mm") is not None]
    assert drill and drill[0].metrics["count"] == 1
    ring = [finding for finding in findings if finding.metrics.get("worst_mm") is not None and "count" in finding.metrics and "by_kind" not in finding.metrics and "min_drill_mm" not in finding.metrics]
    assert ring and ring[0].metrics["count"] == 1
    assert "P_RING" in ring[0].primitive_ids


def test_dfm_skips_npth_pad_and_accepts_rotated_slot(config):
    snapshot = make_snapshot()
    snapshot.lines = []
    snapshot.vias = []
    snapshot.pours = []
    snapshot.pads = [
        # NPTH mounting hole: pad equals hole, no plating -> not an annular-ring defect.
        _pad("MH1", "", 1000, 1250, width=100, hole=100, plated=False),
        # Plated slot rotated 90 deg relative to the pad: ring = (66 - 32)/2 = 17 mil.
        _pad("J1", "GND", 2000, 1250, width=120, height=66, hole=32, hole_height=99, hole_type="SLOT"),
    ]
    findings = dfm_basic.evaluate(snapshot, config)
    assert not [item for item in findings if "通孔焊盘" in item.reason]


def test_isolation_copper_uses_top_edge_y(config):
    snapshot = make_snapshot()
    snapshot.lines = [
        {"id": "l_a", "net": "GSM_TX", "layer": 1, "x1": 400, "y1": 1250, "x2": 3000, "y2": 1250, "width": 12},
        {"id": "l_b", "net": "VBAT", "layer": 1, "x1": 400, "y1": 1050, "x2": 3000, "y2": 1050, "width": 50},
    ]
    planner = ActionPlanner(config, config.board_profile)
    action = planner._add_isolation_copper(
        {"net_a": "GSM_TX", "net_b": "VBAT", "ground_net": "GND", "width_mm": 3.0, "layer": 1},
        snapshot,
    )
    params = action["params"]
    width_mil = params["height"]
    # y is the rectangle top edge; copper spans [y - height, y] and must stay
    # centred on the 1150 mil midline between the two traces.
    assert abs(params["y"] - (1150.0 + width_mil / 2.0)) < 0.01
    assert abs((params["y"] - width_mil / 2.0) - 1150.0) < 0.01


def test_dfm_wide_trace_is_advisory_and_aggregated(config):
    snapshot = make_snapshot()
    snapshot.pours = []
    snapshot.pads = []
    snapshot.vias = []
    snapshot.arcs = []
    snapshot.lines = [
        {"id": "w1", "net": "VBAT", "layer": 1, "x1": 1000, "y1": 1250, "x2": 2000, "y2": 1250, "width": 400},
        {"id": "w2", "net": "VBAT", "layer": 1, "x1": 1000, "y1": 1400, "x2": 2000, "y2": 1400, "width": 400},
    ]
    findings = [
        item for item in dfm_basic.evaluate(snapshot, config) if item.metrics.get("maximum_mil") is not None
    ]
    assert len(findings) == 1
    assert findings[0].metrics["count"] == 2
    assert findings[0].severity in {"LOW", "MEDIUM"}


def test_dfm_pad_edge_uses_true_extent_for_elongated_and_rotated_pads(config):
    snapshot = make_snapshot()
    snapshot.pours = []
    snapshot.lines = []
    snapshot.arcs = []
    snapshot.vias = []
    snapshot.pads = [
        # Board bbox is 0..4000 x 0..2500 mil (101.6 x 63.5 mm).  40 mil = 1.016 mm.
        # Elongated pad: long side is vertical, so the right-edge gap is
        # 101.6 - 100.33 - 0.508 = 0.762 mm (not 0.0 mm from a max-side radius).
        _pad("P_LONG", "GND", 3950, 1250, width=40, height=100),
        # Same pad rotated 90 deg: its long side now lies along x, so the
        # extent is 50 mil and the right-edge gap becomes 1.27 - 1.27 = 0.0 mm.
        _pad("P_ROT", "GND", 3950, 1000, width=40, height=100) | {"rotation": 90},
    ]
    findings = [
        item
        for item in dfm_basic.evaluate(snapshot, config)
        if "edge_margin_mm" in item.metrics
    ]
    flagged = {item.primitive_ids[0] for item in findings}
    assert "P_LONG" not in flagged
    assert "P_ROT" in flagged
    worst = next(item for item in findings if item.primitive_ids[0] == "P_ROT")
    assert worst.metrics["edge_margin_mm"] == 0.0


def test_default_rf_regex_ignores_uart_and_can_nets(config):
    from rf_fixture_agent.rules.base import nets_by_role

    snapshot = make_snapshot()
    names = [
        "RXD", "TXD", "CAN_TX", "CAN_RX", "LED_RX", "LED_TX", "RX_A", "TX_A",
        "GSM_TX", "RF_IN", "ANT1", "PA_OUT",
    ]
    snapshot.nets = [{"name": name} for name in names]
    rf_nets = set(nets_by_role(snapshot, config.board_profile, config.rules, "rf"))
    assert {"GSM_TX", "RF_IN", "ANT1"} <= rf_nets
    assert not ({"RXD", "TXD", "CAN_TX", "CAN_RX", "LED_RX", "LED_TX", "RX_A", "TX_A"} & rf_nets)
