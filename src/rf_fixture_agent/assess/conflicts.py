from __future__ import annotations

import math
from typing import Any, Iterable

from ..domain.geometry import segment_distance
from ..domain.models import DesignSnapshot, RiskFinding
from ..domain.units import mil_to_mm


def _rule_items(findings: Iterable[RiskFinding], rule_id: str) -> list[RiskFinding]:
    return [finding for finding in findings if finding.rule_id == rule_id]


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _conflict(
    code: str,
    severity: str,
    rule_ids: list[str],
    message: str,
    details: dict[str, Any],
    resolution_policy: str,
) -> dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "rule_ids": rule_ids,
        "message": message,
        "details": details,
        "resolution_policy": resolution_policy,
        "basis_label": "【硬规则】",
        "uncertainty": "冲突由配置阈值与真实几何计算得出，未进行电磁场求解；最终取舍必须由工程师评审确认。",
        "auto_resolved": False,
    }


def _coordinate_mm(coordinate: dict[str, Any]) -> tuple[float, float] | None:
    if not isinstance(coordinate, dict):
        return None
    if "x_mm" in coordinate or "y_mm" in coordinate:
        return float(coordinate.get("x_mm") or 0.0), float(coordinate.get("y_mm") or 0.0)
    x_value = coordinate.get("x", coordinate.get("x_mil"))
    y_value = coordinate.get("y", coordinate.get("y_mil"))
    if x_value is None or y_value is None:
        return None
    unit = str(coordinate.get("unit") or "mil").lower()
    factor = 1.0 if unit == "mm" else mil_to_mm(1.0)
    return float(x_value) * factor, float(y_value) * factor


def _coordinates_mm(finding: RiskFinding) -> list[tuple[float, float]]:
    result = []
    for coordinate in finding.coordinates or []:
        point = _coordinate_mm(coordinate)
        if point is not None:
            result.append(point)
    return result


def _impedance_limit_conflicts(
    findings: list[RiskFinding],
    snapshot: DesignSnapshot,
    config: Any,
) -> list[dict[str, Any]]:
    """Impedance target width vs process / DFM width limits."""

    safety = dict(getattr(getattr(config, "app", None), "safety", {}) or {})
    dfm = dict((getattr(config, "rules", {}) or {}).get("dfm_basic") or {})
    min_width = _number(safety.get("min_trace_width_mil", dfm.get("min_trace_width_mil", 4.0)), 4.0)
    max_width = _number(safety.get("max_trace_width_mil", dfm.get("max_trace_width_mil", 200.0)), 200.0)
    conflicts: list[dict[str, Any]] = []
    for finding in _rule_items(findings, "impedance_50ohm"):
        target = finding.metrics.get("target_width_mil")
        if target is None:
            continue
        target_value = _number(target)
        if target_value > max_width:
            conflicts.append(
                _conflict(
                    "IMPEDANCE_TARGET_EXCEEDS_MAX_WIDTH",
                    "HIGH",
                    ["impedance_50ohm", "dfm_basic"],
                    (
                        f"阻抗规则反算目标线宽 {target_value:.1f} mil，"
                        f"超过工艺/安全上限 {max_width:.1f} mil；不能直接按阻抗目标加宽。"
                    ),
                    {
                        "net": finding.nets,
                        "target_width_mil": round(target_value, 2),
                        "maximum_width_mil": round(max_width, 2),
                        "primitive_ids": finding.primitive_ids,
                    },
                    "硬约束优先：不自动按目标线宽改版。建议调整叠层/介质厚度、换层布线或改目标阻抗，提交工程变更评审。",
                )
            )
        if target_value < min_width:
            conflicts.append(
                _conflict(
                    "IMPEDANCE_TARGET_BELOW_MIN_WIDTH",
                    "HIGH",
                    ["impedance_50ohm", "dfm_basic"],
                    (
                        f"阻抗规则反算目标线宽 {target_value:.1f} mil，"
                        f"低于工艺/DFM 下限 {min_width:.1f} mil；不能直接按阻抗目标减窄。"
                    ),
                    {
                        "net": finding.nets,
                        "target_width_mil": round(target_value, 2),
                        "minimum_width_mil": round(min_width, 2),
                        "primitive_ids": finding.primitive_ids,
                    },
                    "硬约束优先：不自动按目标线宽改版。建议调整叠层/介质厚度或改用共面波导等结构，提交工程评审。",
                )
            )
    return conflicts


def _line_segment_mm(line: dict[str, Any]) -> tuple[float, float, float, float]:
    return tuple(
        mil_to_mm(float(line[key]))
        for key in ("x1", "y1", "x2", "y2")
    )  # type: ignore[return-value]


def _impedance_clearance_conflicts(
    findings: list[RiskFinding],
    snapshot: DesignSnapshot,
    config: Any,
) -> list[dict[str, Any]]:
    """Impedance widening vs copper clearance / short-circuit safety."""

    clearance_mm = _number(
        (getattr(getattr(config, "app", None), "safety", {}) or {}).get("copper_clearance_mm", 0.5),
        0.5,
    )
    lines_by_id = {str(line.get("id")): line for line in snapshot.lines}
    conflicts: list[dict[str, Any]] = []
    for finding in _rule_items(findings, "impedance_50ohm"):
        target = finding.metrics.get("target_width_mil")
        if target is None or not finding.primitive_ids:
            continue
        line = lines_by_id.get(str(finding.primitive_ids[0]))
        if line is None:
            continue
        target_width_mm = mil_to_mm(_number(target))
        before_width_mm = mil_to_mm(_number(line.get("width")))
        if target_width_mm <= before_width_mm + 1e-9:
            continue
        layer = int(line.get("layer") or 1)
        target_net = str(line.get("net") or "")
        target_segment = _line_segment_mm(line)
        blockers: list[dict[str, Any]] = []

        def consider(kind: str, item: dict[str, Any], item_width_mm: float, distance_mm: float) -> None:
            before_gap = distance_mm - (before_width_mm + item_width_mm) / 2.0
            after_gap = distance_mm - (target_width_mm + item_width_mm) / 2.0
            if after_gap >= clearance_mm - 1e-9:
                return
            if after_gap >= before_gap - 1e-9:
                return
            blockers.append(
                {
                    "kind": kind,
                    "primitive_id": str(item.get("id")),
                    "net": str(item.get("net") or ""),
                    "edge_gap_before_mm": round(before_gap, 4),
                    "edge_gap_after_mm": round(after_gap, 4),
                }
            )

        for other in snapshot.lines:
            if str(other.get("id")) == str(line.get("id")):
                continue
            if int(other.get("layer") or -1) != layer:
                continue
            if str(other.get("net") or "") == target_net:
                continue
            distance_mm = segment_distance(target_segment, _line_segment_mm(other))
            if distance_mm <= 1e-9:
                continue
            consider("LINE", other, mil_to_mm(_number(other.get("width"))), distance_mm)

        for arc in snapshot.arcs:
            if int(arc.get("layer") or -1) != layer:
                continue
            if str(arc.get("net") or "") == target_net:
                continue
            arc_segment = _line_segment_mm(arc)
            distance_mm = segment_distance(target_segment, arc_segment)
            if distance_mm <= 1e-9:
                continue
            consider("ARC", arc, mil_to_mm(_number(arc.get("width"))), distance_mm)

        for pad in snapshot.pads:
            if int(pad.get("layer") or -1) not in {layer, -1}:
                continue
            if str(pad.get("net") or "") == target_net:
                continue
            pad_radius_mm = mil_to_mm(
                max(_number(pad.get("width")), _number(pad.get("height"))) / 2.0
            )
            pad_point = (mil_to_mm(_number(pad.get("x"))), mil_to_mm(_number(pad.get("y"))))
            dx = target_segment[2] - target_segment[0]
            dy = target_segment[3] - target_segment[1]
            length_sq = dx * dx + dy * dy
            if length_sq:
                t = max(
                    0.0,
                    min(
                        1.0,
                        ((pad_point[0] - target_segment[0]) * dx + (pad_point[1] - target_segment[1]) * dy)
                        / length_sq,
                    ),
                )
                qx, qy = target_segment[0] + t * dx, target_segment[1] + t * dy
            else:
                qx, qy = target_segment[0], target_segment[1]
            center_distance = math.hypot(pad_point[0] - qx, pad_point[1] - qy)
            consider("PAD", pad, pad_radius_mm * 2.0, center_distance)

        if blockers:
            blockers.sort(key=lambda item: item["edge_gap_after_mm"])
            conflicts.append(
                _conflict(
                    "IMPEDANCE_WIDTH_VS_CLEARANCE",
                    "HIGH",
                    ["impedance_50ohm", "dfm_basic"],
                    (
                        f"阻抗规则建议把 {finding.nets[0] if finding.nets else 'RF'} 走线从 "
                        f"{_number(line.get('width')):.1f} mil 加宽到 {_number(target):.1f} mil，"
                        f"但会压缩邻铜间距并低于 {clearance_mm:.2f} mm 安全门槛。"
                    ),
                    {
                        "line_id": str(line.get("id")),
                        "net": target_net,
                        "before_width_mil": round(_number(line.get("width")), 2),
                        "target_width_mil": round(_number(target), 2),
                        "required_clearance_mm": round(clearance_mm, 3),
                        "blocking_primitives": blockers[:6],
                    },
                    "安全硬约束优先：执行层拒绝该自动加宽。可重布邻线、移开邻铜或换层后再复核 50Ω；不得为阻抗目标牺牲间距安全。",
                )
            )
    return conflicts


def _dfm_probe_tradeoff_conflicts(findings: list[RiskFinding]) -> list[dict[str, Any]]:
    """DFM minimum pad diameter vs probe exposure/parasitic preference."""

    dfm_pads: dict[str, RiskFinding] = {}
    for finding in _rule_items(findings, "dfm_basic"):
        if "pad_diameter_mm" not in finding.metrics or "minimum_mm" not in finding.metrics:
            continue
        if len(finding.primitive_ids) == 1:
            dfm_pads[str(finding.primitive_ids[0])] = finding
    probe_pads = {}
    for finding in _rule_items(findings, "probe_interference"):
        if len(finding.primitive_ids) == 1:
            probe_pads[str(finding.primitive_ids[0])] = finding
    conflicts: list[dict[str, Any]] = []
    for primitive_id in sorted(set(dfm_pads) & set(probe_pads)):
        dfm = dfm_pads[primitive_id]
        probe = probe_pads[primitive_id]
        conflicts.append(
            _conflict(
                "DFM_PAD_MIN_VS_PROBE_EXPOSURE",
                "MEDIUM",
                ["dfm_basic", "probe_interference"],
                (
                    f"测试点 {primitive_id} 同时触发 DFM 最小直径与探针干扰规则："
                    "DFM 要求增大焊盘以保证可测，探针规则按焊盘尺寸计分，焊盘增大会增加寄生与相邻探针干扰。"
                ),
                {
                    "primitive_id": primitive_id,
                    "pad_diameter_mm": dfm.metrics.get("pad_diameter_mm"),
                    "dfm_minimum_mm": dfm.metrics.get("minimum_mm"),
                    "probe_pad_diameter_mm": probe.metrics.get("pad_diameter_mm"),
                    "probe_score": probe.score,
                },
                "取工艺与探针规格的交集：焊盘不小于 DFM 最小值，同时不超过探针允许的最大接触面；优先满足最低可测，再由工程师确认探针压力、间距和寄生影响。本工具不自动选择直径。",
            )
        )
    return conflicts


def _port_probe_conflicts(findings: list[RiskFinding], config: Any) -> list[dict[str, Any]]:
    """Port isolation distance vs probe/test-point density."""

    rules = getattr(config, "rules", {}) or {}
    required = _number((rules.get("port_isolation") or {}).get("required_distance_mm", 10.0), 10.0)
    ports = _rule_items(findings, "test_port_isolation")
    probes = _rule_items(findings, "probe_interference")
    if not ports or not probes:
        return []
    conflicts: list[dict[str, Any]] = []
    for port in ports:
        port_points = _coordinates_mm(port)
        if not port_points:
            continue
        nearby: list[dict[str, Any]] = []
        for probe in probes:
            nearest = min(
                (
                    math.hypot(px - qx, py - qy)
                    for px, py in port_points
                    for qx, qy in _coordinates_mm(probe)
                ),
                default=None,
            )
            if nearest is not None and nearest < required:
                nearby.append(
                    {
                        "primitive_ids": probe.primitive_ids,
                        "net": probe.nets,
                        "distance_mm": round(nearest, 3),
                        "probe_score": probe.score,
                    }
                )
        if nearby:
            conflicts.append(
                _conflict(
                    "PORT_ISOLATION_VS_PROBE_ACCESS",
                    "MEDIUM",
                    ["test_port_isolation", "probe_interference"],
                    (
                        f"端口隔离规则要求提供 {required:.1f} mm 隔离区，但隔离区内存在探针测试点；"
                        "压缩隔离会降低端口隔离，保留测试点又会占用隔离空间。"
                    ),
                    {
                        "port_nets": port.nets,
                        "required_distance_mm": round(required, 2),
                        "nearby_probe_points": nearby[:6],
                    },
                    "端口隔离优先：不自动移动端口或压缩隔离区。建议把测试点移出隔离区、改用屏蔽/同轴探针或增加局部屏蔽，并重新评估全端口隔离矩阵。",
                )
            )
    return conflicts


def detect_rule_conflicts(
    findings: Iterable[RiskFinding],
    snapshot: DesignSnapshot,
    config: Any,
) -> list[dict[str, Any]]:
    """Detect conflicts between deterministic rules without silently choosing.

    Conflict records are advisory in the report.  Execution-time safety gates
    still reject edits that would create a hard clearance violation; that
    behavior is a separate explicit safety policy, not an assessment decision.
    """

    items = list(findings)
    conflicts: list[dict[str, Any]] = []
    conflicts.extend(_impedance_limit_conflicts(items, snapshot, config))
    conflicts.extend(_impedance_clearance_conflicts(items, snapshot, config))
    conflicts.extend(_dfm_probe_tradeoff_conflicts(items))
    conflicts.extend(_port_probe_conflicts(items, config))

    deduped: dict[tuple[str, tuple[str, ...], str], dict[str, Any]] = {}
    for conflict in conflicts:
        details = conflict.get("details") or {}
        identity = str(
            details.get("line_id")
            or details.get("primitive_id")
            or details.get("port_nets")
            or ""
        )
        if not identity:
            identity = f"{details.get('net')}:{details.get('target_width_mil')}"
        key = (str(conflict.get("code")), tuple(conflict.get("rule_ids") or []), identity)
        deduped[key] = conflict
    return list(deduped.values())
