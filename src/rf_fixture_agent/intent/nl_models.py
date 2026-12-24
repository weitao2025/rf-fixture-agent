from __future__ import annotations

from dataclasses import dataclass, field as dataclass_field
from typing import Any

from ..domain.models import ActionSpec, ChangePlan
from ..errors import IntentError


@dataclass
class PromptCheck:
    """Result of validating a raw natural-language instruction."""

    ok: bool
    code: str | None = None
    message: str = ""
    normalized_text: str = ""
    warnings: list[str] = dataclass_field(default_factory=list)
    checks: list[str] = dataclass_field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "code": self.code,
            "message": self.message,
            "warnings": list(self.warnings),
            "checks": list(self.checks),
        }


@dataclass
class ParseIssue:
    """A blocking question or rejection reason returned to the engineer."""

    code: str
    message: str
    field: str | None = None
    candidates: list[str] = dataclass_field(default_factory=list)
    action_index: int | None = None
    clause: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "field": self.field,
            "message": self.message,
            "candidates": list(self.candidates),
            "action_index": self.action_index,
            "clause": self.clause,
        }


@dataclass
class ParsedAction:
    """One structured action produced from one natural-language clause.

    ``target_net`` / ``target_component`` / ``target_coordinates`` are kept
    separate from ``parameters`` so the JSON is easy to audit.  A partially
    parsed action is retained with ``status="incomplete"`` and descriptive
    questions instead of silently filling defaults.
    """

    action_type: str
    target_net: str | None
    target_component: str | None
    target_coordinates: dict[str, Any] | None
    parameters: dict[str, Any] = dataclass_field(default_factory=dict)
    source_text: str = ""
    status: str = "ready"
    missing_fields: list[str] = dataclass_field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "action_type": self.action_type,
            "target_net": self.target_net,
            "target_component": self.target_component,
            "target_coordinates": self.target_coordinates,
            "parameters": self.parameters,
            "source_text": self.source_text,
            "status": self.status,
            "missing_fields": list(self.missing_fields),
        }

    def to_action_spec(self) -> ActionSpec:
        """Convert a complete parsed action into the executor's ActionSpec."""

        if self.status != "ready":
            raise IntentError(
                f"动作尚缺少必要参数: {', '.join(self.missing_fields) or '未知'}",
                details={"action": self.to_dict()},
            )
        if self.action_type == "add_test_point":
            coordinates = self.target_coordinates or {}
            params = {
                "net": self.target_net,
                "anchor": self.target_component or coordinates.get("anchor"),
                "direction": coordinates.get("direction"),
                "offset_mm": coordinates.get("offset_mm"),
                "x_mm": coordinates.get("x_mm"),
                "y_mm": coordinates.get("y_mm"),
                "diameter_mm": self.parameters.get("diameter_mm"),
                "layer": self.parameters.get("layer"),
                "pad_number": self.parameters.get("pad_number"),
                "pad_type": self.parameters.get("pad_type", "TEST"),
                "connect": self.parameters.get("connect"),
            }
            return ActionSpec("add_test_point", params)
        if self.action_type == "change_trace_width":
            return ActionSpec(
                "change_trace_width",
                {
                    "net": self.target_net,
                    "layer": self.parameters.get("layer"),
                    "expected_width_mil": self.parameters.get("expected_width_mil"),
                    "target_width_mil": self.parameters.get("target_width_mil"),
                },
            )
        if self.action_type == "add_isolation_copper":
            return ActionSpec(
                "add_isolation_copper",
                {
                    "net_a": self.parameters.get("net_a"),
                    "net_b": self.parameters.get("net_b"),
                    "ground_net": self.parameters.get("ground_net"),
                    "width_mm": self.parameters.get("width_mm"),
                    "layer": self.parameters.get("layer"),
                    "priority": self.parameters.get("priority"),
                    "add_vias": self.parameters.get("add_vias", False),
                },
            )
        if self.action_type == "adjust_port_layout":
            return ActionSpec(
                "adjust_port_layout",
                {
                    "target": self.target_component,
                    "direction": self.parameters.get("direction"),
                    "offset_mm": self.parameters.get("offset_mm", 0.0),
                    "dx_mm": self.parameters.get("dx_mm", 0.0),
                    "dy_mm": self.parameters.get("dy_mm", 0.0),
                    "rotation_deg": self.parameters.get("rotation_deg", 0.0),
                },
            )
        raise IntentError(f"不支持的动作类型: {self.action_type}")


@dataclass
class ParseResult:
    """Structured result returned by :class:`NaturalLanguageParser`."""

    status: str
    instruction: str
    prompt_check: PromptCheck
    actions: list[ParsedAction] = dataclass_field(default_factory=list)
    questions: list[ParseIssue] = dataclass_field(default_factory=list)
    warnings: list[str] = dataclass_field(default_factory=list)
    llm_hints: dict[str, Any] = dataclass_field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "instruction": self.instruction,
            "prompt_check": self.prompt_check.to_dict(),
            "actions": [action.to_dict() for action in self.actions],
            "questions": [question.to_dict() for question in self.questions],
            "warnings": list(self.warnings),
            "llm_hints": dict(self.llm_hints),
        }

    def to_change_plan(self) -> ChangePlan:
        if self.status != "ok":
            raise IntentError(
                "指令尚不完整，不能执行改版",
                details={"status": self.status, "questions": [q.to_dict() for q in self.questions]},
            )
        return ChangePlan(
            instruction=self.instruction,
            actions=[action.to_action_spec() for action in self.actions],
        )
