from __future__ import annotations

import math
from typing import Any

from ..domain.geometry import distance_point_to_segment
from ..domain.models import DesignSnapshot, RiskFinding
from ..domain.units import mil_to_mm
from .base import (
    board_bbox_mm,
    clamp01,
    is_test_pad,
    severity_from_score,
)


RULE_ID = "test_point_clearance"


def _pad_radius_mm(pad: dict[str, Any]) -> float:
    return max(float(pad.get("width") or 0), float(pad.get("height") or 0)) / 2.0 * 0.0254


def _line_edge_distance_mm(point: tuple[float, float], line: dict[str, Any], pad_radius: float) -> float:
    segment = (
        mil_to_mm(float(line["x1"])),
        mil_to_mm(float(line["y1"])),
        mil_to_mm(float(line["x2"])),
        mil_to_mm(float(line["y2"])),
    )
    return max(0.0, distance_point_to_segment(point, segment) - mil_to_mm(float(line.get("width") or 0)) / 2.0 - pad_radius)


def evaluate(snapshot: DesignSnapshot, config: Any) -> list[RiskFinding]:
    """Check keep-out/clearance around test points.

    This rule evaluates same-layer different-net copper and neighbouring test
    points.  Ground pours are intentionally not used as obstacles here because
    raw EDA pour outlines often cover the entire board even when the actual
    copper fill has thermal relief around a pad.
    """

    rules = config.rules
    cfg = rules.get("test_point_clearance") or {}
    if not cfg.get("enabled", True):
        return []
    test_pads = [pad for pad in snapshot.pads if is_test_pad(pad, config)]
    if not test_pads:
        return []
    min_clearance = float(cfg.get("min_copper_clearance_mm", 0.5))
    min_spacing = float(cfg.get("min_test_pad_spacing_mm", 2.0))
    min_edge = float(cfg.get("board_edge_margin_mm", 1.0))
    bbox = board_bbox_mm(snapshot)
    findings: list[RiskFinding] = []

    for pad in test_pads:
        layer = int(pad.get("layer") or 1)
        point = (mil_to_mm(float(pad["x"])), mil_to_mm(float(pad["y"])))
        pad_radius = _pad_radius_mm(pad)
        nearest: dict[str, Any] | None = None

        for other in snapshot.pads:
            if str(other.get("id")) == str(pad.get("id")):
                continue
            if str(other.get("net") or "") == str(pad.get("net") or ""):
                continue
            if int(other.get("layer") or -1) not in {layer, -1}:
                continue
            other_point = (mil_to_mm(float(other["x"])), mil_to_mm(float(other["y"])))
            distance = max(0.0, math.hypot(point[0] - other_point[0], point[1] - other_point[1]) - pad_radius - _pad_radius_mm(other))
            if nearest is None or distance < nearest["distance_mm"]:
                nearest = {
                    "kind": "PAD",
                    "id": str(other.get("id")),
                    "net": str(other.get("net") or ""),
                    "distance_mm": distance,
                }

        for line in snapshot.lines:
            if str(line.get("net") or "") == str(pad.get("net") or ""):
                continue
            if int(line.get("layer") or -1) != layer:
                continue
            distance = _line_edge_distance_mm(point, line, pad_radius)
            if nearest is None or distance < nearest["distance_mm"]:
                nearest = {
                    "kind": "LINE",
                    "id": str(line.get("id")),
                    "net": str(line.get("net") or ""),
                    "distance_mm": distance,
                }

        for arc in snapshot.arcs:
            if str(arc.get("net") or "") == str(pad.get("net") or ""):
                continue
            if int(arc.get("layer") or -1) != layer:
                continue
            segment = (
                mil_to_mm(float(arc["x1"])),
                mil_to_mm(float(arc["y1"])),
                mil_to_mm(float(arc["x2"])),
                mil_to_mm(float(arc["y2"])),
            )
            distance = max(
                0.0,
                distance_point_to_segment(point, segment)
                - mil_to_mm(float(arc.get("width") or 0)) / 2.0
                - pad_radius,
            )
            if nearest is None or distance < nearest["distance_mm"]:
                nearest = {
                    "kind": "ARC",
                    "id": str(arc.get("id")),
                    "net": str(arc.get("net") or ""),
                    "distance_mm": distance,
                }

        for via in snapshot.vias:
            if str(via.get("net") or "") == str(pad.get("net") or ""):
                continue
            via_radius = max(float(via.get("diameter") or 0), float(via.get("hole_diameter") or 0)) / 2.0 * 0.0254
            distance = max(
                0.0,
                math.hypot(point[0] - mil_to_mm(float(via["x"])), point[1] - mil_to_mm(float(via["y"])))
                - pad_radius
                - via_radius,
            )
            if nearest is None or distance < nearest["distance_mm"]:
                nearest = {
                    "kind": "VIA",
                    "id": str(via.get("id")),
                    "net": str(via.get("net") or ""),
                    "distance_mm": distance,
                }

        nearest_spacing = None
        for other in test_pads:
            if str(other.get("id")) == str(pad.get("id")):
                continue
            other_point = (mil_to_mm(float(other["x"])), mil_to_mm(float(other["y"])))
            spacing = max(0.0, math.hypot(point[0] - other_point[0], point[1] - other_point[1]) - pad_radius - _pad_radius_mm(other))
            if nearest_spacing is None or spacing < nearest_spacing:
                nearest_spacing = spacing

        edge_margin = None
        if bbox:
            edge_margin = min(point[0] - bbox[0], bbox[2] - point[0], point[1] - bbox[1], bbox[3] - point[1]) - pad_radius

        clearance_score = (
            clamp01((min_clearance - nearest["distance_mm"]) / min_clearance)
            if nearest is not None and nearest["distance_mm"] < min_clearance
            else 0.0
        )
        spacing_score = (
            clamp01((min_spacing - nearest_spacing) / min_spacing)
            if nearest_spacing is not None and nearest_spacing < min_spacing
            else 0.0
        )
        edge_score = (
            clamp01((min_edge - edge_margin) / min_edge)
            if edge_margin is not None and edge_margin < min_edge
            else 0.0
        )
        score = 100.0 * (0.55 * clearance_score + 0.25 * spacing_score + 0.20 * edge_score)
        if score < 15.0:
            continue
        reasons = [f"测试点 {pad.get('number')}（{pad.get('net')}）周围避让不足"]
        if nearest is not None and nearest["distance_mm"] < min_clearance:
            reasons.append(
                f"与不同网络 {nearest['kind']} {nearest['id']}（{nearest['net']}）净距仅 {nearest['distance_mm']:.2f} mm"
            )
        if nearest_spacing is not None and nearest_spacing < min_spacing:
            reasons.append(f"与最近测试点净距 {nearest_spacing:.2f} mm")
        if edge_margin is not None and edge_margin < min_edge:
            reasons.append(f"距板框仅 {edge_margin:.2f} mm")
        primitive_ids = [str(pad.get("id"))]
        nets = [str(pad.get("net") or "")]
        if nearest is not None:
            primitive_ids.append(nearest["id"])
            if nearest["net"]:
                nets.append(nearest["net"])
        findings.append(
            RiskFinding(
                rule_id=RULE_ID,
                severity=severity_from_score(score, rules),
                score=round(score, 1),
                coordinates=[
                    {
                        "x": round(mil_to_mm(float(pad["x"])) / 0.0254, 2),
                        "y": round(mil_to_mm(float(pad["y"])) / 0.0254, 2),
                        "unit": "mil",
                    }
                ],
                primitive_ids=primitive_ids,
                nets=nets,
                layer_ids=[layer],
                metrics={
                    "pad_number": str(pad.get("number")),
                    "min_copper_clearance_mm": round(nearest["distance_mm"], 3) if nearest else None,
                    "required_copper_clearance_mm": min_clearance,
                    "nearest_test_point_spacing_mm": round(nearest_spacing, 3) if nearest_spacing is not None else None,
                    "required_test_point_spacing_mm": min_spacing,
                    "board_edge_margin_mm": round(edge_margin, 3) if edge_margin is not None else None,
                    "required_board_edge_margin_mm": min_edge,
                },
                reason="；".join(reasons) + "。",
                recommendation="测试点周围保留足够禁布/避让区；远离不同网络铜皮、走线和板边，成组测试点保持间距，避免探针误触和寄生耦合。",
                confidence="B",
            )
        )
    return findings
