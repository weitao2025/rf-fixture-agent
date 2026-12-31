from __future__ import annotations

import math
from typing import Any

from ..domain.models import DesignSnapshot, RiskFinding
from .base import (
    clamp01,
    ground_geometry,
    nearest_ground_distance_mm,
    port_objects,
    nets_by_role,
    parallel_candidates,
    severity_from_score,
)


RULE_ID = "test_port_isolation"

def evaluate(snapshot: DesignSnapshot, config: Any) -> list[RiskFinding]:
    rules = config.rules
    cfg = rules.get("port_isolation") or {}
    if not cfg.get("enabled", True):
        return []
    ports = port_objects(snapshot, config)
    if len(ports) < 2:
        return []
    required = float(cfg.get("required_distance_mm", 8.0))
    max_gap = float(cfg.get("max_edge_gap_mm", 2.0))
    min_len = float(cfg.get("min_parallel_length_mm", 3.0))
    reference_len = float(cfg.get("reference_parallel_length_mm", 10.0))
    angle_tol = float((rules.get("geometry") or {}).get("parallel_angle_deg", 10.0))
    segments = snapshot.trace_segments_mm()
    geometry = ground_geometry(snapshot)
    return_search_radius = float((rules.get("rf_port_ground") or {}).get("via_search_radius_mm", 3.0))
    # Index segments by net once: a large board with hundreds of ports and
    # tens of thousands of segments otherwise repeats an O(N) scan per pair.
    segments_by_net: dict[str, list[dict[str, Any]]] = {}
    for segment in segments:
        segments_by_net.setdefault(str(segment.get("net") or ""), []).append(segment)
    ground_distance: dict[str, float | None] = {}
    for port in ports:
        if port["net"]:
            ground_distance[port["id"]] = nearest_ground_distance_mm(
                (port["x"], port["y"]),
                geometry,
                layer=port["layer"],
            )
    # The parallel-feed metric only depends on the unordered net pair; many
    # ports share nets (e.g. 17 GND test pads on a motherboard), so cache it.
    feed_cache: dict[tuple[str, str], tuple[float, float | None, float]] = {}
    findings: list[RiskFinding] = []

    for i, port_a in enumerate(ports):
        for port_b in ports[i + 1 :]:
            if port_a["net"] and port_a["net"] == port_b["net"]:
                # Two probes/connectors on the same RF net are a spacing issue,
                # not a port-to-port isolation issue; test_point_clearance
                # already covers same-layer probe spacing.
                continue
            center_distance = math.hypot(port_a["x"] - port_b["x"], port_a["y"] - port_b["y"])
            actual_gap = max(0.0, center_distance - port_a["radius"] - port_b["radius"])
            distance_score = clamp01((required - actual_gap) / required)
            feed_score = 0.0
            parallel_length = 0.0
            feed_gap = None
            if port_a["net"] and port_b["net"]:
                key = (
                    (port_a["net"], port_b["net"])
                    if port_a["net"] <= port_b["net"]
                    else (port_b["net"], port_a["net"])
                )
                cached = feed_cache.get(key)
                if cached is None:
                    segs_a = segments_by_net.get(key[0], [])
                    segs_b = segments_by_net.get(key[1], [])
                    candidates = parallel_candidates(
                        segs_a,
                        segs_b,
                        max_edge_gap_mm=max_gap,
                        min_parallel_length_mm=min_len,
                        angle_tol_deg=angle_tol,
                    )
                    if candidates:
                        best = max(candidates, key=lambda item: item["parallel_length_mm"])
                        parallel_length = best["parallel_length_mm"]
                        feed_gap = best["edge_gap_mm"]
                        feed_score = clamp01(parallel_length / reference_len)
                    cached = (parallel_length, feed_gap, feed_score)
                    feed_cache[key] = cached
                parallel_length, feed_gap, feed_score = cached
            shared_return_ground = False
            if port_a["net"] and port_b["net"] and port_a["net"] != port_b["net"]:
                near_a = ground_distance.get(port_a["id"])
                near_b = ground_distance.get(port_b["id"])
                shared_return_ground = (
                    near_a is not None
                    and near_b is not None
                    and near_a <= return_search_radius
                    and near_b <= return_search_radius
                )
            return_score = 1.0 if shared_return_ground else 0.0
            score = 100.0 * (0.50 * distance_score + 0.30 * feed_score + 0.20 * return_score)
            if score < 15.0:
                continue
            midpoint = ((port_a["x"] + port_b["x"]) / 2.0, (port_a["y"] + port_b["y"]) / 2.0)
            findings.append(
                RiskFinding(
                    rule_id=RULE_ID,
                    severity=severity_from_score(score, rules),
                    score=round(score, 1),
                    coordinates=[{"x": round(midpoint[0] / 0.0254, 2), "y": round(midpoint[1] / 0.0254, 2), "unit": "mil"}],
                    primitive_ids=[port_a["id"], port_b["id"]],
                    nets=[port_a["net"], port_b["net"]],
                    layer_ids=sorted({int(port_a["layer"]), int(port_b["layer"])}),
                    metrics={
                        "port_a": port_a["label"],
                        "port_b": port_b["label"],
                        "center_distance_mm": round(center_distance, 3),
                        "edge_distance_mm": round(actual_gap, 3),
                        "required_distance_mm": required,
                        "parallel_feed_length_mm": round(parallel_length, 3),
                        "feed_edge_gap_mm": round(feed_gap, 3) if feed_gap is not None else None,
                        "shared_return_ground": shared_return_ground,
                    },
                    reason=(
                        f"测试端口 {port_a['label']} 与 {port_b['label']} 边距 {actual_gap:.2f} mm"
                        f"（要求 ≥ {required:.2f} mm），平行馈线 {parallel_length:.2f} mm，"
                        "存在端口间近场/回流耦合风险。"
                    ),
                    recommendation=(
                        f"将端口边距从 {actual_gap:.2f} mm 增大到 ≥{required:.2f} mm，并把平行馈线从 "
                        f"{parallel_length:.2f} mm 缩短；必要时在端口间增加地墙或独立屏蔽腔，并分离回流路径。"
                    ),
                    confidence="B",
                )
            )
    return findings
