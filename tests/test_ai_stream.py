from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from rf_fixture_agent.assess.ai_stream import (
    build_review_messages,
    check_model,
    iter_sse_deltas,
    llm_ready,
    review_events,
)
from rf_fixture_agent.assess.risk_assessor import RiskAssessor


class _FakeResponse:
    def __init__(self, lines: list[str]):
        self._lines = lines

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def __iter__(self):
        for line in self._lines:
            yield line.encode("utf-8")


class _ModelServer:
    """Local OpenAI-compatible endpoint used to exercise real HTTP/SSE."""

    def __init__(self, *, status: int = 200, chunks: list[str] | None = None, error: str | None = None):
        self.status = status
        self.chunks = chunks if chunks is not None else ["风险", "解读", "完成"]
        self.error = error
        self.requests: list[dict[str, Any]] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # keep test output clean
                return

            def do_POST(self) -> None:  # noqa: N802 - stdlib naming
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                body = json.loads(raw.decode("utf-8"))
                owner.requests.append(
                    {
                        "path": self.path,
                        "authorization": self.headers.get("Authorization"),
                        "body": body,
                    }
                )
                if owner.status != 200:
                    payload = json.dumps(
                        {"error": {"message": owner.error or "invalid api key"}}
                    ).encode("utf-8")
                    self.send_response(owner.status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                if body.get("stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    for chunk in owner.chunks:
                        line = "data: " + json.dumps(
                            {"choices": [{"delta": {"content": chunk}}]},
                            ensure_ascii=False,
                        )
                        self.wfile.write((line + "\n\n").encode("utf-8"))
                        self.wfile.flush()
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    return
                payload = json.dumps(
                    {"choices": [{"message": {"content": "pong"}}]},
                    ensure_ascii=False,
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def _configure_llm(config, base_url: str, *, env: str = "TEST_AI_KEY") -> dict[str, Any]:
    llm = {
        "enabled": True,
        "base_url": base_url,
        "model": "test-model",
        "api_key_env": env,
        "timeout_s": 5,
    }
    config.llm.update(llm)
    return llm


def test_llm_ready_requires_enabled_and_key_or_local(monkeypatch):
    monkeypatch.delenv("TEST_MISSING_KEY", raising=False)
    ready, reason = llm_ready({"enabled": False})
    assert ready is False and "未启用" in reason

    ready, reason = llm_ready(
        {
            "enabled": True,
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key_env": "TEST_MISSING_KEY",
        }
    )
    assert ready is False and "API Key" in reason

    ready, _ = llm_ready(
        {
            "enabled": True,
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "qwen2.5:7b",
            "api_key_env": "TEST_MISSING_KEY",
        }
    )
    assert ready is True

    monkeypatch.setenv("TEST_MISSING_KEY", "secret")
    ready, _ = llm_ready(
        {
            "enabled": True,
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key_env": "TEST_MISSING_KEY",
        }
    )
    assert ready is True


def test_iter_sse_deltas_supports_sse_and_plain_json():
    sse = [
        'data: {"choices":[{"delta":{"content":"A"}}]}',
        "",
        'data: {"choices":[{"delta":{"content":"B"}}]}',
        "data: [DONE]",
    ]
    assert "".join(iter_sse_deltas(_FakeResponse(sse))) == "AB"

    plain = [json.dumps({"choices": [{"message": {"content": "一次性回复"}}]}, ensure_ascii=False)]
    assert "".join(iter_sse_deltas(_FakeResponse(plain))) == "一次性回复"

    error = ['data: {"error":{"message":"quota exceeded"}}']
    with pytest.raises(RuntimeError, match="quota exceeded"):
        list(iter_sse_deltas(_FakeResponse(error)))


def test_build_review_messages_includes_followup_context(snapshot, config):
    messages = build_review_messages(
        snapshot,
        [],
        {"rule_count": 11, "finding_count": 0},
        config,
        question="RF_TX 的风险怎么改？",
        previous_answer="上一轮结论",
    )
    assert messages[0]["role"] == "system"
    assert "固定规则结果是主评估" in messages[0]["content"]
    assert "RF_TX 的风险怎么改？" in messages[1]["content"]
    assert "上一轮结论" in messages[1]["content"]


def test_review_events_streams_from_local_openai_compatible_server(
    snapshot, config, monkeypatch
):
    monkeypatch.setenv("TEST_AI_KEY", "secret")
    server = _ModelServer(chunks=["## 总体判断\n", "风险可控", "\n需复核"])
    try:
        _configure_llm(config, server.base_url)
        assessor = RiskAssessor(config)
        evaluation = assessor.evaluate_rules(snapshot)
        assessment = assessor.assess(snapshot, use_llm=False, evaluation=evaluation)
        events = list(
            review_events(
                snapshot,
                evaluation["findings"],
                assessment.summary,
                config,
                question="哪些风险优先处理？",
            )
        )
    finally:
        server.close()

    kinds = [event["event"] for event in events]
    assert kinds[0] == "meta"
    assert kinds[-1] == "done"
    assert kinds.count("delta") == 3
    text = "".join(event["text"] for event in events if event["event"] == "delta")
    assert text == "## 总体判断\n风险可控\n需复核"
    assert events[-1]["text"] == text
    assert events[-1]["model"] == "test-model"

    assert len(server.requests) == 1
    request = server.requests[0]
    assert request["path"] == "/v1/chat/completions"
    assert request["authorization"] == "Bearer secret"
    assert request["body"]["stream"] is True
    assert request["body"]["model"] == "test-model"
    assert "哪些风险优先处理？" in request["body"]["messages"][1]["content"]


def test_review_events_reports_unconfigured_llm(snapshot, config):
    config.llm["enabled"] = False
    events = list(review_events(snapshot, [], {}, config))
    assert events == [
        {
            "event": "error",
            "code": "LLM_NOT_CONFIGURED",
            "message": events[0]["message"],
        }
    ]
    assert "未启用" in events[0]["message"]


def test_review_events_maps_http_error_to_friendly_message(snapshot, config, monkeypatch):
    monkeypatch.setenv("TEST_AI_KEY", "bad-key")
    server = _ModelServer(status=401, error="Invalid API key")
    try:
        _configure_llm(config, server.base_url)
        events = list(review_events(snapshot, [], {}, config))
    finally:
        server.close()
    assert events[0]["event"] == "meta"
    errors = [event for event in events if event["event"] == "error"]
    assert len(errors) == 1
    assert errors[0]["code"] == "LLM_REQUEST_FAILED"
    assert "HTTP 401" in errors[0]["message"]
    assert "Invalid API key" in errors[0]["message"]
    assert not any(event["event"] == "done" for event in events)


def test_review_events_allows_local_server_without_api_key(snapshot, config, monkeypatch):
    monkeypatch.delenv("TEST_AI_KEY", raising=False)
    server = _ModelServer(chunks=["本地模型", "回复"])
    try:
        _configure_llm(config, server.base_url)
        events = list(review_events(snapshot, [], {}, config))
    finally:
        server.close()
    text = "".join(event["text"] for event in events if event["event"] == "delta")
    assert text == "本地模型回复"
    assert server.requests[0]["authorization"] is None


def test_check_model_success_and_failure(monkeypatch):
    monkeypatch.setenv("TEST_AI_KEY", "secret")
    server = _ModelServer()
    try:
        result = check_model(
            {
                "enabled": True,
                "base_url": server.base_url,
                "model": "test-model",
                "api_key_env": "TEST_AI_KEY",
                "timeout_s": 5,
            }
        )
        assert result["ok"] is True
        assert result["reply"] == "pong"
        assert result["model"] == "test-model"
    finally:
        server.close()

    bad = _ModelServer(status=401, error="Invalid API key")
    try:
        result = check_model(
            {
                "enabled": True,
                "base_url": bad.base_url,
                "model": "test-model",
                "api_key_env": "TEST_AI_KEY",
                "timeout_s": 5,
            }
        )
    finally:
        bad.close()
    assert result["ok"] is False
    assert "HTTP 401" in result["error"]


def test_gui_run_ndjson_forwards_events_and_logs(tmp_path, monkeypatch):
    from rf_fixture_gui.cli_bridge import CliBridge
    from rf_fixture_gui.settings import GuiSettings

    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ("extract_snapshot.js", "apply_action.js"):
        (scripts / name).write_text("", encoding="utf-8")
    bridge = CliBridge(tmp_path, GuiSettings(js_dir=str(scripts)))
    script = (
        "import json,sys\n"
        "print(json.dumps({'event':'stage','stage':'ai_review','progress':70}), flush=True)\n"
        "print(json.dumps({'event':'delta','text':'你好'}, ensure_ascii=False), flush=True)\n"
        "print('plain log line', flush=True)\n"
        "print(json.dumps({'event':'done','status':'ok','text':'你好'}, ensure_ascii=False), flush=True)\n"
    )
    monkeypatch.setattr(
        bridge,
        "_command",
        lambda args: [sys.executable, "-X", "utf8", "-c", script],
    )
    events: list[dict[str, Any]] = []
    logs: list[str] = []
    result = bridge.run_ndjson(
        ["ai-analyze"],
        on_event=events.append,
        log_callback=logs.append,
        timeout_s=30,
    )
    assert result["returncode"] == 0
    assert [event["event"] for event in events] == ["stage", "delta", "done"]
    assert events[1]["text"] == "你好"
    assert any("plain log line" in line for line in logs)


def test_main_window_handles_ai_stream_events(tmp_path: Path):
    pytest.importorskip("PySide6")
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from rf_fixture_gui.main import MainWindow
    from rf_fixture_gui.settings import GuiSettings

    application = QApplication.instance() or QApplication([])
    window = MainWindow(
        tmp_path,
        GuiSettings(
            llm_enabled=True,
            llm_model="demo-model",
            llm_base_url="http://127.0.0.1:11434/v1",
        ),
    )
    try:
        window._on_ai_event(
            {"event": "stage", "stage": "rule_scan", "message": "运行固定规则筛查", "progress": 50}
        )
        assert window.ai_progress_bar.value() == 50
        assert "固定规则" in window.ai_stage_label.text()

        window._on_ai_event(
            {"event": "meta", "model": "demo-model", "findings": 3, "highest_severity": "HIGH"}
        )
        assert "demo-model" in window.ai_model_label.text()
        assert "3" in window.ai_model_label.text()

        window._on_ai_event({"event": "delta", "text": "风险"})
        window._on_ai_event({"event": "delta", "text": "解读"})
        assert "风险解读" in window.ai_view.toPlainText()

        window._on_ai_event({"event": "done", "text": "风险解读", "model": "demo-model"})
        assert window.ai_progress_bar.value() == 100
        assert window.ai_last_answer == "风险解读"
        assert "完成" in window.ai_stage_label.text()

        window.ai_view.clear()
        window._on_ai_event(
            {"event": "error", "code": "LLM_REQUEST_FAILED", "message": "模型请求超时"}
        )
        assert "模型请求超时" in window.ai_view.toPlainText()
        assert window._ai_error_message == "模型请求超时"
        assert window._ai_error_code == "LLM_REQUEST_FAILED"
    finally:
        window.close()
        application.processEvents()


def test_gui_llm_presets_shipped(project_root: Path):
    from rf_fixture_gui.settings import load_llm_presets

    presets = load_llm_presets(project_root)
    ids = {preset["id"] for preset in presets}
    assert {"deepseek", "qwen", "openai", "ollama", "custom"} <= ids
    ollama = next(preset for preset in presets if preset["id"] == "ollama")
    assert ollama["requires_api_key"] is False
    assert "127.0.0.1" in ollama["base_url"]


def test_settings_dialog_preset_populates_fields(project_root: Path):
    pytest.importorskip("PySide6")
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from rf_fixture_gui.dialogs import SettingsDialog
    from rf_fixture_gui.settings import GuiSettings

    application = QApplication.instance() or QApplication([])
    dialog = SettingsDialog(GuiSettings(), project_root)
    try:
        index = next(
            i for i, preset in enumerate(dialog._presets) if preset.get("id") == "deepseek"
        )
        dialog.preset_combo.setCurrentIndex(index)
        assert dialog.base_url_edit.text() == "https://api.deepseek.com/v1"
        assert dialog.model_edit.text() == "deepseek-chat"
        assert dialog.settings().llm_preset == "deepseek"

        ollama_index = next(
            i for i, preset in enumerate(dialog._presets) if preset.get("id") == "ollama"
        )
        dialog.preset_combo.setCurrentIndex(ollama_index)
        assert dialog.model_edit.text() == "qwen2.5:7b"
        assert "无需 API Key" in dialog.preset_note.text()
    finally:
        dialog.close()
        application.processEvents()
