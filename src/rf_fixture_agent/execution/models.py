from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class ExecutionOptions:
    """Runtime options for a revision execution."""

    work_root: str | Path | None = None
    output_dir: str | Path | None = None
    include_drc: bool = True
    max_actions: int = 8
    invoke_timeout_s: float | None = None
    overwrite_output: bool = False


@dataclass
class ActionExecutionRecord:
    """One action and the evidence produced after its save/readback cycle."""

    index: int
    action_type: str
    concrete_action: dict[str, Any]
    status: str
    before_hash: str | None = None
    after_hash: str | None = None
    response: dict[str, Any] = field(default_factory=dict)
    verification: dict[str, Any] = field(default_factory=dict)
    error: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "action_type": self.action_type,
            "concrete_action": self.concrete_action,
            "status": self.status,
            "before_hash": self.before_hash,
            "after_hash": self.after_hash,
            "response": self.response,
            "verification": self.verification,
            "error": self.error,
        }


@dataclass
class ExecutionResult:
    """Result returned by :class:`RevisionExecutor`."""

    status: str
    run_id: str
    run_dir: str
    source_project: str
    output_project: str | None = None
    actions: list[ActionExecutionRecord] = field(default_factory=list)
    verification: dict[str, Any] = field(default_factory=dict)
    error: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return self.status == "success"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "run_id": self.run_id,
            "run_dir": self.run_dir,
            "source_project": self.source_project,
            "output_project": self.output_project,
            "actions": [action.to_dict() for action in self.actions],
            "verification": self.verification,
            "error": self.error,
        }
