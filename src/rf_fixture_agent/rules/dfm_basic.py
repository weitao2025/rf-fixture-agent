from __future__ import annotations

from typing import Any

from ..domain.models import DesignSnapshot, RiskFinding
from ..domain.units import mil_to_mm
from .base import board_bbox_mm, clamp01, is_test_pad, severity_from_score


RULE_ID = "dfm_basic"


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
    min_edge = float(cfg.get("min_copper_to_edge_mm", 0.30))
    bbox = board_bbox_mm(snapshot)
    findings: list[RiskFinding] = []

    for line in snapshot.lines:
        width = float(line.get("width") or 0.0)
        if width <= 0:
            continue
        if width < min_trace:
            score = 50.0 + clamp01((min_trace - width) / max(min_trace, 1e-9)) * 50.0
            findings.append(
                _finding(
                    score=score,
                    reason=f"走线 {line.get('id')} 宽度 {width:.1f} mil，低于 DFM 最小线宽 {min_trace:.1f} mil。",
                    recommendation="按板厂工艺能力加宽走线，或与板厂确认超细线工艺；RF 线宽同时需复核目标阻抗。",
                    coordinates=[
                        {
                            "x": round((float(line["x1"]) + float(line["x2"])) / 2.0, 2),
                            "y": round((float(line["y1"]) + float(line["y2"])) / 2.0, 2),
                            "unit": "mil",
                        }
                    ],
                    primitive_ids=[str(line.get("id"))],
                    nets=[str(line.get("net") or "")],
                    layer_ids=[int(line.get("layer") or 1)],
                    metrics={"width_mil": width, "minimum_mil": min_trace},
                    rules=rules,
                )
            )
        elif width > max_trace:
            score = 50.0 + clamp01((width - max_trace) / max(max_trace, 1e-9)) * 50.0
            findings.append(
                _finding(
                    score=score,
                    reason=f"走线 {line.get('id')} 宽度 {width:.1f} mil，高于 DFM 最大线宽 {max_trace:.1f} mil。",
                    recommendation="确认是否为电源/大电流路径；若为普通信号线，核对板厂蚀刻和阻抗能力。",
                    coordinates=[
                        {
                            "x": round((float(line["x1"]) + float(line["x2"])) / 2.0, 2),
                            "y": round((float(line["y1"]) + float(line["y2"])) / 2.0, 2),
                            "unit": "mil",
                        }
                    ],
                    primitive_ids=[str(line.get("id"))],
                    nets=[str(line.get("net") or "")],
                    layer_ids=[int(line.get("layer") or 1)],
                    metrics={"width_mil": width, "maximum_mil": max_trace},
                    rules=rules,
                )
            )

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
        if is_test_pad(pad, config) and diameter_mm < min_pad:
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
        elif is_test_pad(pad, config) and diameter_mm > max_pad:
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
            radius_mm = diameter_mm / 2.0
            x_mm = mil_to_mm(float(pad.get("x") or 0))
            y_mm = mil_to_mm(float(pad.get("y") or 0))
            edge_distance = min(x_mm - bbox[0], bbox[2] - x_mm, y_mm - bbox[1], bbox[3] - y_mm) - radius_mm
            if edge_distance < min_edge:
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

    for via in snapshot.vias:
        diameter_mm = float(via.get("diameter") or 0) * 0.0254
        hole_mm = float(via.get("hole_diameter") or 0) * 0.0254
        if diameter_mm <= 0 or hole_mm <= 0:
            continue
        annular = (diameter_mm - hole_mm) / 2.0
        if annular < min_annular:
            score = 60.0 + clamp01((min_annular - annular) / max(min_annular, 1e-9)) * 40.0
            findings.append(
                _finding(
                    score=score,
                    reason=f"过孔 {via.get('id')} 最小环宽约 {annular:.3f} mm，低于 DFM 最小 {min_annular:.2f} mm。",
                    recommendation="增大过孔盘或减小钻孔；确认板厂最小环宽和钻孔能力。",
                    coordinates=[
                        {
                            "x": round(float(via.get("x") or 0), 2),
                            "y": round(float(via.get("y") or 0), 2),
                            "unit": "mil",
                        }
                    ],
                    primitive_ids=[str(via.get("id"))],
                    nets=[str(via.get("net") or "")],
                    layer_ids=[],
                    metrics={"annular_ring_mm": round(annular, 4), "minimum_mm": min_annular},
                    rules=rules,
                )
            )
    return findings
