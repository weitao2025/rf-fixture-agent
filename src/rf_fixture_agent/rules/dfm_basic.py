from __future__ import annotations

import math
from typing import Any

from ..domain.models import DesignSnapshot, RiskFinding
from ..domain.units import mil_to_mm
from .base import board_bbox_mm, clamp01, is_test_pad, severity_from_score


RULE_ID = "dfm_basic"

# Comparisons use a 1-micron numeric tolerance: EDA coordinates are stored in
# mil and converted to mm, so values exactly on a threshold (e.g. 0.30 mm
# board-edge margin, 3.2 mm mounting hole) otherwise fail by float rounding.
_MM_EPS = 1e-3


def _finding(
    *,
    score: float,
    reason: str,
    recommendation: str,
    coordinates: list[dict[str, Any]],
    primitive_ids: list[str],
    nets: list[str],
    layer_ids: list[int],
    metrics: dict[str, Any],
    rules: dict[str, Any],
    confidence: str = "A",
) -> RiskFinding:
    return RiskFinding(
        rule_id=RULE_ID,
        severity=severity_from_score(score, rules),
        score=round(score, 1),
        coordinates=coordinates,
        primitive_ids=primitive_ids,
        nets=nets,
        layer_ids=layer_ids,
        metrics=metrics,
        reason=reason,
        recommendation=recommendation,
        confidence=confidence,
    )


def evaluate(snapshot: DesignSnapshot, config: Any) -> list[RiskFinding]:
    """Basic manufacturing checks that are independent of RF coupling.

    This intentionally covers only rules that can be evaluated deterministically
    from the extracted EDA snapshot.  Solder-mask expansion, panelization and
    assembly checks still require fabrication data not exposed by the PCB API.
    """

    rules = config.rules
    cfg = rules.get("dfm_basic") or {}
    if not cfg.get("enabled", True):
        return []
    min_trace = float(cfg.get("min_trace_width_mil", 4.0))
    max_trace = float(cfg.get("max_trace_width_mil", 200.0))
    min_pad = float(cfg.get("min_test_pad_diameter_mm", 0.5))
    max_pad = float(cfg.get("max_test_pad_diameter_mm", 3.0))
    min_annular = float(cfg.get("min_annular_ring_mm", 0.10))
    min_pad_annular = float(cfg.get("min_pad_annular_ring_mm", 0.10))
    min_via_drill = float(cfg.get("min_via_drill_mm", 0.20))
    min_edge = float(cfg.get("min_copper_to_edge_mm", 0.30))
    bbox = board_bbox_mm(snapshot)
    findings: list[RiskFinding] = []

    def edge_margin(point_mil: tuple[float, float], half_width_mm: float) -> float:
        x_mm = mil_to_mm(point_mil[0])
        y_mm = mil_to_mm(point_mil[1])
        assert bbox is not None
        return min(x_mm - bbox[0], bbox[2] - x_mm, y_mm - bbox[1], bbox[3] - y_mm) - half_width_mm

    # Group trace-width findings by width value: high-density boards can carry
    # thousands of 3.5 mil lines and a per-line list swamps the report.
    narrow_groups: dict[float, list[dict[str, Any]]] = {}
    wide_groups: dict[float, list[dict[str, Any]]] = {}
    for line in snapshot.lines:
        width = float(line.get("width") or 0.0)
        if width <= 0:
            continue
        if width < min_trace - _MM_EPS:
            narrow_groups.setdefault(round(width, 2), []).append(line)
        elif width > max_trace + _MM_EPS:
            wide_groups.setdefault(round(width, 2), []).append(line)

    def _line_group_finding(
        width: float,
        lines: list[dict[str, Any]],
        *,
        limit: float,
        is_min: bool,
    ) -> RiskFinding:
        first = lines[0]
        if is_min:
            score = 50.0 + clamp01((limit - width) / max(limit, 1e-9)) * 50.0
            reason = (
                f"走线 {first.get('id')} 宽度 {width:.1f} mil，低于 DFM 最小线宽 {limit:.1f} mil。"
                if len(lines) == 1
                else f"{len(lines)} 条走线宽度 {width:.1f} mil，低于 DFM 最小线宽 {limit:.1f} mil（示例 {first.get('id')}）。"
            )
            recommendation = "按板厂工艺能力加宽走线，或与板厂确认超细线工艺；RF 线宽同时需复核目标阻抗。"
            metrics: dict[str, Any] = {"width_mil": width, "minimum_mil": limit, "count": len(lines)}
        else:
            # Wide copper is usually an intentional power path; keep this an
            # advisory (at most MEDIUM) instead of a CRITICAL defect.
            score = 35.0 + clamp01((width - limit) / max(limit, 1e-9)) * 20.0
            reason = (
                f"走线 {first.get('id')} 宽度 {width:.1f} mil，高于 DFM 最大线宽 {limit:.1f} mil。"
                if len(lines) == 1
                else f"{len(lines)} 条走线宽度 {width:.1f} mil，高于 DFM 最大线宽 {limit:.1f} mil（示例 {first.get('id')}）。"
            )
            recommendation = "确认是否为电源/大电流路径；若为普通信号线，核对板厂蚀刻和阻抗能力。"
            metrics = {"width_mil": width, "maximum_mil": limit, "count": len(lines)}
        return _finding(
            score=score,
            reason=reason,
            recommendation=recommendation,
            coordinates=[
                {
                    "x": round((float(first["x1"]) + float(first["x2"])) / 2.0, 2),
                    "y": round((float(first["y1"]) + float(first["y2"])) / 2.0, 2),
                    "unit": "mil",
                }
            ],
            primitive_ids=[str(item.get("id")) for item in lines[:20]],
            nets=sorted({str(item.get("net") or "") for item in lines if item.get("net")})[:20],
            layer_ids=sorted({int(item.get("layer") or 1) for item in lines}),
            metrics=metrics,
            rules=rules,
        )

    for width, lines in sorted(narrow_groups.items()):
        findings.append(_line_group_finding(width, lines, limit=min_trace, is_min=True))
    for width, lines in sorted(wide_groups.items()):
        findings.append(_line_group_finding(width, lines, limit=max_trace, is_min=False))

    for pad in snapshot.pads:
        diameter_mm = max(float(pad.get("width") or 0), float(pad.get("height") or 0)) * 0.0254
        if diameter_mm <= 0:
            continue
        layer = int(pad.get("layer") or 1)
        coordinate = {
            "x": round(float(pad.get("x") or 0), 2),
            "y": round(float(pad.get("y") or 0), 2),
            "unit": "mil",
        }
        if is_test_pad(pad, config) and diameter_mm < min_pad - _MM_EPS:
            score = 55.0 + clamp01((min_pad - diameter_mm) / max(min_pad, 1e-9)) * 45.0
            findings.append(
                _finding(
                    score=score,
                    reason=f"测试点 {pad.get('number')} 直径 {diameter_mm:.2f} mm，低于可测最小直径 {min_pad:.2f} mm。",
                    recommendation="增大测试焊盘至工艺/探针可测尺寸，并确认探针压力、间距和阻焊开窗。",
                    coordinates=[coordinate],
                    primitive_ids=[str(pad.get("id"))],
                    nets=[str(pad.get("net") or "")],
                    layer_ids=[layer],
                    metrics={"pad_diameter_mm": round(diameter_mm, 4), "minimum_mm": min_pad},
                    rules=rules,
                )
            )
        elif is_test_pad(pad, config) and diameter_mm > max_pad + _MM_EPS:
            score = 45.0 + clamp01((diameter_mm - max_pad) / max(max_pad, 1e-9)) * 55.0
            findings.append(
                _finding(
                    score=score,
                    reason=f"测试点 {pad.get('number')} 直径 {diameter_mm:.2f} mm，高于建议最大直径 {max_pad:.2f} mm。",
                    recommendation="确认探针和夹具空间；减小焊盘或改用专用测试焊盘，避免 RF 寄生和相邻探针干涉。",
                    coordinates=[coordinate],
                    primitive_ids=[str(pad.get("id"))],
                    nets=[str(pad.get("net") or "")],
                    layer_ids=[layer],
                    metrics={"pad_diameter_mm": round(diameter_mm, 4), "maximum_mm": max_pad},
                    rules=rules,
                )
            )
        if bbox:
            # Use the pad's actual extent per axis instead of a radius from its
            # longest side: an elongated pad near an edge otherwise reports a
            # margin far smaller than the real copper gap (e.g. 1.02 mm -> 0.25 mm).
            width_mm_pad = float(pad.get("width") or 0) * 0.0254
            height_mm_pad = float(pad.get("height") or 0) * 0.0254
            angle = math.radians(float(pad.get("rotation") or 0.0))
            cos_a, sin_a = abs(math.cos(angle)), abs(math.sin(angle))
            half_x = (width_mm_pad * cos_a + height_mm_pad * sin_a) / 2.0
            half_y = (width_mm_pad * sin_a + height_mm_pad * cos_a) / 2.0
            x_mm = mil_to_mm(float(pad.get("x") or 0))
            y_mm = mil_to_mm(float(pad.get("y") or 0))
            edge_distance = min(
                x_mm - bbox[0] - half_x,
                bbox[2] - x_mm - half_x,
                y_mm - bbox[1] - half_y,
                bbox[3] - y_mm - half_y,
            )
            if edge_distance < min_edge - _MM_EPS:
                score = 55.0 + clamp01((min_edge - edge_distance) / max(min_edge, 1e-9)) * 45.0
                findings.append(
                    _finding(
                        score=score,
                        reason=f"焊盘 {pad.get('number')} 到板边净距仅 {edge_distance:.2f} mm，低于 DFM 最小 {min_edge:.2f} mm。",
                        recommendation="将焊盘/走线向内移动或调整板框；确认铣边公差和夹具夹持不会切入铜面。",
                        coordinates=[coordinate],
                        primitive_ids=[str(pad.get("id"))],
                        nets=[str(pad.get("net") or "")],
                        layer_ids=[layer],
                        metrics={"edge_margin_mm": round(edge_distance, 3), "minimum_mm": min_edge},
                        rules=rules,
                    )
                )

    # ---- Through-hole pad annular ring (plated only; NPTH holes have no ring) ----
    pad_ring_hits: list[dict[str, Any]] = []
    for pad in snapshot.pads:
        if not pad.get("plated", True):
            continue
        if not str(pad.get("net") or "").strip():
            # Netless plated holes are mechanical mounting holes; a zero
            # annular ring (pad == drill) is intentional there.
            continue
        hole_w_mil = float(pad.get("hole_diameter") or 0.0)
        if hole_w_mil <= 0:
            continue
        width_mil = float(pad.get("width") or 0.0)
        height_mil = float(pad.get("height") or 0.0)
        if width_mil <= 0 or height_mil <= 0:
            continue
        hole_h_mil = float(pad.get("hole_height") or hole_w_mil)
        # Slot holes may be rotated relative to their pad; use the orientation
        # that leaves the largest ring instead of blindly mixing min/max sides.
        ring_mil = max(
            min(width_mil - hole_w_mil, height_mil - hole_h_mil),
            min(width_mil - hole_h_mil, height_mil - hole_w_mil),
        ) / 2.0
        annular = ring_mil * 0.0254
        if annular < min_pad_annular - _MM_EPS:
            pad_ring_hits.append(
                {
                    "margin": annular,
                    "id": str(pad.get("id")),
                    "label": str(pad.get("number") or pad.get("id")),
                    "net": str(pad.get("net") or ""),
                    "layer": int(pad.get("layer") or 1),
                    "x": round(float(pad.get("x") or 0), 2),
                    "y": round(float(pad.get("y") or 0), 2),
                }
            )
    if pad_ring_hits:
        pad_ring_hits.sort(key=lambda item: item["margin"])
        worst = pad_ring_hits[0]
        score = 60.0 + clamp01((min_pad_annular - worst["margin"]) / max(min_pad_annular, 1e-9)) * 40.0
        findings.append(
            _finding(
                score=score,
                reason=(
                    f"{len(pad_ring_hits)} 个通孔焊盘最小环宽低于 DFM 最小 {min_pad_annular:.2f} mm"
                    f"（最差为焊盘 {worst['label']}，环宽约 {worst['margin']:.3f} mm）。"
                ),
                recommendation="增大焊盘或减小钻孔/槽宽；确认板厂 PTH 孔壁铜厚与最小环宽能力，避免钻孔偏位破环。",
                coordinates=[{"x": worst["x"], "y": worst["y"], "unit": "mil"}],
                primitive_ids=[item["id"] for item in pad_ring_hits[:20]],
                nets=sorted({item["net"] for item in pad_ring_hits if item["net"]})[:20],
                layer_ids=sorted({item["layer"] for item in pad_ring_hits}),
                metrics={"count": len(pad_ring_hits), "worst_mm": round(worst["margin"], 4), "minimum_mm": min_pad_annular},
                rules=rules,
            )
        )

    # ---- Copper-to-edge for tracks / arcs / vias (pads are checked above) ----
    edge_hits: list[dict[str, Any]] = []
    if bbox:
        for line in snapshot.lines:
            width_mil = float(line.get("width") or 0.0)
            coords = (line.get("x1"), line.get("y1"), line.get("x2"), line.get("y2"))
            if width_mil <= 0 or any(value is None for value in coords):
                continue
            half = mil_to_mm(width_mil) / 2.0
            margin = min(
                edge_margin((float(coords[0]), float(coords[1])), half),
                edge_margin((float(coords[2]), float(coords[3])), half),
            )
            if margin < min_edge - _MM_EPS:
                edge_hits.append(
                    {
                        "margin": margin,
                        "kind": "track",
                        "id": str(line.get("id")),
                        "net": str(line.get("net") or ""),
                        "layer": int(line.get("layer") or 1),
                        "x": round((float(coords[0]) + float(coords[2])) / 2.0, 2),
                        "y": round((float(coords[1]) + float(coords[3])) / 2.0, 2),
                    }
                )
        for arc in snapshot.arcs:
            width_mil = float(arc.get("width") or 0.0)
            coords = (arc.get("x1"), arc.get("y1"), arc.get("x2"), arc.get("y2"))
            if width_mil <= 0 or any(value is None for value in coords):
                continue
            half = mil_to_mm(width_mil) / 2.0
            margin = min(
                edge_margin((float(coords[0]), float(coords[1])), half),
                edge_margin((float(coords[2]), float(coords[3])), half),
            )
            if margin < min_edge - _MM_EPS:
                edge_hits.append(
                    {
                        "margin": margin,
                        "kind": "arc",
                        "id": str(arc.get("id")),
                        "net": str(arc.get("net") or ""),
                        "layer": int(arc.get("layer") or 1),
                        "x": round((float(coords[0]) + float(coords[2])) / 2.0, 2),
                        "y": round((float(coords[1]) + float(coords[3])) / 2.0, 2),
                    }
                )
    edge_kind_labels = {"track": "走线", "arc": "圆弧走线", "via": "过孔"}
    via_ring_hits: list[dict[str, Any]] = []
    via_drill_hits: list[dict[str, Any]] = []

    for via in snapshot.vias:
        diameter_mm = float(via.get("diameter") or 0) * 0.0254
        hole_mm = float(via.get("hole_diameter") or 0) * 0.0254
        if diameter_mm <= 0 or hole_mm <= 0:
            continue
        annular = (diameter_mm - hole_mm) / 2.0
        if annular < min_annular - _MM_EPS:
            via_ring_hits.append(
                {
                    "margin": annular,
                    "id": str(via.get("id")),
                    "net": str(via.get("net") or ""),
                    "x": round(float(via.get("x") or 0), 2),
                    "y": round(float(via.get("y") or 0), 2),
                }
            )
        if hole_mm < min_via_drill - _MM_EPS:
            via_drill_hits.append(
                {
                    "margin": hole_mm,
                    "id": str(via.get("id")),
                    "net": str(via.get("net") or ""),
                    "x": round(float(via.get("x") or 0), 2),
                    "y": round(float(via.get("y") or 0), 2),
                }
            )
        if bbox and via.get("x") is not None and via.get("y") is not None:
            margin = edge_margin((float(via["x"]), float(via["y"])), diameter_mm / 2.0)
            if margin < min_edge - _MM_EPS:
                edge_hits.append(
                    {
                        "margin": margin,
                        "kind": "via",
                        "id": str(via.get("id")),
                        "net": str(via.get("net") or ""),
                        "layer": 0,
                        "x": round(float(via["x"]), 2),
                        "y": round(float(via["y"]), 2),
                    }
                )

    if via_ring_hits:
        via_ring_hits.sort(key=lambda item: item["margin"])
        worst = via_ring_hits[0]
        score = 60.0 + clamp01((min_annular - worst["margin"]) / max(min_annular, 1e-9)) * 40.0
        findings.append(
            _finding(
                score=score,
                reason=(
                    f"{len(via_ring_hits)} 个过孔最小环宽低于 DFM 最小 {min_annular:.2f} mm"
                    f"（最差为过孔 {worst['id']}，环宽约 {worst['margin']:.3f} mm）。"
                ),
                recommendation="增大过孔盘或减小钻孔；确认板厂最小环宽和钻孔能力。",
                coordinates=[{"x": worst["x"], "y": worst["y"], "unit": "mil"}],
                primitive_ids=[item["id"] for item in via_ring_hits[:20]],
                nets=sorted({item["net"] for item in via_ring_hits if item["net"]})[:20],
                layer_ids=[],
                metrics={"count": len(via_ring_hits), "worst_mm": round(worst["margin"], 4), "minimum_mm": min_annular},
                rules=rules,
            )
        )

    if via_drill_hits:
        via_drill_hits.sort(key=lambda item: item["margin"])
        worst = via_drill_hits[0]
        score = 55.0 + clamp01((min_via_drill - worst["margin"]) / max(min_via_drill, 1e-9)) * 40.0
        findings.append(
            _finding(
                score=score,
                reason=(
                    f"{len(via_drill_hits)} 个过孔钻孔直径低于 DFM 最小 {min_via_drill:.2f} mm"
                    f"（最小约 {worst['margin']:.2f} mm，过孔 {worst['id']}）。"
                ),
                recommendation="按板厂常规钻孔能力放大孔径；若确为微孔/盲埋孔，请在板级 profile 中下调阈值并确认工艺与费用。",
                coordinates=[{"x": worst["x"], "y": worst["y"], "unit": "mil"}],
                primitive_ids=[item["id"] for item in via_drill_hits[:20]],
                nets=sorted({item["net"] for item in via_drill_hits if item["net"]})[:20],
                layer_ids=[],
                metrics={"count": len(via_drill_hits), "min_drill_mm": round(worst["margin"], 4), "minimum_mm": min_via_drill},
                rules=rules,
            )
        )

    if edge_hits:
        edge_hits.sort(key=lambda item: item["margin"])
        worst = edge_hits[0]
        score = 55.0 + clamp01((min_edge - worst["margin"]) / max(min_edge, 1e-9)) * 45.0
        counts: dict[str, int] = {}
        for item in edge_hits:
            counts[item["kind"]] = counts.get(item["kind"], 0) + 1
        count_text = "、".join(f"{edge_kind_labels[kind]} {count} 处" for kind, count in counts.items())
        findings.append(
            _finding(
                score=score,
                reason=(
                    f"{count_text}距板边不足 DFM 最小 {min_edge:.2f} mm"
                    f"（最差为{edge_kind_labels[worst['kind']]} {worst['id']}，净距 {worst['margin']:.2f} mm）。"
                ),
                recommendation="将铜箔内移或重铺；确认铣边/邮票孔公差与夹具，避免成型切入铜箔导致毛刺或短路。",
                coordinates=[{"x": worst["x"], "y": worst["y"], "unit": "mil"}],
                primitive_ids=[item["id"] for item in edge_hits[:20]],
                nets=sorted({item["net"] for item in edge_hits if item["net"]})[:20],
                layer_ids=sorted({item["layer"] for item in edge_hits if item["layer"]}),
                metrics={"count": len(edge_hits), "worst_mm": round(worst["margin"], 3), "minimum_mm": min_edge, "by_kind": counts},
                rules=rules,
            )
        )

    return findings
