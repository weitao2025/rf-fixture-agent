from __future__ import annotations

import math
from typing import Any

from ..domain.models import DesignSnapshot, RiskFinding
from .base import (
    board_bbox_mm,
    clamp01,
    ground_geometry,
    nets_by_role,
    nearest_ground_distance_mm,
    point_covered_by_ground,
    port_objects,
    reference_plane_candidates,
    severity_from_score,
)


RULE_ID = "rf_port_ground_continuity"


def _inside_bbox(point: tuple[float, float], bbox: tuple[float, float, float, float] | None) -> bool:
    if not bbox:
        return True
    return bbox[0] <= point[0] <= bbox[2] and bbox[1] <= point[1] <= bbox[3]


def evaluate(snapshot: DesignSnapshot, config: Any) -> list[RiskFinding]:
    """Check ground-copper continuity around RF/test ports.

    The score is based on a sampled ring around the port (same copper layer),
    the nearest ground object and local stitching vias.  It intentionally does
    not treat a distant ground pour on another layer as continuity at the port.
    """

    rules = config.rules
    cfg = rules.get("rf_port_ground") or {}
    if not cfg.get("enabled", True):
        return []
    rf_nets = set(nets_by_role(snapshot, config.board_profile, rules, "rf"))
    ports = [port for port in port_objects(snapshot, config) if port["net"] in rf_nets]
    if not ports:
        return []
    geometry = ground_geometry(snapshot)
    bbox = board_bbox_mm(snapshot)
    ring_radius = float(cfg.get("ring_radius_mm", 3.0))
    ring_samples = max(8, int(cfg.get("ring_samples", 48)))
    copper_search = float(cfg.get("copper_search_radius_mm", 0.5))
    required_distance = float(cfg.get("required_ground_distance_mm", 2.0))
    via_radius = float(cfg.get("via_search_radius_mm", 3.0))
    required_vias = float(cfg.get("required_ground_vias", 2.0))
    findings: list[RiskFinding] = []

    if not geometry["pours"] and not geometry["pads"] and not geometry["lines"] and not geometry["vias"]:
        for port in ports:
            findings.append(
                RiskFinding(
                    rule_id=RULE_ID,
                    severity="HIGH",
                    score=80.0,
                    coordinates=[
                        {
                            "x": round(port["x"] / 0.0254, 2),
                            "y": round(port["y"] / 0.0254, 2),
                            "unit": "mil",
                        }
                    ],
                    primitive_ids=[port["id"]],
                    nets=[port["net"]],
                    layer_ids=[port["layer"]],
                    metrics={"ground_objects": 0, "port": port["label"]},
                    reason=f"端口 {port['label']} 附近未读取到任何 GND 铜皮、焊盘或走线，地回流连续性无法确认。",
                    recommendation="确认 GND 网络与端口地平面完整；在端口周围补充地铜和接地过孔后再评估。",
                    confidence="C",
                )
            )
        return findings

    for port in ports:
        center = (port["x"], port["y"])
        samples = []
        for index in range(ring_samples):
            angle = 2.0 * math.pi * index / ring_samples
            point = (
                center[0] + ring_radius * math.cos(angle),
                center[1] + ring_radius * math.sin(angle),
            )
            if _inside_bbox(point, bbox):
                samples.append(point)
        if not samples:
            samples = [center]
        covered = sum(
            1 for point in samples if point_covered_by_ground(point, port["layer"], geometry, copper_search)
        )
        coverage_same_layer = covered / len(samples)
        reference_layers = reference_plane_candidates(snapshot, port["layer"])
        reference_covered = 0
        if reference_layers:
            reference_covered = sum(
                1
                for point in samples
                if any(
                    point_covered_by_ground(
                        point,
                        int(item["layer_id"]),
                        geometry,
                        copper_search,
                    )
                    for item in reference_layers
                )
            )
        reference_coverage = reference_covered / len(samples) if samples else 0.0
        # A bottom/adjacent reference plane can provide return current, but it
        # does not replace a local top-side ground ring at a connector launch.
        # Weight it at 0.75 so a plane-only launch is reported as a lower-level
        # risk instead of the false CRITICAL produced by the old same-layer
        # check.
        coverage_ratio = max(coverage_same_layer, reference_coverage * 0.75)
        nearest_candidates = [
            distance
            for distance in (
                nearest_ground_distance_mm(center, geometry, layer=port["layer"]),
                *[
                    nearest_ground_distance_mm(center, geometry, layer=int(item["layer_id"]))
                    for item in reference_layers
                ],
            )
            if distance is not None
        ]
        nearest = min(nearest_candidates) if nearest_candidates else None
        via_count = sum(
            1
            for via in geometry["vias"]
            if math.hypot(via["x"] - center[0], via["y"] - center[1]) <= via_radius
        )
        coverage_score = 1.0 - coverage_ratio
        # High score means "ground is far away / missing"; a nearby ground
        # plane must not be reported as a continuity risk.
        distance_score = (
            1.0
            if nearest is None or required_distance <= 0
            else clamp01(nearest / required_distance)
        )
        via_score = 0.0 if required_vias <= 0 else clamp01(1.0 - via_count / required_vias)
        score = 100.0 * (0.70 * coverage_score + 0.20 * distance_score + 0.10 * via_score)
        if score < 15.0:
            continue
        real_fill = any(pour.get("real_fill") for pour in geometry["pours"])
        findings.append(
            RiskFinding(
                rule_id=RULE_ID,
                severity=severity_from_score(score, rules),
                score=round(score, 1),
                coordinates=[
                    {
                        "x": round(port["x"] / 0.0254, 2),
                        "y": round(port["y"] / 0.0254, 2),
                        "unit": "mil",
                    }
                ],
                primitive_ids=[port["id"]],
                nets=[port["net"]],
                layer_ids=[port["layer"]],
                metrics={
                    "port": port["label"],
                    "ring_radius_mm": ring_radius,
                    "ground_coverage_ratio": round(coverage_ratio, 3),
                    "same_layer_coverage_ratio": round(coverage_same_layer, 3),
                    "reference_plane_coverage_ratio": round(reference_coverage, 3),
                    "reference_layers": [int(item["layer_id"]) for item in reference_layers],
                    "nearest_ground_distance_mm": round(nearest, 3) if nearest is not None else None,
                    "ground_via_count_within_radius": via_count,
                    "via_search_radius_mm": via_radius,
                    "required_ground_vias": required_vias,
                    "real_fill_data": real_fill,
                },
                reason=(
                    f"射频端口 {port['label']}（{port['net']}）周边地铜覆盖率 "
                    f"{coverage_ratio * 100:.1f}%，最近地距 "
                    + (f"{nearest:.2f} mm" if nearest is not None else "未知")
                    + f"，{via_radius:.1f} mm 内 GND 过孔 {via_count} 个"
                    f"（建议 ≥{required_vias:.0f} 个）。"
                ),
                recommendation=(
                    f"端口地铜覆盖率 {coverage_ratio * 100:.0f}%，最近地距 "
                    + (f"{nearest:.2f} mm" if nearest is not None else "未知")
                    + f"，局部 GND 过孔 {via_count} 个；建议将覆盖率提升到 ≥90%、地距控制在 "
                    f"≤{required_distance:.1f} mm，并补足至 ≥{required_vias:.0f} 个局部地孔，"
                    "避免地分割跨过端口回流路径。"
                ),
                confidence="A" if real_fill else "B",
            )
        )
    return findings
