from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..errors import CliCommandError, CliUnavailableError
from ..utils.process import terminate_process_tree
from ..utils.textio import decode_cli_bytes


def _extract_json(text: str) -> dict[str, Any]:
    """Parse the JSON envelope emitted by lceda-pro.

    Some CLI commands may print warnings before the envelope. The CLI always
    ends with one JSON object, so prefer the last complete line first and
    fall back to the outermost brace pair.
    """

    stripped = text.strip()
    if not stripped:
        raise CliCommandError("CLI 没有返回内容")
    try:
        value = json.loads(stripped)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    for line in reversed(stripped.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                value = json.loads(line)
                if isinstance(value, dict):
                    return value
            except json.JSONDecodeError:
                continue
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start >= 0 and end > start:
        try:
            value = json.loads(stripped[start : end + 1])
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass
    raise CliCommandError("CLI 返回无法解析为 JSON", details={"stdout": text[:2000]})


@dataclass
class SessionInfo:
    session_id: str
    path: str
    headless: bool
    raw: dict[str, Any]


class LcedaCli:
    """Small, testable wrapper around the external lceda-pro CLI."""

    def __init__(
        self,
        executable: str = "lceda-pro",
        *,
        open_timeout_ms: int = 120000,
        invoke_timeout_ms: int = 120000,
        default_headless: bool = True,
    ):
        self.executable = executable
        self.open_timeout_ms = int(open_timeout_ms)
        self.invoke_timeout_ms = int(invoke_timeout_ms)
        self.default_headless = bool(default_headless)
        self._resolved = self._resolve_executable(executable)
        self._doctor_cache: dict[str, Any] | None = None

    @staticmethod
    def _resolve_executable(executable: str) -> str:
        candidate = Path(executable).expanduser()
        # An explicit path (absolute, relative with separators, or .exe name)
        # must never silently resolve to the developer's local installation.
        looks_explicit = (
            candidate.is_absolute()
            or os.sep in executable
            or (os.altsep is not None and os.altsep in executable)
            or candidate.suffix.lower() in {".exe", ".bat", ".cmd"}
        )
        if looks_explicit:
            if candidate.exists():
                return str(candidate.resolve())
            raise CliUnavailableError(
                f"指定的嘉立创 EDA CLI 不存在: {executable}",
                details={"hint": "检查 app.yaml 的 eda.executable 或 GUI 设置中的路径"},
            )
        if candidate.exists():
            return str(candidate.resolve())
        found = shutil.which(executable)
        if found:
            return found
        if not looks_explicit:
            # A bare command name (for example the default ``lceda-pro``) is
            # returned unchanged: construction stays cheap, and a missing
            # installation surfaces as CLI_UNAVAILABLE when a command is
            # actually executed instead of silently resolving to a developer's
            # machine-specific absolute path.
            return executable
        raise CliUnavailableError(
            f"找不到嘉立创 EDA CLI: {executable}",
            details={"hint": "请把 lceda-pro 加入 PATH，或设置 app.yaml 的 eda.executable"},
        )

    def run(self, args: list[str], *, timeout_s: float | None = None) -> dict[str, Any]:
        command = [self._resolved, *args]
        timeout_value = float(timeout_s or (self.invoke_timeout_ms / 1000.0))
        creationflags = 0
        if os.name == "nt":
            creationflags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=False,
                creationflags=creationflags,
                start_new_session=os.name != "nt",
            )
        except OSError as exc:
            raise CliUnavailableError(
                f"无法启动嘉立创 EDA CLI: {self._resolved}",
                details={"command": command, "error": str(exc)},
            ) from exc
        try:
            stdout_bytes, stderr_bytes = process.communicate(timeout=timeout_value)
        except subprocess.TimeoutExpired as exc:
            terminate_process_tree(process)
            try:
                process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            raise CliCommandError(
                "CLI 调用超时",
                details={"command": command, "timeout_s": timeout_value},
            ) from exc
        stdout, stdout_encoding = decode_cli_bytes(stdout_bytes)
        stderr, stderr_encoding = decode_cli_bytes(stderr_bytes)
        if process.returncode != 0:
            raise CliCommandError(
                f"CLI 返回非零退出码: {process.returncode}",
                details={
                    "command": command,
                    "exit_code": process.returncode,
                    "stdout": stdout[-2000:],
                    "stderr": stderr[-2000:],
                    "stdout_encoding": stdout_encoding,
                    "stderr_encoding": stderr_encoding,
                },
            )
        parsed = _extract_json(stdout + ("\n" + stderr if stderr.strip() else ""))
        if not parsed.get("ok", False):
            raise CliCommandError(
                "CLI 返回业务失败",
                details={
                    "command": command,
                    "exit_code": process.returncode,
                    "response": parsed,
                    "stderr": stderr[-2000:],
                    "stdout_encoding": stdout_encoding,
                    "stderr_encoding": stderr_encoding,
                },
            )
        return parsed

    def doctor(self) -> dict[str, Any]:
        return self.run(["doctor"])

    def doctor_info(self) -> dict[str, Any]:
        """Return (and cache) the bridge identity reported by ``doctor``."""

        if self._doctor_cache is None:
            response = self.doctor()
            self._doctor_cache = dict(response.get("value") or {})
        return self._doctor_cache

    def open_project(self, project_file: str | Path, *, headless: bool | None = None) -> SessionInfo:
        path = Path(project_file).resolve()
        headless_value = self.default_headless if headless is None else headless
        response = self.run(
            ["open", "--path", str(path), "--headless", "true" if headless_value else "false"],
            timeout_s=self.open_timeout_ms / 1000.0,
        )
        value = response.get("value") or {}
        session_id = value.get("sessionId")
        if not session_id:
            raise CliCommandError("CLI open 未返回 sessionId", details={"response": response})
        return SessionInfo(
            session_id=str(session_id),
            path=str(value.get("path", path)),
            headless=bool(value.get("headless", headless_value)),
            raw=response,
        )

    def invoke(
        self,
        session_id: str,
        code_file: str | Path | None = None,
        *,
        code: str | None = None,
        args: dict[str, Any] | None = None,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        if not code_file and not code:
            raise ValueError("invoke 需要 code_file 或 code")
        command = ["invoke", "--session", str(session_id)]
        if code_file:
            command.extend(["--code-file", str(Path(code_file).resolve()).replace("\\", "/")])
        else:
            command.extend(["--code", str(code)])
        if args is not None:
            command.extend(["--args", json.dumps(args, ensure_ascii=False, separators=(",", ":"))])
        budget_ms = int(round((timeout_s or (self.invoke_timeout_ms / 1000.0)) * 1000))
        command.extend(["--timeout", str(max(1, budget_ms))])
        return self.run(command, timeout_s=timeout_s or self.invoke_timeout_ms / 1000.0)

    def close_session(
        self,
        session_id: str,
        *,
        destroy: bool = True,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        return self.run(
            [
                "session",
                "close",
                "--session",
                str(session_id),
                "--destroy",
                "true" if destroy else "false",
            ],
            timeout_s=timeout_s,
        )

    def abort_session(self, session_id: str, *, timeout_s: float = 15.0) -> dict[str, Any]:
        """Best-effort abort for a session whose close call failed or hung."""

        return self.run(
            ["session", "abort", "--session", str(session_id)],
            timeout_s=timeout_s,
        )

    def validate_file(self, file_path: str | Path, *, lenient: bool = False, max_problems: int = 100) -> dict[str, Any]:
        command = ["format", "validate", "--file", str(Path(file_path).resolve()).replace("\\", "/"), "--max-problems", str(max_problems)]
        if lenient:
            command.extend(["--lenient", "true"])
        return self.run(command)

    def list_sessions(self) -> list[dict[str, Any]]:
        response = self.run(["session", "list"])
        return list((response.get("value") or []))

    @property
    def executable_path(self) -> str:
        return self._resolved
