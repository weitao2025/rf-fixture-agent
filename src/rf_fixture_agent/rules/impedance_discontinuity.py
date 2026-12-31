from __future__ import annotations

import math
from typing import Any

from ..domain.models import DesignSnapshot, RiskFinding
from ..domain.units import mil_to_mm
from .base import (
    clamp01,
    layer_has_ground_geometry,
    nets_by_role,
    ordered_copper_layers,
    severity_from_score,
)


RULE_ID = "impedance_discontinuity"


def _touching(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    tolerance_mm: float,
) -> bool:
    """Return True when two segments share an endpoint within tolerance."""

    ends_a = ((a[0], a[1]), (a[2], a[3]))
    ends_b = ((b[0], b[1]), (b[2], b[3]))
    for ax, ay in ends_a:
        for bx, by in ends_b:
            if math.hypot(ax - bx, ay - by) <= tolerance_mm:
                return True
    return False


def _join_point(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> tuple[float, float]:
    """Return the actual shared endpoint of two touching segments.

    Trace direction is arbitrary in EDA data, so the first point of either
    segment is not necessarily the step location.  Report the closest endpoint
    pair instead; otherwise the risk marker can land at the far end of the
    narrow segment.
    """

    ends_a = ((a[0], a[1]), (a[2], a[3]))
    ends_b = ((b[0], b[1]), (b[2], b[3]))
    best: tuple[float, tuple[float, float]] | None = None
    for ax, ay in ends_a:
        for bx, by in ends_b:
            distance = math.hypot(ax - bx, ay - by)
            if best is None or distance < best[0]:
                best = (distance, ((ax + bx) / 2.0, (ay + by) / 2.0))
    assert best is not None
    return best[1]


def _width_step_findings(
    snapshot: DesignSnapshot,
    rf_nets: list[str],
    cfg: dict[str, Any],
    rules: dict[str, Any],
) -> list[RiskFinding]:
    ratio_limit = max(float(cfg.get("width_step_ratio", 1.5)), 1.05)
    min_width_mm = mil_to_mm(float(cfg.get("min_step_width_mil", 1.0)))
    min_length_mm = float(cfg.get("min_segment_length_mm", 0.5))
    tolerance_mm = float(cfg.get("connection_tolerance_mm", 0.02))
    segments = [
        segment for segment in snapshot.trace_segments_mm() if segment["net"] in rf_nets
    ]
    findings: list[RiskFinding] = []

    for net in rf_nets:
        net_segments = [segment for segment in segments if segment["net"] == net]
        if len(net_segments) < 2:
            continue
        worst: dict[str, Any] | None = None
        for index, first in enumerate(net_segments):
            for second in net_segments[index + 1 :]:
                if int(first.get("layer") or 0) != int(second.get("layer") or 0):
                    continue
                width_a = float(first.get("width_mm") or 0.0)
                width_b = float(second.get("width_mm") or 0.0)
                if min(width_a, width_b) < min_width_mm:
                    continue
                length_a = math.dist(first["segment"][:2], first["segment"][2:])
                length_b = math.dist(second["segment"][:2], second["segment"][2:])
                if max(length_a, length_b) < min_length_mm:
                    continue
                if not _touching(first["segment"], second["segment"], tolerance_mm):
                    continue
                ratio = max(width_a, width_b) / max(min(width_a, width_b), 1e-9)
                if ratio < ratio_limit:
                    continue
                candidate = {
                    "ratio": ratio,
                    "wide": first if width_a >= width_b else second,
                    "narrow": second if width_a >= width_b else first,
                }
                if worst is None or candidate["ratio"] > worst["ratio"]:
                    worst = candidate
        if worst is None:
            continue
        wide = worst["wide"]
        narrow = worst["narrow"]
        wide_width = float(wide.get("width_mm") or 0.0)
        narrow_width = float(narrow.get("width_mm") or 0.0)
        score = min(100.0, 40.0 + (worst["ratio"] - ratio_limit) * 30.0)
        join = _join_point(wide["segment"], narrow["segment"])
        findings.append(
            RiskFinding(
                rule_id=RULE_ID,
                severity=severity_from_score(score, rules),
                score=round(score, 1),
                coordinates=[
                    {
                        "x": round(join[0] / 0.0254, 2),
                        "y": round(join[1] / 0.0254, 2),
                        "unit": "mil",
                    }
                ],
                primitive_ids=[str(wide.get("id")), str(narrow.get("id"))],
                nets=[net],
                layer_ids=[int(wide.get("layer") or 1)],
                metrics={
                    "kind": "width_step",
                    "width_step_ratio": round(worst["ratio"], 3),
                    "ratio_limit": ratio_limit,
                    "wide_width_mil": round(wide_width / 0.0254, 2),
                    "narrow_width_mil": round(narrow_width / 0.0254, 2),
                    "data_gap": False,
                },
                reason=(
                    f"{net} 在第 {wide.get('layer')} 层存在线宽突变："
                    f"{wide_width / 0.0254:.1f} mil 接 {narrow_width / 0.0254:.1f} mil，"
                    f"宽度比 {worst['ratio']:.2f}（阈值 {ratio_limit:.2f}）。"
                ),
                recommendation=(
                    "采用阶梯阻抗过渡、锥形过渡或多段线宽渐变，避免突变处产生反射；"
                    "过渡段长度与形状如需更高置信度，可在后续落地验证阶段用"
                    "场求解器（HFSS/ADS/CST）或 TDR 复核。"
                ),
                confidence="A",
            )
        )
    return findings


def _return_via_findings(
    snapshot: DesignSnapshot,
    rf_nets: list[str],
    cfg: dict[str, Any],
    rules: dict[str, Any],
) -> list[RiskFinding]:
    max_distance = float(cfg.get("max_return_via_distance_mm", 2.0))
    copper_layers = ordered_copper_layers(snapshot)
    ground_vias = [
        {
            "id": str(via.get("id")),
            "x": mil_to_mm(float(via.get("x") or 0.0)),
            "y": mil_to_mm(float(via.get("y") or 0.0)),
        }
        for via in snapshot.vias
        if str(via.get("net", "")).upper()
        in {"GND", "AGND", "PGND", "DGND", "EARTH", "VSS"}
    ]
    rf_net_set = set(rf_nets)
    rf_vias = [via for via in snapshot.vias if str(via.get("net", "")) in rf_net_set]
    if not rf_vias:
        return []
    missing_planes = [
        layer_id
        for layer_id in copper_layers
        if layer_id not in {1, 2} and not layer_has_ground_geometry(snapshot, layer_id)
    ]
    findings: list[RiskFinding] = []
    for via in rf_vias:
        net = str(via.get("net", ""))
        x = mil_to_mm(float(via.get("x") or 0.0))
        y = mil_to_mm(float(via.get("y") or 0.0))
        nearest = min(
            (math.hypot(x - item["x"], y - item["y"]) for item in ground_vias),
            default=None,
        )
        if nearest is not None and nearest <= max_distance and not missing_planes:
            continue
        distance_score = 1.0 if nearest is None else clamp01(nearest / max(max_distance, 1e-9))
        plane_penalty = 0.25 if missing_planes else 0.0
        score = min(100.0, 100.0 * (0.75 * distance_score + plane_penalty) + 10.0)
        confidence = "B" if nearest is not None else "C"
        findings.append(
            RiskFinding(
                rule_id=RULE_ID,
                severity=severity_from_score(score, rules),
                score=round(score, 1),
                coordinates=[
                    {"x": round(x / 0.0254, 2), "y": round(y / 0.0254, 2), "unit": "mil"}
                ],
                primitive_ids=[str(via.get("id"))],
                nets=[net],
                layer_ids=[],
                metrics={
                    "kind": "return_via",
                    "nearest_ground_via_mm": round(nearest, 3) if nearest is not None else None,
                    "max_return_via_distance_mm": max_distance,
                    "ground_via_count": len(ground_vias),
                    "inner_layers_without_ground": missing_planes,
                    "data_gap": nearest is None,
                },
                reason=(
                    f"{net} 的换层过孔 {via.get('id')} 的地回流完整性不足："
                    + (
                        (
                            f"最近 GND 过孔 {nearest:.2f} mm，超过 {max_distance:.2f} mm 要求。"
                            if nearest > max_distance
                            else f"最近 GND 过孔 {nearest:.2f} mm，已满足 ≤ {max_distance:.2f} mm 的间距要求。"
                        )
                        if nearest is not None
                        else "工程中未读取到任何 GND 过孔，无法确认回流路径。"
                    )
                    + (
                        f" 内层 {missing_planes} 缺少可识别的地铜几何，换层回流路径不连续。"
                        if missing_planes
                        else ""
                    )
                ),
                recommendation=(
                    "在 RF 过孔两侧就近增加 GND 回流过孔（建议 ≤ 2 mm），确认换层处参考平面连续；"
                    "并用场求解器复核过孔 stub 与反焊盘寄生。"
                ),
                confidence=confidence,
            )
        )
    return findings


def evaluate(snapshot: DesignSnapshot, config: Any) -> list[RiskFinding]:
    """Detect impedance discontinuities that a width-only 50Ω check cannot see.

    Two deterministic checks are performed on real geometry:

    1. Abrupt trace-width steps between connected segments of the same RF net
       and layer, which create a local impedance jump.
    2. RF layer-change vias without a nearby ground return via, or without a
       continuous inner ground reference, which breaks the return path.

    Both are screening checks, not field-solver results.
    """

    rules = config.rules
    cfg = rules.get("impedance_discontinuity") or {}
    if not cfg.get("enabled", True):
        return []
    rf_nets = nets_by_role(snapshot, config.board_profile, rules, "rf")
    if not rf_nets:
        return []
    findings = _width_step_findings(snapshot, rf_nets, cfg, rules)
    findings.extend(_return_via_findings(snapshot, rf_nets, cfg, rules))
    return findings
