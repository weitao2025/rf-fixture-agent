from __future__ import annotations

import math
from typing import Any

from ..domain.models import DesignSnapshot, RiskFinding
from ..domain.units import mil_to_mm
from .base import (
    clamp01,
    frequency_mhz,
    is_test_pad,
    nearest_ground_distance_mm,
    ground_geometry,
    nets_by_role,
    severity_from_score,
)


RULE_ID = "probe_interference"

def evaluate(snapshot: DesignSnapshot, config: Any) -> list[RiskFinding]:
    rules = config.rules
    cfg = rules.get("probe_interference") or {}
    if not cfg.get("enabled", True):
        return []
    rf_nets = set(nets_by_role(snapshot, config.board_profile, rules, "rf"))
    # Probe interference is an RF concern: only test pads on RF nets or test
    # points explicitly declared in the board profile are evaluated.  Generic
    # TP pads on power/digital nets of unrelated boards otherwise produce
    # meaningless stub/ground warnings at the default frequency.
    declared_test_points = {
        str(key).upper() for key in (config.board_profile.get("test_points") or {})
    }
    geometry = ground_geometry(snapshot)
    reference_diameter = float(cfg.get("reference_pad_diameter_mm", 2.0))
    required_ground = float(cfg.get("required_ground_distance_mm", 3.0))
    max_stub = float(cfg.get("max_stub_length_mm", 6.0))
    findings: list[RiskFinding] = []

    for pad in snapshot.pads:
        if not is_test_pad(pad, config):
            continue
        pad_net = str(pad.get("net", ""))
        if pad_net not in rf_nets and str(pad.get("number", "")).upper() not in declared_test_points:
            continue
        x = mil_to_mm(float(pad["x"]))
        y = mil_to_mm(float(pad["y"]))
        net = str(pad.get("net", ""))
        diameter = max(float(pad.get("width") or 0), float(pad.get("height") or 0)) * 0.0254
        # Use the frequency of the test point's own net.  A fixture may carry
        # 900 MHz and 1.8/2.4 GHz channels on the same board; a global default
        # would mis-scale the lambda/20 stub criterion for every other band.
        frequency = float(frequency_mhz(net, config.board_profile) or config.board_profile.get("default_frequency_mhz") or 900.0)
        lambda_mm = 299792.458 / frequency
        lambda_limit = lambda_mm / 20.0
        nearest_stub = None
        best = None
        wire_candidates = list(snapshot.lines) + list(snapshot.arcs)
        for line in wire_candidates:
            if str(line.get("net", "")) != net:
                continue
            x1, y1 = mil_to_mm(float(line["x1"])), mil_to_mm(float(line["y1"]))
            x2, y2 = mil_to_mm(float(line["x2"])), mil_to_mm(float(line["y2"]))
            dx, dy = x2 - x1, y2 - y1
            length_sq = dx * dx + dy * dy
            if length_sq:
                t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length_sq))
                qx, qy = x1 + t * dx, y1 + t * dy
            else:
                qx, qy = x1, y1
            distance = math.hypot(x - qx, y - qy)
            if best is None or distance < best:
                best = distance
        nearest_stub = best
        connected = nearest_stub is not None
        if nearest_stub is None:
            # A test pad with no same-net trace must not be treated as a zero
            # length stub.  It is an open/disconnected probe point and needs
            # the most conservative stub score.
            nearest_stub = max_stub
        if nearest_stub > max_stub:
            # A pad not connected to an RF line is still a probe hazard; cap
            # the stub score at 1 but keep the measured value in metrics.
            stub_score = 1.0
        else:
            stub_score = clamp01(nearest_stub / max(lambda_limit, 1e-9))
        ground_distance = nearest_ground_distance_mm((x, y), geometry, layer=int(pad.get("layer") or 1))
        # A far-away or missing ground reference increases probe risk.
        ground_score = 1.0 if ground_distance is None else clamp01(ground_distance / required_ground)
        size_score = clamp01(diameter / reference_diameter)
        rf_bonus = 0.2 if net in rf_nets else 0.0
        score = 100.0 * min(1.0, 0.45 * stub_score + 0.30 * ground_score + 0.25 * size_score + rf_bonus)
        if score < 15.0:
            continue
        if connected:
            reason = (
                f"测试点 {pad.get('number')} 位于 {net} 网络，焊盘直径 {diameter:.2f} mm，"
                f"支线长度 {nearest_stub:.2f} mm（λ/20 = {lambda_limit:.2f} mm），"
                + (f"最近地 {ground_distance:.2f} mm。" if ground_distance is not None else "未找到可用地参考。")
            )
        else:
            reason = (
                f"测试点 {pad.get('number')} 位于 {net} 网络，未连接到同网络走线（悬空测试点），"
                f"焊盘直径 {diameter:.2f} mm，按最大支线风险处理"
                + (f"，最近地 {ground_distance:.2f} mm。" if ground_distance is not None else "，且未找到可用地参考。")
            )
        findings.append(
            RiskFinding(
                rule_id=RULE_ID,
                severity=severity_from_score(score, rules),
                score=round(score, 1),
                coordinates=[{"x": round(x / 0.0254, 2), "y": round(y / 0.0254, 2), "unit": "mil"}],
                primitive_ids=[str(pad.get("id"))],
                nets=[net],
                layer_ids=[int(pad.get("layer") or 1)],
                metrics={
                    "pad_number": str(pad.get("number")),
                    "connected": connected,
                    "stub_length_mm": round(nearest_stub, 3),
                    "lambda_20_mm": round(lambda_limit, 3),
                    "frequency_mhz": round(frequency, 3),
                    "ground_distance_mm": round(ground_distance, 3) if ground_distance is not None else None,
                    "pad_diameter_mm": round(diameter, 3),
                    "is_rf_net": net in rf_nets,
                },
                reason=reason,
                recommendation="缩短探针支线、减小测试焊盘；测试点旁增加局部地焊盘/地孔，并远离敏感 RF 走线。",
                confidence="B" if geometry["pours"] else "C",
            )
        )
    return findings
