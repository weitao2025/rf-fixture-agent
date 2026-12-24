from __future__ import annotations

from typing import Any

from ..domain.models import ChangePlan, DesignSnapshot
from ..errors import ParameterValidationError
from ..domain.units import parse_length_mm
from ..rules.base import stackup_is_usable


def _require(condition: bool, message: str, *, details: dict[str, Any] | None = None) -> None:
    if not condition:
        raise ParameterValidationError(message, details=details or {})


def validate_plan(plan: ChangePlan, snapshot: DesignSnapshot, config: Any) -> ChangePlan:
    """Validate every action against the real snapshot and safety config."""

    if plan.actions and (not snapshot.board_outline or snapshot.board_bbox_mil is None):
        raise ParameterValidationError(
            "工程缺少板框轮廓，禁止自动改版",
            details={"reason": "MISSING_BOARD_OUTLINE"},
        )
    safety = config.app.safety
    min_width = float(safety.get("min_trace_width_mil", 4.0))
    max_width = float(safety.get("max_trace_width_mil", 200.0))
    min_pad = float(safety.get("min_test_pad_diameter_mm", 0.5))
    max_pad = float(safety.get("max_test_pad_diameter_mm", 3.0))
    max_move = float(safety.get("max_move_mm", 10.0))
    layers = {int(layer.get("id", -1)): layer for layer in snapshot.layers}
    nets = snapshot.net_names

    for action in plan.actions:
        params = action.params
        if action.op == "add_test_point":
            _require(str(params.get("net") or "") in nets, "测试点网络不存在", details={"net": params.get("net"), "known": sorted(nets)})
            diameter = float(params.get("diameter_mm", 2.0))
            _require(min_pad <= diameter <= max_pad, f"测试点直径超出范围 [{min_pad}, {max_pad}] mm", details={"diameter_mm": diameter})
            layer = int(params.get("layer", 1))
            _require(layer in layers and layers[layer].get("type") in {"SIGNAL", "TOP", "BOTTOM"}, "测试点层不合法", details={"layer": layer})
        elif action.op == "change_trace_width":
            _require(str(params.get("net") or "") in nets, "走线网络不存在", details={"net": params.get("net")})
            _require(
                stackup_is_usable(snapshot),
                "叠层数据不完整，禁止自动修改线宽",
                details={"reason": "MISSING_STACKUP"},
            )
            target = float(params.get("target_width_mil", 0))
            _require(min_width <= target <= max_width, f"目标线宽超出工艺范围 [{min_width}, {max_width}] mil", details={"target_width_mil": target})
            expected = params.get("expected_width_mil")
            if expected is not None:
                _require(float(expected) > 0, "期望线宽必须大于 0")
        elif action.op == "add_isolation_copper":
            for key in ("net_a", "net_b", "ground_net"):
                _require(str(params.get(key) or "") in nets, f"{key} 网络不存在", details={key: params.get(key)})
            _require(params.get("net_a") != params.get("net_b"), "隔离铜皮的两条网络不能相同")
            _require(float(params.get("width_mm", 0)) > 0, "隔离铜皮宽度必须大于 0")
            layer = int(params.get("layer", 1))
            _require(layer in layers and layers[layer].get("type") in {"SIGNAL", "TOP", "BOTTOM"}, "隔离铜皮层不合法")
            priority = params.get("priority")
            _require(0 <= int(5 if priority is None else priority) <= 99, "覆铜优先级超出范围 0-99")
        elif action.op == "adjust_port_layout":
            dx = float(params.get("dx_mm", 0.0))
            dy = float(params.get("dy_mm", 0.0))
            rotation = float(params.get("rotation_deg", 0.0))
            relative_move = str(params.get("direction") or "") in {"inward", "outward"} and float(params.get("offset_mm", 0.0)) > 0
            _require(abs(dx) <= max_move + 1e-9 and abs(dy) <= max_move + 1e-9, f"平移量超出安全上限 {max_move} mm", details={"dx_mm": dx, "dy_mm": dy})
            if relative_move:
                _require(float(params.get("offset_mm", 0.0)) <= max_move + 1e-9, f"平移量超出安全上限 {max_move} mm", details={"offset_mm": params.get("offset_mm")})
            _require(abs(rotation) % 90.0 < 1e-9, "只允许 90 度的整数倍旋转", details={"rotation_deg": rotation})
            _require(abs(dx) > 1e-9 or abs(dy) > 1e-9 or abs(rotation) > 1e-9 or relative_move, "调整布局至少需要平移或旋转")
        else:
            raise ParameterValidationError(f"不支持的动作: {action.op}")
    return plan


def parse_length_to_mil(value: str | float | int, default_unit: str = "mil") -> float:
    return parse_length_mm(value, default_unit=default_unit) / 0.0254
