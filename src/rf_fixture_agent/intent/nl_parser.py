from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..domain.models import DesignSnapshot
from ..domain.units import mm_to_mil, parse_length_mm
from ..errors import IntentError
from .nl_models import ParseIssue, ParseResult, ParsedAction
from .prompt_guard import PromptGuard


_NUM = r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))"
_UNIT = r"(mm|mil|cm|in|毫米|密耳|厘米|英寸|inch)?"

_UNIT_MAP = {
    "": None,
    "mm": "mm",
    "毫米": "mm",
    "mil": "mil",
    "密耳": "mil",
    "cm": "cm",
    "厘米": "cm",
    "in": "in",
    "inch": "in",
    "英寸": "in",
}

_REF_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]{1,4}\d{1,4})(?![A-Za-z0-9_])")
_NET_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9_+./-]{1,})(?![A-Za-z0-9_])")


def _casefold(value: Any) -> str:
    return str(value or "").casefold()


def _standard_unit(value: str | None) -> str | None:
    if not value:
        return None
    return _UNIT_MAP.get(value.lower(), _UNIT_MAP.get(value, value.lower()))


def _quantity(text: str, patterns: list[str]) -> dict[str, Any] | None:
    """Return a quantity with its unit; never silently assumes a unit."""

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if not match:
            continue
        number = float(match.group(1))
        unit = _standard_unit(match.group(2))
        raw = match.group(0)
        if not unit:
            return {
                "number": number,
                "unit": None,
                "value_mm": None,
                "raw": raw,
                "needs_unit": True,
            }
        try:
            value_mm = parse_length_mm(f"{number}{unit}", default_unit=unit)
        except ValueError:
            continue
        return {
            "number": number,
            "unit": unit,
            "value_mm": value_mm,
            "raw": raw,
            "needs_unit": False,
        }
    return None


def _direction(text: str) -> str | None:
    lowered = text.lower()
    if "向板内" in text or "板内" in text or "向内" in text or "inward" in lowered:
        return "inward"
    if "向板外" in text or "板外" in text or "向外" in text or "outward" in lowered:
        return "outward"
    if "右侧" in text or "右边" in text or "向右" in text or "right" in lowered:
        return "right"
    if "左侧" in text or "左边" in text or "向左" in text or "left" in lowered:
        return "left"
    if "上方" in text or "上侧" in text or "向上" in text or "up" in lowered:
        return "up"
    if "下方" in text or "下侧" in text or "向下" in text or "down" in lowered:
        return "down"
    if "旁边" in text or "附近" in text or "near" in lowered:
        return "near"
    return None


def _layer_id(text: str) -> int | None:
    lowered = text.lower()
    if "顶层" in text or "上层" in text or "top" in lowered:
        return 1
    if "底层" in text or "下层" in text or "背面" in text or "bottom" in lowered:
        return 2
    return None


def _is_ground_name(name: str) -> bool:
    return bool(re.match(r"(?i)^(GND|AGND|PGND|DGND|EARTH|SHIELD)$", name or ""))


def _looks_like_parameter_continuation(text: str) -> bool:
    return bool(
        re.search(
            r"顶层|底层|上层|下层|背面|优先级|宽度|直径|半径|偏移|距离|方向|坐标|位置|"
            r"连接|层|mm|mil|cm|毫米|密耳|厘米|英寸|度",
            text,
            re.IGNORECASE,
        )
    )


def _action_kind(text: str) -> str | None:
    """Classify one clause without extracting any values."""

    if re.search(r"(测试点|测试焊盘|探针点|耦合测试点|test\s*point)", text, re.IGNORECASE) and re.search(
        r"(增加|新增|添加|加|放置|放|布|create|add)", text, re.IGNORECASE
    ):
        return "add_test_point"
    if re.search(
        r"(隔离地铜皮|隔离铜皮|地铜皮|接地铜皮|覆铜|copper\s*pour)",
        text,
        re.IGNORECASE,
    ) and re.search(r"(增加|新增|添加|加|铺|放置|create|add)", text, re.IGNORECASE):
        return "add_isolation_copper"
    if re.search(r"(走线|线宽|trace|width)", text, re.IGNORECASE) and re.search(
        r"(加宽|改宽|改到|改为|改成|调整|修改|变成|变宽|set|change)",
        text,
        re.IGNORECASE,
    ):
        return "change_trace_width"
    if re.search(r"(平移|移动|挪动|旋转|adjust|move|rotate)", text, re.IGNORECASE) or re.search(
        r"调整.{0,6}(布局|位置)", text, re.IGNORECASE
    ):
        return "adjust_port_layout"
    return None


def split_clauses(text: str) -> list[str]:
    """Split a normalized instruction into single-action clauses.

    Public helper so auxiliary features (for example the optional LLM slot
    resolver) can count actions without reaching into parser internals.
    """

    pieces: list[str] = []
    buffer: list[str] = []
    depth = 0
    for index, char in enumerate(text):
        if char in "(（":
            depth += 1
            buffer.append(char)
        elif char in ")）":
            depth = max(0, depth - 1)
            buffer.append(char)
        elif depth == 0 and (
            char in ",，;；。\n"
            or (
                char == "."
                and not (
                    0 < index < len(text) - 1
                    and text[index - 1].isdigit()
                    and text[index + 1].isdigit()
                )
            )
        ):
            piece = "".join(buffer).strip()
            if piece:
                pieces.append(piece)
            buffer = []
        else:
            buffer.append(char)
    tail = "".join(buffer).strip()
    if tail:
        pieces.append(tail)
    clauses: list[str] = []
    for piece in pieces:
        cleaned = re.sub(r"^(请|帮我|帮忙|麻烦|另外|并且|然后)\s*", "", piece).strip()
        if not cleaned:
            continue
        if _action_kind(cleaned):
            clauses.append(cleaned)
        elif clauses and _looks_like_parameter_continuation(cleaned):
            clauses[-1] = f"{clauses[-1]}，{cleaned}"
        elif re.fullmatch(r"(谢谢|感谢|好的|ok)[.!！。]*", cleaned, re.IGNORECASE):
            continue
        else:
            clauses.append(cleaned)
    return clauses


@dataclass
class _Context:
    instruction: str
    snapshot: DesignSnapshot | None
    board_profile: dict[str, Any]
    rules: dict[str, Any]
    known_nets: list[str]
    known_components: list[str]
    aliases: dict[str, str]
    hints: dict[str, Any] | None = None

    @property
    def net_roles(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for name, config in (self.board_profile.get("nets") or {}).items():
            if isinstance(config, dict) and config.get("role"):
                result[str(name)] = str(config["role"])
        return result

    def role_of_net(self, name: str) -> str:
        configured = self.net_roles.get(name)
        if configured:
            return configured
        net_classes = (self.rules.get("net_classes") or {})
        for role, key in (
            ("ground", "ground_regex"),
            ("rf", "rf_regex"),
            ("high_current", "high_current_regex"),
        ):
            pattern = net_classes.get(key)
            if pattern:
                try:
                    if re.search(pattern, name):
                        return role
                except re.error:
                    continue
        return "other"

    def nets_with_role(self, role: str) -> list[str]:
        return [name for name in self.known_nets if self.role_of_net(name) == role]


def _context(
    instruction: str,
    snapshot: DesignSnapshot | None,
    board_profile: dict[str, Any] | None,
    rules: dict[str, Any] | None,
    hints: dict[str, Any] | None = None,
) -> _Context:
    profile = board_profile or {}
    known_nets = set()
    if snapshot:
        known_nets.update(name for name in snapshot.net_names if name)
    for name in (profile.get("nets") or {}).keys():
        known_nets.add(str(name))
    for group in ("ports", "test_points"):
        for config in (profile.get(group) or {}).values():
            if isinstance(config, dict) and config.get("net"):
                known_nets.add(str(config["net"]))
    known_components = set()
    if snapshot:
        known_components.update(
            str(component.get("designator")).upper()
            for component in snapshot.components
            if component.get("designator")
        )
        known_components.update(
            str(pad.get("number")).upper()
            for pad in snapshot.pads
            if pad.get("number") and _REF_RE.fullmatch(str(pad["number"]))
        )
    aliases: dict[str, str] = {}
    for group in ("ports", "test_points"):
        for ref, config in (profile.get(group) or {}).items():
            if not isinstance(config, dict):
                continue
            normalized_ref = str(ref).upper()
            known_components.add(normalized_ref)
            aliases[_casefold(ref)] = normalized_ref
            for alias in config.get("aliases") or []:
                aliases[_casefold(alias)] = normalized_ref
    return _Context(
        instruction=instruction,
        snapshot=snapshot,
        board_profile=profile,
        rules=rules or {},
        known_nets=sorted(known_nets),
        known_components=sorted(known_components),
        aliases=aliases,
        hints=hints or {},
    )


def _extract_nets_exact(text: str, context: _Context) -> list[str]:
    matches: list[tuple[int, int, str]] = []
    for name in context.known_nets:
        if not name:
            continue
        pattern = rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])"
        for match in re.finditer(pattern, text, re.IGNORECASE):
            matches.append((match.start(), -len(name), name))
    matches.sort(key=lambda item: (item[0], item[1]))
    found: list[str] = []
    for _, _, name in matches:
        if name not in found:
            found.append(name)
    if not found and not context.known_nets:
        for match in _NET_TOKEN_RE.findall(text):
            name = str(match)
            if name not in found and name.upper() not in {"RF", "GND", "MM", "MIL"}:
                found.append(name)
    return found


def _extract_components(text: str, context: _Context) -> list[str]:
    found: list[str] = []
    folded = _casefold(text)
    for alias, ref in context.aliases.items():
        if alias and alias in folded and ref not in found:
            found.append(ref)
    for raw in _REF_RE.findall(text):
        ref = str(raw).upper()
        if ref not in found and (not context.known_components or ref in context.known_components):
            found.append(ref)
    return found


def _component_net(component: str, context: _Context) -> tuple[str | None, list[str]]:
    profile = context.board_profile
    for group in ("ports", "test_points"):
        config = (profile.get(group) or {}).get(component)
        if isinstance(config, dict) and config.get("net"):
            return str(config["net"]), []
    if context.snapshot:
        nets: list[str] = []
        for pad in context.snapshot.pads:
            if str(pad.get("number", "")).upper() == component.upper() and pad.get("net"):
                nets.append(str(pad["net"]))
            if str(pad.get("parent_component_id", "")).upper() == component.upper() and pad.get("net"):
                nets.append(str(pad["net"]))
        unique = sorted(set(nets))
        if len(unique) == 1:
            return unique[0], []
        if len(unique) > 1:
            return None, unique
    return None, []


def _resolve_net(
    text: str,
    context: _Context,
    *,
    exclude_ground: bool = False,
) -> tuple[str | None, list[str]]:
    exact = _extract_nets_exact(text, context)
    if exclude_ground:
        exact = [name for name in exact if not _is_ground_name(name)]
    if len(exact) == 1:
        return exact[0], []
    hint_net = str((context.hints or {}).get("target_net") or "")
    if hint_net and hint_net in (exact or context.known_nets):
        if not (exclude_ground and _is_ground_name(hint_net)):
            return hint_net, []
    if len(exact) > 1:
        return None, exact
    lowered = text.lower()
    role: str | None = None
    if re.search(r"射频|rf|高频", lowered):
        role = "rf"
    elif re.search(r"大电流|电源|供电|power|vbat|vcc", lowered):
        role = "high_current"
    elif re.search(r"\b地\b|接地|gnd|ground", lowered):
        role = "ground"
    if role:
        candidates = context.nets_with_role(role)
        if len(candidates) == 1:
            return candidates[0], []
        if candidates:
            return None, candidates
    candidates = [name for name in context.known_nets if not (_is_ground_name(name) and exclude_ground)]
    return None, candidates[:12]


def _resolve_ground(context: _Context) -> tuple[str | None, list[str]]:
    candidates = [name for name in context.known_nets if _is_ground_name(name)]
    if len(candidates) == 1:
        return candidates[0], []
    if len(candidates) > 1:
        return None, candidates
    configured = context.nets_with_role("ground")
    if len(configured) == 1:
        return configured[0], []
    return None, configured or candidates


def _extract_ref_or_issue(
    text: str,
    context: _Context,
    *,
    action_index: int,
    clause: str,
    allow_missing: bool = True,
) -> tuple[str | None, list[ParseIssue]]:
    refs = _extract_components(text, context)
    if not refs:
        hint_ref = str((context.hints or {}).get("target_component") or "").upper()
        if hint_ref and (not context.known_components or hint_ref in context.known_components):
            refs = [hint_ref]
    if len(refs) == 1:
        return refs[0], []
    if len(refs) > 1:
        return None, [
            ParseIssue(
                "AMBIGUOUS_TARGET_COMPONENT",
                f"同一句中出现多个元件/端口，请明确本次操作对象：{'、'.join(refs)}。",
                field="target_component",
                candidates=refs,
                action_index=action_index,
                clause=clause,
            )
        ]
    if not allow_missing:
        candidates = context.known_components or sorted(
            key for key in (context.board_profile.get("ports") or {}).keys()
        )
        return None, [
            ParseIssue(
                "MISSING_TARGET_COMPONENT",
                "请指定端口或元件位号，例如 J1。",
                field="target_component",
                candidates=candidates,
                action_index=action_index,
                clause=clause,
            )
        ]
    return None, []


def _extract_absolute_coordinates(text: str) -> dict[str, Any] | None:
    match = re.search(
        rf"(?:坐标|位置)?\s*[\(（]\s*(?:x\s*[=:：]\s*)?{_NUM}\s*{_UNIT}\s*[,，]\s*"
        rf"(?:y\s*[=:：]\s*)?{_NUM}\s*{_UNIT}\s*[\)）]",
        text,
        re.IGNORECASE,
    )
    if not match:
        return None
    first_unit = _standard_unit(match.group(2))
    second_unit = _standard_unit(match.group(4))
    if not first_unit or not second_unit:
        return None
    try:
        x_mm = parse_length_mm(f"{match.group(1)}{first_unit}", default_unit=first_unit)
        y_mm = parse_length_mm(f"{match.group(3)}{second_unit}", default_unit=second_unit)
    except ValueError:
        return None
    return {
        "mode": "absolute",
        "x_mm": round(x_mm, 6),
        "y_mm": round(y_mm, 6),
        "x_mil": round(mm_to_mil(x_mm), 6),
        "y_mil": round(mm_to_mil(y_mm), 6),
    }


def _extract_offset(text: str) -> dict[str, Any] | None:
    return _quantity(
        text,
        [
            rf"(?:偏移|平移|移动|距离|向板内|向板外|向右|向左|向上|向下|右侧|左侧|上方|下方)"
            rf"\s*(?:约|为|是|:)?\s*{_NUM}\s*{_UNIT}",
            rf"{_NUM}\s*{_UNIT}\s*(?:处|远|距离|的位置)",
        ],
    )


def _extract_diameter(text: str) -> dict[str, Any] | None:
    return _quantity(
        text,
        [
            rf"(?:直径|焊盘直径|探针直径)\s*(?:为|是|约|:)?\s*{_NUM}\s*{_UNIT}",
            rf"{_NUM}\s*{_UNIT}\s*(?:直径|的测试点|的焊盘)",
        ],
    )


def _extract_width_target(text: str) -> dict[str, Any] | None:
    return _quantity(
        text,
        [
            rf"(?:加宽到|加宽至|改到|改为|改成|调整到|调整成|变成|变为|到|为)\s*{_NUM}\s*{_UNIT}",
            rf"(?:线宽|走线宽度|宽度)\s*(?:为|是|:)?\s*{_NUM}\s*{_UNIT}",
        ],
    )


def _extract_width_expected(text: str) -> dict[str, Any] | None:
    return _quantity(
        text,
        [
            rf"(?:从|由)\s*{_NUM}\s*{_UNIT}\s*(?:改|变|调整|加宽|改宽|到|为|成)",
        ],
    )


def _extract_isolation_width(text: str) -> dict[str, Any] | None:
    return _quantity(
        text,
        [
            rf"(?:铜皮宽度|隔离宽度|铜皮|隔离|宽度)\s*(?:为|是|约|:)?\s*{_NUM}\s*{_UNIT}",
            rf"{_NUM}\s*{_UNIT}\s*(?:宽|宽度)",
        ],
    )


def _extract_priority(text: str) -> int | None:
    match = re.search(r"优先级\s*(?:为|是|:)?\s*(\d+)", text)
    return int(match.group(1)) if match else None


def _missing_question(
    field: str,
    message: str,
    *,
    action_index: int,
    clause: str,
    candidates: list[str] | None = None,
    code: str = "MISSING_PARAMETER",
) -> ParseIssue:
    return ParseIssue(
        code,
        message,
        field=field,
        candidates=candidates or [],
        action_index=action_index,
        clause=clause,
    )


class NaturalLanguageParser:
    """Strict, deterministic natural-language parser for fixture revisions.

    The parser never invents a missing network, component, coordinate, offset,
    diameter, layer or width.  It returns a ``needs_clarification`` result
    with explicit questions and candidate values instead.  Only the four
    supported fixture actions are accepted.
    """

    def __init__(self, *, prompt_guard: PromptGuard | None = None):
        self.prompt_guard = prompt_guard or PromptGuard()

    def parse(
        self,
        instruction: str,
        snapshot: DesignSnapshot | None = None,
        board_profile: dict[str, Any] | None = None,
        rules: dict[str, Any] | None = None,
        hints: dict[str, Any] | None = None,
    ) -> ParseResult:
        prompt = self.prompt_guard.check(instruction)
        if not prompt.ok:
            return ParseResult(
                status="rejected",
                instruction=instruction,
                prompt_check=prompt,
                questions=[
                    ParseIssue(
                        prompt.code or "PROMPT_REJECTED",
                        prompt.message,
                        field="instruction",
                    )
                ],
            )
        context = _context(instruction, snapshot, board_profile, rules, hints)
        clauses = split_clauses(prompt.normalized_text)
        if len(clauses) > self.prompt_guard.max_actions:
            return ParseResult(
                status="rejected",
                instruction=instruction,
                prompt_check=prompt,
                questions=[
                    ParseIssue(
                        "PROMPT_TOO_MANY_ACTIONS",
                        f"一次最多支持 {self.prompt_guard.max_actions} 个改版动作，"
                        f"当前识别到 {len(clauses)} 个，请拆分后提交。",
                        field="instruction",
                    )
                ],
            )
        actions: list[ParsedAction] = []
        questions: list[ParseIssue] = []
        warnings: list[str] = []
        for index, clause in enumerate(clauses):
            kind = _action_kind(clause)
            if kind is None:
                questions.append(
                    ParseIssue(
                        "UNSUPPORTED_CLAUSE",
                        f"无法识别这一段改版需求：“{clause}”。请改为测试点、走线宽度、隔离地铜皮或端口布局动作。",
                        action_index=index,
                        clause=clause,
                    )
                )
                continue
            try:
                action, action_questions = self._parse_action(kind, clause, index, context)
            except (TypeError, ValueError) as exc:
                questions.append(
                    ParseIssue(
                        "PARSE_ERROR",
                        f"解析“{clause}”时发现参数格式错误：{exc}",
                        action_index=index,
                        clause=clause,
                    )
                )
                continue
            actions.append(action)
            questions.extend(action_questions)
        if not actions and not questions:
            questions.append(ParseIssue("INTENT_UNSUPPORTED", "没有识别到可执行的改版动作。", field="instruction"))
        status = "ok" if not questions and all(action.status == "ready" for action in actions) else "needs_clarification"
        return ParseResult(
            status=status,
            instruction=instruction,
            prompt_check=prompt,
            actions=actions,
            questions=questions,
            warnings=warnings,
        )

    def _parse_action(
        self,
        kind: str,
        clause: str,
        action_index: int,
        context: _Context,
    ) -> tuple[ParsedAction, list[ParseIssue]]:
        if kind == "add_test_point":
            return self._parse_add_test_point(clause, action_index, context)
        if kind == "change_trace_width":
            return self._parse_change_trace_width(clause, action_index, context)
        if kind == "add_isolation_copper":
            return self._parse_add_isolation_copper(clause, action_index, context)
        if kind == "adjust_port_layout":
            return self._parse_adjust_port_layout(clause, action_index, context)
        raise IntentError(f"不支持的动作类型: {kind}")

    def _parse_add_test_point(
        self,
        clause: str,
        action_index: int,
        context: _Context,
    ) -> tuple[ParsedAction, list[ParseIssue]]:
        issues: list[ParseIssue] = []
        component, component_issues = _extract_ref_or_issue(
            clause,
            context,
            action_index=action_index,
            clause=clause,
        )
        issues.extend(component_issues)
        net, net_candidates = _resolve_net(clause, context)
        if not net and component:
            component_net, candidate_nets = _component_net(component, context)
            if component_net:
                net = component_net
            elif candidate_nets:
                issues.append(
                    _missing_question(
                        "target_net",
                        f"端口/元件 {component} 对应多个网络，请明确测试点目标网络：{'、'.join(candidate_nets)}。",
                        action_index=action_index,
                        clause=clause,
                        candidates=candidate_nets,
                        code="AMBIGUOUS_TARGET_NET",
                    )
                )
        if not net and not component_issues:
            issues.append(
                _missing_question(
                    "target_net",
                    "请指定测试点连接的网络，例如 GSM_TX；同时请给出端口/元件或明确坐标。",
                    action_index=action_index,
                    clause=clause,
                    candidates=net_candidates,
                )
            )
        coordinates = _extract_absolute_coordinates(clause)
        if coordinates:
            target_coordinates = coordinates
        else:
            if not component and not component_issues:
                issues.append(
                    _missing_question(
                        "target_component",
                        "请指定测试点相对定位的端口/元件，或给出绝对坐标，例如“(10 mm, 20 mm)”。",
                        action_index=action_index,
                        clause=clause,
                        candidates=list(context.known_components)[:12],
                    )
                )
            direction = _direction(clause)
            offset = _extract_offset(clause)
            if not offset:
                issues.append(
                    _missing_question(
                        "offset_mm",
                        f"请给出测试点相对 {component if component else '目标网络'} 的方向和距离，例如“右侧 4 mm”。",
                        action_index=action_index,
                        clause=clause,
                    )
                )
            elif offset.get("needs_unit"):
                issues.append(
                    _missing_question(
                        "offset_mm",
                        "测试点偏移量缺少单位，请补充 mm 或 mil。",
                        action_index=action_index,
                        clause=clause,
                    )
                )
            if direction in {None, "near"}:
                issues.append(
                    _missing_question(
                        "direction",
                        "请明确测试点相对目标的放置方向：右侧/左侧/上方/下方/板内/板外。",
                        action_index=action_index,
                        clause=clause,
                    )
                )
            target_coordinates = {
                "mode": "relative",
                "anchor": component,
                "direction": direction if direction != "near" else None,
                "offset_mm": offset.get("value_mm") if offset and not offset.get("needs_unit") else None,
            }
        diameter = _extract_diameter(clause)
        if not diameter:
            issues.append(
                _missing_question(
                    "diameter_mm",
                    "请给出测试点直径，例如“直径 2 mm”。",
                    action_index=action_index,
                    clause=clause,
                )
            )
        elif diameter.get("needs_unit"):
            issues.append(
                _missing_question("diameter_mm", "测试点直径缺少单位，请补充 mm 或 mil。", action_index=action_index, clause=clause)
            )
        layer = _layer_id(clause)
        if layer is None:
            issues.append(
                _missing_question(
                    "layer",
                    "请指定测试点图层：顶层或底层。",
                    action_index=action_index,
                    clause=clause,
                    candidates=_layer_candidates(context.snapshot),
                )
            )
        kind = "coupling" if re.search(r"耦合", clause) else ("probe" if re.search(r"探针", clause) else "generic")
        if re.search(r"不连接|无需连接|不接入", clause):
            connect: bool | None = False
        elif re.search(r"连接|接入|连到|相连", clause):
            connect = True
        else:
            connect = None
        parameters = {
            "test_point_kind": kind,
            "diameter_mm": diameter.get("value_mm") if diameter and not diameter.get("needs_unit") else None,
            "diameter_mil": round(mm_to_mil(diameter["value_mm"]), 6)
            if diameter and not diameter.get("needs_unit")
            else None,
            "layer": layer,
            "pad_type": "TEST",
            "connect": connect,
        }
        return (
            ParsedAction(
                action_type="add_test_point",
                target_net=net,
                target_component=component,
                target_coordinates=target_coordinates,
                parameters=parameters,
                source_text=clause,
                status="incomplete" if issues else "ready",
                missing_fields=_missing_fields(issues),
            ),
            issues,
        )

    def _parse_change_trace_width(
        self,
        clause: str,
        action_index: int,
        context: _Context,
    ) -> tuple[ParsedAction, list[ParseIssue]]:
        issues: list[ParseIssue] = []
        net, candidates = _resolve_net(clause, context)
        if not net:
            message = (
                "请明确要加宽的走线网络。候选网络：" + "、".join(candidates)
                if candidates
                else "请指定网络名，例如 GSM_TX。"
            )
            issues.append(
                _missing_question(
                    "target_net",
                    message,
                    action_index=action_index,
                    clause=clause,
                    candidates=candidates,
                    code="AMBIGUOUS_TARGET_NET" if candidates else "MISSING_PARAMETER",
                )
            )
        target = _extract_width_target(clause)
        if not target:
            issues.append(
                _missing_question(
                    "target_width",
                    "请给出目标线宽并带单位，例如“加宽到 0.7 mm”。",
                    action_index=action_index,
                    clause=clause,
                )
            )
        elif target.get("needs_unit"):
            issues.append(
                _missing_question(
                    "target_width",
                    "目标线宽缺少单位，请补充 mm 或 mil。",
                    action_index=action_index,
                    clause=clause,
                )
            )
        expected = _extract_width_expected(clause)
        layer = _layer_id(clause)
        if layer is None:
            issues.append(
                _missing_question(
                    "layer",
                    "请指定走线所在层：顶层或底层。",
                    action_index=action_index,
                    clause=clause,
                    candidates=_layer_candidates(context.snapshot),
                )
            )
        parameters = {
            "target_width_mm": target.get("value_mm") if target and not target.get("needs_unit") else None,
            "target_width_mil": round(mm_to_mil(target["value_mm"]), 6)
            if target and not target.get("needs_unit")
            else None,
            "expected_width_mm": expected.get("value_mm") if expected and not expected.get("needs_unit") else None,
            "expected_width_mil": round(mm_to_mil(expected["value_mm"]), 6)
            if expected and not expected.get("needs_unit")
            else None,
            "layer": layer,
        }
        return (
            ParsedAction(
                action_type="change_trace_width",
                target_net=net,
                target_component=None,
                target_coordinates=None,
                parameters=parameters,
                source_text=clause,
                status="incomplete" if issues else "ready",
                missing_fields=_missing_fields(issues),
            ),
            issues,
        )

    def _parse_add_isolation_copper(
        self,
        clause: str,
        action_index: int,
        context: _Context,
    ) -> tuple[ParsedAction, list[ParseIssue]]:
        issues: list[ParseIssue] = []
        exact_nets = [name for name in _extract_nets_exact(clause, context) if not _is_ground_name(name)]
        net_a: str | None = None
        net_b: str | None = None
        if len(exact_nets) >= 2:
            net_a, net_b = exact_nets[0], exact_nets[1]
            if len(exact_nets) > 2:
                issues.append(
                    _missing_question(
                        "net_a/net_b",
                        "检测到超过两条候选网络，请明确要隔离的两条网络：" + "、".join(exact_nets) + "。",
                        action_index=action_index,
                        clause=clause,
                        candidates=exact_nets,
                        code="AMBIGUOUS_TARGET_NET",
                    )
                )
        else:
            if len(exact_nets) == 1:
                net_a = exact_nets[0]
            issues.append(
                _missing_question(
                    "net_a/net_b",
                    "增加隔离地铜皮需要两条被隔离网络，请指定，例如“在 GSM_TX 和 VBAT 平行段之间”。",
                    action_index=action_index,
                    clause=clause,
                    candidates=[name for name in context.known_nets if not _is_ground_name(name)],
                )
            )
        ground_net, ground_candidates = _resolve_ground(context)
        if not ground_net:
            issues.append(
                _missing_question(
                    "ground_net",
                    "无法确定隔离铜皮使用的接地网络，请指定 GND/AGND 等。",
                    action_index=action_index,
                    clause=clause,
                    candidates=ground_candidates,
                )
            )
        width = _extract_isolation_width(clause)
        if not width:
            issues.append(
                _missing_question(
                    "width_mm",
                    "请给出隔离地铜皮宽度，例如“宽度 3 mm”。",
                    action_index=action_index,
                    clause=clause,
                )
            )
        elif width.get("needs_unit"):
            issues.append(
                _missing_question("width_mm", "隔离地铜皮宽度缺少单位，请补充 mm 或 mil。", action_index=action_index, clause=clause)
            )
        layer = _layer_id(clause)
        if layer is None:
            issues.append(
                _missing_question(
                    "layer",
                    "请指定隔离地铜皮层：顶层或底层。",
                    action_index=action_index,
                    clause=clause,
                    candidates=_layer_candidates(context.snapshot),
                )
            )
        priority = _extract_priority(clause)
        parameters = {
            "net_a": net_a,
            "net_b": net_b,
            "ground_net": ground_net,
            "width_mm": width.get("value_mm") if width and not width.get("needs_unit") else None,
            "width_mil": round(mm_to_mil(width["value_mm"]), 6)
            if width and not width.get("needs_unit")
            else None,
            "layer": layer,
            "priority": priority,
            "add_vias": bool(re.search(r"过孔|地孔|via", clause, re.IGNORECASE)),
        }
        coordinates = {"mode": "between_nets", "net_a": net_a, "net_b": net_b}
        return (
            ParsedAction(
                action_type="add_isolation_copper",
                target_net=ground_net,
                target_component=None,
                target_coordinates=coordinates,
                parameters=parameters,
                source_text=clause,
                status="incomplete" if issues else "ready",
                missing_fields=_missing_fields(issues),
            ),
            issues,
        )

    def _parse_adjust_port_layout(
        self,
        clause: str,
        action_index: int,
        context: _Context,
    ) -> tuple[ParsedAction, list[ParseIssue]]:
        issues: list[ParseIssue] = []
        component, component_issues = _extract_ref_or_issue(
            clause,
            context,
            action_index=action_index,
            clause=clause,
            allow_missing=False,
        )
        issues.extend(component_issues)
        net = _component_net(component, context)[0] if component else None
        direction = _direction(clause)
        offset = _extract_offset(clause)
        rotation_match = re.search(rf"旋转\s*{_NUM}\s*(?:度|deg|°)?", clause, re.IGNORECASE)
        rotation = float(rotation_match.group(1)) if rotation_match else 0.0
        if "逆时针" in clause or "counter" in clause.lower():
            rotation = -rotation
        if offset is None and abs(rotation) < 1e-9:
            issues.append(
                _missing_question(
                    "offset_mm",
                    "请给出平移距离或旋转角度，例如“向板内平移 2 mm”。",
                    action_index=action_index,
                    clause=clause,
                )
            )
        elif offset is not None and offset.get("needs_unit"):
            issues.append(
                _missing_question("offset_mm", "平移距离缺少单位，请补充 mm 或 mil。", action_index=action_index, clause=clause)
            )
        if offset is not None and direction in {None, "near"}:
            issues.append(
                _missing_question(
                    "direction",
                    "请明确平移方向：右侧/左侧/上方/下方/板内/板外。",
                    action_index=action_index,
                    clause=clause,
                )
            )
        offset_mm = offset.get("value_mm") if offset and not offset.get("needs_unit") else 0.0
        dx_mm = 0.0
        dy_mm = 0.0
        if direction == "right":
            dx_mm = float(offset_mm or 0.0)
        elif direction == "left":
            dx_mm = -float(offset_mm or 0.0)
        elif direction == "up":
            dy_mm = float(offset_mm or 0.0)
        elif direction == "down":
            dy_mm = -float(offset_mm or 0.0)
        coordinates = {
            "mode": "relative",
            "anchor": component,
            "direction": direction if direction != "near" else None,
            "offset_mm": offset_mm,
        }
        parameters = {
            "direction": direction if direction != "near" else None,
            "offset_mm": offset_mm,
            "dx_mm": dx_mm,
            "dy_mm": dy_mm,
            "rotation_deg": rotation,
        }
        return (
            ParsedAction(
                action_type="adjust_port_layout",
                target_net=net,
                target_component=component,
                target_coordinates=coordinates,
                parameters=parameters,
                source_text=clause,
                status="incomplete" if issues else "ready",
                missing_fields=_missing_fields(issues),
            ),
            issues,
        )


def _layer_candidates(snapshot: DesignSnapshot | None) -> list[str]:
    if not snapshot:
        return ["1: Top Layer", "2: Bottom Layer"]
    result: list[str] = []
    for layer in snapshot.layers:
        try:
            layer_id = int(layer.get("id"))
        except (TypeError, ValueError):
            continue
        if layer_id in {1, 2}:
            result.append(f"{layer_id}: {layer.get('name')}")
    return result or ["1: Top Layer", "2: Bottom Layer"]


def _missing_fields(issues: list[ParseIssue]) -> list[str]:
    fields: list[str] = []
    for issue in issues:
        if issue.field and issue.field not in fields:
            fields.append(issue.field)
    return fields


def parse_instruction(
    instruction: str,
    snapshot: DesignSnapshot | None = None,
    board_profile: dict[str, Any] | None = None,
    rules: dict[str, Any] | None = None,
) -> ParseResult:
    """Convenience function for callers that do not need a parser instance."""

    return NaturalLanguageParser().parse(
        instruction,
        snapshot=snapshot,
        board_profile=board_profile,
        rules=rules,
    )
