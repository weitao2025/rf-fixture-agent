"""Structured action execution and readback verification."""

from .executor import RevisionExecutor, coerce_actions
from .models import ActionExecutionRecord, ExecutionOptions, ExecutionResult
from .verifier import verify_action_effect

__all__ = [
    "ActionExecutionRecord",
    "ExecutionOptions",
    "ExecutionResult",
    "RevisionExecutor",
    "coerce_actions",
    "verify_action_effect",
]
