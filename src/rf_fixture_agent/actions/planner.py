from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from ..domain.geometry import (
    distance,
    distance_point_to_segment,
    parallel_overlap,
    point_in_polygon,
    segment_distance,
    segment_length,
)
from ..domain.models import ChangePlan, DesignSnapshot
from ..domain.units import mil_to_mm, mm_to_mil
from ..errors import ParameterValidationError, PrecheckError
from ..rules.base import stackup_is_usable


def _pad_radius_mil(pad: dict[str, Any]) -> float:
    return max(float(pad.get("width") or 0), float(pad.get("height") or 0)) / 2.0


def _pad_point(pad: dict[str, Any]) -> tuple[float, float]:
    return float(pad["x"]), float(pad["y"])


def _line_segment(line: dict[str, Any]) -> tuple[float, float, float, float]:
    return (
        float(line["x1"]),
        float(line["y1"]),
        float(line["x2"]),
        float(line["y2"]),
    )


def _board_bbox_mm(snapshot: DesignSnapshot) -> tuple[float, float, float, float] | None:
    bbox = snapshot.board_bbox_mil
    if not bbox:
        return None
    return tuple(mil_to_mm(value) for value in bbox)  # type: ignore[return-value]


def _point_distance_to_board_edge_mm(point: tuple[float, float], bbox: tuple[float, float, float, float]) -> float:
    x, y = point
    x1, y1, x2, y2 = bbox
    return min(x - x1, x2 - x, y - y1, y2 - y)


def _find_pad(snapshot: DesignSnapshot, ref: str) -> dict[str, Any] | None:
    upper = ref.upper()
    for pad in snapshot.pads:
        if str(pad.get("number", "")).upper() == upper:
            return pad
    return None


def _find_component(snapshot: DesignSnapshot, ref: str) -> dict[str, Any] | None:
    upper = ref.upper()
    for component in snapshot.components:
        if str(component.get("designator", "")).upper() == upper:
            return component
    return None


def _net_lines(snapshot: DesignSnapshot, net: str, layer: int | None = None) -> list[dict[str, Any]]:
    result = []
    for line in snapshot.lines:
        if str(line.get("net", "")) != net:
            continue
        if layer is not None and int(line.get("layer", 1)) != layer:
            continue
        result.append(line)
    return result


def _nearest_point_on_lines(point: tuple[float, float], lines: list[dict[str, Any]]) -> tuple[tuple[float, float], float] | None:
    best: tuple[tuple[float, float], float] | None = None
    px, py = point
    for line in lines:
        x1, y1, x2, y2 = _line_segment(line)
        dx, dy = x2 - x1, y2 - y1
        length_sq = dx * dx + dy * dy
        if length_sq == 0:
            qx, qy = x1, y1
        else:
            t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_sq))
            qx, qy = x1 + t * dx, y1 + t * dy
        dist = math.hypot(px - qx, py - qy)
        if best is None or dist < best[1]:
            best = ((qx, qy), dist)
    return best


@dataclass
class ActionPlanner:
    """Translate parsed intents into concrete, validated EDA mutations."""

    config: Any
    board_profile: dict[str, Any]

    def build(self, plan: ChangePlan, snapshot: DesignSnapshot) -> list[dict[str, Any]]:
        if plan.actions and (not snapshot.board_outline or snapshot.board_bbox_mil is None):
            raise PrecheckError(
                "工程缺少板框轮廓，禁止自动改版",
                details={"reason": "MISSING_BOARD_OUTLINE"},
            )
        actions = []
        for spec in plan.actions:
            if spec.op == "add_test_point":
                actions.append(self._add_test_point(spec.params, snapshot))
            elif spec.op == "change_trace_width":
                actions.append(self._change_trace_width(spec.params, snapshot))
            elif spec.op == "add_isolation_copper":
                actions.append(self._add_isolation_copper(spec.params, snapshot))
            elif spec.op == "adjust_port_layout":
                actions.append(self._adjust_port_layout(spec.params, snapshot))
            else:
                raise ParameterValidationError(f"不支持的动作: {spec.op}")
        # lceda-pro 4.1.128 splits and renumbers a track when its width is
        # changed.  Execute port moves first so their connected-line updates
        # still target the primitive IDs captured from the pre-change
        # snapshot.  Python's sort is stable, so every other action keeps the
        # user-specified order.
        actions.sort(key=lambda item: 0 if item.get("op") == "adjust_port_layout" else 1)
        return actions

    def _anchor_point(self, snapshot: DesignSnapshot, anchor: str | None, net: str) -> tuple[float, float]:
        if anchor:
            pad = _find_pad(snapshot, anchor)
            if pad is not None:
                return _pad_point(pad)
            component = _find_component(snapshot, anchor)
            if component is not None:
                return float(component["x"]), float(component["y"])
            port_cfg = (self.board_profile.get("ports") or {}).get(anchor, {})
            if port_cfg:
                for item in snapshot.pads:
                    if str(item.get("number", "")).upper() == anchor.upper():
                        return _pad_point(item)
        pads = [p for p in snapshot.pads if str(p.get("net", "")) == net and p.get("x") is not None]
        if pads:
            return _pad_point(pads[0])
        lines = _net_lines(snapshot, net)
        if lines:
            line = lines[0]
            return (float(line["x1"]) + float(line["x2"])) / 2.0, (float(line["y1"]) + float(line["y2"])) / 2.0
        raise PrecheckError(f"网络 {net} 没有可用于定位的焊盘或走线")

    def _add_test_point(self, params: dict[str, Any], snapshot: DesignSnapshot) -> dict[str, Any]:
        net = str(params["net"])
        layer = int(params.get("layer", 1))
        if params.get("x_mm") is not None and params.get("y_mm") is not None:
            x = mm_to_mil(float(params["x_mm"]))
            y = mm_to_mil(float(params["y_mm"]))
            bbox = _board_bbox_mm(snapshot)
        else:
            anchor_x, anchor_y = self._anchor_point(snapshot, params.get("anchor"), net)
            direction = str(params.get("direction") or "right")
            offset_mm = float(params.get("offset_mm") or 4.0)
            offset_mil = mm_to_mil(offset_mm)
            bbox = _board_bbox_mm(snapshot)
            if direction == "inward" and bbox:
                center_x = (bbox[0] + bbox[2]) / 2.0
                center_y = (bbox[1] + bbox[3]) / 2.0
                dx = center_x - mil_to_mm(anchor_x)
                dy = center_y - mil_to_mm(anchor_y)
                length = math.hypot(dx, dy) or 1.0
                x = anchor_x + mm_to_mil(offset_mm * dx / length)
                y = anchor_y + mm_to_mil(offset_mm * dy / length)
            elif direction == "outward" and bbox:
                center_x = (bbox[0] + bbox[2]) / 2.0
                center_y = (bbox[1] + bbox[3]) / 2.0
                dx = mil_to_mm(anchor_x) - center_x
                dy = mil_to_mm(anchor_y) - center_y
                length = math.hypot(dx, dy) or 1.0
                x = anchor_x + mm_to_mil(offset_mm * dx / length)
                y = anchor_y + mm_to_mil(offset_mm * dy / length)
            else:
                deltas = {
                    "right": (offset_mil, 0.0),
                    "left": (-offset_mil, 0.0),
                    "up": (0.0, offset_mil),
                    "down": (0.0, -offset_mil),
                }
                dx, dy = deltas.get(direction, (offset_mil, 0.0))
                x, y = anchor_x + dx, anchor_y + dy

        diameter_mm = float(params.get("diameter_mm", 2.0))
        if bbox:
            point_mm = (mil_to_mm(x), mil_to_mm(y))
            margin = _point_distance_to_board_edge_mm(point_mm, bbox)
            required_margin = float(self.config.app.safety.get("board_edge_margin_mm", 0.5))
            if margin - diameter_mm / 2.0 < required_margin:
                raise PrecheckError(
                    "测试点超出板框安全边界",
                    details={
                        "x_mil": x,
                        "y_mil": y,
                        "margin_mm": margin,
                        "required_margin_mm": required_margin,
                        "pad_radius_mm": diameter_mm / 2.0,
                    },
                )

        min_pad = float(self.config.app.safety.get("min_test_pad_diameter_mm", 0.5))
        max_pad = float(self.config.app.safety.get("max_test_pad_diameter_mm", 3.0))
        if not min_pad <= diameter_mm <= max_pad:
            raise PrecheckError(
                "测试点直径超出工艺范围",
                details={"diameter_mm": diameter_mm, "minimum_mm": min_pad, "maximum_mm": max_pad},
            )
        diameter_mil = mm_to_mil(diameter_mm)
        clearance_mil = mm_to_mil(float(self.config.app.safety.get("copper_clearance_mm", 0.25)))
        for pad in snapshot.pads:
            px, py = _pad_point(pad)
            if math.hypot(px - x, py - y) < (diameter_mil / 2.0 + _pad_radius_mil(pad) + clearance_mil):
                if str(pad.get("net", "")) != net:
                    raise PrecheckError(
                        "测试点与不同网络的焊盘间距不足",
                        details={"conflict_pad": pad.get("id"), "conflict_net": pad.get("net")},
                    )

        # Avoid accidental overlap with another-net trace bodies.
        copper_layer_ids = {
            int(layer["id"]) for layer in snapshot.copper_layers() if layer.get("id") is not None
        }
        for line in snapshot.lines:
            if str(line.get("net", "")) == net:
                continue
            # Silkscreen/mechanical lines are not copper and must stay a
            # human-check item; only copper tracks participate in clearance.
            if copper_layer_ids and int(line.get("layer") or 1) not in copper_layer_ids:
                continue
            dist = distance_point_to_segment((x, y), _line_segment(line))
            if dist < diameter_mil / 2.0 + float(line.get("width") or 0) / 2.0 + clearance_mil:
                raise PrecheckError(
                    "测试点与不同网络的走线间距不足",
                    details={"conflict_line": line.get("id"), "conflict_net": line.get("net")},
                )

        connect = None
        if params.get("connect") is not False:
            same_net_lines = [line for line in _net_lines(snapshot, net, layer) if not line.get("locked")]
            nearest = _nearest_point_on_lines((x, y), same_net_lines)
            if nearest:
                (qx, qy), distance_mil = nearest
                if distance_mil > 0.01 and distance_mil <= mm_to_mil(25.0):
                    connect = {
                        "x1": x,
                        "y1": y,
                        "x2": qx,
                        "y2": qy,
                        "width": min(12.0, max(6.0, float(params.get("width_mil", 10.0)))),
                    }

        pad_number = params.get("pad_number")
        if not pad_number:
            used = {str(p.get("number", "")).upper() for p in snapshot.pads}
            index = 1
            while f"TP{index}" in used:
                index += 1
            pad_number = f"TP{index}"

        return {
            "op": "add_test_point",
            "params": {
                "net": net,
                "layer": layer,
                "x": x,
                "y": y,
                "diameter": diameter_mil,
                "pad_number": pad_number,
                "pad_type": 1,
                "connect": connect,
            },
        }

    def _change_trace_width(self, params: dict[str, Any], snapshot: DesignSnapshot) -> dict[str, Any]:
        if not stackup_is_usable(snapshot):
            raise PrecheckError(
                "叠层数据不完整，禁止自动修改线宽",
                details={"reason": "MISSING_STACKUP"},
            )
        net = str(params["net"])
        layer = int(params.get("layer", 1))
        target = float(params["target_width_mil"])
        min_width = float(self.config.app.safety.get("min_trace_width_mil", 4.0))
        max_width = float(self.config.app.safety.get("max_trace_width_mil", 200.0))
        if not min_width <= target <= max_width:
            raise PrecheckError(
                "目标线宽超出工艺范围",
                details={"target_width_mil": target, "minimum_mil": min_width, "maximum_mil": max_width},
            )
        expected = params.get("expected_width_mil")
        matched: list[dict[str, Any]] = []
        for line in _net_lines(snapshot, net, layer):
            if expected is not None and abs(float(line.get("width") or 0) - float(expected)) > 0.5:
                continue
            if line.get("locked"):
                raise PrecheckError(
                    "目标走线已锁定，拒绝修改",
                    details={"line_id": line.get("id")},
                )
            matched.append({"id": str(line["id"]), "type": "LINE", "before_width": float(line.get("width") or 0)})
            self._check_trace_width_clearance(line, target, snapshot)
        if not matched:
            raise PrecheckError(
                "没有找到符合网络、层和当前线宽条件的走线",
                details={"net": net, "layer": layer, "expected_width_mil": expected},
            )
        return {
            "op": "change_trace_width",
            "params": {
                "net": net,
                "layer": layer,
                "target_width": target,
                "primitives": matched,
            },
        }

    def _check_trace_width_clearance(
        self,
        line: dict[str, Any],
        target_width_mil: float,
        snapshot: DesignSnapshot,
    ) -> None:
        """Reject a width increase that would violate copper clearance.

        Impedance targeting is a soft engineering target; manufacturing
        clearance and short-circuit avoidance are hard safety constraints.
        When the two conflict, the planner refuses the automatic edit and
        asks the engineer to reroute or move the neighbouring copper.
        """

        clearance_mm = float(self.config.app.safety.get("copper_clearance_mm", 0.5))
        layer = int(line.get("layer", 1))
        target_width_mm = mil_to_mm(float(target_width_mil))
        before_width_mm = mil_to_mm(float(line.get("width") or 0))
        target_segment = tuple(mil_to_mm(float(value)) for value in _line_segment(line))
        target_net = str(line.get("net") or "")

        def enforce(kind: str, item: dict[str, Any], before_gap: float, after_gap: float) -> None:
            # A pre-existing DRC violation is not caused by this width edit;
            # only reject when the edit narrows an existing gap further or
            # creates a new clearance violation.
            if after_gap >= clearance_mm - 1e-9:
                return
            if after_gap >= before_gap - 1e-9:
                return
            raise PrecheckError(
                "加宽走线会违反与相邻铜的间距安全约束",
                details={
                    "conflict_code": "IMPEDANCE_WIDTH_VS_CLEARANCE",
                    "kind": kind,
                    "primitive_id": item.get("id"),
                    "net": item.get("net"),
                    "edge_gap_before_mm": round(before_gap, 4),
                    "edge_gap_after_mm": round(after_gap, 4),
                    "required_clearance_mm": clearance_mm,
                    "target_width_mil": round(float(target_width_mil), 3),
                    "resolution_policy": "不自动加宽；请重布邻线、移开邻铜或换层后重新评估。",
                },
            )

        for other in snapshot.lines:
            if str(other.get("id")) == str(line.get("id")):
                continue
            if int(other.get("layer") or -1) != layer:
                continue
            if str(other.get("net") or "") == target_net:
                continue
            other_width_mm = mil_to_mm(float(other.get("width") or 0))
            distance_mm = segment_distance(
                target_segment,
                tuple(mil_to_mm(float(value)) for value in _line_segment(other)),
            )
            if distance_mm <= 1e-9:
                # Pre-existing crossing/overlap is an independent DRC defect;
                # changing width does not create or worsen the intersection.
                continue
            enforce(
                "LINE",
                other,
                distance_mm - (before_width_mm + other_width_mm) / 2.0,
                distance_mm - (target_width_mm + other_width_mm) / 2.0,
            )

        for arc in snapshot.arcs:
            if int(arc.get("layer") or -1) != layer:
                continue
            if str(arc.get("net") or "") == target_net:
                continue
            arc_segment = (
                mil_to_mm(float(arc["x1"])),
                mil_to_mm(float(arc["y1"])),
                mil_to_mm(float(arc["x2"])),
                mil_to_mm(float(arc["y2"])),
            )
            arc_width_mm = mil_to_mm(float(arc.get("width") or 0))
            distance_mm = segment_distance(target_segment, arc_segment)
            if distance_mm <= 1e-9:
                continue
            enforce(
                "ARC",
                arc,
                distance_mm - (before_width_mm + arc_width_mm) / 2.0,
                distance_mm - (target_width_mm + arc_width_mm) / 2.0,
            )

        for pad in snapshot.pads:
            pad_layer = int(pad.get("layer") or -1)
            if pad_layer not in {layer, -1}:
                continue
            if str(pad.get("net") or "") == target_net:
                continue
            pad_radius_mm = mil_to_mm(max(float(pad.get("width") or 0), float(pad.get("height") or 0)) / 2.0)
            pad_point = (mil_to_mm(float(pad["x"])), mil_to_mm(float(pad["y"])))
            distance_mm = distance_point_to_segment(pad_point, target_segment)
            enforce(
                "PAD",
                pad,
                distance_mm - pad_radius_mm - before_width_mm / 2.0,
                distance_mm - pad_radius_mm - target_width_mm / 2.0,
            )

    def _add_isolation_copper(self, params: dict[str, Any], snapshot: DesignSnapshot) -> dict[str, Any]:
        net_a = str(params["net_a"])
        net_b = str(params["net_b"])
        ground_net = str(params["ground_net"])
        layer = int(params.get("layer", 1))
        width_mm = float(params.get("width_mm", 3.0))
        width_mil = mm_to_mil(width_mm)
        lines_a = _net_lines(snapshot, net_a, layer)
        lines_b = _net_lines(snapshot, net_b, layer)
        if not lines_a or not lines_b:
            raise PrecheckError(
                "隔离铜皮的目标网络在该层没有可用的走线",
                details={"net_a": net_a, "net_b": net_b, "layer": layer},
            )

        best: tuple[float, dict[str, Any], dict[str, Any], float, float] | None = None
        for line_a in lines_a:
            seg_a = _line_segment(line_a)
            for line_b in lines_b:
                seg_b = _line_segment(line_b)
                overlap, center_distance = parallel_overlap(
                    (mil_to_mm(seg_a[0]), mil_to_mm(seg_a[1]), mil_to_mm(seg_a[2]), mil_to_mm(seg_a[3])),
                    (mil_to_mm(seg_b[0]), mil_to_mm(seg_b[1]), mil_to_mm(seg_b[2]), mil_to_mm(seg_b[3])),
                )
                gap = center_distance - (
                    mil_to_mm(float(line_a.get("width") or 0)) + mil_to_mm(float(line_b.get("width") or 0))
                ) / 2.0
                if overlap <= 0:
                    continue
                if best is None or overlap > best[0]:
                    best = (overlap, line_a, line_b, center_distance, gap)
        if not best:
            raise PrecheckError(
                "未找到两条目标网络之间的平行段，无法安全放置隔离地铜皮",
                details={"net_a": net_a, "net_b": net_b},
            )
        overlap_mm, line_a, line_b, center_distance_mm, gap_mm = best
        if gap_mm < width_mm + 0.2:
            raise PrecheckError(
                "两条走线之间的净间距不足以放入指定宽度的隔离铜皮",
                details={
                    "available_gap_mm": round(gap_mm, 3),
                    "requested_width_mm": width_mm,
                    "required_margin_mm": 0.2,
                },
            )

        # Safe subset: only orthogonal parallel runs.  For diagonal runs the
        # caller is asked to draw the pour manually rather than risk a short.
        ax1, ay1, ax2, ay2 = _line_segment(line_a)
        bx1, by1, bx2, by2 = _line_segment(line_b)
        horizontal = abs(ay1 - ay2) < 1e-6 and abs(by1 - by2) < 1e-6
        vertical = abs(ax1 - ax2) < 1e-6 and abs(bx1 - bx2) < 1e-6
        if not horizontal and not vertical:
            raise PrecheckError(
                "当前安全子集只支持水平或垂直平行段的隔离地铜皮",
                details={"net_a": net_a, "net_b": net_b},
            )

        if horizontal:
            center_y = (ay1 + by1) / 2.0
            x1, x2 = ax1, ax2
            overlaps = (
                max(min(ax1, ax2), min(bx1, bx2)),
                min(max(ax1, ax2), max(bx1, bx2)),
            )
            x1, x2 = overlaps
            # EasyEDA's rectangle path ('R', x, y, w, h) uses y as the TOP edge:
            # the copper spans [y - height, y].  Store y as that top edge so the
            # strip stays centred on the gap between the two nets.
            y_top = center_y + width_mil / 2.0
            rect = {"x": x1, "y": y_top, "width": max(x2 - x1, 1.0), "height": width_mil}
        else:
            center_x = (ax1 + bx1) / 2.0
            overlaps = (
                max(min(ay1, ay2), min(by1, by2)),
                min(max(ay1, ay2), max(by1, by2)),
            )
            y1, y2 = overlaps
            x = center_x - width_mil / 2.0
            rect = {"x": x, "y": y2, "width": width_mil, "height": max(y2 - y1, 1.0)}

        bbox = snapshot.board_bbox_mil
        if bbox:
            if (
                rect["x"] < bbox[0]
                or rect["y"] > bbox[3]
                or rect["x"] + rect["width"] > bbox[2]
                or rect["y"] - rect["height"] < bbox[1]
            ):
                raise PrecheckError("隔离地铜皮超出板框", details={"rect": rect})

        vias: list[dict[str, Any]] = []
        if params.get("add_vias"):
            count = max(1, int(math.ceil(overlap_mm / 2.0)))
            for index in range(count):
                t = (index + 0.5) / count
                if horizontal:
                    vias.append({"x": rect["x"] + rect["width"] * t, "y": center_y})
                else:
                    vias.append({"x": center_x, "y": rect["y"] - rect["height"] * t})

        return {
            "op": "add_isolation_copper",
            "params": {
                "net": ground_net,
                "layer": layer,
                "x": rect["x"],
                "y": rect["y"],
                "width": rect["width"],
                "height": rect["height"],
                "priority": int(params.get("priority") if params.get("priority") is not None else 5),
                "name": str(params.get("name") or f"ISO_{net_a}_{net_b}"),
                "vias": vias,
            },
        }

    def _adjust_port_layout(self, params: dict[str, Any], snapshot: DesignSnapshot) -> dict[str, Any]:
        target = str(params["target"]).upper()
        pad = _find_pad(snapshot, target)
        component = _find_component(snapshot, target)
        direction = params.get("direction")
        offset_mm = float(params.get("offset_mm") or 0.0)
        dx_mm = float(params.get("dx_mm") or 0.0)
        dy_mm = float(params.get("dy_mm") or 0.0)
        bbox = _board_bbox_mm(snapshot)

        if direction in {"inward", "outward"} and offset_mm and bbox:
            if pad is not None:
                px, py = mil_to_mm(pad["x"]), mil_to_mm(pad["y"])
            elif component is not None:
                px, py = mil_to_mm(component["x"]), mil_to_mm(component["y"])
            else:
                raise PrecheckError(f"找不到布局调整目标: {target}")
            center_x = (bbox[0] + bbox[2]) / 2.0
            center_y = (bbox[1] + bbox[3]) / 2.0
            vx, vy = center_x - px, center_y - py
            length = math.hypot(vx, vy) or 1.0
            sign = 1.0 if direction == "inward" else -1.0
            dx_mm = sign * offset_mm * vx / length
            dy_mm = sign * offset_mm * vy / length

        dx = mm_to_mil(dx_mm)
        dy = mm_to_mil(dy_mm)
        rotation = float(params.get("rotation_deg") or 0.0)

        if pad is not None:
            if pad.get("locked"):
                raise PrecheckError(
                    "目标焊盘已锁定，拒绝自动调整布局",
                    details={"target": target, "primitive_id": pad.get("id")},
                )
            new_x = float(pad["x"]) + dx
            new_y = float(pad["y"]) + dy
            line_updates = []
            touching: list[dict[str, Any]] = []
            for line in snapshot.lines:
                for endpoint, (ex, ey) in (
                    ("start", (float(line["x1"]), float(line["y1"]))),
                    ("end", (float(line["x2"]), float(line["y2"]))),
                ):
                    if math.hypot(ex - float(pad["x"]), ey - float(pad["y"])) <= 1.0:
                        if line.get("locked"):
                            raise PrecheckError(
                                "目标焊盘连接了锁定走线，拒绝自动同步端点",
                                details={"target": target, "line_id": line.get("id")},
                            )
                        touching.append({"line": line, "endpoint": endpoint})
            if len(touching) > 1:
                raise PrecheckError(
                    "目标焊盘连接了多段走线，安全子集拒绝自动同步端点",
                    details={"target": target, "connections": len(touching)},
                )
            if touching:
                item = touching[0]
                line = item["line"]
                update = {
                    "id": str(line["id"]),
                    "endpoint": item["endpoint"],
                    "x": new_x,
                    "y": new_y,
                    # The editor may split and renumber a track when an
                    # earlier action changes its width.  Keep a geometric
                    # fallback so execution can still find the connected
                    # segment by net/layer/old endpoint coordinates.
                    "net": str(line.get("net") or pad.get("net") or ""),
                    "layer": int(line.get("layer") or pad.get("layer") or 1),
                    "old_x": float(pad["x"]),
                    "old_y": float(pad["y"]),
                }
                line_updates.append(update)
            return {
                "op": "adjust_port_layout",
                "params": {
                    "target_type": "PAD",
                    "target_id": str(pad["id"]),
                    "x": new_x,
                    "y": new_y,
                    "rotation": float(pad.get("rotation") or 0) + rotation,
                    "line_updates": line_updates,
                },
            }

        if component is not None:
            if component.get("locked"):
                raise PrecheckError(
                    "目标器件已锁定，拒绝自动调整布局",
                    details={"target": target, "primitive_id": component.get("id")},
                )
            pins = [p for p in snapshot.pads if str(p.get("parent_component_id") or "") == str(component["id"])]
            line_updates = []
            for pin in pins:
                touching = []
                for line in snapshot.lines:
                    for endpoint, (ex, ey) in (
                        ("start", (float(line["x1"]), float(line["y1"]))),
                        ("end", (float(line["x2"]), float(line["y2"]))),
                    ):
                        if math.hypot(ex - float(pin["x"]), ey - float(pin["y"])) <= 1.0:
                            if line.get("locked"):
                                raise PrecheckError(
                                    "目标器件连接了锁定走线，拒绝自动同步端点",
                                    details={"target": target, "pin": pin.get("number"), "line_id": line.get("id")},
                                )
                            touching.append({"line": line, "endpoint": endpoint})
                if len(touching) > 1:
                    raise PrecheckError(
                        "目标器件存在多段走线连接，安全子集拒绝自动同步端点",
                        details={"target": target, "pin": pin.get("number")},
                    )
                if touching:
                    item = touching[0]
                    line_updates.append(
                        {
                            "id": str(item["line"]["id"]),
                            "endpoint": item["endpoint"],
                            "x": float(pin["x"]) + dx,
                            "y": float(pin["y"]) + dy,
                            "net": str(item["line"].get("net") or pin.get("net") or ""),
                            "layer": int(item["line"].get("layer") or pin.get("layer") or 1),
                            "old_x": float(pin["x"]),
                            "old_y": float(pin["y"]),
                        }
                    )
            return {
                "op": "adjust_port_layout",
                "params": {
                    "target_type": "COMPONENT",
                    "target_id": str(component["id"]),
                    "x": float(component["x"]) + dx,
                    "y": float(component["y"]) + dy,
                    "rotation": float(component.get("rotation") or 0) + rotation,
                    "line_updates": line_updates,
                },
            }

        raise PrecheckError(f"找不到布局调整目标: {target}")


def net_role(name: str, board_profile: dict[str, Any], rules: dict[str, Any]) -> str:
    configured = ((board_profile.get("nets") or {}).get(name) or {}).get("role")
    if configured:
        return str(configured)
    net_classes = rules.get("net_classes") or {}
    for role, key in (
        ("ground", "ground_regex"),
        ("rf", "rf_regex"),
        ("high_current", "high_current_regex"),
    ):
        pattern = net_classes.get(key)
        if pattern and re.search(pattern, name):
            return role
    return "other"
