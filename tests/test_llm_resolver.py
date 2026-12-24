from __future__ import annotations

import json
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from rf_fixture_agent.intent import llm_resolver
from rf_fixture_agent.intent.nl_parser import NaturalLanguageParser


class _FakeResponse:
    def __init__(self, content: str):
        self._content = content

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self) -> bytes:
        return self._content.encode("utf-8")


def _llm_config(
    *, enabled: bool = True, base_url: str = "https://api.example.test/v1"
) -> dict:
    return {
        "enabled": enabled,
        "base_url": base_url,
        "model": "test-model",
        "api_key_env": "TEST_INTENT_API_KEY",
        "timeout_s": 5,
    }


def _respond(monkeypatch, payload: dict) -> None:
    content = json.dumps(payload, ensure_ascii=False)
    monkeypatch.setattr(
        llm_resolver.urllib.request,
        "urlopen",
        lambda request, timeout=60: _FakeResponse(
            json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False)
        ),
    )


def test_candidate_values_only_include_real_snapshot_and_profile(snapshot, config):
    candidates = llm_resolver.candidate_values(snapshot, config.board_profile)
    assert {"GSM_TX", "PA_OUT", "HARM_MEAS", "VBAT", "GND"} <= set(candidates["nets"])
    assert "NOT_A_NET" not in candidates["nets"]
    assert {"J1", "J2", "TP1", "TP2"} <= set(candidates["components"])


def test_llm_disabled_returns_no_hints(snapshot, config):
    result = llm_resolver.resolve_intent_hints(
        "把射频走线加宽到 0.7 mm", snapshot, config.board_profile, _llm_config(enabled=False)
    )
    assert result["enabled"] is False
    assert result["hints"] == {}
    assert "未启用" in result["error"]
    assert "不生成坐标" in result["disclaimer"]


def test_llm_missing_key_is_non_blocking(snapshot, config, monkeypatch):
    monkeypatch.delenv("TEST_INTENT_API_KEY", raising=False)
    result = llm_resolver.resolve_intent_hints(
        "把射频走线加宽到 0.7 mm", snapshot, config.board_profile, _llm_config()
    )
    assert result["enabled"] is False
    assert result["hints"] == {}
    assert "API Key" in result["error"]


def test_llm_hint_accepts_only_real_candidates(snapshot, config, monkeypatch):
    monkeypatch.setenv("TEST_INTENT_API_KEY", "secret")
    _respond(
        monkeypatch,
        {
            "target_net": "PA_OUT",
            "target_component": "J1",
            "confidence": "B",
            "evidence": "指令提到射频主通道",
        },
    )
    result = llm_resolver.resolve_intent_hints(
        "把射频走线加宽到 0.7 mm", snapshot, config.board_profile, _llm_config()
    )
    assert result["enabled"] is True
    assert result["hints"] == {"target_net": "PA_OUT", "target_component": "J1"}
    assert result["confidence"] == "B"
    assert result["evidence"]


def test_llm_hallucinated_values_are_discarded(snapshot, config, monkeypatch):
    monkeypatch.setenv("TEST_INTENT_API_KEY", "secret")
    _respond(
        monkeypatch,
        {"target_net": "NOT_A_NET", "target_component": "U99", "confidence": "A"},
    )
    result = llm_resolver.resolve_intent_hints(
        "把射频走线加宽到 0.7 mm", snapshot, config.board_profile, _llm_config()
    )
    assert result["hints"] == {}


def test_llm_is_skipped_for_multi_action_instruction(snapshot, config, monkeypatch):
    monkeypatch.setenv("TEST_INTENT_API_KEY", "secret")
    _respond(monkeypatch, {"target_net": "PA_OUT"})
    result = llm_resolver.resolve_intent_hints(
        "把 GSM_TX 顶层走线加宽到 0.7 mm;将 J1 向板内平移 2 mm",
        snapshot,
        config.board_profile,
        _llm_config(),
    )
    assert result["hints"] == {}
    assert "多动作" in result["error"]


def test_llm_failure_falls_back_to_deterministic_parse(snapshot, config, monkeypatch):
    monkeypatch.setenv("TEST_INTENT_API_KEY", "secret")

    def _boom(request, timeout=60):
        raise urllib.error.URLError("network down")

    monkeypatch.setattr(llm_resolver.urllib.request, "urlopen", _boom)
    result = llm_resolver.resolve_intent_hints(
        "把射频走线加宽到 0.7 mm", snapshot, config.board_profile, _llm_config()
    )
    assert result["hints"] == {}
    assert "回退" in result["error"]


def test_parser_hint_resolves_ambiguous_rf_net(snapshot, config):
    instruction = "把射频走线加宽到 0.7 mm，放到顶层"
    baseline = NaturalLanguageParser().parse(
        instruction,
        snapshot=snapshot,
        board_profile=config.board_profile,
        rules=config.rules,
    )
    assert baseline.status == "needs_clarification"
    assert any(question.field == "target_net" for question in baseline.questions)

    hinted = NaturalLanguageParser().parse(
        instruction,
        snapshot=snapshot,
        board_profile=config.board_profile,
        rules=config.rules,
        hints={"target_net": "PA_OUT"},
    )
    assert hinted.status == "ok"
    assert hinted.actions[0].target_net == "PA_OUT"


def test_parser_hint_cannot_invent_component(snapshot, config):
    result = NaturalLanguageParser().parse(
        "将 U99 向板内平移 2 mm",
        snapshot=snapshot,
        board_profile=config.board_profile,
        rules=config.rules,
        hints={"target_component": "U99"},
    )
    assert result.status == "needs_clarification"
    assert result.actions[0].target_component is None


class _StubLLMServer:
    """Loopback OpenAI-compatible endpoint for the real HTTP transport path.

    The other tests replace ``urlopen`` itself, which never proves the request
    line, headers or body are valid.  This stub binds an ephemeral port on
    127.0.0.1 so the resolver runs its unmodified code end to end.
    """

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.status = 200
        self.reply: dict = {
            "target_net": "PA_OUT",
            "target_component": "j1",
            "confidence": "b",
            "evidence": "指令只涉及射频主通道",
        }
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - stdlib naming
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                owner.requests.append(
                    {
                        "path": self.path,
                        "authorization": self.headers.get("Authorization"),
                        "content_type": self.headers.get("Content-Type"),
                        "body": json.loads(raw.decode("utf-8")),
                    }
                )
                content = json.dumps(owner.reply, ensure_ascii=False)
                payload = json.dumps(
                    {"choices": [{"message": {"content": content}}]},
                    ensure_ascii=False,
                ).encode("utf-8")
                self.send_response(owner.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format: str, *args: object) -> None:
                return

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


@pytest.fixture()
def stub_llm_server():
    server = _StubLLMServer()
    try:
        yield server
    finally:
        server.close()


def _use_direct_connection(monkeypatch) -> None:
    """Keep the loopback request off any system proxy configured on the host."""

    monkeypatch.setattr(llm_resolver.urllib.request, "getproxies", lambda: {})
    monkeypatch.setattr(llm_resolver.urllib.request, "_opener", None)


def test_llm_uses_real_http_transport(snapshot, config, monkeypatch, stub_llm_server):
    monkeypatch.setenv("TEST_INTENT_API_KEY", "local-secret")
    _use_direct_connection(monkeypatch)

    result = llm_resolver.resolve_intent_hints(
        "把射频走线加宽到 0.7 mm",
        snapshot,
        config.board_profile,
        _llm_config(base_url=stub_llm_server.base_url),
    )

    assert result["enabled"] is True
    assert result["hints"] == {"target_net": "PA_OUT", "target_component": "J1"}
    assert result["confidence"] == "B"
    assert len(stub_llm_server.requests) == 1
    captured = stub_llm_server.requests[0]
    assert captured["path"] == "/v1/chat/completions"
    assert captured["authorization"] == "Bearer local-secret"
    assert captured["content_type"] == "application/json"
    assert captured["body"]["model"] == "test-model"
    assert captured["body"]["temperature"] == 0.0
    prompt = captured["body"]["messages"][1]["content"]
    assert "PA_OUT" in prompt
    assert "J1" in prompt


def test_llm_http_error_falls_back_over_real_transport(
    snapshot, config, monkeypatch, stub_llm_server
):
    stub_llm_server.status = 500
    monkeypatch.setenv("TEST_INTENT_API_KEY", "local-secret")
    _use_direct_connection(monkeypatch)

    result = llm_resolver.resolve_intent_hints(
        "把射频走线加宽到 0.7 mm",
        snapshot,
        config.board_profile,
        _llm_config(base_url=stub_llm_server.base_url),
    )

    assert result["hints"] == {}
    assert "回退" in result["error"]
