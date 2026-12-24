from __future__ import annotations

import math
from typing import Any

from ..domain.models import DesignSnapshot
from ..errors import PrecheckError


def _inside_board(x: float, y: float, bbox: tuple[float, float, float, float] | None) -> bool:
    if not bbox:
        return True
    return bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]


def precheck_actions(actions: list[dict[str, Any]], snapshot: DesignSnapshot) -> dict[str, Any]:
    """Final numeric and board-boundary gate before touching the editor."""

    bbox = snapshot.board_bbox_mil
    if actions and (not snapshot.board_outline or bbox is None):
        raise PrecheckError(
            "工程缺少板框轮廓，禁止自动改版",
            details={"reason": "MISSING_BOARD_OUTLINE"},
        )
    checks: list[dict[str, Any]] = []
    for action in actions:
        op = action.get("op")
        p = action.get("params") or {}
        values: list[tuple[str, float]] = []
        for key in ("x", "y", "width", "height", "diameter", "target_width", "rotation"):
            if key in p and p[key] is not None:
                values.append((key, float(p[key])))
        for key, value in values:
            if not math.isfinite(value):
                raise PrecheckError("动作参数不是有限数值", details={"op": op, "field": key})
        if op == "add_test_point":
            if not _inside_board(float(p["x"]), float(p["y"]), bbox):
                raise PrecheckError("测试点坐标超出板框", details={"x": p["x"], "y": p["y"]})
        elif op == "add_isolation_copper":
            x, y = float(p["x"]), float(p["y"])
            w, h = float(p["width"]), float(p["height"])
            if not (_inside_board(x, y, bbox) and _inside_board(x + w, y + h, bbox)):
                raise PrecheckError("隔离地铜皮超出板框", details={"rect": [x, y, w, h]})
        elif op == "adjust_port_layout":
            if not _inside_board(float(p["x"]), float(p["y"]), bbox):
                raise PrecheckError("端口调整后坐标超出板框", details={"x": p["x"], "y": p["y"]})
            for update in p.get("line_updates") or []:
                if not isinstance(update, dict):
                    raise PrecheckError("端口调整的联动走线记录必须是对象", details={"update": update})
                update_x = float(update.get("x", 0.0))
                update_y = float(update.get("y", 0.0))
                if not _inside_board(update_x, update_y, bbox):
                    raise PrecheckError(
                        "端口调整的联动走线端点超出板框",
                        details={"line_id": update.get("id"), "x": update_x, "y": update_y},
                    )
                if not math.isfinite(update_x) or not math.isfinite(update_y):
                    raise PrecheckError(
                        "端口调整的联动走线端点不是有限数值",
                        details={"line_id": update.get("id"), "x": update_x, "y": update_y},
                    )
        checks.append({"op": op, "status": "pass"})
    return {"status": "pass", "checks": checks, "count": len(checks)}
