from __future__ import annotations

import math
from typing import Any

from ..domain.geometry import sample_segment
from ..domain.models import DesignSnapshot, RiskFinding
from ..domain.units import mil_to_mm
from .base import (
    clamp01,
    ground_geometry,
    nets_by_role,
    point_covered_by_ground,
    reference_plane_candidates,
    severity_from_score,
)


RULE_ID = "ground_return_continuity"


def evaluate(snapshot: DesignSnapshot, config: Any) -> list[RiskFinding]:
    rules = config.rules
    cfg = rules.get("ground_return") or {}
    if not cfg.get("enabled", True):
        return []
    rf_nets = nets_by_role(snapshot, config.board_profile, rules, "rf")
    if not rf_nets:
        return []
    geometry = ground_geometry(snapshot)
    if not geometry["pours"] and not geometry["pads"] and not geometry["lines"]:
        return [
            RiskFinding(
                rule_id=RULE_ID,
                severity="INFO",
                score=0,
                coordinates=[],
                primitive_ids=[],
                nets=rf_nets,
                layer_ids=[],
                metrics={"ground_objects": 0},
                reason="工程中未读取到 GND 覆铜、焊盘或走线，地回流连续性无法评估。",
                recommendation="确认 GND 网络和覆铜已正确创建并重建铜面。",
                confidence="C",
            )
        ]
    step = float(cfg.get("sample_step_mm", 1.0))
    search_radius = float(cfg.get("copper_search_radius_mm", 1.5))
    required_density = float(cfg.get("required_stitch_density_per_10mm", 2.0))
    stitch_radius = float(cfg.get("stitch_search_radius_mm", 3.0))
    findings: list[RiskFinding] = []

    for net in rf_nets:
        segments = [s for s in snapshot.trace_segments_mm() if s["net"] == net]
        if not segments:
            continue
        total = 0
        covered = 0
        split_events = 0
        worst_point: tuple[float, float] | None = None
        all_reference_layers: set[int] = set()
        for segment in segments:
            points = sample_segment(segment["segment"], step)
            layer = int(segment.get("layer") or 1)
            reference_layers = reference_plane_candidates(snapshot, layer)
            all_reference_layers.update(int(item["layer_id"]) for item in reference_layers)
            coverage_layers = [layer] + [int(item["layer_id"]) for item in reference_layers]
            for point in points:
                total += 1
                is_covered = any(
                    point_covered_by_ground(point, item_layer, geometry, search_radius)
                    for item_layer in coverage_layers
                )
                if is_covered:
                    covered += 1
                else:
                    if worst_point is None:
                        # Keep the first uncovered point as the visual anchor;
                        # the numeric metric is global.
                        worst_point = point
            # Count real copper transitions along this segment.
            states = [
                any(
                    point_covered_by_ground(point, item_layer, geometry, search_radius)
                    for item_layer in coverage_layers
                )
                for point in points
            ]
            split_events += sum(1 for i in range(1, len(states)) if states[i] != states[i - 1])
        coverage_ratio = covered / total if total else 0.0
        length_mm = sum(
            math.hypot(seg[2] - seg[0], seg[3] - seg[1])
            for seg in [s["segment"] for s in segments]
        )
        via_count = 0
        for via in geometry["vias"]:
            for segment in segments:
                seg = segment["segment"]
                x1, y1, x2, y2 = seg
                dx, dy = x2 - x1, y2 - y1
                length_sq = dx * dx + dy * dy
                if length_sq:
                    t = max(0.0, min(1.0, ((via["x"] - x1) * dx + (via["y"] - y1) * dy) / length_sq))
                    qx, qy = x1 + t * dx, y1 + t * dy
                else:
                    qx, qy = x1, y1
                if math.hypot(via["x"] - qx, via["y"] - qy) <= stitch_radius:
                    via_count += 1
                    break
        density = via_count / max(length_mm / 10.0, 1e-9)
        via_score = clamp01(1.0 - density / required_density)
        split_penalty = split_events / max(total - 1, 1)
        score = 100.0 * (
            0.50 * (1.0 - coverage_ratio)
            + 0.30 * via_score
            + 0.20 * clamp01(split_penalty)
        )
        if score < 15.0:
            continue
        if worst_point is None and segments:
            first = segments[0]["segment"]
            worst_point = ((first[0] + first[2]) / 2.0, (first[1] + first[3]) / 2.0)
        anchor = worst_point or (0.0, 0.0)
        real_fills = any(p.get("real_fill") for p in geometry["pours"])
        findings.append(
            RiskFinding(
                rule_id=RULE_ID,
                severity=severity_from_score(score, rules),
                score=round(score, 1),
                coordinates=[{"x": round(anchor[0] / 0.0254, 2), "y": round(anchor[1] / 0.0254, 2), "unit": "mil"}],
                primitive_ids=[str(v["id"]) for v in geometry["vias"]][:10],
                nets=[net],
                layer_ids=sorted({int(s.get("layer") or 1) for s in segments}),
                metrics={
                    "coverage_ratio": round(coverage_ratio, 3),
                    "ground_via_count": via_count,
                    "via_density_per_10mm": round(density, 3),
                    "required_density_per_10mm": required_density,
                    "split_transition_ratio": round(split_penalty, 3),
                    "real_fill_data": real_fills,
                    "reference_layers": sorted(all_reference_layers),
                },
                reason=(
                    f"{net} 沿线地铜覆盖率 {coverage_ratio * 100:.1f}%，"
                    f"{length_mm:.1f} mm 范围内检测到 {via_count} 个 GND 过孔"
                    f"（要求密度 {required_density:.1f} 个/10mm），铜面跳变比例 {split_penalty * 100:.1f}%。"
                ),
                recommendation=(
                    f"沿 {net} 的 {length_mm:.1f} mm 回流路径补全日地铜，将覆盖率从 "
                    f"{coverage_ratio * 100:.0f}% 提升到目标值；按 {required_density:.1f} 个/10mm 至少需要约 "
                    f"{math.ceil(required_density * length_mm / 10.0)} 个缝合地孔（当前 {via_count} 个），"
                    "并避免跨越地平面分割。"
                ),
                confidence="A" if real_fills else "B",
            )
        )
    return findings
