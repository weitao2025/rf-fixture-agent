from __future__ import annotations

from typing import Any

from ..domain.models import DesignSnapshot, RiskFinding
from .base import (
    clamp01,
    nets_by_role,
    parallel_candidates,
    severity_from_score,
)


RULE_ID = "rf_power_parallel_coupling"


def evaluate(snapshot: DesignSnapshot, config: Any) -> list[RiskFinding]:
    """Check parallel runs between RF traces and ordinary power nets."""

    rules = config.rules
    cfg = rules.get("rf_power_parallel") or {}
    if not cfg.get("enabled", True):
        return []
    rf_nets = nets_by_role(snapshot, config.board_profile, rules, "rf")
    power_nets = nets_by_role(snapshot, config.board_profile, rules, "power")
    if not rf_nets or not power_nets:
        return []
    max_gap = float(cfg.get("max_edge_gap_mm", 3.0))
    min_len = float(cfg.get("min_parallel_length_mm", 2.0))
    angle_tol = float((rules.get("geometry") or {}).get("parallel_angle_deg", 10.0))
    reference_len = float(cfg.get("reference_parallel_length_mm", 20.0))
    reference_width = float(cfg.get("reference_width_mil", 40.0))
    gap_denominator = max(max_gap, 1e-9)
    copper_layers = [int(layer["id"]) for layer in snapshot.copper_layers()]
    segments = snapshot.trace_segments_mm()
    findings: list[RiskFinding] = []

    for rf_net in rf_nets:
        segs_rf = [s for s in segments if s["net"] == rf_net]
        if not segs_rf:
            continue
        for power_net in power_nets:
            segs_power = [s for s in segments if s["net"] == power_net]
            if not segs_power:
                continue
            candidates = parallel_candidates(
                segs_rf,
                segs_power,
                max_edge_gap_mm=max_gap,
                min_parallel_length_mm=min_len,
                angle_tol_deg=angle_tol,
                copper_layers=copper_layers,
            )
            if not candidates:
                continue
            best = max(
                candidates,
                key=lambda item: (
                    item["parallel_length_mm"]
                    * clamp01((max_gap - item["edge_gap_mm"]) / gap_denominator)
                ),
            )
            width_mil = float(best["b"].get("width_mm", 0.0)) / 0.0254
            length_score = clamp01(best["parallel_length_mm"] / max(reference_len, 1e-9))
            gap_score = clamp01((max_gap - best["edge_gap_mm"]) / gap_denominator)
            width_score = clamp01(width_mil / max(reference_width, 1e-9))
            layer_factor = {"same": 1.0, "adjacent": 0.7}.get(best["layer_relation"], 0.2)
            score = 100.0 * (0.50 * length_score + 0.30 * gap_score + 0.20 * width_score) * layer_factor
            if score < 15.0:
                continue
            midpoint = best["midpoint_mm"]
            findings.append(
                RiskFinding(
                    rule_id=RULE_ID,
                    severity=severity_from_score(score, rules),
                    score=round(score, 1),
                    coordinates=[
                        {
                            "x": round(midpoint[0] / 0.0254, 2),
                            "y": round(midpoint[1] / 0.0254, 2),
                            "unit": "mil",
                        }
                    ],
                    primitive_ids=[str(best["a"].get("id")), str(best["b"].get("id"))],
                    nets=[rf_net, power_net],
                    layer_ids=[int(best["a"].get("layer") or 0), int(best["b"].get("layer") or 0)],
                    metrics={
                        "parallel_length_mm": round(best["parallel_length_mm"], 3),
                        "edge_gap_mm": round(best["edge_gap_mm"], 3),
                        "power_width_mil": round(width_mil, 2),
                        "layer_relation": best["layer_relation"],
                    },
                    reason=(
                        f"射频走线 {rf_net} 与电源走线 {power_net} 存在 "
                        f"{best['parallel_length_mm']:.2f} mm 平行段，边距仅 "
                        f"{best['edge_gap_mm']:.2f} mm；电源线宽 {width_mil:.1f} mil，"
                        "可能通过容性/磁性耦合抬高 RF 底噪。"
                    ),
                    recommendation=(
                        f"将平行段从 {best['parallel_length_mm']:.1f} mm 缩短并拉开间距（当前边距 "
                        f"{best['edge_gap_mm']:.2f} mm）；改为正交跨线，在二者之间增加连续 GND 屏蔽/回流铜皮，"
                        "电源入口增加去耦。"
                    ),
                    confidence="B",
                )
            )
    return findings
