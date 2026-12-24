from __future__ import annotations

import math
from typing import Any

from ..domain.models import DesignSnapshot, RiskFinding
from .base import (
    clamp01,
    frequency_mhz,
    nets_by_role,
    parallel_candidates,
    severity_from_score,
    stackup_epsilon,
)


RULE_ID = "harmonic_coupling"


def evaluate(snapshot: DesignSnapshot, config: Any) -> list[RiskFinding]:
    rules = config.rules
    cfg = rules.get("harmonic_coupling") or {}
    if not cfg.get("enabled", True):
        return []
    rf_nets = nets_by_role(snapshot, config.board_profile, rules, "rf")
    if len(rf_nets) < 2:
        return []
    max_gap = float(cfg.get("max_edge_gap_mm", 3.0))
    min_len = float(cfg.get("min_parallel_length_mm", 2.0))
    angle_tol = float((rules.get("geometry") or {}).get("parallel_angle_deg", 10.0))
    eps = stackup_epsilon(config.board_profile, snapshot)
    copper_layers = [int(layer["id"]) for layer in snapshot.copper_layers()]
    segments = snapshot.trace_segments_mm()
    findings: list[RiskFinding] = []

    for index, net_a in enumerate(rf_nets):
        for net_b in rf_nets[index + 1 :]:
            f0 = frequency_mhz(net_a, config.board_profile)
            if not f0:
                continue
            segs_a = [s for s in segments if s["net"] == net_a]
            segs_b = [s for s in segments if s["net"] == net_b]
            if not segs_a or not segs_b:
                continue
            candidates = parallel_candidates(
                segs_a,
                segs_b,
                max_edge_gap_mm=max_gap,
                min_parallel_length_mm=min_len,
                angle_tol_deg=angle_tol,
                copper_layers=copper_layers,
            )
            if not candidates:
                continue
            best: dict[str, Any] | None = None
            best_score = -1.0
            best_order = 2
            for order in range(2, int(cfg.get("max_harmonic_order", 3)) + 1):
                wavelength_mm = 299792.458 / (f0 * math.sqrt(eps)) / order
                order_factor = 1.0 if order == 2 else (0.8 if order == 3 else 0.6)
                for candidate in candidates:
                    length_score = clamp01((candidate["parallel_length_mm"] / wavelength_mm) / float(cfg.get("reference_electrical_ratio", 0.25)))
                    gap_score = clamp01((max_gap - candidate["edge_gap_mm"]) / max_gap)
                    layer_score = {"same": 1.0, "adjacent": 0.7}.get(candidate["layer_relation"], 0.2)
                    score = 100.0 * order_factor * (
                        0.45 * length_score + 0.35 * gap_score + 0.20 * layer_score
                    )
                    if score > best_score:
                        best_score = score
                        best = candidate
                        best_order = order
            if best is None or best_score < 15.0:
                continue
            midpoint = best["midpoint_mm"]
            severity = severity_from_score(best_score, rules)
            findings.append(
                RiskFinding(
                    rule_id=RULE_ID,
                    severity=severity,
                    score=round(best_score, 1),
                    coordinates=[{"x": round(midpoint[0] / 0.0254, 2), "y": round(midpoint[1] / 0.0254, 2), "unit": "mil"}],
                    primitive_ids=[str(best["a"].get("id")), str(best["b"].get("id"))],
                    nets=[net_a, net_b],
                    layer_ids=[int(best["a"].get("layer") or 0), int(best["b"].get("layer") or 0)],
                    metrics={
                        "fundamental_mhz": f0,
                        "harmonic_order": best_order,
                        "parallel_length_mm": round(best["parallel_length_mm"], 3),
                        "edge_gap_mm": round(best["edge_gap_mm"], 3),
                        "layer_relation": best["layer_relation"],
                        "eps_eff": eps,
                    },
                    reason=(
                        f"{net_a} 与 {net_b} 存在 {best['parallel_length_mm']:.2f} mm 平行段，"
                        f"边距 {best['edge_gap_mm']:.2f} mm；按 {f0:.0f} MHz 的 {best_order} 次谐波"
                        f"（介质波长 {299792.458 / (f0 * math.sqrt(eps)) / best_order:.1f} mm）计算耦合风险。"
                    ),
                    recommendation="增加平行段间距、缩短耦合长度；必要时在 PA 输出增加低通/谐波滤波，并在敏感线间增加地屏蔽。",
                    confidence="B",
                )
            )
    return findings
