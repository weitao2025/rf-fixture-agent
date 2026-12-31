from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QThread, Signal

from .cli_bridge import CliBridge, CliCancelledError


WorkerOperation = Callable[[Callable[[str], None], Callable[[int, str], None]], Any]


class CliWorker(QThread):
    """Run one blocking CLI operation without blocking the Qt event loop."""

    log_line = Signal(str)
    succeeded = Signal(object)
    failed = Signal(object)
    progress = Signal(int, str)

    def __init__(self, bridge: CliBridge, operation: WorkerOperation, parent=None):
        super().__init__(parent)
        self._bridge = bridge
        self._operation = operation
        self._cancelled = False

    def run(self) -> None:  # noqa: D401 - QThread API
        try:
            self.progress.emit(3, "准备启动 CLI")
            result = self._operation(self.log_line.emit, self.progress.emit)
        except CliCancelledError as exc:
            self.failed.emit(exc)
            return
        except Exception as exc:  # convert to a signal-safe payload
            self.failed.emit(exc)
            return
        if self._cancelled:
            self.failed.emit(CliCancelledError("用户已取消当前任务"))
            return
        self.progress.emit(100, "完成")
        self.succeeded.emit(result)

    def cancel(self) -> None:
        self._cancelled = True
        self._bridge.cancel()


class AiStreamWorker(QThread):
    """Stream ``ai-analyze`` NDJSON events without blocking the UI thread."""

    event = Signal(object)
    succeeded = Signal(object)
    failed = Signal(object)

    def __init__(
        self,
        bridge: CliBridge,
        project: str,
        *,
        question: str | None = None,
        previous_answer: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self._bridge = bridge
        self._project = str(project)
        self._question = question
        self._previous_answer = previous_answer
        self._cancelled = False

    def run(self) -> None:  # noqa: D401 - QThread API
        try:
            result = self._bridge.ai_analyze(
                self._project,
                question=self._question,
                previous_answer=self._previous_answer,
                on_event=self.event.emit,
            )
        except Exception as exc:
            self.failed.emit(exc)
            return
        if self._cancelled:
            self.failed.emit(CliCancelledError("用户已取消当前 AI 分析"))
            return
        self.succeeded.emit(result)

    def cancel(self) -> None:
        self._cancelled = True
        self._bridge.cancel()
