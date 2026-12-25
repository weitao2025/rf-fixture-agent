from __future__ import annotations

import math
from typing import Any

from ..domain.models import DesignSnapshot, RiskFinding
from .base import (
    nets_by_role,
    reference_plane_candidates,
    severity_from_score,
    stackup_is_usable,
    stackup_rows,
)


RULE_ID = "impedance_50ohm"


def _microstrip_z0(
    width_mm: float,
    dielectric_height_mm: float,
    permittivity: float,
    copper_thickness_mm: float,
) -> float | None:
    """First-order IPC-style microstrip impedance estimate.

    This is deliberately an engineering estimate, not a field-solver result.
    The formula is the Hammerstad/Jensen approximation with a finite-copper
    correction.  The report must still label it as a screening estimate.
    """

    width = max(float(width_mm), 1e-4)
    height = max(float(dielectric_height_mm), 1e-4)
    epsilon = max(float(permittivity), 1.000001)
    thickness = max(float(copper_thickness_mm), 0.0)
    if thickness > 0 and width > 0:
        correction = (thickness / math.pi) * math.log(
            4.0 * math.e / math.sqrt(
                (thickness / height) ** 2
                + (1.0 / math.pi) * (1.0 / (width / thickness + 1.1)) ** 2
            )
        )
        effective_width = width + correction
    else:
        effective_width = width
    ratio = effective_width / height
    if ratio <= 1.0:
        effective_eps = (epsilon + 1.0) / 2.0 + (epsilon - 1.0) / 2.0 * (
            1.0 / math.sqrt(1.0 + 12.0 / ratio)
        )
        z0 = (60.0 / math.sqrt(effective_eps)) * math.log(8.0 / ratio + ratio / 4.0)
    else:
        effective_eps = (epsilon + 1.0) / 2.0 + (epsilon - 1.0) / 2.0 * (
            1.0 / math.sqrt(1.0 + 12.0 / ratio)
        )
        z0 = 120.0 * math.pi / (
            math.sqrt(effective_eps) * (ratio + 1.393 + 0.667 * math.log(ratio + 1.444))
        )
    return z0 if math.isfinite(z0) and z0 > 0 else None


def _stripline_z0(
    width_mm: float,
    dielectric_height_mm: float,
    permittivity: float,
    copper_thickness_mm: float,
) -> float | None:
    """First-order symmetric stripline estimate."""

    width = max(float(width_mm), 1e-4)
    height = max(float(dielectric_height_mm), 1e-4)
    epsilon = max(float(permittivity), 1.000001)
    thickness = max(float(copper_thickness_mm), 0.0)
    denominator = 0.67 * math.pi * (0.8 * width + thickness)
    if denominator <= 0:
        return None
    z0 = (60.0 / math.sqrt(epsilon)) * math.log(4.0 * height / denominator)
    return z0 if math.isfinite(z0) and z0 > 0 else None


def _copper_thickness_mm(snapshot: DesignSnapshot, layer_id: int, default_mm: float) -> float:
    for row in stackup_rows(snapshot):
        if row.get("layer_id") == int(layer_id) and row.get("kind") == "copper":
            return float(row.get("thickness_mm") or default_mm)
    return float(default_mm)


def _estimate_z0(
    snapshot: DesignSnapshot,
    layer_id: int,
    width_mm: float,
    references: list[dict[str, Any]],
    copper_thickness_mm: float,
) -> tuple[float | None, str, float | None, float | None]:
    """Return (z0, model, dielectric_height, permittivity) for a trace."""

    below = next((item for item in references if item["side"] == "below"), None)
    above = next((item for item in references if item["side"] == "above"), None)
    if below and above:
        height = float(below["thickness_mm"]) + float(above["thickness_mm"])
        epsilon = (
            float(below["permittivity"]) * float(below["thickness_mm"])
            + float(above["permittivity"]) * float(above["thickness_mm"])
        ) / max(height, 1e-9)
        return (
            _stripline_z0(width_mm, height, epsilon, copper_thickness_mm),
            "stripline",
            height,
            epsilon,
        )
    reference = below or above
    if reference:
        height = float(reference["thickness_mm"])
        epsilon = float(reference["permittivity"])
        model = "microstrip"
        return _microstrip_z0(width_mm, height, epsilon, copper_thickness_mm), model, height, epsilon
    return None, "none", None, None


def _target_width_mm(
    snapshot: DesignSnapshot,
    layer_id: int,
    target_ohm: float,
    references: list[dict[str, Any]],
    copper_thickness_mm: float,
) -> float | None:
    """Bisection for a first-order target width; returns None if unbracketed."""

    low, high = 0.01, 20.0
    low_z = _estimate_z0(snapshot, layer_id, low, references, copper_thickness_mm)[0]
    high_z = _estimate_z0(snapshot, layer_id, high, references, copper_thickness_mm)[0]
    if low_z is None or high_z is None or not (high_z <= target_ohm <= low_z):
        return None
    for _ in range(80):
        middle = (low + high) / 2.0
        middle_z = _estimate_z0(snapshot, layer_id, middle, references, copper_thickness_mm)[0]
        if middle_z is None:
            return None
        if middle_z > target_ohm:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0


def _data_gap_finding(
    *,
    net: str,
    layer: int | None,
    score: float = 10.0,
    reason: str,
    recommendation: str,
    primitive_ids: list[str] | None = None,
) -> RiskFinding:
    return RiskFinding(
        rule_id=RULE_ID,
        severity="INFO",
        score=score,
        coordinates=[],
        primitive_ids=primitive_ids or [],
        nets=[net],
        layer_ids=[layer] if layer is not None else [],
        metrics={"data_gap": True},
        reason=reason,
        recommendation=recommendation,
        confidence="C",
    )


def evaluate(snapshot: DesignSnapshot, config: Any) -> list[RiskFinding]:
    """Check RF trace widths against a configurable target impedance.

    The rule is a screening estimate based on the real stack-up.  It is not a
    substitute for a field solver or TDR measurement.  Missing stack-up data
    is emitted as a ``C`` confidence data-gap finding rather than silently
    assuming an impedance.
    """

    rules = config.rules
    cfg = rules.get("impedance") or {}
    if not cfg.get("enabled", True):
        return []
    rf_nets = nets_by_role(snapshot, config.board_profile, rules, "rf")
    if not rf_nets:
        return []
    target_ohm = float(cfg.get("target_ohm", 50.0))
    tolerance = max(float(cfg.get("tolerance_percent", 10.0)), 0.1) / 100.0
    default_copper = float(cfg.get("default_copper_thickness_mm", 0.035))
    segments = [segment for segment in snapshot.trace_segments_mm() if segment["net"] in rf_nets]
    if not segments:
        return [
            _data_gap_finding(
                net=rf_nets[0],
                layer=None,
                reason="未读取到 RF 走线，无法执行 50Ω 阻抗筛查。",
                recommendation="确认 RF 网络已布线并完成工程解析后重试。",
            )
        ]
    if not stackup_is_usable(snapshot):
        return [
            _data_gap_finding(
                net=rf_nets[0],
                layer=None,
                reason="叠层缺少铜层、介质厚度或介电常数，无法计算 50Ω 阻抗。",
                recommendation="补充完整叠层参数后再进行阻抗评估；不得用默认介电常数替代真实叠层。",
            )
        ]

    findings: list[RiskFinding] = []
    for net in rf_nets:
        net_segments = [segment for segment in segments if segment["net"] == net]
        by_layer: dict[int, list[dict[str, Any]]] = {}
        for segment in net_segments:
            by_layer.setdefault(int(segment.get("layer") or 1), []).append(segment)
        for layer, layer_segments in sorted(by_layer.items()):
            references = reference_plane_candidates(snapshot, layer)
            if not references:
                findings.append(
                    _data_gap_finding(
                        net=net,
                        layer=layer,
                        reason=f"{net} 在第 {layer} 层附近没有找到可识别的 GND 参考平面，无法计算 50Ω。",
                        recommendation="确认参考地层、叠层顺序和 GND 覆铜/焊盘是否完整后重试。",
                        primitive_ids=[str(item.get("id")) for item in layer_segments[:4]],
                    )
                )
                continue
            copper_thickness = _copper_thickness_mm(snapshot, layer, default_copper)
            worst: dict[str, Any] | None = None
            for segment in layer_segments:
                width_mm = float(segment.get("width_mm") or 0.0)
                z0, model, height, epsilon = _estimate_z0(
                    snapshot,
                    layer,
                    width_mm,
                    references,
                    copper_thickness,
                )
                if z0 is None:
                    continue
                error_ratio = abs(z0 - target_ohm) / max(target_ohm, 1e-9)
                if error_ratio <= tolerance:
                    continue
                score = min(100.0, 15.0 + (error_ratio - tolerance) * 250.0)
                candidate = {
                    "segment": segment,
                    "width_mm": width_mm,
                    "z0": z0,
                    "model": model,
                    "height_mm": height,
                    "epsilon": epsilon,
                    "error_ratio": error_ratio,
                    "score": score,
                }
                if worst is None or candidate["error_ratio"] > worst["error_ratio"]:
                    worst = candidate
            if worst is None:
                continue
            segment = worst["segment"]
            start = segment["segment"]
            midpoint = ((start[0] + start[2]) / 2.0, (start[1] + start[3]) / 2.0)
            target_width = _target_width_mm(
                snapshot,
                layer,
                target_ohm,
                references,
                copper_thickness,
            )
            target_width_text = (
                f"；按同一阶模型反算目标宽度约 {target_width / 0.0254:.1f} mil"
                "（如需更高置信度，可用场求解器复核，属后续落地验证）"
                if target_width
                else ""
            )
            findings.append(
                RiskFinding(
                    rule_id=RULE_ID,
                    severity=severity_from_score(worst["score"], rules),
                    score=round(worst["score"], 1),
                    coordinates=[
                        {
                            "x": round(midpoint[0] / 0.0254, 2),
                            "y": round(midpoint[1] / 0.0254, 2),
                            "unit": "mil",
                        }
                    ],
                    primitive_ids=[str(segment.get("id"))],
                    nets=[net],
                    layer_ids=[layer],
                    metrics={
                        "target_ohm": target_ohm,
                        "estimated_ohm": round(worst["z0"], 2),
                        "tolerance_percent": round(tolerance * 100.0, 2),
                        "width_mil": round(worst["width_mm"] / 0.0254, 2),
                        "target_width_mil": round(target_width / 0.0254, 2) if target_width else None,
                        "dielectric_height_mm": round(float(worst["height_mm"] or 0.0), 4),
                        "permittivity": round(float(worst["epsilon"] or 0.0), 4),
                        "model": worst["model"],
                        "reference_layers": [item["layer_id"] for item in references],
                        "data_gap": False,
                    },
                    reason=(
                        f"{net} 第 {layer} 层走线宽度 {worst['width_mm'] / 0.0254:.1f} mil，"
                        f"按 {worst['model']} 一阶模型估算 Z0≈{worst['z0']:.1f} Ω，"
                        f"偏离 {target_ohm:.1f} Ω 目标 {worst['error_ratio'] * 100:.1f}%"
                        f"（允许 ±{tolerance * 100:.1f}%）。"
                    ),
                    recommendation=(
                        f"按当前叠层调整 RF 线宽到目标阻抗附近{target_width_text}；"
                        "如需更高置信度，可用场求解器（HFSS/ADS/CST）或 TDR 对连接器 launch、"
                        "过孔和实际蚀刻做复核；该复核属后续落地验证，不在本工具交付范围。"
                    ),
                    confidence="A" if stackup_is_usable(snapshot) else "B",
                )
            )
    return findings
