from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from .paths import is_frozen, runtime_root
from .settings import GuiSettings


LogCallback = Callable[[str], None]
ProgressCallback = Callable[[int, str], None]


def _decode_process_bytes(payload: bytes) -> str:
    """Decode one line of child-process output without assuming UTF-8.

    ``lceda-pro`` and some Windows Python builds write GBK or UTF-16 to the
    console.  Decoding every line as UTF-8 is what produced ``?`` characters
    in the GUI log panel; probing the real bytes keeps Chinese logs readable.
    """

    if not payload:
        return ""
    if payload[:2] in {b"\xff\xfe", b"\xfe\xff"}:
        for encoding in ("utf-16", "utf-16-le", "utf-16-be"):
            try:
                return payload.decode(encoding)
            except UnicodeDecodeError:
                continue
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return payload.decode(encoding)
        except UnicodeDecodeError:
            continue
    return payload.decode("utf-8", "replace")


class CliCancelledError(RuntimeError):
    """Raised when the user cancels a running CLI task."""


class CliError(RuntimeError):
    """A user-facing CLI failure with a stable error code."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "CLI_ERROR",
        details: dict[str, Any] | None = None,
        output: str = "",
        command: list[str] | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}
        self.output = output
        self.command = command or []

    def __str__(self) -> str:
        if self.code:
            return f"[{self.code}] {self.message}"
        return self.message


@dataclass
class CliResult:
    command: list[str]
    returncode: int
    output: str
    payload: dict[str, Any] | None
    duration_s: float


def extract_last_json_object(text: str) -> dict[str, Any] | None:
    """Return the last top-level JSON object found in mixed CLI output."""

    decoder = json.JSONDecoder()
    index = 0
    candidates: list[dict[str, Any]] = []
    length = len(text)
    while index < length:
        start = text.find("{", index)
        if start < 0:
            break
        try:
            value, consumed = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            index = start + 1
            continue
        if isinstance(value, dict):
            candidates.append(value)
        index = start + max(1, consumed)
    return candidates[-1] if candidates else None


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise CliError(
            f"CLI 未生成预期文件: {path}",
            code="CLI_OUTPUT_MISSING",
            details={"path": str(path)},
        ) from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(
            f"无法读取 CLI 输出文件: {path}",
            code="CLI_OUTPUT_INVALID",
            details={"path": str(path), "error": str(exc)},
        ) from exc
    if not isinstance(value, dict):
        raise CliError(
            f"CLI 输出文件不是 JSON 对象: {path}",
            code="CLI_OUTPUT_INVALID",
            details={"path": str(path)},
        )
    return value


class CliBridge:
    """Thin subprocess wrapper around ``python -m rf_fixture_agent``.

    This module deliberately contains no PCB parsing or rule logic.  Every
    engineering operation is delegated to the existing CLI; the GUI only
    prepares arguments, streams log lines and reads the JSON artifacts emitted
    by the CLI.
    """

    def __init__(
        self,
        project_root: str | Path | None = None,
        settings: GuiSettings | None = None,
        *,
        timeout_s: float = 30 * 60,
    ):
        self.root = Path(project_root).resolve() if project_root else runtime_root()
        self.settings = settings or GuiSettings()
        self.timeout_s = float(timeout_s)
        self._process: subprocess.Popen[bytes] | None = None
        self._cancel_event = threading.Event()

    # ------------------------------------------------------------------
    # Command and environment construction
    # ------------------------------------------------------------------
    def _cli_launcher(self) -> list[str]:
        """Return the command prefix used to start the core CLI.

        In development the current Python interpreter is used.  A frozen GUI
        build carries a sibling ``rf-fixture-agent-cli.exe`` so end users do
        not need a Python installation.
        """

        if is_frozen():
            executable_dir = Path(sys.executable).resolve().parent
            sibling = executable_dir / "rf-fixture-agent-cli.exe"
            if sibling.exists():
                return [str(sibling)]
            raise CliError(
                "打包目录缺少 CLI 组件 rf-fixture-agent-cli.exe",
                code="CLI_COMPONENT_MISSING",
                details={"expected": str(sibling)},
            )
        return [sys.executable, "-m", "rf_fixture_agent"]

    def _environment(self) -> dict[str, str]:
        environment = dict(os.environ)
        environment["PYTHONUTF8"] = "1"
        environment["PYTHONIOENCODING"] = "utf-8"
        if not is_frozen():
            source_path = str(self.root / "src")
            existing = environment.get("PYTHONPATH", "")
            environment["PYTHONPATH"] = (
                source_path + (os.pathsep + existing if existing else "")
            )
        if self.settings.lceda_pro_path.strip():
            executable = Path(self.settings.lceda_pro_path).expanduser()
            if not executable.exists():
                raise CliError(
                    "配置的 lceda-pro 路径不存在",
                    code="CLI_PATH_INVALID",
                    details={"path": str(executable)},
                )
            environment["RF_FIXTURE_AGENT_EDA_EXECUTABLE"] = str(executable.resolve())
            environment["PATH"] = (
                str(executable.resolve().parent)
                + os.pathsep
                + environment.get("PATH", "")
            )
        js_dir = self.effective_js_dir()
        if js_dir:
            environment["RF_FIXTURE_AGENT_JS_DIR"] = str(js_dir)
        environment["RF_FIXTURE_AGENT_LLM_ENABLED"] = (
            "1" if self.settings.llm_enabled else "0"
        )
        if self.settings.llm_base_url.strip():
            environment["RF_FIXTURE_AGENT_LLM_BASE_URL"] = (
                self.settings.llm_base_url.strip()
            )
        if self.settings.llm_model.strip():
            environment["RF_FIXTURE_AGENT_LLM_MODEL"] = self.settings.llm_model.strip()
        if self.settings.llm_timeout_s > 0:
            environment["RF_FIXTURE_AGENT_LLM_TIMEOUT_S"] = str(
                self.settings.llm_timeout_s
            )
        if self.settings.llm_api_key:
            environment["OPENAI_API_KEY"] = self.settings.llm_api_key
        return environment

    def effective_js_dir(self) -> Path:
        configured = self.settings.js_dir.strip()
        if configured:
            return Path(configured).expanduser().resolve()
        script_dir = (self.root / "scripts").resolve()
        if (script_dir / "extract_snapshot.js").is_file():
            return script_dir
        return (self.root / "js").resolve()

    def validate_environment(self) -> None:
        """Validate local paths before starting an expensive EDA process."""

        if self.settings.lceda_pro_path.strip():
            executable = Path(self.settings.lceda_pro_path).expanduser()
            if not executable.exists():
                raise CliError(
                    "配置的 lceda-pro 路径不存在",
                    code="CLI_PATH_INVALID",
                    details={"path": str(executable)},
                )
        js_dir = self.effective_js_dir()
        missing = [
            name
            for name in ("extract_snapshot.js", "apply_action.js")
            if not (js_dir / name).is_file()
        ]
        if missing:
            raise CliError(
                "桥接 JS 脚本目录不完整",
                code="JS_DIR_INVALID",
                details={"js_dir": str(js_dir), "missing": missing},
            )

    def _command(self, args: Iterable[str]) -> list[str]:
        return [*self._cli_launcher(), "--root", str(self.root), *map(str, args)]

    # ------------------------------------------------------------------
    # Process execution
    # ------------------------------------------------------------------
    def _start_process(self, command: list[str], environment: dict[str, str]) -> subprocess.Popen[bytes]:
        creationflags = 0
        if os.name == "nt":
            creationflags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return subprocess.Popen(
            command,
            cwd=str(self.root),
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=False,
            bufsize=0,
            creationflags=creationflags,
        )

    def _pump_output(
        self,
        process: subprocess.Popen[bytes],
        *,
        timeout_s: float,
        on_line: Callable[[str], None],
    ) -> tuple[int, bool]:
        """Read decoded lines from ``process`` until exit, timeout or cancel.

        The process is always terminated in the ``finally`` block so a
        cancelled or timed-out child never survives its worker thread.
        """

        line_queue: queue.Queue[str | None] = queue.Queue()

        def reader() -> None:
            assert process.stdout is not None
            pending = b""
            while True:
                chunk = process.stdout.readline()
                if not chunk:
                    break
                pending += chunk
                while b"\n" in pending:
                    raw, pending = pending.split(b"\n", 1)
                    line_queue.put(_decode_process_bytes(raw).rstrip("\r"))
            if pending:
                line_queue.put(_decode_process_bytes(pending).rstrip("\r"))
            line_queue.put(None)

        reader_thread = threading.Thread(target=reader, daemon=True)
        reader_thread.start()
        started_at = time.monotonic()
        timed_out = False
        try:
            while True:
                if self._cancel_event.is_set():
                    self._terminate_process(process)
                    raise CliCancelledError("用户已取消当前任务")
                elapsed = time.monotonic() - started_at
                if elapsed > timeout_s:
                    timed_out = True
                    self._terminate_process(process)
                    break
                try:
                    item = line_queue.get(timeout=0.2)
                except queue.Empty:
                    if process.poll() is not None and line_queue.empty():
                        break
                    continue
                if item is None:
                    break
                on_line(item)
            returncode = process.wait(timeout=5)
            return returncode, timed_out
        finally:
            if process.poll() is None:
                self._terminate_process(process)
            self._process = None

    def run(
        self,
        args: Iterable[str],
        *,
        timeout_s: float | None = None,
        log_callback: LogCallback | None = None,
    ) -> CliResult:
        """Run one CLI command and stream stdout/stderr line by line."""

        self.validate_environment()
        command = self._command(args)
        environment = self._environment()
        timeout_value = float(timeout_s or self.timeout_s)
        self._cancel_event.clear()
        started_at = time.monotonic()
        if log_callback:
            log_callback("[GUI] 启动 CLI: " + subprocess.list2cmdline(command))
        try:
            process = self._start_process(command, environment)
        except FileNotFoundError as exc:
            raise CliError(
                "找不到嘉立创 EDA CLI 或 Python 解释器",
                code="CLI_UNAVAILABLE",
                details={"command": command, "hint": "请在设置面板指定 lceda-pro 绝对路径。"},
            ) from exc
        except OSError as exc:
            raise CliError(
                "无法启动 CLI 子进程",
                code="CLI_UNAVAILABLE",
                details={"command": command, "error": str(exc)},
            ) from exc

        self._process = process
        output_lines: list[str] = []

        def collect(line: str) -> None:
            output_lines.append(line)
            if log_callback:
                log_callback(line)

        returncode, timed_out = self._pump_output(
            process,
            timeout_s=timeout_value,
            on_line=collect,
        )
        duration = time.monotonic() - started_at
        output = "\n".join(output_lines)
        if timed_out:
            raise CliError(
                f"CLI 执行超时（{timeout_value:.0f} 秒）",
                code="CLI_TIMEOUT",
                details={"command": command, "timeout_s": timeout_value},
                output=output,
                command=command,
            )
        payload = extract_last_json_object(output)
        return CliResult(
            command=command,
            returncode=returncode,
            output=output,
            payload=payload,
            duration_s=duration,
        )

    def run_ndjson(
        self,
        args: Iterable[str],
        *,
        on_event: Callable[[dict[str, Any]], None],
        log_callback: LogCallback | None = None,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """Run one CLI command that emits NDJSON events on stdout.

        JSON lines are parsed and forwarded to ``on_event`` as soon as they
        arrive, so ``ai-analyze`` streaming tokens reach the GUI in real time.
        Anything else is treated as a log line.
        """

        self.validate_environment()
        command = self._command(args)
        environment = self._environment()
        timeout_value = float(timeout_s or self.timeout_s)
        self._cancel_event.clear()
        started_at = time.monotonic()
        if log_callback:
            log_callback("[GUI] 启动 CLI: " + subprocess.list2cmdline(command))
        try:
            process = self._start_process(command, environment)
        except FileNotFoundError as exc:
            raise CliError(
                "找不到嘉立创 EDA CLI 或 Python 解释器",
                code="CLI_UNAVAILABLE",
                details={"command": command, "hint": "请在设置面板指定 lceda-pro 绝对路径。"},
            ) from exc
        except OSError as exc:
            raise CliError(
                "无法启动 CLI 子进程",
                code="CLI_UNAVAILABLE",
                details={"command": command, "error": str(exc)},
            ) from exc

        self._process = process
        events: list[dict[str, Any]] = []

        def handle_line(line: str) -> None:
            text = line.strip()
            if text.startswith("{"):
                try:
                    event = json.loads(text)
                except json.JSONDecodeError:
                    event = None
                if isinstance(event, dict):
                    events.append(event)
                    try:
                        on_event(event)
                    except Exception:
                        pass
                    return
            if log_callback:
                log_callback(line)

        returncode, timed_out = self._pump_output(
            process,
            timeout_s=timeout_value,
            on_line=handle_line,
        )
        duration = time.monotonic() - started_at
        if timed_out:
            raise CliError(
                f"CLI 执行超时（{timeout_value:.0f} 秒）",
                code="CLI_TIMEOUT",
                details={"command": command, "timeout_s": timeout_value},
                output="",
                command=command,
            )
        return {"returncode": returncode, "events": events, "duration_s": duration}

    @staticmethod
    def _terminate_process(process: subprocess.Popen[bytes]) -> None:
        if process.poll() is not None:
            return
        try:
            process.terminate()
            process.wait(timeout=3)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass

    def cancel(self) -> None:
        self._cancel_event.set()
        process = self._process
        if process is not None:
            self._terminate_process(process)

    def run_checked(
        self,
        args: Iterable[str],
        *,
        timeout_s: float | None = None,
        log_callback: LogCallback | None = None,
    ) -> dict[str, Any]:
        result = self.run(args, timeout_s=timeout_s, log_callback=log_callback)
        payload = result.payload
        error = (payload or {}).get("error")
        status = str((payload or {}).get("status") or "")
        if result.returncode != 0 or status in {"error", "failed", "demo_failed"}:
            if isinstance(error, dict):
                message = str(error.get("message") or "CLI 执行失败")
                code = str(error.get("code") or "CLI_FAILED")
                details = dict(error.get("details") or {})
            else:
                message = f"CLI 返回退出码 {result.returncode}"
                code = "CLI_FAILED"
                details = {}
            raise CliError(
                message,
                code=code,
                details=details,
                output=result.output,
                command=result.command,
            )
        if payload is None:
            raise CliError(
                "CLI 未返回可解析的 JSON 结果",
                code="CLI_OUTPUT_INVALID",
                details={"returncode": result.returncode},
                output=result.output,
                command=result.command,
            )
        return payload

    # ------------------------------------------------------------------
    # High-level operations used by the GUI
    # ------------------------------------------------------------------
    def doctor(self, *, log_callback: LogCallback | None = None) -> dict[str, Any]:
        return self.run_checked(["doctor"], timeout_s=120, log_callback=log_callback)

    def parse_project(
        self,
        project: str | Path,
        *,
        log_callback: LogCallback | None = None,
    ) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="rf-gui-parse-") as temporary:
            output_path = Path(temporary) / "snapshot.json"
            self.run_checked(
                ["parse", "--project", str(project), "--output", str(output_path)],
                timeout_s=15 * 60,
                log_callback=log_callback,
            )
            return _read_json(output_path)

    def risk_scan(
        self,
        project: str | Path,
        *,
        use_llm: bool = False,
        log_callback: LogCallback | None = None,
    ) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="rf-gui-risk-") as temporary:
            output_path = Path(temporary) / "risk_assessment.json"
            command = [
                "risk",
                "--project",
                str(project),
                "--output",
                str(output_path),
            ]
            if not use_llm:
                command.append("--no-llm")
            self.run_checked(
                command,
                timeout_s=15 * 60,
                log_callback=log_callback,
            )
            return _read_json(output_path)

    def preview_project(
        self,
        project: str | Path,
        *,
        log_callback: LogCallback | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        """Load project basics and run a read-only baseline risk scan."""

        if progress_callback:
            progress_callback(10, "读取工程结构与叠层")
        snapshot = self.parse_project(project, log_callback=log_callback)
        if progress_callback:
            progress_callback(55, "执行改版前风险预扫描")
        assessment = self.risk_scan(
            project,
            use_llm=self.settings.llm_enabled,
            log_callback=log_callback,
        )
        if progress_callback:
            progress_callback(100, "预扫描完成")
        return {"snapshot": snapshot, "assessment": assessment}

    def run_revision(
        self,
        project: str | Path,
        instruction: str,
        *,
        dry_run: bool = False,
        log_callback: LogCallback | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        """Run the full natural-language revision pipeline through the CLI."""

        if progress_callback:
            progress_callback(5, "启动改版流程")
        # Windows may rewrite non-ASCII argv through the active code page when
        # a child process is started programmatically.  A UTF-8 instruction
        # file is deterministic and also makes every GUI run auditable.
        with tempfile.TemporaryDirectory(prefix="rf-gui-instruction-") as temporary:
            instruction_path = Path(temporary) / "instruction.txt"
            instruction_path.write_text(instruction, encoding="utf-8")
            command = [
                "run",
                "--project",
                str(project),
                "--instruction-file",
                str(instruction_path),
            ]
            if dry_run:
                command.append("--dry-run")
            payload = self.run_checked(
                command,
                timeout_s=60 * 60,
                log_callback=log_callback,
            )
        if progress_callback:
            progress_callback(80, "读取 CLI 产物与回读校验结果")
        run_dir = Path(str(payload.get("run_dir") or ""))
        change_log: dict[str, Any] = {}
        manifest: dict[str, Any] = {}
        assessment: dict[str, Any] = {}
        if run_dir.is_dir():
            change_log_path = run_dir / "03_after" / "change_log.json"
            if change_log_path.is_file():
                change_log = _read_json(change_log_path)
            manifest_path = run_dir / "run_manifest.json"
            if manifest_path.is_file():
                manifest = _read_json(manifest_path)
            assessment_path = run_dir / "03_after" / "risk_assessment.json"
            if assessment_path.is_file():
                assessment = _read_json(assessment_path)
        if progress_callback:
            progress_callback(100, "改版流程完成")
        return {
            "result": payload,
            "change_log": change_log,
            "manifest": manifest,
            "assessment": assessment,
        }

    def ai_analyze(
        self,
        project: str | Path,
        *,
        question: str | None = None,
        previous_answer: str | None = None,
        on_event: Callable[[dict[str, Any]], None],
        log_callback: LogCallback | None = None,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """Stream one AI interpretation of the project as NDJSON events."""

        with tempfile.TemporaryDirectory(prefix="rf-gui-ai-") as temporary:
            arguments = ["ai-analyze", "--project", str(project)]
            if question and question.strip():
                question_path = Path(temporary) / "question.txt"
                question_path.write_text(question.strip(), encoding="utf-8")
                arguments.extend(["--question-file", str(question_path)])
            if previous_answer and previous_answer.strip():
                previous_path = Path(temporary) / "previous.txt"
                previous_path.write_text(previous_answer, encoding="utf-8")
                arguments.extend(["--previous-file", str(previous_path)])
            return self.run_ndjson(
                arguments,
                on_event=on_event,
                log_callback=log_callback,
                timeout_s=timeout_s or 30 * 60,
            )

    def ai_check(self, *, log_callback: LogCallback | None = None) -> dict[str, Any]:
        """Ask the core CLI to verify the configured model service."""

        result = self.run(["ai-check"], timeout_s=150, log_callback=log_callback)
        payload = result.payload or {}
        if result.returncode != 0 or payload.get("ok") is not True:
            message = str(
                payload.get("error") or f"模型连接测试失败（退出码 {result.returncode}）"
            )
            raise CliError(
                message,
                code=str(payload.get("code") or "LLM_CHECK_FAILED"),
                details=payload,
                output=result.output,
                command=result.command,
            )
        return payload

    def export_risk_csv(
        self,
        assessment: dict[str, Any],
        output_path: str | Path,
        *,
        log_callback: LogCallback | None = None,
    ) -> dict[str, Any]:
        """Export an existing assessment through the core CLI.

        The GUI deliberately does not format CSV itself: it hands the CLI
        artifact JSON to ``export-risk-csv`` so the core stays the only place
        that decides column order and encoding (UTF-8 BOM for Excel).
        """

        with tempfile.TemporaryDirectory(prefix="rf-gui-csv-") as temporary:
            risks_path = Path(temporary) / "risk_assessment.json"
            risks_path.write_text(
                json.dumps(assessment, ensure_ascii=False),
                encoding="utf-8",
            )
            return self.run_checked(
                [
                    "export-risk-csv",
                    "--risks",
                    str(risks_path),
                    "--output",
                    str(output_path),
                ],
                timeout_s=120,
                log_callback=log_callback,
            )
