from __future__ import annotations

import math
from typing import Any

from ..domain.models import DesignSnapshot
from ..errors import ReadbackMismatchError


def _ids(rows: list[dict[str, Any]]) -> set[str]:
    return {str(row.get("id")) for row in rows if row.get("id") is not None}


def _new_rows(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> list[dict[str, Any]]:
    old = _ids(before)
    return [row for row in after if str(row.get("id")) not in old]


def _close(value: Any, expected: float, tolerance: float = 1.0) -> bool:
    try:
        return abs(float(value) - float(expected)) <= tolerance
    except (TypeError, ValueError):
        return False


def _number(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _outline_bbox(outline: Any) -> tuple[float, float, float, float] | None:
    """Return (x1, y1, x2, y2) from common EasyEDA path forms."""

    if not isinstance(outline, (list, tuple)) or not outline:
        return None
    command = str(outline[0]).upper()
    if command == "R" and len(outline) >= 5:
        x = _number(outline[1])
        y = _number(outline[2])
        width = _number(outline[3])
        height = _number(outline[4])
        # EasyEDA rectangle paths use y as the top edge: bbox spans y - height .. y.
        return min(x, x + width), min(y, y - height), max(x, x + width), max(y, y - height)
    if command in {"L", "PL", "P"}:
        points: list[tuple[float, float]] = []
        index = 1
        while index + 1 < len(outline):
            points.append((_number(outline[index]), _number(outline[index + 1])))
            index += 2
        if points:
            xs = [point[0] for point in points]
            ys = [point[1] for point in points]
            return min(xs), min(ys), max(xs), max(ys)
    return None


def _check_add_test_point(
    action: dict[str, Any],
    before: DesignSnapshot,
    after: DesignSnapshot,
    checks: list[dict[str, Any]],
) -> None:
    params = action.get("params") or {}
    net = str(params.get("net") or "")
    layer = int(params.get("layer") or 1)
    expected_x = _number(params.get("x"))
    expected_y = _number(params.get("y"))
    expected_diameter = _number(params.get("diameter"))
    new_pads = [
        pad
        for pad in _new_rows(before.pads, after.pads)
        if str(pad.get("net") or "") == net and int(pad.get("layer") or -1) == layer
    ]
    if not new_pads:
        raise ReadbackMismatchError(
            "回读未发现目标网络/图层的新测试焊盘",
            details={"net": net, "layer": layer, "new_pads": len(_new_rows(before.pads, after.pads))},
        )
    matched = [
        pad
        for pad in new_pads
        if _close(pad.get("x"), expected_x) and _close(pad.get("y"), expected_y)
    ]
    if not matched:
        raise ReadbackMismatchError(
            "新测试焊盘坐标与规划值不一致",
            details={
                "expected": {"x": expected_x, "y": expected_y},
                "actual": new_pads[:5],
            },
        )
    pad = matched[0]
    if expected_diameter > 0:
        width = _number(pad.get("width"))
        height = _number(pad.get("height"))
        if not (_close(width, expected_diameter) and _close(height, expected_diameter)):
            raise ReadbackMismatchError(
                "新测试焊盘直径与规划值不一致",
                details={"expected": expected_diameter, "width": width, "height": height},
            )
    checks.append(
        {
            "name": "new_test_pad",
            "status": "pass",
            "pad_id": str(pad.get("id")),
            "net": net,
            "layer": layer,
            "x": pad.get("x"),
            "y": pad.get("y"),
            "diameter": expected_diameter,
        }
    )


def _check_change_trace_width(
    action: dict[str, Any],
    before: DesignSnapshot,
    after: DesignSnapshot,
    checks: list[dict[str, Any]],
) -> None:
    params = action.get("params") or {}
    net = str(params.get("net") or "")
    layer = int(params.get("layer") or 1)
    target = _number(params.get("target_width"))
    old_widths = [
        _number(item.get("before_width"))
        for item in (params.get("primitives") or [])
        if item.get("before_width") is not None
    ]
    if target <= 0:
        raise ReadbackMismatchError("线宽动作缺少有效目标线宽", details={"params": params})
    after_lines = [
        line
        for line in after.lines
        if str(line.get("net") or "") == net and int(line.get("layer") or -1) == layer
    ]
    target_lines = [line for line in after_lines if _close(line.get("width"), target)]
    if not target_lines:
        raise ReadbackMismatchError(
            "回读未发现目标线宽的走线",
            details={"net": net, "layer": layer, "target": target, "widths": [line.get("width") for line in after_lines]},
        )
    remaining = [
        line
        for line in after_lines
        if any(_close(line.get("width"), old) for old in old_widths)
        and not _close(line.get("width"), target)
    ]
    if remaining:
        raise ReadbackMismatchError(
            "回读仍存在旧线宽走线",
            details={"net": net, "layer": layer, "remaining": remaining[:10], "old_widths": old_widths},
        )
    checks.append(
        {
            "name": "trace_width",
            "status": "pass",
            "net": net,
            "layer": layer,
            "target_width": target,
            "matched_line_ids": [str(line.get("id")) for line in target_lines],
            "old_widths": old_widths,
        }
    )


def _check_add_isolation_copper(
    action: dict[str, Any],
    before: DesignSnapshot,
    after: DesignSnapshot,
    checks: list[dict[str, Any]],
) -> None:
    params = action.get("params") or {}
    net = str(params.get("net") or "")
    layer = int(params.get("layer") or 1)
    new_pours = [
        pour
        for pour in _new_rows(before.pours, after.pours)
        if str(pour.get("net") or "") == net and int(pour.get("layer") or -1) == layer
    ]
    if not new_pours:
        raise ReadbackMismatchError(
            "回读未发现目标网络/图层的新隔离地铜皮",
            details={"net": net, "layer": layer, "new_pours": len(_new_rows(before.pours, after.pours))},
        )
    expected_priority = params.get("priority")
    matched = []
    for pour in new_pours:
        expected_x = _number(params.get("x"))
        expected_y = _number(params.get("y"))
        expected_width = _number(params.get("width"))
        expected_height = _number(params.get("height"))
        bbox = _outline_bbox(pour.get("outline"))
        if bbox and expected_width > 0 and expected_height > 0:
            # params carry EasyEDA's rectangle convention: y is the top edge, so
            # the expected bbox spans [y - height, y].
            if not (
                _close(bbox[0], expected_x)
                and _close(bbox[1], expected_y - expected_height)
                and _close(bbox[2], expected_x + expected_width)
                and _close(bbox[3], expected_y)
            ):
                continue
        matched.append(pour)
    if not matched:
        raise ReadbackMismatchError(
            "新隔离地铜皮的网络、图层或边界与规划值不一致",
            details={"expected": params, "new_pours": new_pours[:5]},
        )
    pour = matched[0]
    effective_priority = pour.get("priority")
    priority_warning = None
    if expected_priority is not None and not _close(effective_priority, _number(expected_priority), 0.01):
        # EDA 将同层铺铜优先级规范化为连续顺序，创建值 5 可能回读为实际序号 2。
        # 该差异不改变网络/边界，记录请求值、实际值供审计，不作为失败条件。
        priority_warning = "priority_adjusted_by_editor"
    checks.append(
        {
            "name": "isolation_copper",
            "status": "pass",
            "pour_id": str(pour.get("id")),
            "net": net,
            "layer": layer,
            "priority_requested": expected_priority,
            "priority_effective": effective_priority,
            "priority_warning": priority_warning,
            "outline_bbox": _outline_bbox(pour.get("outline")),
        }
    )


def _check_adjust_port_layout(
    action: dict[str, Any],
    before: DesignSnapshot,
    after: DesignSnapshot,
    checks: list[dict[str, Any]],
) -> None:
    """Verify a pad/component move and its synchronized line endpoints."""

    params = action.get("params") or {}
    target_type = str(params.get("target_type") or "").upper()
    target_id = str(params.get("target_id") or "")
    expected_x = _number(params.get("x"))
    expected_y = _number(params.get("y"))
    expected_rotation = _number(params.get("rotation"))
    if not target_id:
        raise ReadbackMismatchError("端口布局动作缺少目标图元 ID", details={"params": params})
    if target_type not in {"PAD", "COMPONENT"}:
        raise ReadbackMismatchError(
            "端口布局动作的 target_type 非法",
            details={"target_type": target_type, "params": params},
        )

    if target_type == "COMPONENT":
        before_target = next(
            (item for item in before.components if str(item.get("id")) == target_id),
            None,
        )
        after_target = next(
            (item for item in after.components if str(item.get("id")) == target_id),
            None,
        )
    else:
        before_target = next(
            (item for item in before.pads if str(item.get("id")) == target_id),
            None,
        )
        after_target = next(
            (item for item in after.pads if str(item.get("id")) == target_id),
            None,
        )
    if before_target is None:
        raise ReadbackMismatchError(
            "端口布局目标在修改前快照中不存在",
            details={"target_type": target_type, "target_id": target_id},
        )
    if after_target is None:
        raise ReadbackMismatchError(
            "端口布局目标在修改后快照中不存在",
            details={"target_type": target_type, "target_id": target_id},
        )
    if not (_close(after_target.get("x"), expected_x) and _close(after_target.get("y"), expected_y)):
        raise ReadbackMismatchError(
            "端口布局目标的回读坐标与规划值不一致",
            details={
                "target_type": target_type,
                "target_id": target_id,
                "expected": {"x": expected_x, "y": expected_y},
                "actual": {"x": after_target.get("x"), "y": after_target.get("y")},
            },
        )
    if "rotation" in params and not _close(after_target.get("rotation"), expected_rotation, 0.51):
        raise ReadbackMismatchError(
            "端口布局目标的回读旋转角与规划值不一致",
            details={
                "target_type": target_type,
                "target_id": target_id,
                "expected_rotation": expected_rotation,
                "actual_rotation": after_target.get("rotation"),
            },
        )

    after_lines = {str(line.get("id")): line for line in after.lines}
    before_lines = {str(line.get("id")): line for line in before.lines}
    line_checks: list[dict[str, Any]] = []
    for update in params.get("line_updates") or []:
        if not isinstance(update, dict):
            continue
        line_id = str(update.get("id") or "")
        line = after_lines.get(line_id)
        endpoint = str(update.get("endpoint") or "")
        if endpoint not in {"start", "end"}:
            raise ReadbackMismatchError(
                "端口布局联动走线端点类型非法",
                details={"line_id": line_id, "endpoint": endpoint},
            )
        resegmented = False
        if line is None:
            # EDA 4.1.128 may split a line at an intersecting pad when the pad
            # is moved.  Accept a replacement primitive only when it belongs
            # to the same net/layer and exposes the planned endpoint.
            old = before_lines.get(line_id) or {}
            expected_x = _number(update.get("x"))
            expected_y = _number(update.get("y"))
            candidates = []
            for candidate in after.lines:
                if str(candidate.get("net") or "") != str(old.get("net") or ""):
                    continue
                if int(candidate.get("layer") or -1) != int(old.get("layer") or -1):
                    continue
                candidate_point = (
                    (candidate.get("x1"), candidate.get("y1"))
                    if endpoint == "start"
                    else (candidate.get("x2"), candidate.get("y2"))
                )
                if _close(candidate_point[0], expected_x) and _close(candidate_point[1], expected_y):
                    candidates.append(candidate)
            if len(candidates) != 1:
                raise ReadbackMismatchError(
                    "端口布局联动走线在回读快照中缺失或重分段不唯一",
                    details={
                        "line_id": line_id,
                        "update": update,
                        "candidate_ids": [str(item.get("id")) for item in candidates],
                    },
                )
            line = candidates[0]
            resegmented = True
        actual = (
            (line.get("x1"), line.get("y1"))
            if endpoint == "start"
            else (line.get("x2"), line.get("y2"))
        )
        if not (_close(actual[0], _number(update.get("x"))) and _close(actual[1], _number(update.get("y")))):
            raise ReadbackMismatchError(
                "端口布局联动走线端点与规划值不一致",
                details={
                    "line_id": line_id,
                    "endpoint": endpoint,
                    "expected": {"x": update.get("x"), "y": update.get("y")},
                    "actual": {"x": actual[0], "y": actual[1]},
                },
            )
        line_checks.append(
            {
                "line_id": line_id,
                "resolved_line_id": str(line.get("id")),
                "endpoint": endpoint,
                "x": actual[0],
                "y": actual[1],
                "resegmented": resegmented,
            }
        )

    checks.append(
        {
            "name": "adjust_port_layout",
            "status": "pass",
            "target_type": target_type,
            "target_id": target_id,
            "x": after_target.get("x"),
            "y": after_target.get("y"),
            "rotation": after_target.get("rotation"),
            "line_updates": line_checks,
        }
    )


def verify_action_effect(
    action: dict[str, Any],
    before: DesignSnapshot,
    after: DesignSnapshot,
    diff: dict[str, Any],
) -> dict[str, Any]:
    """Verify that a concrete action produced the intended real change.

    This check consumes a *post-save* snapshot extracted from a fresh CLI
    session, not the in-session return value from the mutation script.
    """

    op = str(action.get("op") or "")
    checks: list[dict[str, Any]] = []
    if op == "add_test_point":
        _check_add_test_point(action, before, after, checks)
    elif op == "change_trace_width":
        _check_change_trace_width(action, before, after, checks)
    elif op == "add_isolation_copper":
        _check_add_isolation_copper(action, before, after, checks)
    elif op == "adjust_port_layout":
        _check_adjust_port_layout(action, before, after, checks)
    else:
        raise ReadbackMismatchError(
            "执行模块不支持的动作类型",
            details={"op": op},
        )
    counts = diff.get("counts") or {}
    if not any(int(counts.get(key, 0)) > 0 for key in ("added", "modified", "removed")):
        raise ReadbackMismatchError(
            "动作执行前后的真实快照没有任何差异",
            details={"op": op, "diff_counts": counts},
        )
    return {
        "status": "pass",
        "op": op,
        "checks": checks,
        "diff_counts": counts,
    }
