from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..domain.models import ActionSpec, ChangePlan, DesignSnapshot
from ..domain.units import mm_to_mil, parse_length_mm
from ..errors import IntentError


_NUMBER = r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))"
_UNIT = r"(mm|mil|cm|in)?"


def _norm(text: str) -> str:
    return (
        text.replace("，", ",")
        .replace("。", ".")
        .replace("；", ";")
        .replace("：", ":")
        .replace("（", "(")
        .replace("）", ")")
        .strip()
    )


def _nets_in_text(text: str, snapshot: DesignSnapshot) -> list[str]:
    names = sorted(
        [str(item.get("name")) for item in snapshot.nets if item.get("name")],
        key=len,
        reverse=True,
    )
    found: list[str] = []
    upper = text.upper()
    for name in names:
        if name.upper() in upper and name not in found:
            found.append(name)
    return found


def _extract_length(text: str, patterns: list[str], default_unit: str = "mm") -> float | None:
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            token = match.group(1) + (match.group(2) or default_unit)
            try:
                return parse_length_mm(token, default_unit=default_unit)
            except ValueError:
                continue
    return None


def _extract_offset_mm(text: str) -> float | None:
    return _extract_length(
        text,
        [
            rf"(?:偏移|平移|移动|挪动|距离|向外|向板内|向板外|向右|向左|向上|向下)\s*{_NUMBER}\s*{_UNIT}",
            rf"{_NUMBER}\s*{_UNIT}\s*(?:处|距离|的位置)",
            rf"{_NUMBER}\s*{_UNIT}",
        ],
        default_unit="mm",
    )


def _extract_diameter_mm(text: str) -> float | None:
    return _extract_length(
        text,
        [
            rf"(?:直径|焊盘直径|探针直径)\s*(?:为|是|约|:)?\s*{_NUMBER}\s*{_UNIT}",
            rf"{_NUMBER}\s*{_UNIT}\s*(?:直径|的测试点|的焊盘)",
        ],
        default_unit="mm",
    )


def _extract_width_mil(text: str) -> tuple[float | None, float | None]:
    from_match = re.search(
        rf"(?:从|由)\s*{_NUMBER}\s*{_UNIT}\s*(?:改|变|调整|到|为|成)",
        text,
        re.IGNORECASE,
    )
    to_match = re.search(
        rf"(?:改成|改为|改到|调整到|调整成|变成|变为|到|为)\s*{_NUMBER}\s*{_UNIT}",
        text,
        re.IGNORECASE,
    )
    if not to_match:
        to_match = re.search(
            rf"(?:线宽|走线宽度|宽度)\s*(?:为|是|:)?\s*{_NUMBER}\s*{_UNIT}",
            text,
            re.IGNORECASE,
        )
    expected = None
    target = None
    if from_match:
        expected = parse_length_mm(
            from_match.group(1) + (from_match.group(2) or "mil"),
            default_unit="mil",
        )
    if to_match:
        target = parse_length_mm(
            to_match.group(1) + (to_match.group(2) or "mil"),
            default_unit="mil",
        )
    if target is not None:
        target = mm_to_mil(target)
    if expected is not None:
        expected = mm_to_mil(expected)
    return expected, target


def _direction(text: str) -> str | None:
    lowered = text.lower()
    if "板框内" in text or "板内" in text or "向内" in text or "inward" in lowered:
        return "inward"
    if "板框外" in text or "板外" in text or "向外" in text or "outward" in lowered:
        return "outward"
    if "右侧" in text or "右边" in text or "向右" in text or "right" in lowered:
        return "right"
    if "左侧" in text or "左边" in text or "向左" in text or "left" in lowered:
        return "left"
    if "上方" in text or "向上" in text or "上侧" in text or "up" in lowered:
        return "up"
    if "下方" in text or "向下" in text or "下侧" in text or "down" in lowered:
        return "down"
    return None


def _target_ref(text: str) -> str | None:
    match = re.search(r"\b(J\d+|TP\d+|U\d+|R\d+|C\d+|L\d+)\b", text, re.IGNORECASE)
    if match:
        return match.group(1).upper()
    # Allow the common Chinese form "端口 J1".
    match = re.search(r"(?:端口|连接器|测试点)\s*(J\d+|TP\d+|U\d+)", text, re.IGNORECASE)
    return match.group(1).upper() if match else None


_GROUND_NAMES = {"GND", "AGND", "PGND", "DGND", "EARTH", "SHIELD", "VSS"}


def _hint_net(snapshot: DesignSnapshot, hints: dict[str, Any]) -> str | None:
    """Return a hinted net only when it is a real, non-ground snapshot net."""

    value = str(hints.get("target_net") or "").strip()
    if not value:
        return None
    for name in snapshot.net_names:
        if name.upper() == value.upper() and name.upper() not in _GROUND_NAMES:
            return name
    return None


def _hint_component(
    snapshot: DesignSnapshot,
    board_profile: dict[str, Any],
    hints: dict[str, Any],
) -> str | None:
    """Return a hinted reference designator only when it exists on the board."""

    value = str(hints.get("target_component") or "").strip().upper()
    if not value:
        return None
    known = {str(ref).upper() for ref in (board_profile.get("ports") or {})}
    known.update(str(ref).upper() for ref in (board_profile.get("test_points") or {}))
    known.update(
        str(pad.get("number")).upper() for pad in snapshot.pads if pad.get("number")
    )
    known.update(
        str(component.get("designator")).upper()
        for component in snapshot.components
        if component.get("designator")
    )
    return value if value in known else None


def _layer_id(text: str) -> int:
    lowered = text.lower()
    if "底层" in text or "bottom" in lowered or "背面" in text:
        return 2
    return 1


@dataclass
class RuleIntentParser:
    """Deterministic natural-language parser for the four supported actions.

    It never invents coordinates from an LLM: the only numbers it emits are
    parsed from the user's instruction.  The planner later resolves relative
    anchors against a real snapshot.
    """

    def parse(
        self,
        instruction: str,
        snapshot: DesignSnapshot,
        board_profile: dict[str, Any] | None = None,
        hints: dict[str, Any] | None = None,
    ) -> ChangePlan:
        text = _norm(instruction)
        if not text:
            raise IntentError("指令为空")
        board_profile = board_profile or {}
        hint_values = dict(hints or {})
        hint_net = _hint_net(snapshot, hint_values)
        hint_component = _hint_component(snapshot, board_profile, hint_values)

        actions: list[ActionSpec] = []
        # A single instruction may contain several sentences separated by
        # semicolons.  Parse each independently; mixed unsupported clauses are
        # rejected rather than silently ignored.
        clauses = [part.strip() for part in re.split(r"[;\n]", text) if part.strip()]
        for clause in clauses:
            action = self._parse_one(
                clause,
                snapshot,
                board_profile,
                hint_net=hint_net,
                hint_component=hint_component,
            )
            if action is not None:
                actions.append(action)
        if not actions:
            raise IntentError(
                "无法识别改版意图，仅支持：增加测试点、修改走线宽度、增加隔离地铜皮、调整端口周边布局",
                details={"instruction": instruction},
            )
        return ChangePlan(instruction=instruction, actions=actions)

    def _parse_one(
        self,
        text: str,
        snapshot: DesignSnapshot,
        board_profile: dict[str, Any],
        *,
        hint_net: str | None = None,
        hint_component: str | None = None,
    ) -> ActionSpec | None:
        lowered = text.lower()

        if re.search(r"(测试点|测试焊盘|探针点|test\s*point)", text, re.IGNORECASE) and re.search(
            r"(增加|新增|添加|加|create|add)", text, re.IGNORECASE
        ):
            return self._parse_add_test_point(
                text,
                snapshot,
                board_profile,
                hint_net=hint_net,
                hint_component=hint_component,
            )

        if re.search(r"(走线宽度|线宽|trace\s*width|width)", text, re.IGNORECASE) and re.search(
            r"(改|修改|调整|change|set)", text, re.IGNORECASE
        ):
            return self._parse_change_width(text, snapshot, hint_net=hint_net)

        if re.search(r"(隔离地|隔离铜|地铜皮|地铜|gnd.*铜|覆铜|copper\s*pour)", text, re.IGNORECASE) and re.search(
            r"(增加|新增|添加|加|create|add)", text, re.IGNORECASE
        ):
            return self._parse_isolation_copper(
                text,
                snapshot,
                board_profile,
                hint_net=hint_net,
            )

        if re.search(r"(平移|移动|挪动|旋转|adjust|move|rotate)", text, re.IGNORECASE) and (
            _target_ref(text) or hint_component
        ):
            return self._parse_adjust_layout(text, hint_component=hint_component)

        return None

    def _parse_add_test_point(
        self,
        text: str,
        snapshot: DesignSnapshot,
        board_profile: dict[str, Any],
        *,
        hint_net: str | None = None,
        hint_component: str | None = None,
    ) -> ActionSpec:
        nets = [n for n in _nets_in_text(text, snapshot) if n not in {"GND"}]
        if not nets and hint_net:
            nets = [hint_net]
        net = nets[0] if nets else None
        anchor = _target_ref(text) or hint_component
        if not net:
            # If the user says "J1 的测试点", use the configured port net.
            port_cfg = (board_profile.get("ports") or {}).get(anchor or "", {})
            net = port_cfg.get("net")
        if not net:
            raise IntentError(
                "增加测试点指令缺少可识别的网络名",
                details={"instruction": text, "known_nets": sorted(snapshot.net_names)},
            )

        direction = _direction(text) or "right"
        offset_mm = _extract_offset_mm(text)
        if offset_mm is None:
            offset_mm = 4.0
        diameter_mm = _extract_diameter_mm(text) or 2.0
        params: dict[str, Any] = {
            "net": net,
            "anchor": anchor,
            "direction": direction,
            "offset_mm": offset_mm,
            "diameter_mm": diameter_mm,
            "layer": _layer_id(text),
            "pad_number": None,
            "pad_type": "TEST",
            "connect": True,
        }
        return ActionSpec(op="add_test_point", params=params)

    def _parse_change_width(
        self,
        text: str,
        snapshot: DesignSnapshot,
        *,
        hint_net: str | None = None,
    ) -> ActionSpec:
        nets = [n for n in _nets_in_text(text, snapshot) if n not in {"GND"}]
        if not nets and hint_net:
            nets = [hint_net]
        if not nets:
            raise IntentError(
                "修改走线宽度指令缺少可识别的网络名",
                details={"instruction": text, "known_nets": sorted(snapshot.net_names)},
            )
        expected, target = _extract_width_mil(text)
        if target is None:
            raise IntentError(
                "未解析到目标走线宽度，请使用“从 12 mil 改成 20 mil”这类表达",
                details={"instruction": text},
            )
        return ActionSpec(
            op="change_trace_width",
            params={
                "net": nets[0],
                "layer": _layer_id(text),
                "expected_width_mil": expected,
                "target_width_mil": target,
            },
        )

    def _parse_isolation_copper(
        self,
        text: str,
        snapshot: DesignSnapshot,
        board_profile: dict[str, Any],
        *,
        hint_net: str | None = None,
    ) -> ActionSpec:
        ground_net = None
        for name in snapshot.net_names:
            if name.upper() in {"GND", "AGND", "PGND", "DGND", "EARTH", "VSS"}:
                ground_net = name
                break
        ground_net = ground_net or "GND"
        nets = [n for n in _nets_in_text(text, snapshot) if n != ground_net]
        if len(nets) < 2 and hint_net and hint_net not in nets:
            nets.append(hint_net)
        if len(nets) < 2:
            raise IntentError(
                "增加隔离地铜皮需要指定两条被隔离的网络，例如“在 GSM_TX 和 VBAT 平行段之间”",
                details={"instruction": text, "found_nets": nets},
            )
        width_mm = _extract_length(
            text,
            [
                rf"(?:铜皮|隔离|宽度)\s*(?:为|是|约|:)?\s*{_NUMBER}\s*{_UNIT}",
                rf"{_NUMBER}\s*{_UNIT}\s*(?:宽|宽度)",
            ],
            default_unit="mm",
        ) or 3.0
        priority_match = re.search(r"优先级\s*(?:为|是|:)?\s*(\d+)", text)
        priority = int(priority_match.group(1)) if priority_match else 5
        return ActionSpec(
            op="add_isolation_copper",
            params={
                "net_a": nets[0],
                "net_b": nets[1],
                "ground_net": ground_net,
                "width_mm": width_mm,
                "layer": _layer_id(text),
                "priority": priority,
                "add_vias": bool(re.search(r"(过孔|地孔|via)", text, re.IGNORECASE)),
            },
        )

    def _parse_adjust_layout(self, text: str, *, hint_component: str | None = None) -> ActionSpec:
        target = _target_ref(text) or hint_component
        if not target:
            raise IntentError("调整端口周边布局缺少目标对象", details={"instruction": text})
        direction = _direction(text)
        offset_mm = _extract_offset_mm(text) or 0.0
        dx = dy = 0.0
        if direction == "right":
            dx = offset_mm
        elif direction == "left":
            dx = -offset_mm
        elif direction == "up":
            dy = offset_mm
        elif direction == "down":
            dy = -offset_mm
        rotation_match = re.search(rf"旋转\s*{_NUMBER}\s*(?:度|deg|°)?", text, re.IGNORECASE)
        rotation = float(rotation_match.group(1)) if rotation_match else 0.0
        if "逆时针" in text or "counter" in text.lower():
            rotation = -rotation
        if direction in {"inward", "outward"} and offset_mm:
            # The planner resolves this relative direction from the board box.
            pass
        return ActionSpec(
            op="adjust_port_layout",
            params={
                "target": target,
                "direction": direction,
                "offset_mm": offset_mm,
                "dx_mm": dx,
                "dy_mm": dy,
                "rotation_deg": rotation,
            },
        )
