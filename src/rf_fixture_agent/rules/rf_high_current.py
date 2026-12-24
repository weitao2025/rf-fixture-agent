from __future__ import annotations

from typing import Any

from ..domain.geometry import parallel_overlap, segment_distance
from ..domain.models import DesignSnapshot, RiskFinding
from .base import (
    clamp01,
    layer_relation,
    nets_by_role,
    severity_from_score,
)


RULE_ID = "rf_high_current_crosstalk"


def evaluate(snapshot: DesignSnapshot, config: Any) -> list[RiskFinding]:
    """Find high-current traces that run close to RF traces.

    Unlike the power-parallel rule, this rule considers both parallel and
    non-parallel proximity, and weights the known/estimated current.  It is
    deliberately limited to same/adjacent copper layers because distant
    layers have much weaker magnetic coupling in a fixture.
    """

    rules = config.rules
    cfg = rules.get("rf_high_current") or {}
    if not cfg.get("enabled", True):
        return []
    rf_nets = nets_by_role(snapshot, config.board_profile, rules, "rf")
    current_nets = nets_by_role(snapshot, config.board_profile, rules, "high_current")
    if not rf_nets or not current_nets:
        return []
    max_proximity = float(cfg.get("max_proximity_mm", cfg.get("max_edge_gap_mm", 2.0)))
    min_len = float(cfg.get("min_parallel_length_mm", 2.0))
    angle_tol = float((rules.get("geometry") or {}).get("parallel_angle_deg", 10.0))
    reference_current = float(cfg.get("reference_current_a", 2.0))
    reference_width = float(cfg.get("reference_width_mil", 50.0))
    reference_len = float(cfg.get("reference_parallel_length_mm", 20.0))
    proximity_denominator = max(max_proximity, 1e-9)
    copper_layers = [int(layer["id"]) for layer in snapshot.copper_layers()]
    segments = snapshot.trace_segments_mm()
    findings: list[RiskFinding] = []

    for rf_net in rf_nets:
        segs_rf = [s for s in segments if s["net"] == rf_net]
        if not segs_rf:
            continue
        for current_net in current_nets:
            segs_current = [s for s in segments if s["net"] == current_net]
            if not segs_current:
                continue
            candidates: list[dict[str, Any]] = []
            for seg_rf in segs_rf:
                for seg_current in segs_current:
                    if seg_rf["id"] == seg_current["id"]:
                        continue
                    seg_a = tuple(float(v) for v in seg_rf["segment"])
                    seg_b = tuple(float(v) for v in seg_current["segment"])
                    relation = layer_relation(seg_rf.get("layer"), seg_current.get("layer"), copper_layers)
                    if relation == "far":
                        continue
                    distance = segment_distance(seg_a, seg_b)  # type: ignore[arg-type]
                    edge_gap = max(
                        0.0,
                        distance
                        - (float(seg_rf.get("width_mm") or 0) + float(seg_current.get("width_mm") or 0)) / 2.0,
                    )
                    if edge_gap > max_proximity:
                        continue
                    overlap, _ = parallel_overlap(seg_a, seg_b, angle_tol_deg=angle_tol)  # type: ignore[arg-type]
                    if overlap < min_len and edge_gap > max_proximity * 0.5:
                        continue
                    midpoint = (
                        (seg_a[0] + seg_a[2] + seg_b[0] + seg_b[2]) / 4.0,
                        (seg_a[1] + seg_a[3] + seg_b[1] + seg_b[3]) / 4.0,
                    )
                    candidates.append(
                        {
                            "a": seg_rf,
                            "b": seg_current,
                            "parallel_length_mm": overlap,
                            "minimum_edge_gap_mm": edge_gap,
                            "midpoint_mm": midpoint,
                            "layer_relation": relation,
                        }
                    )
            if not candidates:
                continue
            best = max(
                candidates,
                key=lambda item: (
                    clamp01((max_proximity - item["minimum_edge_gap_mm"]) / proximity_denominator)
                    * 0.6
                    + clamp01(item["parallel_length_mm"] / max(reference_len, 1e-9)) * 0.4
                ),
            )
            net_cfg = (config.board_profile.get("nets") or {}).get(current_net) or {}
            current_a = float(net_cfg.get("current_a") or 0.0)
            width_mil = float(best["b"].get("width_mm", 0.0)) / 0.0254
            current_score = (
                clamp01(current_a / max(reference_current, 1e-9))
                if current_a
                else clamp01(width_mil / max(reference_width, 1e-9))
            )
            length_score = clamp01(best["parallel_length_mm"] / max(reference_len, 1e-9))
            proximity_score = clamp01((max_proximity - best["minimum_edge_gap_mm"]) / proximity_denominator)
            layer_factor = {"same": 1.0, "adjacent": 0.7}.get(best["layer_relation"], 0.2)
            score = 100.0 * (0.55 * proximity_score + 0.25 * length_score + 0.20 * current_score) * layer_factor
            if score < 15.0:
                continue
            midpoint = best["midpoint_mm"]
            orientation = "parallel" if best["parallel_length_mm"] >= min_len else "non_parallel"
            proximity_text = (
                f"存在 {best['parallel_length_mm']:.2f} mm 平行段"
                if orientation == "parallel"
                else f"存在非平行近距离（并行段 {best['parallel_length_mm']:.2f} mm）"
            )
            findings.append(
                RiskFinding(
                    rule_id=RULE_ID,
                    severity=severity_from_score(score, rules),
                    score=round(score, 1),
                    coordinates=[{"x": round(midpoint[0] / 0.0254, 2), "y": round(midpoint[1] / 0.0254, 2), "unit": "mil"}],
                    primitive_ids=[str(best["a"].get("id")), str(best["b"].get("id"))],
                    nets=[rf_net, current_net],
                    layer_ids=[int(best["a"].get("layer") or 0), int(best["b"].get("layer") or 0)],
                    metrics={
                        "parallel_length_mm": round(best["parallel_length_mm"], 3),
                        "minimum_edge_gap_mm": round(best["minimum_edge_gap_mm"], 3),
                        "current_a": current_a or None,
                        "width_mil": round(width_mil, 2),
                        "layer_relation": best["layer_relation"],
                        "orientation": orientation,
                    },
                    reason=(
                        f"{rf_net} 与 {current_net} {proximity_text}，"
                        f"最近边距仅 {best['minimum_edge_gap_mm']:.2f} mm；{current_net} 线宽 {width_mil:.1f} mil"
                        + (f"、已知电流 {current_a:.1f} A" if current_a else "")
                        + "，存在大电流回流磁场耦合风险。"
                    ),
                    recommendation=(
                        f"将最小边距从 {best['minimum_edge_gap_mm']:.2f} mm 拉开到 ≥{max_proximity:.1f} mm；"
                        "尽量正交跨线，在 RF 与大电流路径之间增加地回流/屏蔽，并保证电源路径足够宽、回流路径连续。"
                    ),
                    confidence="B",
                )
            )
    return findings
