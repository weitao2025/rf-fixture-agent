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
